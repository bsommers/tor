// One Ring web interface. Everything from the API is untrusted text: it only ever
// reaches the page through text nodes and checked attributes, never as markup.
import {
  createTone, frameStyles, mixHex, themeCssVars, toCssText, toUnitStyle,
} from "/static/vendor/framekit/index.js";

const PAGE = 500;          // rows fetched at a time when "All" is wider than that
const POLL_MS = 60_000;
const AGENTS = ["claude", "codex", "agy", "cursor", "grok", "opencode", "pi", "gemini", "qwen"];
const main = document.getElementById("main");
const status = document.getElementById("status");
const kit = new CSSStyleSheet();
document.adoptedStyleSheets = [kit];

let session = sessionStorage.getItem("or-session") || "";
let generation = 0;        // only the newest load may write to the page
let poll = 0;

// ---- DOM helpers ----

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (value === true) node.setAttribute(name, "");
    else if (value !== false && value != null) node.setAttribute(name, String(value));
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== ""));
  return node;
}

// Names written by others are isolated so right-to-left text cannot reorder the row.
const text = (value) => (value === undefined || value === null || value === ""
  ? "" : el("bdi", {}, String(value)));
const unknown = (value) => text(value) || el("span", { class: "muted" }, "unknown");
const chip = (tone, label) => el("span", { class: `chip fk-frame chip-${tone}` }, label);
const link = (href, ...children) => el("a", { href }, ...children);
const repoLink = (id, name) => (id
  ? link(`/repo?id=${encodeURIComponent(id)}`, text(name)) : text(name));
const count = (n, tone = "warning") => (n ? chip(tone, String(n)) : el("span", { class: "muted" }, "0"));

function when(iso) {
  if (!iso) return el("span", { class: "muted" }, "never");
  const date = new Date(iso);
  return el("time", { datetime: iso, title: iso },
    date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }));
}

function duration(seconds) {
  if (!seconds) return "0s";
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  return hours < 48 ? `${hours}h ${minutes % 60}m` : `${Math.floor(hours / 24)}d ${hours % 24}h`;
}

function prLink(number, url) {
  try {
    const parsed = new URL(url);
    if (parsed.protocol === "https:") {
      return el("a", { href: parsed.href, rel: "noopener noreferrer", target: "_blank" }, `#${number}`);
    }
  } catch { /* not a URL: show the number only */ }
  return `#${number}`;
}

function copyButton(value, label) {
  const button = el("button", { type: "button", class: "small", title: value }, label);
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(value);
      say(`Copied: ${value}`);
      button.textContent = "Copied";
    } catch {
      say("The clipboard is not available");
      button.textContent = "Copy failed";
    }
    setTimeout(() => { button.textContent = label; }, 1500);
  });
  return button;
}

const say = (message) => { status.textContent = message; };

// ---- API ----

class Unauthorized extends Error {}

async function api(path, params) {
  const query = params && params.toString();
  const response = await fetch(`/api/v1/${path}${query ? `?${query}` : ""}`, {
    headers: { authorization: `Bearer ${session}` }, cache: "no-store", credentials: "omit",
  });
  if (response.status === 401) throw new Unauthorized();
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `request failed (${response.status})`);
  return body;
}

function signOut(message) {
  session = "";
  sessionStorage.removeItem("or-session");
  showLogin(message);
}

async function redeem(code) {
  const response = await fetch("/web/login", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ code }), credentials: "omit", cache: "no-store",
  }).catch(() => null);
  if (!response || !response.ok) return false;
  session = (await response.json()).session;
  sessionStorage.setItem("or-session", session);
  return true;
}

// The code arrives in the fragment (never sent to a server, so never logged) and is
// removed from the address bar and history before anything else happens.
async function takeCode() {
  const match = /^#code=([A-Za-z0-9_-]{20,200})$/.exec(location.hash);
  if (!match) return null;
  history.replaceState(null, "", location.pathname + location.search);
  return redeem(match[1]);
}

