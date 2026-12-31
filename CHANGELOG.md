# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Build one portable archive with bytecode for CPython 3.11 through 3.14
  using `scripts/build_zipapp.py --all-pythons`. The default build still
  needs only the interpreter used for packaging.
- Review atomic pushes for stacked branches and fast-forward inactive branches
  after pulling. Configure main branches excluded from the stack.
- Build a custom patch from historical lines or hunks, including additions
  and deletions of regular text files. Apply, reverse, copy,
  remove, split or move the selection to another commit or the index.
- Inspect conflict origins, including deleted lines. Open trusted working files
  through desktop associations and edit either side of a hunk externally.
- Search history, select ranges, inspect commit messages on hover, switch graph
  order and hide whitespace in read-only previews.
- Review GitHub pull request lookups by commit and links to published lines,
  including both sides of historical changes.
- Restore a branch tip across sessions from its reflog. Full session checkpoints
  check for later edits, including changes hidden by clean filters, ignored
  path collisions and changed index flags.
- Measure status output separately from index publication in paired terminal runs.

- Choose Files menu options for copying diffs, excluding files locally and stashing only unstaged edits.

- Follow replacement and range origins with B and revisit them with Alt+Left and Alt+Right.
- Pan sidebar lists with H and L and copy worktree and submodule names with Ctrl+O.
- Register a submodule without fetching and review bulk submodule operations.

- Edit authors and co-authors or remove selected changes from an earlier commit.
- Copy full binary-capable patches and launch a reviewed commit diff tool.
- Rename a stash in place with position-checked undo and redo.
- Reset or advance a selected branch from its upstream and rename remotes.
- Choose a local base when moving unpublished commits. Undo and redo check both tips.
- Create a branch from a stash with the changes recorded as a single commit.
- Status details, related lists, jump history, configurable diff views, pinned
  revision comparisons, rename controls and persistent hunk or line selection.
- Branch workflows, references and commit selections, conflict block history,
  stash file inspection, provider links and reviewed command execution.
- Atomic index checkpoints for whole-file staging with checks for intervening
  Git changes, plus paired terminal navigation benchmarks.

- A portable Python zipapp build with locked dependencies, a `-C` repository
  option and startup diagnostics for missing Git and invalid directories.
- Searchable actions, contextual shortcuts, compact layouts and list filters.
- Multi-file staging and stashing, hunk navigation, single-hunk editing and line-range selection.
  Search the working tree or index and act on a match from the results.
- Commit file lists, branch and tag comparisons, file history, blame, a
  tracked-file finder and reflog recovery branches.
- Per-block conflict resolution, a bisect progress view, and controls for
  continuing, skipping and aborting supported Git operations.
- An optional file tree, find in diff, staged and unstaged side switching,
  adjacent file navigation and discard by hunk or line range.
- Apply files from a comparison, split HEAD by file, amend an older commit,
  autosquash fixups and choose soft, mixed or hard reset.
- Remote management, review links, staged-only and keep-index stashes,
  applying with the index and creating a branch from a stash.

### Fixed

- Refuse a stale stage or unstage after HEAD moves, including branch
  switches that leave the index unchanged. Handle a tag named `HEAD`.
- Protect later file edits and unrelated index changes during fallback
  staging. Block undo when a full checkpoint cannot safely restore them.
- Ignore a delayed mouse click on a removed row or a row that now
  represents a different file.
- Finish cancelling background work before the terminal closes. A late
  preview no longer tries to move focus after its screen has closed.
- Keep a slow preview running across unchanged status polls. A new
  selection still cancels the previous read, and another edit to the
  selected file still refreshes the diff.
- Keep the selected file visible after crossing a page boundary or resizing
  the terminal, including after a burst of navigation keys.

- Keep Enter, scrolling and Escape on the correct preview when a file
  is binary or the next untracked file is still loading.

- Attribute repeated conflict lines when the full indexed side matches.
  Find deletions with CRLF markers or no final newline and prefer the
  verified tip when commit times tie.

- Skip stale untracked previews if a parent directory changes to a link
  between status and navigation.

- Recheck `.gitignore` before replacing it, preserve redo after a rejected
  write and finish recording undo when a cancelled write reaches disk.

- Preserve the working copy of a newly force-added file during full undo
  and detect subsequent edits before redo.

### Changed

- Reuse unchanged file rows during refresh and repaint only the affected
  diff rows when possible.
