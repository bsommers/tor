# One Ring phase 2: GitHub pull requests, remote branches, GitHub-only repos

Design note, updated to what was built. GitHub access is read-only: GraphQL queries and
`gh auth token`, nothing else.

## Owners
Configured users, the organizations each belongs to, and extra owners; deduplicated, each
with one `gh` account. An owner that is not found or not accessible is reported and does
not stop the sync.

## Fetching
1. Sweep, per owner, 100 repos a page: identity, push time, default branch, counts.
2. Open pull requests: one search per account for its owners, plus one by author for pull
   requests on other people's repos. Always rerun: checks and reviews do not move push time.
3. Branches: batches of 20 repos, only for repos that changed (push time, branch count or
   default tip) or were listed more than a day ago. Whether deleting a branch moves the
   push time is unverified, hence the daily relist.

Deeply nested queries hit GitHub's time limit, so the three are kept apart.

## Limits and errors
Every query asks for the remaining rate limit; an account below the floor, or rate
limited, is stopped and its cached data kept. Transient errors retry once and shrink the
page or batch. Rows are replaced only after a complete listing.

## Matching to clones
All remotes are read, after `insteadOf`. The key is (owner, name), ignoring case. A remote
under a configured owner that matches nothing is looked up once, which follows renames and
transfers. Branches join by upstream, else by name. Ahead/behind is computed locally when
the remote tip is present; otherwise the state is "differs".

## Not built
Ahead/behind for branches with no clone; automatic backoff and retry after a rate limit.