function showLogin(message) {
  clearInterval(poll);
  generation += 1;
  document.body.classList.add("signed-out");
  document.title = "Sign in - One Ring";
  const input = el("input", { type: "password", id: "code", autocomplete: "off", required: true });
  const form = el("form", { class: "card fk-frame login" },
    el("h1", {}, "Speak, friend, and enter"),
    message ? el("p", { class: "error", role: "alert" }, message) : null,
    el("p", {}, "Run ", el("code", {}, "one-ring web"), " and open the link it prints, or paste the code after ",
      el("code", {}, "#code="), " here. A code works once, for two minutes."),
    el("label", { for: "code" }, "One-time code"), input,
    el("button", { type: "submit" }, "Sign in"));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const code = input.value.trim().replace(/^.*#code=/, "");
    if (await redeem(code)) { document.body.classList.remove("signed-out"); route(); }
    else showLogin("That code did not work. Make a new one with one-ring web.");
  });
  main.replaceChildren(form);
  input.focus();
}

// ---- list views ----

const select = (name, label, options) => ({ name, label, type: "select", options });
const input = (name, label, placeholder = "") => ({ name, label, type: "text", placeholder });
const check = (name, label) => ({ name, label, type: "checkbox" });
const tri = (name, label, yes, no) => select(name, label, [["", "any"], ["true", yes], ["false", no]]);
const AGENT_OPTIONS = [["", "any"], ...AGENTS.map((a) => [a, a])];

const col = (label, render, sort, desc) => ({ label, render, sort, desc });

const ACTIVITY_COLUMNS = [
  col("Last active", (r) => when(r.time), "time", true),
  col("Agent", (r) => [chip("primary", r.agent), r.parent ? " (subagent)" : ""], "agent"),
  col("Repo", (r) => (r.repo ? repoLink(r.repo_id, r.repo)
    : ["(unmapped) ", text(r.cwd)]), "repo"),
  col("Branch", (r) => [unknown(r.branch), r.branch_source === "inferred"
    ? el("span", { class: "muted" }, " (inferred)") : ""], "branch"),
  col("Started", (r) => when(r.started_at), "start", true),
  col("Took", (r) => duration(r.duration_s), "duration", true),
  col("Session", (r) => [
    el("span", { class: "mono" }, text(String(r.session_id).slice(0, 8))),
    r.subagents ? el("span", { class: "muted" }, ` +${r.subagents}`) : "",
    r.resume ? copyButton(r.resume, "Copy resume") : "",
  ], "session"),
];

const REPO_COLUMNS = [
  col("Repo", (r) => repoLink(r.repo_id, r.name), "name"),
  col("Owner", (r) => text(r.owner)),
  col("Head", (r) => (r.detached ? "(detached)" : text(r.current_branch))),
  col("Dirty", (r) => count(r.dirty_count), "dirty_count", true),
  col("Unpushed", (r) => count(r.unpushed, "danger"), "unpushed", true),
  col("Branches", (r) => String(r.branch_count ?? "")),
  col("Worktrees", (r) => String(r.worktree_count ?? "")),
  col("Open PRs", (r) => count(r.open_prs, "primary"), "open_prs", true),
  col("Last activity", (r) => when(r.last_activity), "last_activity", true),
  col("Last agent", (r) => text(r.last_agent)),
  col("Path", (r) => el("span", { class: "mono" }, text(r.path))),
];

const BRANCH_COLUMNS = [
  col("Branch", (r) => [text(r.name), r.is_default ? el("span", { class: "muted" }, " (default)") : ""], "name"),
  col("Repo", (r) => repoLink(r.repo_id, r.repo)),
  col("Where", (r) => (r.scope === "remote" ? "GitHub" : "local")),
  col("Ahead", (r) => (r.scope === "local" ? String(r.ahead ?? 0) : ""), "ahead", true),
  col("Behind", (r) => (r.scope === "local" ? String(r.behind ?? 0) : ""), "behind", true),
  col("Unpushed", (r) => (r.scope === "local" ? count(r.unpushed, "danger") : "")),
  col("Merged", (r) => (r.merged && !r.is_default ? chip("success", "merged") : "")),
  col("Upstream", (r) => (r.upstream_gone ? chip("warning", "gone") : text(r.upstream))),
  col("Open PR", (r) => (r.pr_number ? `#${r.pr_number}` : "")),
  col("Last commit", (r) => when(r.last_commit_at), "last_commit", true),
  col("Last agent", (r) => text(r.last_agent)),
];

