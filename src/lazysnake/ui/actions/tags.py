"""Tags-panel actions: create, delete, checkout.

``TagActions`` is composed into :class:`lazysnake.ui.app.LazysnakeApp`.
It relies on the app for ``mutate``/``confirm`` and ``refresh_state``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual import work

from lazysnake.git.remote import Remote, read_remotes, safe_url, valid_name
from lazysnake.git.runner import GitError
from lazysnake.git.tags import Tag

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

    from lazysnake.git.models import RepoSnapshot
    from lazysnake.git.runner import Git
    from lazysnake.ui.remotes import RemoteChoice


class TagActions:
    """Everything the Tags panel triggers."""

    if TYPE_CHECKING:
        # App-provided state and infrastructure; app.py is the owner.
        push_screen: Callable[..., Any]
        mutate: Callable[..., Any]
        confirm: Callable[..., Any]
        checkout_detached: Callable[..., Any]
        git: Git
        snapshot: RepoSnapshot
        push_screen_wait: Callable[..., Any]
        notify: Callable[..., Any]
        _notify_error: Callable[..., Any]

    def request_create_tag(self, start: str | None = None) -> None:
        from lazysnake.ui.modals import InputScreen

        target = start or self.snapshot.oid
        if not target:
            self.notify("Create a commit before tagging.", severity="warning")
            return
        self.push_screen(
            InputScreen(f"New tag at {target[:12]}", placeholder="v1.0.0"),
            lambda name: self.create_tag(name, target) if name else None,
        )

    @work(exclusive=True, group="action")
    async def create_tag(self, name: str, target: str = "HEAD") -> None:
        await self.mutate("create tag", "tag", "--", name, target, success=f"Tagged {name}")

    async def _push_destination(self, remote: Remote) -> str:
        # A single remote may push to several URLs or mirror every local ref.
        if not valid_name(remote.name) or any(k == "mirror" for k, _ in remote.settings):
            raise GitError(["push"], 1, "", "Use Git for mirrored or nonstandard remotes.")
        urls = await self.git.run("remote", "get-url", "--push", "--all", "--", remote.name)
        url = urls.removesuffix("\n")
        if not safe_url(url):
            raise GitError(["push"], 1, "", "Choose one push URL without credentials.")
        return url

    @work(exclusive=True, group="tag-review")
    async def request_push_tag(self, tag: Tag) -> None:
        from lazysnake.ui.remotes import RemotesScreen

        try:
            remotes = list((await read_remotes(self.git)).values())
            if not remotes:
                self.notify("Add a remote in Branches first.", severity="warning")
                return
            remote = remotes[0]
            if len(remotes) > 1:
                choice: RemoteChoice | None = await self.push_screen_wait(
                    RemotesScreen(remotes, pick_for="Push tag to remote")
                )
                if not choice or not choice.remote:
                    return
                remote = choice.remote
            destination = await self._push_destination(remote)
        except GitError as err:
            self._notify_error("push tag", err)
            return
        self.confirm(
            f"Push tag {tag.name} ({(tag.object_id or tag.sha)[:12]}) to {remote.name}?\n"
            f"{destination}\nUndo cannot recall a push.",
            lambda: self.push_tag(tag, remote, destination),
        )

    @work(exclusive=True, group="action")
    async def push_tag(self, tag: Tag, remote: Remote, destination: str) -> None:
        source = tag.object_id or tag.sha
        ref = f"refs/tags/{tag.name}"

        async def verify() -> None:
            if (await self.git.run("show-ref", "--hash", "--verify", ref)).strip() != source:
                raise GitError(["push"], 1, "", "Tag changed. Review it again.")
            if (await read_remotes(self.git)).get(
                remote.name
            ) != remote or await self._push_destination(remote) != destination:
                raise GitError(["push"], 1, "", "Remote changed. Review it again.")

        await self.mutate(
            "push tag",
            "push",
            "--no-follow-tags",
            "--recurse-submodules=no",
            "--",
            remote.name,
            f"{source}:{ref}",
            checkpoint=False,
            prepare=verify,
            success=f"Pushed {tag.name} to {remote.name}",
            refresh_on_error=True,
        )

    def request_delete_tag(self, tag: Tag) -> None:
        self.confirm(f"Delete tag '{tag.name}'?", lambda: self.delete_tag(tag))

    @work(exclusive=True, group="action")
    async def delete_tag(self, tag: Tag) -> None:
        await self.mutate(
            "delete tag",
            "update-ref",
            "-d",
            f"refs/tags/{tag.name}",
            tag.object_id or tag.sha,
            refresh_on_error=True,
            success=f"Deleted tag {tag.name}",
        )

    def request_checkout_tag(self, tag: Tag) -> None:
        self.confirm(
            f"Checkout tag '{tag.name}' (detached HEAD)?",
            lambda: self.checkout_detached(tag.sha, label=tag.name),
        )
