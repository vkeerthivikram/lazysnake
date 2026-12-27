"""Review provider links without contacting the host or invoking a shell."""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from typing import ClassVar

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, OptionList

from lazysnake.git.hosting import LinkTarget, ProviderLink, valid_branch
from lazysnake.git.remote import Remote, read_remotes
from lazysnake.git.runner import Git, GitError
from lazysnake.ui.modals import ConfirmScreen, InputScreen


class HostLinksScreen(ModalScreen[None]):
    DEFAULT_CSS = """
    HostLinksScreen { align: center middle; background: $background 80%; }
    #host-links {
        width: 92%; height: 85%; padding: 0 1;
        border: round $accent; background: $surface;
    }
    #host-url { color: $accent; height: auto; max-height: 40%; overflow-y: auto; }
    #host-hint { color: $text-muted; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "dismiss", "Back"),
        ("y", "copy", "Copy link"),
        ("g", "lookup", "Find GitHub pull requests"),
        ("c", "create", "Create request"),
        ("o", "open", "Open link"),
        ("r", "remote", "Next remote"),
        ("n", "edit('number')", "Request number"),
        ("b", "edit('base')", "Base branch"),
        ("s", "edit('source')", "Source branch"),
        ("t", "edit('title')", "Request title"),
    ]

    def __init__(
        self, git: Git, remotes: list[Remote], target: LinkTarget, *, preferred: str = ""
    ) -> None:
        super().__init__()
        self.git = git
        self.remotes = remotes
        self.target = target
        self.preferred = preferred
        self.options = {"base": "", "title": "", "number": "", "source": target.branch}
        self.links: list[ProviderLink] = []
        self.menu = OptionList()

    def compose(self) -> ComposeResult:
        with Vertical(id="host-links") as box:
            box.border_title = "Provider links"
            yield Label(id="host-destination", markup=False)
            yield self.menu
            yield Label(id="host-url", markup=False)
            yield Label(
                "Enter open after confirmation  y copy  r remote  n request number\n"
                "s source  b base  t title  c new draft  g GitHub PR lookup  Esc back",
                id="host-hint",
            )

    def on_mount(self) -> None:
        self._refresh_links(self.preferred)
        self.menu.focus()

    @property
    def selected(self) -> ProviderLink | None:
        index = self.menu.highlighted
        return self.links[index] if index is not None and index < len(self.links) else None

    def _refresh_links(self, preferred: str) -> None:
        remote = self.remotes[0]
        self.links = replace(self.target, branch=self.options["source"]).links(
            remote,
            target=self.options["base"],
            title=self.options["title"],
            number=self.options["number"],
        )
        self.query_one("#host-destination", Label).update(f"{remote.name}   {remote.label}")
        self.menu.clear_options()
        self.menu.add_options(Text(link.label) for link in self.links)
        self.menu.highlighted = next(
            (i for i, link in enumerate(self.links) if link.kind == preferred), 0
        )
        self._show_url()

    def on_option_list_option_highlighted(self) -> None:
        self._show_url()

    def _show_url(self) -> None:
        self.query_one("#host-url", Label).update(self.selected.url if self.selected else "")

    def action_remote(self) -> None:
        if len(self.remotes) > 1:
            self.remotes.append(self.remotes.pop(0))
            self._refresh_links(self.selected.kind if self.selected else "")

    def action_edit(self, key: str) -> None:
        prompts = {
            "base": "Target branch (empty for provider default)",
            "source": "Source branch on the selected remote",
            "number": "Pull or merge request number",
            "title": "Title for the new request",
        }

        def submit(value: str | None) -> None:
            if value is None:
                return
            if key == "number" and not re.fullmatch(r"[1-9][0-9]{0,11}", value):
                self.notify("Use a positive request number.", severity="warning")
                return
            if key in {"base", "source"} and (key == "source" or value) and not valid_branch(value):
                self.notify("Use a valid branch name.", severity="warning")
                return
            if not value.isprintable():
                self.notify("Use printable text.", severity="warning")
                return
            self.options[key] = value
            self._refresh_links("number" if key == "number" else "create")

        self.app.push_screen(InputScreen(prompts[key], prefill=self.options[key]), submit)

    def action_create(self) -> None:
        if any(link.kind == "create" for link in self.links):
            self._refresh_links("create")
            self.action_open()
        else:
            self.notify("Choose a valid source and base first.", severity="warning")

    def action_lookup(self) -> None:
        from lazysnake.git.remote import provider_base

        remote = self.remotes[0]
        base = provider_base(remote.url) or ""
        if not base.startswith("https://github.com/") or not self.target.sha:
            self.notify("Select a GitHub remote and a commit.", severity="warning")
            return
        target = self.target
        description = f"commit {target.sha}"
        if target.review_commit:
            description = f"commit {target.review_commit} (line {target.line})"
        elif target.line:
            description = f"branch {target.branch} at {target.sha} (line {target.line})"

        def confirm(ok: bool | None) -> None:
            if ok:
                self._lookup(remote, target)

        self.app.push_screen(
            ConfirmScreen(
                f"Use gh to query {base} for pull requests for {description}?", danger=False
            ),
            confirm,
        )

    @work(exclusive=True, group="review-lookup")
    async def _lookup(self, remote: Remote, target: LinkTarget) -> None:
        from lazysnake.git.hosting import github_reviews

        try:
            if (await read_remotes(self.git)).get(remote.name) != remote:
                self.notify("Remote changed. Reopen links.", severity="warning")
                return
            links = await github_reviews(remote, target)
        except (OSError, ValueError, GitError):
            self.notify(
                "Lookup failed. Check GitHub CLI access or enter a PR number.", severity="warning"
            )
            return
        if self.app.screen is not self or self.remotes[0] != remote:
            return
        if not links:
            self.notify(
                "No open PR found for this commit."
                if target.review_commit
                else "No matching PR. Line links require a published branch at this exact commit.",
                severity="warning",
            )
            return
        self._refresh_links("")
        self.links.extend(links)
        self.menu.add_options(Text(link.label) for link in links)
        self.menu.highlighted = len(self.links) - len(links)
        self._show_url()

    def action_copy(self) -> None:
        if self.selected:
            self.app.copy_to_clipboard(self.selected.url)
            self.notify("Copied provider link")

    def on_option_list_option_selected(self) -> None:
        self.action_open()

    def action_open(self) -> None:
        if self.selected:
            url = self.selected.url
            remote = self.remotes[0]

            def confirm(ok: bool | None) -> None:
                if ok:
                    self._open(remote, url)

            self.app.push_screen(
                ConfirmScreen(f"Open this URL in your browser?\n{url}", danger=False), confirm
            )

    @work(exclusive=True, group="open-provider-link")
    async def _open(self, remote: Remote, url: str) -> None:
        import webbrowser

        try:
            if (await read_remotes(self.git)).get(remote.name) != remote:
                self.notify("Remote changed. Reopen provider links.", severity="warning")
                return
            if self.app.screen is not self or not self.selected or self.selected.url != url:
                return
            if await asyncio.to_thread(webbrowser.open_new_tab, url):
                return
        except (GitError, OSError, webbrowser.Error):
            pass
        self.notify("Browser unavailable. Press y to copy the link.", severity="warning")