const CHECK_TONES = { SUCCESS: "success", FAILURE: "danger", ERROR: "danger", PENDING: "warning" };
const PR_COLUMNS = [
  col("Number", (r) => prLink(r.number, r.url), "number", true),
  col("Title", (r) => text(r.title)),
  col("Repo", (r) => text(r.repo)),
  col("Head to base", (r) => [text(r.head), " → ", text(r.base)]),
  col("Author", (r) => text(r.author)),
  col("State", (r) => (r.draft ? chip("neutral", "draft") : chip("primary", "open"))),
  col("Review", (r) => text((r.review || "").replaceAll("_", " ").toLowerCase())),
  col("Checks", (r) => (r.checks
    ? chip(CHECK_TONES[r.checks] || "neutral", r.checks.toLowerCase()) : "")),
  col("Updated", (r) => when(r.updated_at), "updated", true),
  col("Local branch", (r) => (r.local_branches || []).map((b) => el("div", {}, text(b.branch)))),
];

const WORKTREE_COLUMNS = [
  col("Repo", (r) => repoLink(r.repo_id, r.repo)),
  col("Head", (r) => (r.detached ? ["detached at ", el("span", { class: "mono" }, text(String(r.head_sha).slice(0, 8)))] : text(r.branch))),
  col("Kind", (r) => (r.is_main ? "main" : "linked")),
  col("Dirty", (r) => count(r.dirty_count)),
  col("Flags", (r) => [r.missing ? chip("danger", "missing") : "", r.locked ? chip("neutral", "locked") : "",
    r.prunable ? chip("warning", "prunable") : "", r.error ? chip("danger", "error") : ""]),
  col("Path", (r) => el("span", { class: "mono" }, text(r.path))),
];

const VIEWS = {
  "/": {
    title: "Activity queue", noun: "entries", path: "activity", columns: ACTIVITY_COLUMNS,
    sort: "time", queue: true, empty: "No agent sessions in the index. Run: one-ring scan",
    filters: [input("repo", "Repo", "name or path"), input("branch", "Branch"),
      { name: "agent", label: "Agents", type: "agents" },
      select("since", "Active since", [["", "any time"], ["1h", "1 hour"], ["24h", "24 hours"], ["7d", "7 days"], ["30d", "30 days"]]),
      check("unmapped", "Only outside a repo"), check("subagents", "List subagents")],
  },
  "/repos": {
    title: "Repositories", noun: "repositories", path: "repos", columns: REPO_COLUMNS,
    sort: "last_activity", empty: "No repositories in the index. Run: one-ring scan",
    filters: [input("query", "Path contains"), input("owner", "GitHub owner"), input("root", "Under directory"),
      tri("dirty", "Uncommitted", "dirty", "clean"), tri("unpushed", "Unpushed", "yes", "no"),
      tri("has_open_prs", "Open PRs", "yes", "no"), select("agent", "Agent", AGENT_OPTIONS),
      select("since", "Active since", [["", "any time"], ["24h", "24 hours"], ["7d", "7 days"], ["30d", "30 days"]])],
  },
  "/branches": {
    title: "Branches", noun: "branches", path: "branches", columns: BRANCH_COLUMNS,
    sort: "last_commit", empty: "No branches in the index. Run: one-ring scan",
    filters: [input("repo", "Repo", "name, path or owner/name"),
      select("scope", "Where", [["", "local"], ["remote", "GitHub"], ["all", "both"]]),
      tri("merged", "Merged", "merged", "not merged"), tri("unpushed", "Unpushed", "yes", "no"),
      select("stale_days", "Stale", [["", "any age"], ["30", "30+ days"], ["90", "90+ days"], ["365", "a year+"]]),
      select("agent", "Agent", AGENT_OPTIONS)],
  },
  "/prs": {
    title: "Open pull requests", noun: "pull requests", path: "pull-requests", columns: PR_COLUMNS,
    sort: "updated", empty: "No open pull requests in the cache. Run: one-ring sync",
    filters: [input("repo", "Repo", "name or owner/name"), input("owner", "Owner"), input("author", "Author"),
      tri("draft", "Draft", "drafts", "ready"),
      select("checks", "Checks", [["", "any"], ["SUCCESS", "success"], ["FAILURE", "failure"], ["PENDING", "pending"]])],
  },
  "/worktrees": {
    title: "Worktrees", noun: "worktrees", path: "worktrees", columns: WORKTREE_COLUMNS,
    sort: "", empty: "No worktrees in the index. Run: one-ring scan",
    filters: [input("repo", "Repo", "name or path"), tri("dirty", "Uncommitted", "dirty", "clean"),
      tri("linked", "Kind", "linked", "main")],
  },
};