- Read untracked previews in bounded chunks while counting all lines.
  Load the portable stylesheet directly through the package loader.
- Reuse file rows when paging through a flat list and keep the scrollbar
  width steady across pages. Filtering to a short list frees that space.
- Share a pending preview across rapid cursor moves. Commands and marked
  ranges still follow each key immediately.
- Load the custom patch picker and optional history tools on first use.
- Avoid repainting unchanged panel titles and reuse command log styles
  within a frame.

- Style only the visible rows of untracked previews. Expand tab stops by
  terminal cell width without building a Rich text object for each line.

- Repaint short and tall file previews without a full layout when only
  the range of a fixed scrollbar changes.

- Format untracked previews and measure their width in the cancellable
  file reader. Keep wide characters aligned and expand ASCII tabs directly.

- Combine repeated Files panel scrolling during keyboard navigation while
  keeping command targets and marked ranges up to date.

- Scroll long previews without building a display cache for every hidden row.
  Large untracked files count omitted lines in blocks and stop scanning when
  another selection takes over. Control characters are shown as escapes.

- Use index-only undo for ordinary hunk and line staging so later file edits survive.

- Draw visible diff rows directly and start the first file preview while history loads.
- Record keyboard navigation before delayed highlights can lose a previous location.

- Long lists mount one page at a time. Refresh reuses unchanged rows,
  overlaps independent reads and detects further edits to a dirty file.
- Interactive history edits validate the linear range and the planned
  commits. The todo editor supports a full reword message and root commits.
- Recheck reviewed changes before partial staging, conflict resolution,
  stash mutations, ref deletion and bisect decisions. Undo also restores
  bisect state and the branch of a paused rebase.
- Commit dialogs accept F2 or Ctrl+S. Key overrides replace the old binding.
- Cancelling a preview during process launch now waits for pipe setup
  before cleaning up the child process.
- Partial staging checks full Git object IDs so changing an abbreviation
  cannot invalidate an otherwise identical diff.
- Retry a working-tree preview if the file changed while Git read it, and
  refuse to stage a selection if the reviewed diff has changed.
- Clear submitted line ranges immediately so Esc returns to Files while
  the sidebar refreshes.
- Keep rapid keystrokes after Enter in the diff, and wait for children to
  exit even when their preview is cancelled repeatedly.
- Overlap independent checkpoint reads, list branches in one pass and
  reuse unchanged history after staging and unstaging.

## [0.1.0] - 2026-09-29

Initial release: a [lazygit](https://github.com/jesseduffield/lazygit)-style
terminal UI for git, written in Python on top of
[Textual](https://github.com/Textualize/textual).

### Added

- **Files panel**: stage/unstage a file or all files, discard changes (with
  confirmation), ignore via `.gitignore`, copy path to clipboard, open in
  `$EDITOR`, substring filter, enter submodules.
- **Interactive diff**: colored rendering with line numbers, hunk-level and
  line-level staging, adjustable context size, horizontal scrolling for wide
  lines.
- **Committing**: commit, amend with pre-filled message, fixup commits.
- **History**: cherry-pick, revert, reword, drop and squash via rebase, move
  commits up/down, detached checkout, full rebase-todo editor, commit-graph
  lanes, apply a commit's patch to the worktree.
- **Patch mode**: mark a commit range (survives branch switches), apply it to
  the worktree or cherry-pick it onto any branch.
- **Undo/redo**: full-state snapshots (HEAD, index, worktree, untracked files,
  stash list) before every mutating action.
- **Branches & tags**: checkout, create, delete (incl. force and remote
  tracking), merge, fast-forward, rebase onto, set upstream; tag create,
  delete, checkout.
- **Stash**: push (with optional message), apply, pop, drop.
- **Remotes**: fetch, pull, push with live streamed output in the command log.
- **Conflicts**: resolve with ours/theirs/union; sequencer continue
  auto-skips empty picks.
- **Bisect**: mark bad/good, reset, status flag.
- **Worktrees & submodules**: list, create, remove, switch worktrees;
  submodule status, update --init, add, deinit.
- **Grep**: fixed-string search across tracked files with jump-to-match.
- **Global**: refresh with auto-refresh polling, command log pane, copy commit
  sha, file and commit filters, custom shell commands, full key remapping,
  recent-repositories switcher.
- Configuration via `~/.config/lazysnake/config.toml` (layout, key bindings,
  custom commands).

[0.1.0]: https://github.com/vkeerthivikram/lazysnake/releases/tag/v0.1.0
