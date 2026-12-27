"""Read remote settings locally, keeping credentials out of labels and links."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import quote, urlsplit

from lazysnake.git.runner import Git, GitError


def valid_name(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name))


def fork_url(url: str, owner: str) -> str | None:
    """Preserve the transport and project name of a known provider clone URL."""
    if not valid_name(owner) or ".." in owner or not safe_url(url):
        return None
    match = re.fullmatch(
        r"((?:https://|ssh://git@)(?:github|gitlab)\.com/|git@(?:github|gitlab)\.com:)"
        r"([\w./-]+)/([\w.-]+)/?",
        url,
    )
    if not match:
        return None
    prefix, namespace, project = match.groups()
    if any(p in {"", ".", ".."} for p in namespace.split("/")):
        return None
    if "/" in namespace and "github.com" in prefix:
        return None
    if project.removesuffix(".git") in {"", ".", ".."}:
        return None
    return f"{prefix}{owner}/{project}"


def safe_url(url: str) -> bool:
    """Allow ordinary Git transports and paths, excluding remote helpers and credentials."""
    if not url or not url.isprintable() or url.startswith("-") or url != url.strip():
        return False
    if "?" in url or "#" in url or "::" in url:
        return False
    if "://" in url:
        try:
            parts = urlsplit(url)
            if parts.scheme == "file":
                return not parts.netloc and parts.path.startswith("/")
            return (
                parts.scheme in {"https", "http", "ssh", "git"}
                and bool(parts.hostname and parts.path and not parts.hostname.startswith("-"))
                and (parts.username is None or (parts.scheme == "ssh" and parts.username == "git"))
                and parts.password is None
                and "\\" not in parts.netloc
                and not any(ch.isspace() for ch in url)
            )
        except ValueError:
            return False
    if ":" not in url or re.match(r"^[A-Za-z]:[/\\]", url):
        return True
    return bool(re.fullmatch(r"(?:git@)?[\w.][\w.-]*:[^:@]+", url))


@dataclass(frozen=True)
class Remote:
    name: str
    settings: tuple[tuple[str, str], ...] = field(repr=False)

    @property
    def url(self) -> str:
        return next((value for key, value in self.settings if key == "url"), "")

    @property
    def label(self) -> str:
        return self.url if safe_url(self.url) else "(URL hidden or missing)"


async def read_remotes(git: Git) -> dict[str, Remote]:
    """Keep all settings for a stale-selection check without a process per remote."""
    try:
        data = await git.run("config", "--null", "--get-regexp", r"^remote\..+\.")
    except GitError as err:
        if err.returncode == 1 and not err.stderr:
            return {}
        raise GitError(["remote"], 1, "", "Could not read remote settings.") from None
    settings: dict[str, list[tuple[str, str]]] = {}
    for item in data.split("\0"):
        if item:
            key, _, value = item.partition("\n")
            name, _, option = key.removeprefix("remote.").rpartition(".")
            settings.setdefault(name, []).append((option, value))
    return {name: Remote(name, tuple(settings[name])) for name in sorted(settings)}


def provider_base(url: str) -> str | None:
    """Pin provider links to HTTPS on the public service's exact hostname."""
    if not safe_url(url):
        return None
    if url.startswith("git@"):
        url = "ssh://" + url.replace(":", "/", 1) if ":" in url else ""
    match = re.fullmatch(r"(?:https?://|ssh://git@)(github\.com|gitlab\.com)/([\w./-]+)", url)
    if not match:
        return None
    host, path = match.groups()
    path = path.rstrip("/").removesuffix(".git")
    parts = path.split("/")
    if len(parts) < 2 or any(p in {"", ".", ".."} for p in parts):
        return None
    if host == "github.com" and len(parts) != 2:
        return None
    return f"https://{host}/{quote(path)}"


def review_url(url: str, branch: str) -> str | None:
    """Construct a draft link from a known provider's canonical clone URL only."""
    base = provider_base(url)
    if not base or not branch.isprintable() or any(p in {"", ".", ".."} for p in branch.split("/")):
        return None
    if base.startswith("https://github.com/"):
        return f"{base}/compare/{quote(branch)}"
    return f"{base}/-/merge_requests/new?merge_request%5Bsource_branch%5D={quote(branch, safe='')}"