function table(id, caption, columns) {
  const body = el("tbody");
  const head = el("tr", {}, columns.map((c) => el("th", { scope: "col" },
    c.sort && c.onsort
      ? el("button", { type: "button", "aria-description": "Sortable", onclick: c.onsort }, c.label,
        el("span", { class: "arrow", "aria-hidden": "true" }))
      : c.label)));
  const captionNode = el("caption", { id }, caption);
  const node = el("div", { class: "scroll", role: "region", "aria-labelledby": id, tabindex: "0" },
    el("table", {}, captionNode, el("thead", {}, head), body));
  return { node, body, head, caption: captionNode };
}

const rows = (items, columns) => items.map((item) => el("tr", {},
  columns.map((c) => el("td", { "data-label": c.label }, el("div", {}, c.render(item))))));

function filterControl(filter, params, apply) {
  const id = `f-${filter.name}`;
  if (filter.type === "agents") {
    const chosen = new Set(params.getAll("agent"));
    const summary = el("summary", {}, chosen.size ? `Agents (${chosen.size})` : "Agents: any");
    const boxes = AGENTS.map((agent) => el("label", {},
      el("input", { type: "checkbox", checked: chosen.has(agent), onchange: (event) => {
        if (event.target.checked) chosen.add(agent); else chosen.delete(agent);
        summary.textContent = chosen.size ? `Agents (${chosen.size})` : "Agents: any";
        apply("agent", [...chosen]);
      } }), ` ${agent}`));
    return el("details", { class: "agents" }, summary, el("div", { class: "card fk-frame" }, boxes));
  }
  if (filter.type === "checkbox") {
    return el("label", { class: "check" }, el("input", { type: "checkbox", checked: params.get(filter.name) === "true",
      onchange: (e) => apply(filter.name, e.target.checked ? "true" : "") }), ` ${filter.label}`);
  }
  let control;
  if (filter.type === "select") {
    control = el("select", { id, onchange: (e) => apply(filter.name, e.target.value) },
      filter.options.map(([value, label]) => el("option", { value }, label)));
    control.value = params.get(filter.name) || "";
  } else {
    let timer = 0;
    control = el("input", { id, type: "search", placeholder: filter.placeholder, maxlength: "1024",
      oninput: (e) => { clearTimeout(timer); timer = setTimeout(() => apply(filter.name, e.target.value.trim()), 300); } });
    control.value = params.get(filter.name) || "";
  }
  return el("label", { for: id }, filter.label, control);
}

function queueSize(params, apply) {
  const current = params.get("latest") || "50";
  const presets = ["25", "50", "100", "500", "all"];
  const custom = el("input", { type: "number", id: "f-custom", min: "1", max: "1000000",
    value: presets.includes(current) ? "" : current, "aria-label": "Number of latest entries" });
  const choose = el("select", { id: "f-latest" },
    [...presets.map((v) => el("option", { value: v }, v === "all" ? "All" : v)),
      el("option", { value: "custom" }, "Custom")]);
  choose.value = presets.includes(current) ? current : "custom";
  custom.hidden = choose.value !== "custom";
  choose.addEventListener("change", () => {
    custom.hidden = choose.value !== "custom";
    if (custom.hidden) apply("latest", choose.value === "50" ? "" : choose.value);
    else custom.focus();
  });
  custom.addEventListener("change", () => {
    if (/^[1-9][0-9]{0,6}$/.test(custom.value)) apply("latest", custom.value);
  });
  return [el("label", { for: "f-latest" }, "Latest", choose), custom];
}

