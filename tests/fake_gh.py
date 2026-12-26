"""An in-memory GitHub behind the same Runner signature as the real `gh`."""

from __future__ import annotations

import json
import re

TOKENS = {"alice": "ghp_AAAAAAAAAAAAAAAAAAAA", "bob": "ghp_BBBBBBBBBBBBBBBBBBBB"}


def repo(full, branches=None, *, pushed="2030-01-01T00:00:00Z", prs=0):
    return {"full": full, "branches": {"main": "0" * 40} if branches is None else branches,
            "pushed": pushed, "prs": prs}


def pr(full, number, head, oid="1" * 40, *, author="alice", head_repo=None, title="change",
       updated="2030-01-02T00:00:00Z"):
    return {"full": full, "number": number, "head": head, "oid": oid, "author": author,
            "head_repo": head_repo or full, "title": title, "updated": updated}


class FakeGitHub:
    def __init__(self):
        self.tokens = dict(TOKENS)
        self.orgs = {"alice": ["acme"], "bob": []}
        self.owners = {"alice": "User", "acme": "Organization"}
        self.repos: list[dict] = []
        self.prs: list[dict] = []
        self.renamed: dict[str, str] = {}
        self.page_size = 2
        self.remaining = 5000
        self.token_errors: dict[str, str] = {}  # user -> stderr of a failing lookup
        self.cap = 0                  # search result limit; 0 = none
        self.fail = {}                # substring of the query or variables -> response
        self.calls: list[tuple[list[str], dict]] = []

    def __call__(self, argv, env):
        self.calls.append((list(argv), dict(env)))
        if argv[:3] == ["gh", "auth", "token"]:
            user = argv[argv.index("--user") + 1]
            if user in self.token_errors:
                return (1, "", self.token_errors[user])
            token = self.tokens.get(user)
            return (0, token + "\n", "") if token else (1, "", "no oauth token")
        assert argv[:3] == ["gh", "api", "graphql"], argv
        fields = dict(a.split("=", 1) for a, flag in zip(argv[1:], argv) if flag == "-f")
        query = fields.pop("query")
        assert query.lstrip().startswith("query")
        viewer = next((u for u, t in self.tokens.items() if t == env.get("GH_TOKEN")), "")
        for needle, response in self.fail.items():
            if needle in query or needle in fields.values():
                return response
        data, errors = self._answer(query, fields, viewer)
        data["rateLimit"] = {"cost": 1, "remaining": self.remaining,
                             "resetAt": "2030-01-01T01:00:00Z"}
        payload = {"data": data} | ({"errors": errors} if errors else {})
        return (1 if errors else 0), json.dumps(payload), ""

    def _page(self, items, after):
        start = int(after or 0)
        end = start + self.page_size
        return items[start:end], {"hasNextPage": end < len(items), "endCursor": str(end)}

    def _answer(self, query, fields, viewer):
        if "viewer" in query:
            nodes, info = self._page(self.orgs.get(viewer, []), fields.get("after"))
            return {"viewer": {"organizations": {
                "nodes": [{"login": n} for n in nodes], "pageInfo": info}}}, []
        if "repositoryOwner" in query:
            login = fields["login"]
            if login not in self.owners:
                return {"repositoryOwner": None}, []
            mine = [r for r in self.repos if r["full"].split("/")[0] == login]
            nodes, info = self._page(mine, fields.get("after"))
            return {"repositoryOwner": {
                "__typename": self.owners[login], "login": login,
                "repositories": {"pageInfo": info,
                                 "nodes": [self._repo(r) for r in nodes]}}}, []
        if "search(" in query:
            words = fields["q"].split()
            scope = {w.split(":")[1] for w in words if w.startswith(("user:", "org:"))}
            author = next((w[7:] for w in words if w.startswith("author:")), "")
            found = [p for p in self.prs
                     if (p["author"] == author if author else p["full"].split("/")[0] in scope)]
            until = next((w[10:] for w in words if w.startswith("updated:<=")), "")
            found = [p for p in found if not until or p["updated"] <= until]
            found.sort(key=lambda p: p["updated"], reverse=True)
            nodes, info = self._page(found[:self.cap or None], fields.get("after"))
            return {"search": {"issueCount": len(found), "pageInfo": info,
                               "nodes": [self._pr(p) for p in nodes]}}, []
        if "nameWithOwner } }" in query:
            key = f"{fields['o']}/{fields['n']}"
            new = self.renamed.get(key)
            if new:
                return {"repository": {"nameWithOwner": new}}, []
            return {"repository": None}, [{"type": "NOT_FOUND", "path": ["repository"],
                                           "message": "Could not resolve"}]
        data, errors = {}, []
        aliases = re.findall(r"(r\d+): repository", query) or ["repository"]
        for i, alias in enumerate(aliases):
            single = alias == "repository"
            key = (f"{fields['o']}/{fields['n']}" if single
                   else f"{fields[f'o{i}']}/{fields[f'n{i}']}")
            found = next((r for r in self.repos if r["full"].lower() == key), None)
            if found is None:
                data[alias] = None
                errors.append({"path": [alias], "message": "Could not resolve"})
                continue
            names = sorted(found["branches"])
            nodes, info = self._page(names, fields.get("after"))
            data[alias] = {"refs": {"pageInfo": info, "nodes": [
                {"name": n, "target": {"oid": found["branches"][n],
                                       "committedDate": found["pushed"],
                                       "author": {"name": "A", "user": None}}}
                for n in nodes]}}
        return data, errors

    def _repo(self, r):
        owner, name = r["full"].split("/")
        return {"id": f"id-{r['full']}", "name": name, "nameWithOwner": r["full"],
                "url": f"https://github.com/{r['full']}", "pushedAt": r["pushed"],
                "isArchived": False, "isFork": False, "isPrivate": True,
                "defaultBranchRef": {"name": "main",
                                     "target": {"oid": r["branches"].get("main", "")}},
                "refs": {"totalCount": len(r["branches"])},
                "pullRequests": {"totalCount": r["prs"]}}

    def _pr(self, p):
        return {"number": p["number"], "title": p["title"], "isDraft": False,
                "url": f"https://github.com/{p['full']}/pull/{p['number']}",
                "createdAt": "2030-01-01T00:00:00Z", "updatedAt": p["updated"],
                "reviewDecision": None, "mergeable": "MERGEABLE",
                "headRefName": p["head"], "headRefOid": p["oid"], "baseRefName": "main",
                "author": {"login": p["author"]},
                "headRepository": {"nameWithOwner": p["head_repo"]},
                "repository": {"nameWithOwner": p["full"],
                               "owner": {"login": p["full"].split("/")[0]}},
                "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "SUCCESS"}}}]}}
