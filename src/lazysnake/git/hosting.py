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
    # For a single-commit diff the blob may live on its parent (a deletion).
    # The PR query and the review page must still name the selected commit.
    review_commit: str | None = None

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
            commit = self.review_commit or self.sha
            if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", commit):
                return []
            links.append(ProviderLink("commit", f"Commit {commit[:12]}", f"{root}/commit/{commit}"))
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


async def github_reviews(remote: Remote, target: LinkTarget) -> list[ProviderLink]:
    """Ask gh for PR numbers only. Never navigate to a URL returned by a helper."""
    from hashlib import sha256

    from lazysnake.git.runner import run_helper

    base = provider_base(remote.url)
    if not base or not base.startswith("https://github.com/") or not target.links(remote):
        return []
    sha = target.review_commit or target.sha
    if not sha or not re.fullmatch(r"[0-9a-f]{40}", sha):
        return []
    repo = base.removeprefix("https://github.com/")
    endpoint = f"repos/{repo}/commits/{sha}/pulls"
    query = ".[].number"
    if target.review_commit:
        if not target.path or not _safe_path(target.path) or not target.line or target.line < 1:
            return []
        query = '.[] | select(.state == "open") | .number'
    elif target.line and target.path:
        if not valid_branch(target.branch) or not _safe_path(target.path):
            return []
        head = repo.split("/")[0] + ":" + target.branch
        endpoint = f"repos/{repo}/pulls?" + urlencode({"state": "open", "head": head})
        query = f'.[] | select(.head.sha == "{sha}") | .number'
    output = await run_helper("gh", "api", "--hostname", "github.com", endpoint, "--jq", query)
    links = []
    for number in dict.fromkeys(output.decode("ascii").splitlines()):
        if not re.fullmatch("[1-9][0-9]{0,11}", number):
            raise ValueError("Unexpected PR number")
        url = f"{base}/pull/{number}"
        label = f"Pull request #{number}"
        if target.line and target.path:
            digest = sha256(target.path.encode()).hexdigest()
            revision = target.review_commit or f"BASE..{sha}"
            side = "L" if target.review_commit and target.sha != sha else "R"
            url += f"/changes/{revision}#diff-{digest}{side}{target.line}"
            label += f" · line {target.line}"
        links.append(ProviderLink("resolved", label, url))
    return links