function listView(view) {
  const params = new URLSearchParams(location.search);
  const columns = view.columns.map((c) => ({ ...c, onsort: c.sort ? () => sortBy(c) : null }));
  const direction = () => params.get("order")
    || (columns.find((c) => c.sort === (params.get("sort") || view.sort))?.desc ? "desc" : "asc");
  const t = table("caption", view.title, columns);
  const notes = el("div", { class: "notes" });
  const more = el("button", { type: "button", hidden: true }, "Load more");
  const fresh = el("button", { type: "button", class: "fresh", hidden: true });
  const filters = el("form", { class: "filters card fk-frame", role: "search",
    onsubmit: (e) => e.preventDefault() });
  let items = [];
  let cursor = "";
  let baseline = null;

  function apply(name, value) {
    if (!filters.isConnected) return; // a pending keystroke of a view already left
    params.delete(name);
    for (const v of [value].flat()) if (v) params.append(name, v);
    remember();
    load();
  }
  function remember() {
    const query = params.toString();
    history.replaceState(null, "", location.pathname + (query ? `?${query}` : ""));
  }
  function sortBy(column) {
    const same = (params.get("sort") || view.sort) === column.sort;
    const next = same ? (direction() === "asc" ? "desc" : "asc") : (column.desc ? "desc" : "asc");
    params.set("sort", column.sort);
    params.set("order", next);
    const query = params.toString();
    history.pushState(null, "", `${location.pathname}?${query}`);
    load();
  }
  function request() {
    const query = new URLSearchParams(params);
    if (view.queue && !query.has("latest")) query.set("latest", "50");
    query.set("detail", "full");
    query.set("limit", String(PAGE));
    return query;
  }
  function markSort() {
    const current = params.get("sort") || view.sort;
    columns.forEach((c, i) => {
      const th = t.head.children[i];
      if (c.sort && c.sort === current) th.setAttribute("aria-sort", direction() === "asc" ? "ascending" : "descending");
      else th.removeAttribute("aria-sort");
    });
  }
  function describe(total) {
    const sorted = columns.find((c) => c.sort === (params.get("sort") || view.sort));
    const latest = params.get("latest") || "50";
    const all = view.queue && latest === "all" ? "All " : "";
    const newestOnly = view.queue && latest !== "all" ? ` (latest ${latest})` : "";
    return `${all}${total} ${view.noun}${newestOnly}${items.length < total ? `, showing ${items.length}` : ""}`
      + (sorted ? `, sorted by ${sorted.label}, ${direction() === "asc" ? "ascending" : "descending"}` : "");
  }
  const newest = () => new URLSearchParams([
    ...[...params].filter(([k]) => !["sort", "order", "latest"].includes(k)),
    ["latest", "25"], ["limit", "25"]]);
  const identity = (r) => `${r.agent}\n${r.session_id}\n${r.time}`;

  async function load() {
    const mine = ++generation;
    t.node.setAttribute("aria-busy", "true");
    fresh.hidden = true;
    more.hidden = true; // its cursor belongs to the rows being replaced
    markSort();
    try {
      const [page, latest] = await Promise.all([
        api(view.path, request()), view.queue ? api(view.path, newest()) : null]);
      if (mine !== generation) return;
      items = page.items;
      cursor = page.next_cursor || "";
      baseline = latest && new Set(latest.items.map(identity));
      draw(page);
    } catch (error) {
      if (mine !== generation) return;
      fail(error, () => {
        items = [];
        t.body.replaceChildren();
        more.hidden = true;
        t.caption.textContent = view.title;
        notes.replaceChildren(el("p", { class: "error", role: "alert" }, "Could not load: ", text(error.message)));
      });
    } finally {
      t.node.removeAttribute("aria-busy");
    }
  }
  function draw(page) {
    const filtered = view.filters.some((f) => params.has(f.name));
    if (items.length) t.body.replaceChildren(...rows(items, columns));
    else {
      t.body.replaceChildren(el("tr", { class: "none" }, el("td", { colspan: columns.length },
        filtered ? ["Nothing matches these filters. ", el("button", { type: "button", onclick: clear }, "Clear filters")]
          : view.empty)));
    }
    more.hidden = !cursor;
    t.caption.textContent = describe(page.total);
    notes.replaceChildren(...[
      page.indexed_at ? el("p", { class: "muted" }, "Oldest repository scan: ", when(page.indexed_at)) : null,
      ...page.warnings.map((w) => el("p", { class: "warning" }, text(w)))].filter(Boolean));
    say(describe(page.total));
  }
  function clear() {
    location.assign(location.pathname);
  }
  more.addEventListener("click", async () => {
    const mine = generation;
    const query = request();
    query.set("cursor", cursor);
    more.disabled = true;
    try {
      const page = await api(view.path, query);
      if (mine !== generation) return;
      const added = rows(page.items, columns);
      items = items.concat(page.items);
      cursor = page.next_cursor || "";
      t.body.append(...added);
      more.hidden = !cursor;
      t.caption.textContent = describe(page.total);
      say(describe(page.total));
    } catch (error) {
      fail(error, () => say(`Could not load more: ${error.message}`));
    } finally {
      more.disabled = false;
    }
  });
  fresh.addEventListener("click", () => load());

  filters.append(...[view.queue ? queueSize(params, apply) : [],
    view.filters.map((f) => filterControl(f, params, apply))].flat());
  main.replaceChildren(el("h1", {}, view.title), filters, notes, fresh, t.node, more);
  if (view.queue) {
    // New work is announced, never slipped into the rows being read.
    poll = setInterval(async () => {
      if (document.hidden || !baseline) return;
      try {
        const page = await api(view.path, newest());
        const added = page.items.filter((r) => !baseline.has(identity(r))).length;
        if (added && fresh.hidden) say("New activity is available");
        fresh.textContent = `${added}${added === 25 ? "+" : ""} new or updated, show`;
        fresh.hidden = !added;
      } catch (error) {
        fail(error, () => {});
      }
    }, POLL_MS);
  }
  return load();
}

