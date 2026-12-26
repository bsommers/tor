"""Fill the GitHub cache: owners, repos, remote branches and open pull requests.

Rules: queries only; a set of rows is replaced only after a complete listing; one
failing owner never stops the others.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from .config import GitHubSettings
from .gh import Gh, GhError, scrub, valid_login
from .scanner import clean
from .store import Store

MAX_PAGES = 100
SEARCH_CAP = 1000
MAX_WINDOWS = 10
SEARCH_LENGTH = 250
BATCH = 20
BRANCH_MAX_AGE = 86400
_RATE = "rateLimit { cost remaining resetAt }"

ORGS_QUERY = """query($after: String) { %s
  viewer { organizations(first: 100, after: $after) {
    pageInfo { hasNextPage endCursor } nodes { login } } } }""" % _RATE

SWEEP_QUERY = """query($login: String!, $after: String) { %s
  repositoryOwner(login: $login) { __typename login
    repositories(first: SIZE, after: $after, ownerAffiliations: OWNER,
                 orderBy: {field: PUSHED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes { id name nameWithOwner url pushedAt isArchived isFork isPrivate
        defaultBranchRef { name target { oid } }
        refs(refPrefix: "refs/heads/") { totalCount }
        pullRequests(states: OPEN) { totalCount } } } } }""" % _RATE

_REFS = """refs(refPrefix: "refs/heads/", first: 100AFTER) { pageInfo { hasNextPage endCursor }
  nodes { name target { oid ... on Commit { committedDate author { name user { login } } } } } }"""

SEARCH_QUERY = """query($q: String!, $after: String) { %s
  search(type: ISSUE, query: $q, first: 100, after: $after) {
    issueCount pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest {
      number title isDraft url createdAt updatedAt reviewDecision mergeable
      headRefName headRefOid baseRefName author { login }
      headRepository { nameWithOwner } repository { nameWithOwner owner { login } }
      commits(last: 1) { nodes { commit { statusCheckRollup { state } } } } } } } }""" % _RATE


@dataclass
class Owner:
    login: str
    account: str = ""
    kind: str = ""
    status: str = "pending"      # ok | partial | not_found | error | skipped
    error: str = ""
    repos: int = 0
    keep_account: str = ""       # the account to keep on record, if this one differs

    def degrade(self, reason: str) -> None:
        self.status, self.error = "partial", clean(reason)[:300]


@dataclass
class SyncResult:
    owners: list[dict] = field(default_factory=list)
    repos: int = 0
    branch_repos: int = 0
    branches: int = 0
    pull_requests: int = 0
    queries: int = 0
    cost: int = 0
    seconds: float = 0.0
    rate: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def epoch(text: str | None) -> int:
    try:
        return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())
    except (AttributeError, ValueError):
        return 0


def _text(value, limit: int = 300) -> str:
    return clean(str(value or ""))[:limit]


class Session:
    """Sends queries, counts their cost and stops an account that is running low."""

    def __init__(self, gh: Gh, floor: int, result: SyncResult):
        self.gh, self.floor, self.result = gh, floor, result
        self.stopped: dict[str, str] = {}
        self.rate: dict[str, dict] = {}

    def query(self, text: str, account: str, variables: dict[str, str] | None = None):
        if reason := self.stopped.get(account):
            raise GhError(reason, "rate")
        for attempt in (1, 2):
            self.result.queries += 1
            try:
                data, errors = self.gh.query(text, account, variables)
                break
            except GhError as exc:
                if exc.kind == "rate":
                    reset = self.rate.get(account, {}).get("reset_at", "")
                    self.stopped[account] = f"rate limited{', resets ' + reset if reset else ''}"
                    raise GhError(self.stopped[account], "rate") from None
                if exc.kind != "transient" or attempt == 2:
                    raise
        if rate := data.get("rateLimit"):
            self.result.cost += rate.get("cost") or 0
            self.rate[account] = {"account": account or "(active)",
                                  "remaining": rate.get("remaining"),
                                  "reset_at": _text(rate.get("resetAt"), 30)}
            if (rate.get("remaining") or 0) < self.floor:
                self.stopped[account] = (f"below the rate floor of {self.floor}, "
                                         f"resets {self.rate[account]['reset_at']}")
        return data, errors


class Syncer:
    def __init__(self, settings: GitHubSettings, store: Store, gh: Gh,
                 progress: Callable[[str], None] = lambda _: None):
        self.settings, self.store, self.gh, self.progress = settings, store, gh, progress
        self.result = SyncResult()
        self.session = Session(gh, settings.rate_floor, self.result)
        self.complete_owner_list = True

    def warn(self, message: str) -> None:
        self.result.warnings.append(scrub(message, limit=300))

    # owners

    def _account_for(self, login: str, via: str = "") -> str:
        """Raises GhError when a token lookup fails: never fall back on a failure."""
        forced = dict(self.settings.accounts).get(login.lower())
        if forced:
            return forced
        if self.gh.has_login(login):
            return login
        if via:
            return via
        for user in self.settings.users:
            if self.gh.has_login(user):
                return user
        return ""  # gh's active account

    def owners(self) -> list[Owner]:
        found: dict[str, Owner] = {}

        def add(login: str, via: str = "") -> None:
            if not valid_login(login):
                self.warn(f"ignored invalid owner name '{login}'")
            elif login.lower() not in found:
                try:
                    found[login.lower()] = Owner(login, self._account_for(login, via))
                except GhError as exc:
                    found[login.lower()] = Owner(login, status="error", error=_text(exc))

        for user in self.settings.users:
            add(user)
        if self.settings.include_member_orgs:
            for user in self.settings.users:
                if not self._logged_in(user):
                    self.complete_owner_list = False
                    self.warn(f"no gh login for {user}: its organizations were not listed")
                    continue
                try:
                    after = None
                    for _ in range(MAX_PAGES):
                        data, errors = self.session.query(
                            ORGS_QUERY, user, {"after": after} if after else {})
                        if errors:
                            self.complete_owner_list = False
                            self.warn(f"organizations of {user}: {errors[0].get('message')}")
                        page = data["viewer"]["organizations"]
                        for node in page["nodes"]:
                            if node:
                                add(node["login"], user)
                        if not page["pageInfo"]["hasNextPage"]:
                            break
                        after = page["pageInfo"]["endCursor"]
                except (GhError, KeyError, TypeError) as exc:
                    self.complete_owner_list = False
                    self.warn(f"organizations of {user}: {exc}")
        for login in self.settings.extra_owners:
            add(login)
        return list(found.values())

    def _logged_in(self, user: str) -> bool:
        if not valid_login(user):
            return False
        try:
            return self.gh.has_login(user)
        except GhError as exc:
            self.warn(str(exc))
            return False

    # repositories

    def _sweep_pages(self, owner: Owner, account: str) -> tuple[list[dict], str] | None:
        """(repo nodes, why incomplete or ''); None when the account cannot find the owner."""
        nodes, after, size, problem = [], None, 100, ""
        for _ in range(MAX_PAGES):
            variables = {"login": owner.login} | ({"after": after} if after else {})
            try:
                data, errors = self.session.query(
                    SWEEP_QUERY.replace("SIZE", str(size)), account, variables)
            except GhError as exc:
                if exc.kind == "transient" and size > 25:
                    size //= 2
                    continue
                raise
            holder = data.get("repositoryOwner")
            if holder is None:
                if errors and any(e.get("type") != "NOT_FOUND" for e in errors):
                    raise GhError(str(errors[0].get("message")))
                return None
            if errors:
                problem = str(errors[0].get("message"))
            owner.kind = "org" if holder.get("__typename") == "Organization" else "user"
            owner.login = holder.get("login") or owner.login
            page = holder.get("repositories") or {}
            nodes += [n for n in page.get("nodes") or [] if n]
            info = page.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                return nodes, problem or ("" if info else "no page info")
            after = info["endCursor"]
        return nodes, "page limit reached"

    def sweep(self, owner: Owner) -> None:
        self.progress(f"repos of {owner.login}")
        others = [u for u in self.settings.users
                  if u != owner.account and self._logged_in(u)]
        try:
            for account in [owner.account, *others]:
                swept = self._sweep_pages(owner, account)
                if swept is not None:
                    owner.account = account
                    break
            else:
                owner.status, owner.error = "not_found", "not found, or no access"
                return
        except GhError as exc:
            owner.status = "skipped" if exc.kind == "rate" else "error"
            owner.error = _text(exc)
            return
        nodes, problem = swept
        login = owner.login.lower()
        # Another account may see less (public only): its listing must not prune.
        prior = self.store.rows("SELECT account FROM gh_owner WHERE login = ?", (login,))
        if (prior and prior[0]["account"] and prior[0]["account"] != owner.account
                and login not in dict(self.settings.accounts)):
            owner.keep_account = prior[0]["account"]
            problem = problem or (
                f"listed as {owner.account or '(active)'}, previously {owner.keep_account}; "
                f"nothing removed (set [github] accounts to accept)")
        owner.status, owner.repos = "ok", len(nodes)
        if problem:
            owner.degrade(problem)
        rows = [self._repo_row(owner, n) for n in nodes]
        old = {r["id"]: r for r in self.store.rows(
            "SELECT * FROM gh_repo WHERE lower(owner) = ?", (login,))}
        for row in rows:
            if prior := old.get(row["id"]):
                row["branches_sig"] = prior["branches_sig"]
                row["branches_at"] = prior["branches_at"]
        if not problem:
            for repo_id in set(old) - {r["id"] for r in rows}:
                self.store.replace("gh_branch", "repo_id = ?", (repo_id,), [])
            self.store.replace("gh_repo", "lower(owner) = ?", (login,), rows)
        else:  # never prune on an incomplete listing
            for row in rows:
                self.store.replace("gh_repo", "id = ?", (row["id"],), [row])
        self.result.repos += len(rows)

    @staticmethod
    def _repo_row(owner: Owner, node: dict) -> dict:
        default = node.get("defaultBranchRef") or {}
        full = _text(node["nameWithOwner"])
        return {
            "id": _text(node["id"]), "key": full.lower(), "owner": owner.login,
            "name": _text(node["name"]), "url": _text(node.get("url")),
            "private": bool(node.get("isPrivate")), "fork": bool(node.get("isFork")),
            "archived": bool(node.get("isArchived")), "pushed_at": epoch(node.get("pushedAt")),
            "default_branch": _text(default.get("name")),
            "default_oid": _text((default.get("target") or {}).get("oid"), 64),
            "branch_count": (node.get("refs") or {}).get("totalCount") or 0,
            "open_prs": (node.get("pullRequests") or {}).get("totalCount") or 0,
            "branches_sig": "", "branches_at": 0,
        }

    # remote branches

    @staticmethod
    def _sig(repo: dict) -> str:
        return json.dumps([repo["pushed_at"], repo["branch_count"], repo["default_oid"]])

    def branches(self, owner: Owner, full: bool) -> None:
        stale = int(time.time()) - BRANCH_MAX_AGE
        todo = [r for r in self.store.rows(
                    "SELECT * FROM gh_repo WHERE lower(owner) = ? ORDER BY pushed_at DESC",
                    (owner.login.lower(),))
                if full or r["branches_sig"] != self._sig(r) or r["branches_at"] < stale]
        for repo in [r for r in todo if not r["branch_count"]]:
            self._save_branches(repo, [])
        todo = [r for r in todo if r["branch_count"]]
        if todo:
            self.progress(f"branches of {len(todo)} repos of {owner.login}")
        queue = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
        while queue:
            batch = queue.pop(0)
            try:
                self._branch_batch(owner, batch)
            except GhError as exc:
                if exc.kind == "transient" and len(batch) > 1:
                    half = len(batch) // 2
                    queue[:0] = [batch[:half], batch[half:]]
                    continue
                owner.degrade(f"branches: {exc}")
                if exc.kind == "rate":
                    return

    def _branch_batch(self, owner: Owner, batch: list[dict]) -> None:
        declared, parts, variables = [], [], {}
        for i, repo in enumerate(batch):
            login, _, name = repo["key"].partition("/")
            declared.append(f"$o{i}: String!, $n{i}: String!")
            variables |= {f"o{i}": login, f"n{i}": name}
            parts.append(f"r{i}: repository(owner: $o{i}, name: $n{i}) "
                         f"{{ {_REFS.replace('AFTER', '')} }}")
        data, errors = self.session.query(
            f"query({', '.join(declared)}) {{ {_RATE} {' '.join(parts)} }}",
            owner.account, variables)
        failed = {e["path"][0] for e in errors if e.get("path")}
        for i, repo in enumerate(batch):
            alias = f"r{i}"
            node = data.get(alias)
            if alias in failed or not node or not node.get("refs"):
                owner.degrade("some branch listings failed")
                continue
            page = node["refs"]
            refs = list(page["nodes"])
            if page["pageInfo"]["hasNextPage"]:
                rest = self._more_branches(owner, repo, page["pageInfo"]["endCursor"])
                if rest is None:
                    owner.degrade("some branch listings failed")
                    continue
                refs += rest
            self._save_branches(repo, refs)

    def _more_branches(self, owner: Owner, repo: dict, after: str) -> list[dict] | None:
        login, _, name = repo["key"].partition("/")
        query = (f"query($o: String!, $n: String!, $after: String!) {{ {_RATE} "
                 f"repository(owner: $o, name: $n) {{ "
                 f"{_REFS.replace('AFTER', ', after: $after')} }} }}")
        refs: list[dict] = []
        for _ in range(MAX_PAGES):
            data, errors = self.session.query(
                query, owner.account, {"o": login, "n": name, "after": after})
            if errors or not data.get("repository"):
                return None
            page = data["repository"]["refs"]
            refs += page["nodes"]
            if not page["pageInfo"]["hasNextPage"]:
                return refs
            after = page["pageInfo"]["endCursor"]
        return None

    def _save_branches(self, repo: dict, refs: list[dict]) -> None:
        rows = []
        for ref in filter(None, refs):
            target = ref.get("target") or {}
            author = target.get("author") or {}
            rows.append({
                "repo_id": repo["id"], "name": _text(ref["name"]),
                "oid": _text(target.get("oid"), 64),
                "committed_ts": epoch(target.get("committedDate")),
                "author": _text((author.get("user") or {}).get("login") or author.get("name"), 80),
            })
        self.store.replace("gh_branch", "repo_id = ?", (repo["id"],), rows)
        with self.store.db:
            self.store.db.execute(
                "UPDATE gh_repo SET branches_sig = ?, branches_at = ? WHERE id = ?",
                (self._sig(repo), int(time.time()), repo["id"]))
        self.result.branch_repos += 1
        self.result.branches += len(rows)

    # pull requests

    def _search(self, query: str, account: str, window: bool = True
                ) -> tuple[list[dict], int, bool]:
        """(PR nodes, total matching, complete).

        One search returns at most SEARCH_CAP results; with ``window`` the rest is
        read by repeating it for ever older update times, so closed PRs can be pruned.
        """
        found: dict[str, dict] = {}
        total, cutoff = 0, ""
        for attempt in range(MAX_WINDOWS):
            text = f"{query} updated:<={cutoff}" if cutoff else query
            nodes, count, complete = self._search_window(text, account)
            total = total or count
            before = len(found)
            found |= {n.get("url") or f"{n['number']}": n for n in nodes}
            if complete or count <= SEARCH_CAP or not window:
                return list(found.values()), total, complete
            times = [n.get("updatedAt") for n in nodes if epoch(n.get("updatedAt"))]
            if len(found) == before or not times:
                break
            cutoff = min(times, key=epoch)
        return list(found.values()), total, False

    def _search_window(self, query: str, account: str) -> tuple[list[dict], int, bool]:
        nodes, after, total = [], None, 0
        for _ in range(-(-SEARCH_CAP // 100)):
            data, errors = self.session.query(
                SEARCH_QUERY, account, {"q": query} | ({"after": after} if after else {}))
            page = data.get("search") or {}
            total = page.get("issueCount") or 0
            nodes += [n for n in page.get("nodes") or [] if n and n.get("number")]
            info = page.get("pageInfo") or {}
            if errors or not info:
                self.warn(f"pull request search incomplete: "
                          f"{errors[0].get('message') if errors else 'no page info'}")
                return nodes, total, False
            if not info.get("hasNextPage"):
                return nodes, total, total <= SEARCH_CAP
            after = info["endCursor"]
        return nodes, total, False

    @staticmethod
    def _pr_row(node: dict, found_by: str, now: int) -> dict:
        repo = node["repository"]
        commits = (node.get("commits") or {}).get("nodes") or []
        rollup = (commits[0]["commit"].get("statusCheckRollup") or {}) if commits else {}
        full = _text(repo["nameWithOwner"])
        return {
            "key": full.lower(), "repo": full, "owner": _text(repo["owner"]["login"]),
            "number": int(node["number"]), "title": _text(node.get("title"), 200),
            "draft": bool(node.get("isDraft")),
            "author": _text((node.get("author") or {}).get("login"), 80),
            "head_repo": _text((node.get("headRepository") or {}).get("nameWithOwner")).lower(),
            "head_ref": _text(node.get("headRefName")),
            "head_oid": _text(node.get("headRefOid"), 64),
            "base_ref": _text(node.get("baseRefName")),
            "review": _text(node.get("reviewDecision"), 30).lower(),
            "mergeable": _text(node.get("mergeable"), 30).lower(),
            "checks": _text(rollup.get("state"), 30).lower(),
            "created_ts": epoch(node.get("createdAt")),
            "updated_ts": epoch(node.get("updatedAt")),
            "url": _text(node.get("url")), "found_by": found_by, "synced_at": now,
        }

    def _groups(self, owners: list[Owner]) -> list[list[Owner]]:
        by_account: dict[str, list[Owner]] = {}
        for owner in owners:
            by_account.setdefault(owner.account, []).append(owner)
        groups: list[list[Owner]] = []
        for members in by_account.values():
            group: list[Owner] = []
            for owner in members:
                if group and len(self._search_text(group + [owner])) > SEARCH_LENGTH:
                    groups.append(group)
                    group = []
                group.append(owner)
            groups.append(group)
        return groups

    @staticmethod
    def _search_text(owners: list[Owner]) -> str:
        scope = " ".join(f"{'org' if o.kind == 'org' else 'user'}:{o.login}" for o in owners)
        return f"is:pr is:open sort:updated-desc {scope}"

    def _upsert_prs(self, rows: list[dict]) -> None:
        for row in rows:
            self.store.replace("gh_pr", "key = ? AND number = ?",
                               (row["key"], row["number"]), [row])

    def pull_requests(self, owners: list[Owner], authors: list[str]) -> None:
        now = int(time.time())
        queue = self._groups(owners)
        while queue:
            group = queue.pop(0)
            self.progress(f"open pull requests of {', '.join(o.login for o in group)}")
            try:
                nodes, total, complete = self._search(
                    self._search_text(group), group[0].account, window=len(group) == 1)
            except GhError as exc:
                for owner in group:
                    owner.degrade(f"pull requests: {exc}")
                continue
            if total > SEARCH_CAP and len(group) > 1:
                queue[:0] = [[o] for o in group]
                continue
            rows = [self._pr_row(n, "owner", now) for n in nodes]
            for owner in group:
                login = owner.login.lower()
                mine = [r for r in rows if r["owner"].lower() == login]
                if complete and not owner.keep_account:
                    self.store.replace("gh_pr", "lower(owner) = ?", (login,), mine)
                else:
                    owner.degrade("pull request listing incomplete")
                    self._upsert_prs(mine)
        live = {o.login.lower() for o in owners}
        known = {r["login"] for r in self.store.rows("SELECT login FROM gh_owner")}
        self._authored(authors, live, (known | self.configured) - live, now)

    def _authored(self, authors: list[str], live: set[str], failed: set[str], now: int) -> None:
        """Open pull requests the users have on other people's repositories."""
        for account in authors:
            self.progress(f"open pull requests by {account}")
            try:
                nodes, _, complete = self._search(
                    f"is:pr is:open sort:updated-desc author:{account}", account)
            except GhError as exc:
                self.warn(f"pull requests by {account}: {exc}")
                continue
            found_by = f"author:{account.lower()}"
            rows = []
            for row in (self._pr_row(n, found_by, now) for n in nodes):
                owner = row["owner"].lower()
                if owner in live:
                    continue  # the owner search covers it
                if owner in failed:
                    row["found_by"] = "owner"  # so removing the owner purges it
                rows.append(row)
            if complete:
                self.store.replace("gh_pr", "found_by = ?", (found_by,), [])
            self._upsert_prs(rows)

    # renamed repositories

    def resolve_aliases(self, keys: set[str], accounts: dict[str, str]) -> None:
        """Follow renames for clone remotes under a synced owner that matched no repo."""
        known = {r["key"] for r in self.store.rows("SELECT key FROM gh_repo")}
        # A name that exists again is no longer an alias.
        self.store.replace("gh_alias", "old IN (SELECT key FROM gh_repo)", (), [])
        # Only a target that still exists is final: one renamed again, or "gone", is
        # asked about again.
        done = {r["old"] for r in self.store.rows("SELECT * FROM gh_alias") if r["new"] in known}
        query = (f"query($o: String!, $n: String!) {{ {_RATE} "
                 f"repository(owner: $o, name: $n) {{ nameWithOwner }} }}")
        for key in sorted(keys - known - done):
            login, _, name = key.partition("/")
            if login not in accounts:
                continue
            try:
                data, errors = self.session.query(
                    query, accounts[login], {"o": login, "n": name})
            except GhError as exc:
                if exc.kind == "rate":
                    return
                continue
            found = _text((data.get("repository") or {}).get("nameWithOwner")).lower()
            if not found and not (errors and all(e.get("type") == "NOT_FOUND" for e in errors)):
                continue  # only an explicit "not found" means the repo is gone
            self.store.replace("gh_alias", "old = ?", (key,), [{"old": key, "new": found}])

    # the whole run

    def run(self, *, full: bool = False, only: tuple[str, ...] = (),
            remote_keys: set[str] | None = None) -> SyncResult:
        start = time.monotonic()
        owners = self.owners()
        self.configured = {o.login.lower() for o in owners}
        if not only:
            self._forget_authors()
        if only:
            wanted = {o.lower() for o in only}
            for name in sorted(wanted - {o.login.lower() for o in owners}):
                self.warn(f"{name} is not a configured owner")
            owners = [o for o in owners if o.login.lower() in wanted]
        elif self.complete_owner_list:
            self._forget({o.login.lower() for o in owners})
        for owner in owners:
            if owner.status == "pending":
                self.sweep(owner)
        live = [o for o in owners if o.status in ("ok", "partial")]
        for owner in live:
            self.branches(owner, full)
        # A partial run cannot tell which PRs are on other people's repositories.
        authors = [] if only else [u for u in self.settings.users if self._logged_in(u)]
        self.pull_requests(live, authors)
        self.resolve_aliases(remote_keys or set(),
                             {o.login.lower(): o.account for o in live})

        now = int(time.time())
        for owner in owners:
            login = owner.login.lower()
            prior = self.store.rows(
                "SELECT synced_at, account FROM gh_owner WHERE login = ?", (login,))
            account = owner.keep_account or owner.account
            if not account and owner.status != "ok" and prior:
                # A failed lookup must not erase the record the prune guard compares.
                account = prior[0]["account"]
            synced = now if owner.status == "ok" else (prior[0]["synced_at"] if prior else 0)
            self.store.replace("gh_owner", "login = ?", (login,), [{
                "login": login, "name": owner.login, "kind": owner.kind,
                "account": account,
                "status": owner.status, "error": owner.error,
                "synced_at": synced, "attempted_at": now,
                "repo_count": self.store.rows(  # what the cache holds, even after a failure
                    "SELECT count(*) n FROM gh_repo WHERE lower(owner) = ?", (login,))[0]["n"]}])
            self.result.owners.append({
                "owner": owner.login, "kind": owner.kind, "account": owner.account,
                "status": owner.status, "repos": owner.repos, "error": owner.error})
        self.result.pull_requests = self.store.rows("SELECT count(*) n FROM gh_pr")[0]["n"]
        self.result.rate = list(self.session.rate.values())
        self.result.seconds = round(time.monotonic() - start, 1)
        return self.result

    def _forget_authors(self) -> None:
        """Drop PRs found through a user who is no longer configured."""
        wanted = {f"author:{u.lower()}" for u in self.settings.users}
        for row in self.store.rows(
                "SELECT DISTINCT found_by FROM gh_pr WHERE found_by != 'owner'"):
            if row["found_by"] not in wanted:
                self.store.replace("gh_pr", "found_by = ?", (row["found_by"],), [])

    def _forget(self, configured: set[str]) -> None:
        """Drop cached data of owners that are no longer configured."""
        for row in self.store.rows("SELECT login FROM gh_owner"):
            login = row["login"]
            if login in configured:
                continue
            self.store.replace("gh_branch", "repo_id IN (SELECT id FROM gh_repo WHERE "
                               "lower(owner) = ?)", (login,), [])
            for table, where in (("gh_repo", "lower(owner) = ?"),
                                 ("gh_pr", "found_by = 'owner' AND lower(owner) = ?"),
                                 ("gh_owner", "login = ?")):
                self.store.replace(table, where, (login,), [])
