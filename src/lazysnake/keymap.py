"""Keymap: every lazysnake keybinding is data, so users can remap it.

Each panel declares ``ACTIONS`` — ``(action_id, description)`` pairs — and
:func:`bind_keys` generates the panel's ``BINDINGS`` from a key table.
The default table is :data:`DEFAULT_KEYS`; user config ``[keys]`` overlays
it (unknown entries are reported, duplicates within one panel are errors).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol, TypeVar, cast

from textual.binding import Binding

_LIST_SCROLL = {"pan_left": "H", "pan_right": "L"}

_LIST_RANGE = {"toggle_range": "alt+z", "range_up": "shift+up", "range_down": "shift+down"}

# panel_id -> action_id -> key
DEFAULT_KEYS: dict[str, dict[str, str]] = {
    "global": {
        "commands": "?",
        "cursor_down": "j",
        "cursor_up": "k",
        "toggle_log": "@",
        "command_log_options": "alt+l",
        "shell_command": ":",
        "next_screen": "+",
        "previous_screen": "_",
        "edit_config": "alt+shift+c",
        "suspend_process": "ctrl+z",
        "sequencer_options": "m",
        "page_main_down": "ctrl+d",
        "page_main_up": "ctrl+u",
        "focus_files": "1",
        "focus_branches": "2",
        "focus_commits": "3",
        "focus_stash": "4",
        "focus_tags": "5",
        "focus_diff": "6",
        "focus_status": "0",
        "next_tab": "}",
        "previous_tab": "{",
        "jump_back": "alt+left",
        "jump_forward": "alt+right",
        "fetch": "f",
        "pull": "p",
        "push": "P",
        "host_links": "alt+o",
        "rebase_continue": "R",
        "rebase_abort": "K",
        "sequencer_skip": "ctrl+s",
        "jump_diff_file": "alt+j",
        "toggle_whitespace": "alt+i",
        "custom_patch_menu": "ctrl+x",
        "undo": "z",
        "redo": "ctrl+y",
        "context_down": "[",
        "context_up": "]",
        "compare_revisions": "alt+v",
        "rename_less": "(",
        "rename_more": ")",
        "next_renderer": "|",
        "previous_renderer": "\\",
        "recent_repos": "ctrl+r",
        "worktrees": "W",
        "submodules": "U",
        "grep": "ctrl+g",
        "grep_staged": "ctrl+k",
        "browse_files": "ctrl+t",
        "reflog": "ctrl+e",
        "bisect_view": "V",
        "refresh": "r",
        "quit": "q",
    },
    "files": {
        **_LIST_SCROLL,
        "toggle_stage": "space",
        "toggle_stage_all": "a",
        "mark_file": "x",
        "mark_range": "v",
        "range_down": "shift+down",
        "range_up": "shift+up",
        "filter_status": "alt+f",
        "jump_file": "ctrl+f",
        "difftool": "D",
        "clear_marks": "escape",
        "stash_files": "w",
        "commit": "c",
        "editor_commit": "C",
        "skip_hooks": "alt+h",
        "fixup_base": "alt+x",
        "amend": "A",
        "discard": "d",
        "upstream_reset": "g",
        "worktree_reset": "alt+r",
        "open_default": "O",
        "stash": "s",
        "stash_message": "S",
        "stash_options": "alt+s",
        "ignore": "i",
        "ignore_options": "I",
        "copy_path": "y",
        "copy_options": "ctrl+o",
        "open_editor": "E",
        "file_history": "h",
        "blame": "B",
        "resolve_ours": "o",
        "resolve_theirs": "t",
        "resolve_union": "b",
        "enter_entry": "enter",
        "toggle_tree": "`",
        "collapse_all": "-",
        "expand_all": "=",
        "tree_left": "left",
        "tree_right": "right",
        "filter": "/",
    },
    "branches": {
        **_LIST_SCROLL,
        **_LIST_RANGE,
        "checkout": "space",
        "checkout_by_name": "c",
        "checkout_previous": "-",
        "force_checkout": "F",
        "git_flow": "alt+f",
        "toggle_log_ref": "v",
        "move_to_branch": "alt+m",
        "rename": "e",
        "sort": "s",
        "clear_filter": "escape",
        "ref_history": "h",
        "new_tag": "t",
        "new_worktree": "alt+w",
        "reset": "g",
        "bisect_bad": "B",
        "bisect_good": "G",
        "difftool": "alt+d",
        "tracking_options": "alt+u",
        "new_branch": "n",
        "branch_from": "N",
        "copy_branch": "y",
        "delete_branch": "d",
        "force_delete_branch": "D",
        "merge_branch": "M",
        "fast_forward": "f",
        "rebase_onto": "r",
        "set_upstream": "u",
        "remotes": "m",
        "copy_review_url": "o",
        "compare": "enter",
        "filter": "/",
    },
    "commits": {
        **_LIST_SCROLL,
        **_LIST_RANGE,
        "checkout_commit": "space",
        "cherry_pick": "C",
        "toggle_pick": "y",
        "pick_branch": "alt+y",
        "move_branch": "alt+m",
        "log_options": "l",
        "commit_details": "i",
        "commit_difftool": "alt+d",
        "copy_short_sha": "alt+s",
        "tag_commit": "t",
        "worktree_from": "alt+w",
        "fixup_parent": "alt+f",
        "fixup_message": "alt+c",
        "mark_rebase_base": "alt+b",
        "revert": "v",
        "reword": "r",
        "reword_editor": "alt+e",
        "author": "alt+a",
        "fixup": "f",
        "amend_commit": "A",
        "autosquash": "F",
        "reset_to_commit": "g",
        "drop_commit": "D",
        "squash_commit": "S",
        "move_up": "<",
        "move_down": ">",
        "copy_sha": "Y",
        "commit_files": "enter",
        "branch_from": "n",
        "apply_patch": "w",
        "bisect_bad": "B",
        "bisect_good": "G",
        "bisect_reset": "ctrl+b",
        "todo_editor": "T",
        "filter": "/",
        "patch_mark": "m",
        "patch_apply": "a",
        "patch_cherry": "c",
        "patch_clear": "x",
    },
    "stash": {
        **_LIST_SCROLL,
        **_LIST_RANGE,
        "apply_stash": "space",
        "stash_files": "enter",
        "copy_stash": "y",
        "stash_worktree": "alt+w",
        "apply_with_index": "A",
        "stash_staged": "S",
        "stash_keep_index": "s",
        "branch_from_stash": "n",
        "commit_stash_branch": "N",
        "pop_stash": "p",
        "drop_stash": "d",
        "rename_stash": "r",
        "filter": "/",
    },
    "tags": {
        **_LIST_SCROLL,
        **_LIST_RANGE,
        "checkout_tag": "space",
        "push_tag": "P",
        "tag_history": "h",
        "toggle_tag_log": "v",
        "tag_worktree": "alt+w",
        "tag_reset": "g",
        "tag_difftool": "D",
        "tag_bad": "B",
        "tag_good": "G",
        "new_tag": "n",
        "branch_from": "N",
        "copy_tag": "y",
        "delete_tag": "d",
        "compare": "enter",
        "filter": "/",
    },
    "preview": {"leave_preview": "escape"},
    "diff": {
        "stage_hunk": "space",
        "toggle_unit": "a",
        "stage_line": "l",
        "discard": "d",
        "edit_hunk": "e",
        "external_hunk": "alt+e",
        "mark_lines": "v",
        "next_hunk": "n",
        "previous_hunk": "N",
        "switch_side": "tab",
        "next_file": "alt+down",
        "previous_file": "alt+up",
        "find_text": "/",
        "next_match": "alt+n",
        "previous_match": "alt+p",
        "copy_lines": "y",
        "copy_path": "Y",
        "jump_line": "g",
        "jump_file": "ctrl+f",
        "match_line": "M",
        "line_origin": "B",
        "open_default": "O",
        "head_message": "u",
        "open_editor": "E",
        "difftool": "D",
        "commit": "c",
        "editor_commit": "C",
        "skip_hooks": "alt+h",
        "fixup_base": "alt+x",
        "whole_file": "=",
        "ignore_whitespace": "w",
        "leave_diff": "escape",
        "scroll_left": "H",
        "scroll_right": "L",
    },
}


@dataclass
class Keymap:
    """Resolved key table with provenance for diagnostics."""

    keys: dict[str, dict[str, str]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def key(self, panel: str, action: str) -> str:
        table = self.keys.get(panel, {})
        value = table.get(action)
        if value is None:
            raise KeyError(f"no key mapped for {panel}.{action}")
        return value

    @classmethod
    def defaults(cls) -> Keymap:
        return cls(
            keys={p: dict(actions) for p, actions in DEFAULT_KEYS.items()},
        )

    @classmethod
    def with_overrides(cls, overrides: dict[str, dict[str, str]]) -> Keymap:
        """Defaults overlaid by user config; unknown ids become warnings."""
        km = cls.defaults()
        for panel, actions in (overrides or {}).items():
            if panel not in km.keys:
                km.warnings.append(f"unknown key section [keys.{panel}]")
                continue
            for action, key in (actions or {}).items():
                if action not in km.keys[panel]:
                    km.warnings.append(f"unknown key binding {panel}.{action}")
                    continue
                km.keys[panel][action] = str(key)
        km.warnings.extend(km._validate())
        return km

    def _validate(self) -> list[str]:
        problems: list[str] = []
        for panel, actions in self.keys.items():
            seen: dict[str, str] = {}
            for action, key in actions.items():
                if key in seen:
                    problems.append(
                        f"[keys.{panel}] '{key}' is bound to both {seen[key]} and {action}"
                    )
                seen[key] = action
        return problems


def list_tab_bindings(source: str) -> list[Binding]:
    """Opt related list dialogs into tab navigation without binding every modal."""
    return [
        Binding(
            DEFAULT_KEYS["global"][name],
            f"app.cycle_tab({step}, '{source}')",
            label,
            id=f"global.{name}",
        )
        for name, step, label in (
            ("next_tab", 1, "Next list tab"),
            ("previous_tab", -1, "Previous list tab"),
        )
    ]


class _ActionCarrier(Protocol):
    """The surface :func:`bind_keys` needs: a class with an ACTIONS table.

    Panels declare ``list[tuple[str, str]]`` and the app class
    ``list[tuple[str, str, str]]`` (id, description, textual action), so
    the member is typed loosely enough to match both.
    """

    ACTIONS: ClassVar[list[Any]]


_ActionCarrierT = TypeVar("_ActionCarrierT", bound=_ActionCarrier)


def bind_keys(
    base: type[_ActionCarrierT], panel: str, keymap: Keymap, *, identified: bool = False
) -> type[_ActionCarrierT]:
    """Return a subclass of ``base`` with BINDINGS built from ``keymap``.

    ``base`` must declare ``ACTIONS``: a list of ``(action_id, description)``
    pairs, or ``(action_id, description, textual_action)`` when the id and
    the dispatched action differ (e.g. focus_files -> focus_panel('files')).
    The generated class keeps ``base``'s ``__name__`` so CSS selectors and
    imports keep working.
    """
    bindings: list[tuple[str, str, str] | Binding] = []
    for entry in base.ACTIONS:
        action_id, description = entry[0], entry[1]
        textual_action = entry[2] if len(entry) > 2 else action_id
        binding = (keymap.key(panel, action_id), textual_action, description)
        bindings.append(Binding(*binding, id=f"{panel}.{action_id}") if identified else binding)
    # Keep the base's __module__: Textual resolves relative CSS_PATH against
    # the class's module, and repr/pickle expect the real home.
    return cast(
        "type[_ActionCarrierT]",
        type(base.__name__, (base,), {"BINDINGS": bindings, "__module__": base.__module__}),
    )


def bind(panel: str, keymap: Keymap) -> Callable[[type[_ActionCarrierT]], type[_ActionCarrierT]]:
    """Class-decorator form of :func:`bind_keys`.

    Applying the binding at class-creation time (instead of rebinding the
    module-level name afterwards) keeps the public names usable as types
    for both the checker and imports.
    """

    def decorator(base: type[_ActionCarrierT]) -> type[_ActionCarrierT]:
        return bind_keys(base, panel, keymap, identified=True)

    return decorator