function fail(error, otherwise) {
  if (error instanceof Unauthorized) signOut("The session ended (the server restarted or it expired).");
  else otherwise();
}

// ---- one repository ----

async function repoView() {
  const id = new URLSearchParams(location.search).get("id") || "";
  const mine = ++generation;
  main.replaceChildren(el("h1", {}, "Repository"), el("p", {}, "Loading..."));
  let data;
  try {
    if (!/^[0-9a-f]{12}$/.test(id)) throw new Error("no such repository");
    data = await api(`repos/${id}`, new URLSearchParams({ detail: "full" }));
  } catch (error) {
    if (mine === generation) {
      fail(error, () => main.replaceChildren(el("h1", {}, "Repository"),
        el("p", { class: "error", role: "alert" }, "Could not load: ", text(error.message)),
        el("p", {}, link("/repos", "All repositories"))));
    }
    return;
  }
  if (mine !== generation) return;
  const repo = data.repo;
  document.title = `${repo.name} - One Ring`;
  const facts = [
    ["Path", repo.path], ["Remote", repo.remote_url], ["Current branch", repo.detached ? "(detached)" : repo.current_branch],
    ["Default branch", repo.default_branch], ["Uncommitted changes", repo.dirty_count], ["Unpushed commits", repo.unpushed],
    ["Stashes", repo.stashes], ["Open pull requests", repo.open_prs], ["Status", repo.status_note], ["Next step", repo.next_step],
    ["Errors", (repo.errors || []).join("; ")],
  ].filter(([, v]) => v !== undefined && v !== "");
  const section = (title, items, total, columns) => {
    const shown = items.length < total ? `${title} (${items.length} of ${total})` : `${title} (${total})`;
    const t = table(`c-${title.replaceAll(" ", "-")}`, shown, columns.map((c) => ({ ...c, sort: null })));
    t.body.replaceChildren(...rows(items, columns));
    return t.node;
  };
  const without = (columns, label) => columns.filter((c) => c.label !== label);
  main.replaceChildren(
    el("h1", {}, text(repo.name)),
    el("dl", { class: "card fk-frame facts" }, facts.map(([k, v]) => [el("dt", {}, k), el("dd", {}, text(v))]).flat()),
    el("p", { class: "muted" }, "Actions (delete merged branches, prune worktrees, post to Plane) are not enabled in this version."),
    section("Worktrees", data.worktrees, data.totals.worktrees, without(WORKTREE_COLUMNS, "Repo")),
    section("Branches", data.branches, data.totals.branches, without(BRANCH_COLUMNS, "Repo")),
    section("Pull requests", data.pull_requests, data.totals.pull_requests, without(PR_COLUMNS, "Repo")),
    section("Activity", data.activity, data.totals.activity, without(ACTIVITY_COLUMNS, "Repo")),
    el("p", {}, link(`/?repo=${encodeURIComponent(repo.path)}&latest=all`, "All activity in this repository")),
    ...data.warnings.map((w) => el("p", { class: "warning" }, text(w))));
  say(`Repository ${repo.name}`);
}

// ---- routing ----

