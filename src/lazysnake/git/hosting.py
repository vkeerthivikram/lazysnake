"""Build links locally. Only public GitHub and GitLab clone URLs are eligible."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote, urlencode

from lazysnake.git.remote import Remote, provider_base


def _safe_path(value: str) -> bool:
    return (
        value.isprintable()
        and "\\" not in value
        and not any(p in {"", ".", ".."} for p in value.split("/"))
    )


def valid_branch(value: str) -> bool:
    return (
        _safe_path(value)
        and ".." not in value
        and not value.startswith("-")
        and not re.search(r"[\s~^:?*\[]|@\{", value)
        and not any(p.startswith(".") or p.endswith((".", ".lock")) for p in value.split("/"))
    )


@dataclass(frozen=True)
class ProviderLink:
    kind: str
    label: str
    url: str


@dataclass(frozen=True)
class LinkTarget:
    branch: str
    sha: str | None
    path: str | None = None
    line: int | None = None

    def links(
        self, remote: Remote, *, target: str = "", title: str = "", number: str = ""
    ) -> list[ProviderLink]:
        base = provider_base(remote.url)
        if not base or sum(key == "url" for key, _ in remote.settings) != 1:
            return []
        github = base.startswith("https://github.com/")
        root = base if github else f"{base}/-"
        review = "pull request" if github else "merge request"
        links = []
        if self.sha and re.fullmatch(r"[\da-f]{40}(?:[\da-f]{24})?", self.sha, re.ASCII):
            if self.path and _safe_path(self.path):
                blob = f"{root}/blob/{self.sha}/{quote(self.path)}"
                if self.line and self.line > 0:
                    links.append(
                        ProviderLink("line", f"Committed line {self.line}", f"{blob}#L{self.line}")
                    )
                links.append(ProviderLink("file", "File at this revision", blob))
            links.append(
                ProviderLink("commit", f"Commit {self.sha[:12]}", f"{root}/commit/{self.sha}")
            )
        if re.fullmatch(r"[1-9][0-9]{0,11}", number):
            route = "pull" if github else "merge_requests"
            links.append(
                ProviderLink("number", f"View {review} #{number}", f"{root}/{route}/{number}")
            )
        if valid_branch(self.branch):
            source = self.branch
            if github:
                query = urlencode({"q": f"is:pr head:{source}"})
                search = f"{root}/pulls?{query}"
            else:
                search = f"{root}/merge_requests?{urlencode({'source_branch': source})}"
            links.append(ProviderLink("search", f"Find {review}s for {source}", search))
            if (not target or valid_branch(target)) and title.isprintable():
                if github:
                    fields = {"quick_pull": "1"}
                    compare = f"{target}...{source}" if target else source
                    form = f"{root}/compare/{quote(compare)}"
                    if title:
                        fields["title"] = title
                else:
                    fields = {"merge_request[source_branch]": source}
                    form = f"{root}/merge_requests/new"
                    if target:
                        fields["merge_request[target_branch]"] = target
                    if title:
                        fields["merge_request[title]"] = title
                label = f"New {review} from {source} into {target or 'default branch'}"
                links.append(ProviderLink("create", label, f"{form}?{urlencode(fields)}"))
        links.append(ProviderLink("project", "Repository", base))
        return links
