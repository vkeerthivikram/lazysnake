"""Inspect one commit or compare a selected ref with HEAD."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.binding import BindingType
from textual.coordinate import Coordinate
from textual.widgets import DataTable

from lazysnake.git.comparison import Change, Comparison, compare
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.diff_render import MAX_RENDER_LINES
from lazysnake.ui.file_tree import parents
from lazysnake.ui.history import FileHistoryScreen, PatchScreen, display_text
from lazysnake.ui.modals import CommitScreen, InputScreen


class ComparisonScreen(PatchScreen):
    BINDINGS: ClassVar[list[BindingType]] = [
        ("y", "copy_path", "Copy path"),
        ("Y", "copy_object", "Copy revision:path"),
        ("l", "lines", "Select patch lines"),
        ("ctrl+x", "review_patch", "Review custom patch"),
        ("P", "copy_patch", "Copy file patch"),
        ("m", "message", "Commit message"),
        ("O", "open_default", "Open current working file"),
        ("o", "open_blob", "Toggle historical file preview"),
        ("e", "edit_worktree", "Edit current working file"),
        ("D", "difftool", "External diff"),
        ("alt+o", "host_links", "Open or copy provider links"),
        ("c", "restore(True)", "Check out file to index and worktree"),
        ("r", "restore", "Restore file to worktree"),
        ("/", "filter", "Filter changed paths"),
        ("`", "toggle_tree", "Toggle file tree"),
        ("-", "fold(True)", "Collapse folders"),
        ("=", "fold(False)", "Expand folders"),
        ("h", "file_history(False)", "File history"),
        ("b", "file_history(True)", "Blame"),
        ("d", "toggle_direct", "Toggle direct comparison"),
        ("R", "reverse", "Reverse comparison"),
        ("(", "rename_similarity(-1)", "Lower similarity"),
        (")", "rename_similarity(1)", "Raise similarity"),
        ("space", "mark_file", "Select file"),
        ("a", "mark_all", "Select all or none"),
        ("w", "apply_files", "Apply selected files"),
        ("s", "split_commit", "Split HEAD"),
    ]

    def __init__(
        self, git: Git, target: str, title: str, *, head: str | None = None, direct: bool = False
    ) -> None:
        hint = "l lines  Ctrl+X patch  Space mark  a all  w apply  " + (
            "d mode  R reverse" if head else "d discard from commit  s split HEAD"
        )
        hint += "  / filter  ` tree  -/= fold  r restore  c checkout  D tool  Alt+O links"
        hint += "  o file  O open  e edit  y path  Y object  P patch  h history  b blame  m message"
        super().__init__(git, display_text(title[:200]), hint)
        self.target = target
        self.head = head
        self.direct = direct
        self.comparison: Comparison | None = None
        self.changes: list[Change] = []
        self._rows: list[Change | str] = []
        self.filter_text = ""
        self.tree_mode = False
        self.preview_file = False
        self._collapsed: set[str] = set()
        self.marked: set[Change] = set()
        self.truncated = False
        self._caption = ""
        self._previewing: Change | None = None

    @property
    def selected(self) -> Change | None:
        row = self._current
        return row if isinstance(row, Change) else None

    @property
    def _current(self) -> Change | str | None:
        index = self.table.cursor_row
        return self._rows[index] if 0 <= index < len(self._rows) else None

    def on_mount(self) -> None:
        self.table.add_column("Change", width=8)
        self.table.add_column("Path")
        self.table.focus()
        self._load()

    def action_toggle_direct(self) -> None:
        if self.head:
            self.direct = not self.direct
            self._load()
        elif self.comparison and self.selected:
            chosen = self._selection() if self.marked else (self.selected,)
            self.app.review_replacement(
                self.target, self.app.snapshot, "discard", comparison=self.comparison, rows=chosen
            )

    def action_reverse(self) -> None:
        if self.head:
            self.target, self.head = self.head, self.target
            self.query_one("#history-box").border_title = Text(
                f"Compare {self.head[:12]} → {self.target[:12]}"
            )
            self._load()

    def action_rename_similarity(self, delta: int) -> None:
        self.app.action_rename_similarity(delta)
        self._load()

    @work(exclusive=True, group="comparison")
    async def _load(self) -> None:
        previous = self.selected
        self.workers.cancel_group(self, "comparison-preview")
        self._previewing = self.comparison = None
        self.changes = []
        self._rows.clear()
        self.marked.clear()
        self.clear_range()
        self.table.clear()
        self.patch.clear()
        self.patch.border_title = ""
        self.info.update("Loading…")
        try:
            comparison = await compare(self.git, self.target, head=self.head, direct=self.direct)
            comparison = replace(comparison, similarity=self.app.rename_similarity)
            self.changes, self.truncated = await comparison.files(self.git)
        except GitError as err:
            if err.returncode == 1 and err.git_args[0] == "merge-base":
                self.info.update("No common ancestor. Press d to compare tips directly.")
            else:
                self.info.update(Text((err.stderr or str(err)).strip()[:300], "red"))
            return

        self.comparison = comparison
        base = comparison.base
        mode = "Direct" if self.direct else "Merge base"
        if not self.head:
            mode = "First parent" if base else "Root commit"
        start = f" {base[:8]}" if base else ""
        size = len(self.changes)
        count = "1 file" if size == 1 else f"{size} files" if size else "No changes"
        note = " · list truncated" if self.truncated else ""
        self._caption = (
            f"{mode}{start} → {self.target[:8]} · {count}{note}"
            f" · rename {comparison.similarity}% ( )"
        )
        self._rebuild(previous)

    def _rebuild(self, previous: Change | str | None) -> None:
        """Keep selection identity separate from the virtual table's row numbers."""
        if not self.comparison:
            return
        needle = self.filter_text.casefold()
        self.clear_range()
        self.table.clear()
        self._rows.clear()
        seen: set[str] = set()
        cursor = first = None
        changes = sorted(self.changes, key=lambda row: row.path) if self.tree_mode else self.changes
        for row in changes:
            if needle and not any(needle in p.casefold() for p in (row.path, row.old_path or "")):
                continue
            path = row.path
            if self.tree_mode:
                for _, folder in parents("", row.path):
                    if folder not in seen:
                        seen.add(folder)
                        if previous == folder:
                            cursor = len(self._rows)
                        self._rows.append(folder)
                        icon = "▸" if folder in self._collapsed else "▾"
                        self.table.add_row(Text(icon, "cyan"), self._tree_label(folder, "/"))
                    if folder in self._collapsed:
                        break
                else:
                    folder = ""
                if folder:
                    continue
            if isinstance(previous, Change) and previous.path == row.path:
                cursor = len(self._rows)
            if first is None:
                first = len(self._rows)
            self._rows.append(row)
            label = self._tree_label(path) if self.tree_mode else Text(display_text(path))
            if row.old_path:
                if self.tree_mode:
                    label.append(" ← " + display_text(row.old_path), style="dim")
                else:
                    label = Text(display_text(f"{row.old_path} → {row.path}"))
            self.table.add_row(self._status(row), label)
        # A collapsed or filtered-out file must never enter a patch by surprise.
        self.marked.intersection_update(row for row in self._rows if isinstance(row, Change))
        self._update_caption()
        if self._rows:
            self.table.move_cursor(row=cursor if cursor is not None else (first or 0))
        self._select()

    @staticmethod
    def _tree_label(path: str, suffix: str = "") -> Text:
        return Text("  " * path.count("/") + display_text(path.rsplit("/", 1)[-1]) + suffix)

    def _update_caption(self) -> None:
        label = self._caption
        if self.filter_text:
            label += f" · /{self.filter_text}/" if self._rows else " · no matches"
        if self.marked:
            label += f" · {len(self.marked)} marked"
        self.info.update(Text(label))

    def action_filter(self) -> None:
        def submit(query: str | None) -> None:
            if query is not None:
                self.filter_text = query
                self._collapsed.clear()
                # Filtering from a folder should take the user to a matching file.
                self._rebuild(self.selected)

        self.app.push_screen(InputScreen("Filter changed paths", prefill=self.filter_text), submit)

    def action_toggle_tree(self) -> None:
        self.tree_mode = not self.tree_mode
        self._collapsed.clear()
        self._rebuild(self._current)

    def action_fold(self, collapse: bool) -> None:
        self.tree_mode = True
        self._collapsed = (
            {folder for row in self.changes for _, folder in parents("", row.path)}
            if collapse
            else set()
        )
        self._rebuild(self._current)

    @on(DataTable.RowSelected)
    def _activate_row(self, event: DataTable.RowSelected) -> None:
        row = self._current
        if isinstance(row, str):
            event.prevent_default()
            self._collapsed.symmetric_difference_update({row})
            self._rebuild(row)

    def _status(self, row: Change) -> Text:
        style = {"A": "green", "D": "red", "R": "cyan"}.get(row.status[:1], "yellow")
        return Text(("* " if row in self.marked else "  ") + row.status, style)

    def _mark(self, indexes: range, select: bool) -> None:
        for index in indexes:
            row = self._rows[index]
            if isinstance(row, str):
                continue
            if select:
                self.marked.add(row)
            else:
                self.marked.discard(row)
            self.table.update_cell_at(Coordinate(index, 0), self._status(row))
        self._update_caption()

    def action_mark_file(self) -> None:
        if row := self.selected:
            self._mark(self.selected_rows(), row not in self.marked)

    def action_mark_all(self) -> None:
        if self.truncated:
            self.notify("List truncated. Mark individual files instead.", severity="warning")
        elif self._rows:
            visible = sum(isinstance(row, Change) for row in self._rows)
            self._mark(range(len(self._rows)), len(self.marked) != visible)

    def _selection(self) -> tuple[Change, ...]:
        if not self.marked:
            self.notify("Mark files with Space first.", severity="warning")
        return tuple(row for row in self.changes if row in self.marked)

    def action_apply_files(self) -> None:
        comparison = self.comparison
        if not comparison or not (chosen := self._selection()):
            return
        snapshot = self.app.snapshot
        count = len(chosen)
        prompt = (
            f"Apply {count} selected change{'s' if count > 1 else ''} from {self.target[:8]} "
            "to the worktree?\nThe index will stay unchanged."
        )

        def apply() -> None:
            self.app.apply_selected_files(comparison, chosen, snapshot)
            self.dismiss()

        self.app.confirm(prompt, apply)

    def action_split_commit(self) -> None:
        comparison = self.comparison
        snapshot = self.app.snapshot
        if self.head or not comparison or self.target != snapshot.oid or not comparison.base:
            self.notify("Select HEAD with one parent to split it.", severity="warning")
            return
        if self.truncated or not 0 < len(self.marked) < len(self.changes):
            self.notify("Mark a subset of a complete file list to split.", severity="warning")
            return
        chosen = self._selection()

        def message_entered(message: str | None) -> None:
            if not message:
                return

            def split() -> None:
                self.app.split_selected_files(comparison, chosen, snapshot, message)
                self.dismiss()

            self.app.confirm(
                f"Rewrite {self.target[:8]} as two commits?\n"
                f"First, {len(chosen)} marked. Then the rest with the original message.\n"
                "Uses commit-tree without commit hooks.",
                split,
            )

        self.app.push_screen(CommitScreen(verb="Split · first commit"), message_entered)

    def on_data_table_row_highlighted(self) -> None:
        self._select()

    def reload_preview(self) -> None:
        self._previewing = None
        self._select()

    def _select(self) -> None:
        row = self.selected
        if row is None:
            self.workers.cancel_group(self, "comparison-preview")
            self._previewing = None
            self.patch.clear()
            self.patch.border_title = "Enter to toggle folder" if self._rows else ""
            return
        if self.comparison and row != self._previewing:
            self._previewing = row
            self.patch.clear()
            title = display_text(row.path)
            if self.preview_file:
                title = f"Read only · {self.comparison.revision(row)[:8]} · {title}"
            self.patch.border_title = Text(title)
            self._preview(self.comparison, row)

    @work(exclusive=True, group="comparison-preview")
    async def _preview(self, comparison: Comparison, row: Change) -> None:
        await asyncio.sleep(0.05)
        try:
            if self.preview_file:
                raw, truncated = await self.git.run(
                    "cat-file",
                    "blob",
                    f"{comparison.revision(row)}:{row.path}",
                    max_output_bytes=256 * 1024,
                )
                self._show_blob(raw, truncated)
                return
            raw, truncated = await comparison.patch(
                self.git, row, ignore_space=self.hide_whitespace
            )
        except GitError as err:
            self.patch.write(Text(str(err), "red"))
            return
        await self.show_patch(raw, truncated)

    def _show_blob(self, raw: str, truncated: bool) -> None:
        if "\0" in raw:
            self.patch.write("Binary file")
            return
        lines = raw.split("\n", MAX_RENDER_LINES)
        if not lines[-1]:
            lines.pop()
        preview = Text()
        for number, line in enumerate(lines[:MAX_RENDER_LINES], 1):
            preview.append(f"{number:5}  ", style="dim")
            content = line[:4096].removesuffix("\r")
            preview.append(
                "".join(c if c.isprintable() or c == "\t" else ascii(c)[1:-1] for c in content)
            )
            if len(line) > 4096:
                preview.append(" … [line truncated]", style="dim")
            preview.append("\n")
        if truncated or len(lines) > MAX_RENDER_LINES:
            preview.append("File preview truncated", style="yellow")
        self.patch.write(preview or Text("Empty file", "dim"), shrink=False)
        self.patch.scroll_home(animate=False)

    def action_review_patch(self) -> None:
        self.app.action_custom_patch_menu()

    @work(exclusive=True, group="patch-lines")
    async def action_lines(self) -> None:
        from lazysnake.git.diff import parse_diff
        from lazysnake.ui.custom_patch import PatchLines

        if self.hide_whitespace:
            self.notify("Alt+I shows all changes before selecting lines.", severity="warning")
            return
        comparison, row = self.comparison, self.selected
        if not comparison or not row:
            return
        try:
            if row.status not in ("M", "A", "D"):
                raise ValueError("Choose a regular file without a rename for line review.")
            patch = await comparison.selected_patch(self.git, (row,))
            if len(patch.text) > 512 * 1024:
                raise ValueError("Choose a smaller patch.")
            files = await asyncio.to_thread(parse_diff, patch.text, max_rows=4000, max_files=2)
            if (
                len(files) != 1
                or files[0].path != row.path
                or files[0].is_binary
                or not files[0].hunks
                or files[0].truncated
            ):
                raise ValueError("Choose a complete text patch up to 4,000 rows.")
        except (ValueError, GitError) as err:
            self.notify(str(err), severity="warning")
            return
        if self.app.screen is self and self.selected == row and self.comparison == comparison:
            self.app.push_screen(PatchLines(comparison, files[0]))

    def action_open_blob(self) -> None:
        if self.selected:
            self.preview_file = not self.preview_file
            self._previewing = None
            self._select()

    def action_open_default(self) -> None:
        from lazysnake.ui.file_options import request_open

        if row := self.selected:
            request_open(self.app, row.path)

    def action_edit_worktree(self) -> None:
        if row := self.selected:
            self.app.confirm(
                f"Edit the current working copy of {row.path!r}?\n"
                "The historical version stays unchanged.",
                lambda: self._edit_file(row.path),
            )

    @work(exclusive=True, group="edit-file")
    async def _edit_file(self, path: str) -> None:
        try:
            listed, truncated = await self.git.run(
                "--literal-pathspecs", "ls-files", "-z", "--", path, max_output_bytes=65536
            )
            root = self.git.repo_root.resolve()
            file = root / path
            # A path from an old commit might now go through a symlink or
            # designate an untracked file unrelated to the commit.
            if (
                truncated
                or listed != path + "\0"
                or not file.is_file()
                or file.resolve() != file
                or not file.is_relative_to(root)
            ):
                self.notify("No tracked, regular working file at this path.", severity="warning")
                return
        except (OSError, RuntimeError) as err:
            self.notify(str(err), severity="error")
            return
        self.app.open_in_editor(path)

    def action_copy_path(self) -> None:
        rows = [self._rows[i] for i in self.selected_rows() if i < len(self._rows)]
        paths = [row.path for row in rows if isinstance(row, Change)]
        if paths:
            self.app.copy_to_clipboard("\n".join(paths))
            self.notify(f"Copied {len(paths)} paths")

    def action_copy_object(self) -> None:
        if self.comparison and (row := self.selected):
            self.app.copy_to_clipboard(f"{self.comparison.revision(row)}:{row.path}")
            self.notify("Copied revision and path")

    @work(exclusive=True, group="copy-patch")
    async def action_copy_patch(self) -> None:
        if not self.comparison or not (row := self.selected):
            return
        try:
            patch = await self.comparison.selected_patch(self.git, (row,))
        except GitError as err:
            self.notify(str(err), severity="error")
            return
        self.app.copy_to_clipboard(patch.text)
        self.notify("Copied file patch")

    def action_message(self) -> None:
        self.app.request_commit_details(self.target)

    def action_difftool(self) -> None:
        if self.comparison and (row := self.selected):
            self.app.request_difftool(row.path, comparison=self.comparison, old_path=row.old_path)

    def action_host_links(self) -> None:
        if self.comparison and (row := self.selected):
            self.app.request_host_links(sha=self.comparison.revision(row), path=row.path)

    def action_restore(self, staged: bool = False) -> None:
        if not self.comparison or not (row := self.selected):
            return
        revision = self.comparison.revision(row)
        destination = self.app.snapshot

        def restore() -> None:
            self.app.restore_historical_file(revision, row.path, destination, staged=staged)
            self.dismiss()

        self.app.confirm(
            f"Restore {row.path!r} from {revision[:12]} to the worktree?\n"
            "Only this clean or absent path will change. "
            + (
                "Update the index and working file." if staged else "The index will stay unchanged."
            ),
            restore,
        )

    def action_file_history(self, blame: bool) -> None:
        if self.comparison and (row := self.selected):
            self.app.push_screen(
                FileHistoryScreen(
                    self.git,
                    row.path,
                    blame=blame,
                    revision=self.comparison.revision(row),
                    limit=self.app.config.log_limit,
                )
            )