async function route(focus = false) {
  clearInterval(poll);
  generation += 1;
  if (!session) return showLogin();
  document.body.classList.remove("signed-out");
  const path = location.pathname;
  const view = VIEWS[path];
  document.title = `${view ? view.title : "Repository"} - One Ring`;
  for (const a of document.querySelectorAll("nav a")) {
    if (a.getAttribute("href") === path) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  const done = path === "/repo" ? repoView() : listView(view || VIEWS["/"]);
  if (focus) {
    if (path === "/repo") await done; // its heading is replaced once the data is in
    const heading = main.querySelector("h1");
    if (heading) { heading.tabIndex = -1; heading.focus(); }
  }
  return done;
}

document.addEventListener("click", (event) => {
  const a = event.target.closest("a[href^='/']");
  if (!a || event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey) return;
  event.preventDefault();
  history.pushState(null, "", a.getAttribute("href"));
  scrollTo(0, 0);
  route(true);
});
window.addEventListener("popstate", () => route());
// A fragment jump also fires popstate, which would rebuild the view and lose the focus.
document.querySelector(".skip").addEventListener("click", (event) => {
  event.preventDefault();
  main.focus();
});
window.addEventListener("hashchange", async () => {
  const ok = await takeCode();
  if (ok === true) route();
  else if (ok === false) showLogin("That link was already used or has expired.");
});
document.getElementById("refresh").addEventListener("click", () => route());
document.getElementById("signout").addEventListener("click", async () => {
  await fetch("/web/logout", { method: "POST", headers: { authorization: `Bearer ${session}` },
    credentials: "omit" }).catch(() => null);
  signOut("Signed out.");
});

// ---- themes: colours come from themes.py, frames from framekit ----

const SHAPES = {
  heavy: { card: { shape: "notched", variant: "surface", borderWidth: 2 }, chip: "square", radius: "none" },
  double: { card: { shape: "rounded", variant: "double" }, chip: "rounded", radius: "sm" },
  round: { card: { shape: "rounded", variant: "outline" }, chip: "pill", radius: "md" },
};

function frameTheme(name, p) {
  const tone = (solid, border = solid) => createTone(solid, {
    contrast: solid === p.primary ? p["on-primary"] : p.canvas, fg: solid, border,
    accent: solid, surface: p.surface, ink: p.ink,
    subtle: mixHex(solid, p.surface, 0.06), muted: mixHex(solid, p.surface, 0.12),
  });
  const serif = p.frame === "round" ? "system-ui, sans-serif" : "Palatino, 'Book Antiqua', Georgia, serif";
  const radius = p.frame === "heavy" ? "2px" : "6px";
  return {
    name, source: "one-ring themes.py", canvas: p.canvas, panel: p.surface, ink: p.ink, mutedText: p.muted,
    fonts: { sans: "system-ui, sans-serif", mono: "ui-monospace, Menlo, Consolas, monospace", display: serif },
    radii: { card: radius, pill: "9999px" }, colorScheme: p.dark ? "dark" : "light",
    tones: { neutral: tone(p.ink, p.control), primary: tone(p.primary, p.accent), success: tone(p.success),
      warning: tone(p.accent), danger: tone(p.error) },
  };
}

let themes = null;
const dark = matchMedia("(prefers-color-scheme: dark)");

function paint() {
  if (!themes) return;
  const root = document.documentElement;
  const name = root.dataset.theme in themes ? root.dataset.theme : (dark.matches ? "plain-dark" : "plain-light");
  const theme = frameTheme(name, themes[name]);
  const look = SHAPES[themes[name].frame];
  const vars = toUnitStyle(themeCssVars(theme));
  const css = (options) => toCssText(frameStyles(options, theme.tones));
  kit.replaceSync([
    `:root{${toCssText(vars)}}`,
    `.card{${css({ ...look.card, tone: "primary", radius: look.radius, padding: "md" })}}`,
    `button,.filters select,.filters input:not([type=checkbox]),.tools select,.login input{${
      css({ shape: "rounded", variant: "outline", tone: "neutral", radius: look.radius, padding: "xs" })}}`,
    ...Object.keys(theme.tones).map((tone) =>
      `.chip-${tone}{${css({ shape: look.chip, variant: "surface", tone, radius: look.radius, padding: "0" })}}`),
  ].join("\n"));
}

async function start() {
  const data = await fetch("/static/themes.json").then((r) => r.json()).catch(() => null);
  const choice = document.getElementById("theme");
  if (data) {
    themes = data.themes;
    choice.append(...Object.entries(themes).map(([name, p]) => el("option", { value: name }, p.label)));
  }
  choice.value = document.documentElement.dataset.theme || "";
  choice.addEventListener("change", () => {
    if (choice.value) document.documentElement.dataset.theme = choice.value;
    else delete document.documentElement.dataset.theme;
    try { localStorage.setItem("or-theme", choice.value); } catch { /* not remembered */ }
    paint();
  });
  dark.addEventListener("change", paint);
  paint();
  const ok = await takeCode();
  if (ok === false && !session) showLogin("That link was already used or has expired.");
  else route();
}

start();
