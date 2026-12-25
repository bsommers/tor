"""Actions that would change something. All disabled.

There is deliberately no implementation behind these. Enabling any of them needs
the owner's approval, plus a preview and a confirmation for each run.
"""

from __future__ import annotations

from typing import NoReturn


class ActionDisabledError(RuntimeError):
    pass


def _refuse(what: str) -> NoReturn:
    raise ActionDisabledError(
        f"{what} is disabled. One Ring only tracks; it changes nothing.")


def delete_merged_branches(*_args, **_kwargs) -> NoReturn:
    _refuse("Deleting merged branches")


def prune_worktrees(*_args, **_kwargs) -> NoReturn:
    _refuse("Pruning worktrees")


def post_to_plane(*_args, **_kwargs) -> NoReturn:
    _refuse("Posting to Plane")


ACTIONS = {
    "delete-merged": delete_merged_branches,
    "prune-worktrees": prune_worktrees,
    "plane-post": post_to_plane,
}
