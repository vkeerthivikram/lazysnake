"""Resolve local Git Flow roles and pin the inputs for a reviewed integration."""

from __future__ import annotations

from dataclasses import dataclass

from lazysnake.git.branch import Branch, named_branch
from lazysnake.git.models import RepoSnapshot
from lazysnake.git.runner import Git, GitError
from lazysnake.git.selection import verify_destination

KINDS = ("feature", "release", "hotfix")


def _refuse(message: str) -> GitError:
    return GitError(["flow"], 1, "", message)


@dataclass(frozen=True)
class FlowConfig:
    production: str
    development: str
    prefixes: tuple[str, ...]
    version_prefix: str

    @classmethod
    async def read(cls, git: Git) -> FlowConfig:
        try:
            data = await git.run("config", "--null", "--get-regexp", r"^gitflow\.(branch|prefix)\.")
        except GitError as err:
            if err.returncode != 1 or err.stderr:
                raise
            data = ""
        values = {}
        for pair in data.split("\0"):
            key, _, value = pair.partition("\n")
            if key:
                values[key] = value
        production = values.get("gitflow.branch.master")
        if production is None:
            local = await git.run("for-each-ref", "--format=%(refname)", "refs/heads/main")
            production = "main" if "refs/heads/main" in local.splitlines() else "master"
        return cls(
            production,
            values.get("gitflow.branch.develop", "develop"),
            tuple(values.get(f"gitflow.prefix.{kind}", kind + "/") for kind in KINDS),
            values.get("gitflow.prefix.versiontag", ""),
        )

    def base(self, kind: str) -> str:
        return self.production if kind == "hotfix" else self.development

    def kind(self, name: str) -> str:
        matches = [
            kind
            for kind, prefix in zip(KINDS, self.prefixes, strict=True)
            if prefix and name.startswith(prefix) and len(name) > len(prefix)
        ]
        if len(matches) != 1 or name in (self.production, self.development):
            raise _refuse("Choose a branch matching exactly one nonempty Git Flow prefix.")
        return matches[0]


async def _tag_present(git: Git, tag: str, sha: str) -> bool:
    ref = f"refs/tags/{tag}"
    await git.run("check-ref-format", ref)
    raw = await git.run("for-each-ref", "--format=%(refname)", ref)
    if not raw:
        return False
    if raw.removesuffix("\n") != ref or (await git.run("rev-parse", f"{ref}^{{}}")).strip() != sha:
        raise _refuse(f"Tag {tag} is already used by another revision.")
    return True


@dataclass(frozen=True)
class FlowPlan:
    config: FlowConfig
    source: Branch
    targets: tuple[Branch, ...]
    new_name: str = ""
    tag: str = ""
    tagged: bool = False

    @classmethod
    async def start(cls, git: Git, config: FlowConfig, kind: str, suffix: str) -> FlowPlan:
        name = config.prefixes[KINDS.index(kind)] + suffix
        if config.kind(name) != kind:
            raise _refuse("Review the Git Flow prefixes first.")
        await git.run("check-ref-format", f"refs/heads/{name}")
        await git.run("check-ref-format", "--branch", name)
        source = await named_branch(git, f"refs/heads/{config.base(kind)}")
        return cls(config, source, (), new_name=name)

    @classmethod
    async def finish(cls, git: Git, config: FlowConfig, source: Branch) -> FlowPlan:
        if source.is_remote:
            raise _refuse("Select a local Git Flow branch.")
        kind = config.kind(source.name)
        names = [config.development]
        tag = ""
        tagged = False
        if kind != "feature":
            if config.production == config.development:
                raise _refuse("Production and development must be different branches.")
            names.insert(0, config.production)
            tag = config.version_prefix + source.name.removeprefix(
                config.prefixes[KINDS.index(kind)]
            )
            if tag.startswith("-"):
                raise _refuse("Version tags cannot begin with a dash.")
            tagged = await _tag_present(git, tag, source.sha)
        targets = []
        for name in names:
            target = await named_branch(git, f"refs/heads/{name}")
            if target.in_worktree and not target.is_head:
                raise _refuse(f"{name} is checked out in another worktree.")
            targets.append(target)
        return cls(config, source, tuple(targets), tag=tag, tagged=tagged)

    @property
    def prompt(self) -> str:
        source = f"{self.source.name} ({self.source.sha[:10]})"
        if self.new_name:
            return f"Create and switch to {self.new_name} from {source}?"
        names = " then ".join(f"{b.name} ({b.sha[:10]})" for b in self.targets)
        lines = [f"Merge {source} into {names} using --no-ff?"]
        if self.tag:
            lines.append(f"{'Keep' if self.tagged else 'Create'} tag {self.tag} at {source}.")
        lines.append("Local only. Keep the source branch. Each step is checkpointed separately.")
        lines.append("Earlier steps remain if a later step stops. Undo keeps new tags.")
        return "\n".join(lines)

    async def verify(self, git: Git, current: RepoSnapshot, targets: tuple[Branch, ...]) -> None:
        await verify_destination(git, current, clean=False)
        if await git.run(
            "status", "--porcelain", "--ignore-submodules=none", "--untracked-files=no"
        ):
            raise _refuse("Commit or stash tracked changes before using Git Flow.")
        if await FlowConfig.read(git) != self.config:
            raise _refuse("Git Flow settings changed. Review the operation again.")
        # Our own switch changes %(HEAD) on both branches. Verify tips separately.
        for branch in (self.source, *targets):
            actual = await named_branch(git, branch.ref)
            if actual.sha != branch.sha or (
                branch in targets and actual.in_worktree and not actual.is_head
            ):
                raise _refuse(f"Branch {branch.name} changed. Review the operation again.")
        if self.new_name and await git.run(
            "for-each-ref", "--format=%(refname)", f"refs/heads/{self.new_name}"
        ):
            raise _refuse(f"Branch {self.new_name} already exists.")
        if self.tag and await _tag_present(git, self.tag, self.source.sha) != self.tagged:
            raise _refuse(f"Tag {self.tag} changed. Review the operation again.")

    async def merged_head(self, git: Git, target: Branch) -> RepoSnapshot:
        """Hooks may have advanced HEAD. Only accept our expected merge or a true no-op."""
        parents = (await git.run("rev-list", "--parents", "-1", target.ref, "--")).split()
        if parents and parents[0] == target.sha:
            await git.run("merge-base", "--is-ancestor", self.source.sha, target.sha)
        elif parents[1:] != [target.sha, self.source.sha]:
            raise _refuse(f"Unexpected tip of {target.name}. Check this branch before continuing.")
        return RepoSnapshot(branch=target.name, oid=parents[0])
