# lazysnake

A keyboard-driven Git client for the terminal, written in Python with
[Textual](https://github.com/Textualize/textual). The layout takes inspiration
from [lazygit](https://github.com/jesseduffield/lazygit). Pick a file on the
left, review its diff on the right, then stage exactly what belongs in the next
commit.

## Quick start

You need **Python 3.11+** and **Git** on your PATH. With the standalone
`lazysnake.pyz` file, the Python dependencies are already inside the archive.

```sh
python3 lazysnake.pyz -C /path/to/repo
```

On Windows, run `py -3 lazysnake.pyz -C C:\path\to\repo` with Python 3.11
or later. You can omit `-C` and give just a path, including a subdirectory.
Omit the path to open your current working directory. Use `--help` or
`--version` outside a repository.

**From a source checkout**, use [uv](https://docs.astral.sh/uv/) in the
project root. The first run creates the environment from `uv.lock`.

```sh
uv run --locked lazysnake -C /path/to/repo
```

To install the `lazysnake` command for use anywhere, run `uv tool install .`
from the checkout. To make your own single-file copy, run the following
commands. Only the build needs uv and access to the locked packages.

```sh
uv run --locked python scripts/build_zipapp.py
python3 dist/lazysnake.pyz -C /path/to/repo
```

For faster startup, build with the same Python minor version you plan to
run. For example, use `uv run --locked --python 3.12 python scripts/build_zipapp.py`
for Python 3.12. Other supported versions can still run the archive using
its bundled source. See the [startup measurements](docs/parity.md#python-versions-and-the-portable-archive).

To share one precompiled archive across CPython 3.11–3.14, install all four
interpreters on the build machine and run
`uv run --locked python scripts/build_zipapp.py --all-pythons`. The command
writes the same `dist/lazysnake.pyz`, with startup bytecode for each version.
It looks for the additional interpreters locally. This build is about 23 MB,
compared with 11 MB for a default build on 3.14. The machines running the
archive still need only their own Python version and Git.

## First commit

1. Press `1` for Files. Move with `j` and `k` or the arrow keys. Press
   `Space` to stage a file, or mark several with `x` and press `Space` once.
2. To stage part of a tracked file, press `Enter`. Move to a changed line
   and press `l`, or press `v`, extend the selection and press `Space`.
   Press `Esc` to return. Selecting a staged entry reverses those operations.
3. Press `c` in Files, type a subject and optional body, and save with `F2`
   or `Ctrl+S`. `Ctrl+Enter` also works in terminals that distinguish it.
4. Press `3` to inspect the commit, then `Enter` to browse its changed files.

Press **`?`** to find an action by name, **`Esc`** to go back, and **`q`**
to quit. The footer follows the current panel. A panel shortcut takes
precedence over a global one, so `f` in Branches fast-forwards while `f` in
Files fetches. The actions menu can also run those global commands.

## Keybindings

### Navigation and repository actions

See the [LazyGit workflow inventory](docs/parity.md) for feature differences,
limits and the tests behind each group of commands.

| Keys | Action |
| --- | --- |
| `1` `2` `3` `4` `5` `6` | Files, Branches, Commits, Stash, Tags, Diff |
| `0` | Repository details. Cycle log scope with `a` / `A`, check GitHub releases with `u` or press `0` again for the preview |
| `{` / `}` | Previous / next related list, including worktrees, submodules, remotes and reflog |
| `Alt+←` / `Alt+→` | Revisit previous / next list selection |
| `Alt+V` | Compare two revisions. `R` reverses them, `d` toggles direct and merge-base comparisons |
| `(` / `)` | Lower / raise rename similarity for status and comparisons |
| Vertical bar / backslash | Next / previous configured diff renderer |
| `+` / `_` | Cycle layout forward / backward |
| `:` / `Alt+L` | Review a shell command / command log options |
| `Alt+J` | Jump to a rendered file in a commit, stash or history preview without leaving the list |
| `Alt+I` | Toggle whitespace filtering. Set `ignore_whitespace = true` in config for a filtered start. Return to the full diff for line actions |
| `Alt+O` | Review host links for the current selection |
| `j` / `k`, arrows, `PgUp` / `PgDn`, `Home` / `End` | Move within or across pages |
| `H` / `L` | Scroll the focused sidebar list left / right by ten terminal cells |
| `/` | Filter the current list. Submit an empty query to clear or press `Esc` to keep the old filter |
| `?` | Search actions, including custom commands. Use arrows and `Enter` to run |
| `Ctrl+D` / `Ctrl+U` | Page the preview down or up |
| `@` | Show or hide the command log |
| `Ctrl+T` | Find a tracked file, including a clean one. `Enter` opens history, `Ctrl+B` opens blame |
| `Ctrl+G` / `Ctrl+K` | Search tracked working files / the index for literal text |
| `Ctrl+E` | Browse the HEAD reflog. `n` creates a recovery branch at the selected commit without switching |
| `Ctrl+R` | Reopen a recent repository |
| `W` | List, add, remove or switch worktrees. `Ctrl+O` copies the directory name and `y` copies the path |
| `U` | Manage submodules. `Ctrl+O` copies the configured name, `y` copies the path, `Enter` opens, `a` adds and `d` deinitializes |
| Submodules `I` / `i` / `u` | Register one without fetching / initialize and update one / initialize and update all recursively |
| Submodules `b` | Review bulk initialization, update, recursive update or deinitialization. Includes filtered-out paths. Session undo cannot restore submodule checkouts or configuration |
| `f` / `p` / `P` | Fetch / pull / push, with live output in the command log |
| `z` / `Ctrl+Y` | Undo / redo a local checkpoint in this session |
| `Ctrl+E` then `Alt+U` / `Alt+Y` | Review undo / redo of the latest current-branch tip move across sessions. Keeps files and index unchanged. Uses the last 500 branch reflog entries |
| `R` / `K` / `Ctrl+S` | Continue / abort / skip a paused Git operation. Merge has no skip |
| `V` | Inspect an active bisect and its remaining candidates |
| `r` / `q` | Refresh / quit |

In Commits, press `Alt+E` to reword with the configured Git editor. Check the
command before launching it, then review the resulting message and press
`Ctrl+S` to apply it. `Alt+C` folds a commit into its parent while keeping
the child message. `Alt+B` marks or clears a rebase base. Choose the target
in Branches and press `r` to review the rebase.

### Files and diffs

| Keys | Action |
| --- | --- |
| `Space` / `a` | Stage or unstage the selection / stage all, or unstage all when fully staged |
| `x` / `Esc` | Mark paths on the same side of the index / clear marks |
| Backtick | Toggle between the flat file list and the folder tree |
| Tree `←` / `→`, `Enter`, `-` / `=` | Move to a parent or child, toggle a folder, collapse / expand all folders |
| `Enter` | Open the diff, preview an untracked file, resolve a conflict or enter a submodule |
| `O` | Open a trusted working document in its default application. Also available in commit files and conflicts. Type `OPEN` for executable files or uncommon formats because the desktop may run them |
| `c` / `A` | Commit / amend with the existing message prefilled |
| `C` / `Alt+H` / `Alt+X` | Commit with the Git editor / review skipping hooks / find a fixup target |
| `g` / `Alt+R` | Review resetting to the upstream commit / current HEAD |
| `Alt+F` / `Ctrl+F` | Filter by file status / jump to a changed path |
| `d` | Confirm discard. In the unstaged section it keeps the index. In the staged section it discards both sides |
| `s` / `S` / `w` | Stash all / stash with a message / stash selected paths including their staged changes |
| `Alt+S` | Choose tracked, keep index, include untracked, staged only or unstaged tracked only. Enter accepts a blank stash message |
| `Ctrl+O` | Copy the name, relative or absolute path, or a staged or unstaged diff for the selection or all files |
| `I` | Ignore an untracked file in .gitignore or exclude it locally in info/exclude. Local exclusions affect linked worktrees and are outside session undo. LazySnake skips edits if .gitignore is itself ignored or its content changes during capture |
| `i` / `y` / `E` | Ignore an untracked file / copy path / open in the configured editor |
| `h` / `B` | Follow file history across renames / inspect blame |
| `o` / `t` / `b` | Resolve the whole conflicted file with ours / theirs / both |
| Diff `Space` / `l` | Apply a hunk / one logical change. A balanced replacement pairs its removed and added lines |
| Diff `a` | Toggle hunk or line mode for `Space` and `d`. A marked range takes priority |
| Diff `=` / `w` / `u` | Toggle whole file / preview ignoring whitespace / show HEAD message |
| Diff `B` | Inspect the commit that last changed a line or replacement. A range uses the most recent committer timestamp |
| Origin `Alt+←`, Diff `Alt+→` | Return to the source selection, then revisit the same commit and line |
| Diff `v` / `Esc` | Mark a range across hunks, then apply with `Space` or `l` / clear the selection or go back |
| Diff `n` / `N` | Next / previous hunk |
| Diff `Tab`, `Alt+↓` / `Alt+↑` | Switch between staged and unstaged edits of this path, or move to the next / previous visible tracked change |
| Diff `/`, `Alt+N` / `Alt+P` | Find literal text, then jump to the next / previous match across pages. Search ignores case and wraps |
| Diff `d` | Review and discard the current hunk or the lines marked with `v` |
| Diff `e` | Edit an unstaged hunk before applying it to the index |
| Diff `Alt+E` | Review an external hunk edit on either side. F4 reopens the temporary patch in the configured Git editor |
| Diff `[` / `]`, `H` / `L` | Decrease / increase context, scroll left / right |

A path with both staged and unstaged changes has two entries. Check the
highlighted section before pressing `Space`. In search results, `Enter`
jumps to the change or shows a read-only excerpt, `l` acts on the matched
change, and `Space` acts on the file. The index search unstages changes.

Folders are for navigation. Collapsing a folder clears marks on hidden
paths. To discard a few lines, enter the diff, press `v`, extend the range
and press `d`. An unstaged discard leaves the index alone. A staged discard
removes the selection from both the index and the working file. Unstage
renames and files with additional unstaged edits before doing this.

**Edit a hunk.** With `Alt+E`, the external editor receives only the hunk body.
On the staged side, minus lines are from the index and plus lines propose
restoring HEAD. Check the result in the built-in editor before pressing F2.
In an unstaged diff, press `e` to edit the patch that
will go into the index. Change or remove `+` lines. Replace a `-` with a
space to retain that original line. Keep all original text and context in
order. Press `F2` or `Ctrl+S` to review and `y` to stage the edit. This
leaves the working file unchanged. The editor accepts complete hunks of
existing, unchanged-mode UTF-8 files with LF line endings. It limits edits
to 500 rows, 64 KiB and 4,096 characters per row. Use ordinary staging for
other files.

**Conflicts.** Press `Enter` on an unmerged file to review each block. Move
with `j` / `k`, choose `o` / `t` / `b`, clear a choice with `x` and preview
with `v`. Press `Enter` to confirm writing and staging, or `Esc` to cancel.
Use `i` for origins or `h` / `l` then `I` for the selected side’s origin diff.
For repeated lines, LazySnake verifies the position by reconstructing the
entire side against its indexed version. For a deletion it looks for the
removed text in up to 64 file revisions. Ambiguous results stay unselected.
Git's *ours* during rebase is the side being rebased **onto**. Check the
preview before keeping a side. The block editor accepts complete UTF-8 text
conflicts up to 2 MiB. For unsupported files, resolve with your editor and Git.
Use `R` to continue merge, cherry-pick, revert or rebase after resolving.

### Branches, tags and stash

| Panel | Keys | Action |
| --- | --- | --- |
| Branches | `Space` / `n` / `N` | Switch or track a remote branch / new from HEAD / new from the selected tip |
| Branches | `M` / `f` / `r` | Merge, fast-forward or rebase the current branch onto the selection |
| Branches | `u` / `y` | Set upstream / copy the branch name |
| Branches | `Alt+U` | Select an upstream, `d` to clear, `r` to reset to it or `f` to fast-forward the selected branch from it |
| Branches | `m` | Manage remotes. Use `n` to add, `r` to rename, `e` to change the URL, `f` to fetch one or `d` to remove |
| Branches | `o` | Copy a GitHub.com comparison or GitLab.com merge request link for review |
| Branches | `d` / `D` | Confirm deletion / force-delete a local branch. Remote deletion checks the last seen tip |
| Tags | `Space` / `n` / `d` | Check out detached / create / delete |
| Tags | `N` / `y` | Branch from the selected tag / copy the tag name |
| Branches or tags | `Enter` | Compare the selected tip from its merge base with HEAD. `d` switches to a direct comparison |
| Stash | `Space` / `p` / `d` | Apply / pop / drop the selected stash |
| Stash | `r` | Rename one entry in a standard file-backed stash log up to 8 MiB. Use single spaces |
| Stash | `S` / `s` | Stash staged changes only / stash everything including untracked files and keep staged changes in place |
| Stash | `A` / `n` | Apply with the staged state restored / do so on a new branch at the original base. Both keep the stash |
| Stash | `N` | Create a branch with one commit on the original base and keep the stash. Includes stashed untracked and ignored files. Requires a clean checkout and skips commit hooks |

**Update from upstream.** The upstream menu uses the local tracking ref. Fetch
first for the latest tip. If the upstream was rewritten, fast-forward offers
a reset only when its reflog contains the old local tip. Updating an inactive
branch leaves the current checkout untouched. Remote and tracking settings
are outside undo coverage.

**Move unpublished commits.** Use `Alt+M` from Branches, Commits or a branch
log, or `M` from Reflog. Enter a new branch name. Use `Ctrl+G` to alternate
between the selected linear suffix and all unpublished commits. `Ctrl+B`
chooses a local base such as `main`. Leave it blank to keep the stack intact.
Review with Enter. A replay conflict leaves the old branch unchanged. Finishing
the replay manually leaves both branches for you to review.

On a remote branch, `u` sets the upstream of the **checked-out** local
branch, even when the names differ. Copying a review link leaves publishing
the branch and opening the review to you. Staged-only stash needs a Git
version that supports `git stash push --staged`.

### Pull requests

Press `Alt+O` on a branch and `c` to review the new request URL. Use `s`,
`b` and `t` to edit source, base and title. Submit in the browser.
On a commit, `Alt+O` then `g` offers a GitHub CLI lookup by SHA.
In a single commit's file list, press `l` and select a line, then `Alt+O`
and `g` to look for open GitHub PRs containing that commit. Deleted lines
link to the old side, added lines and context to the new side. Merge
commits and arbitrary comparisons are excluded from PR line lookup. On a working diff line already in HEAD, the
lookup checks for an open PR whose branch tip matches HEAD. New local lines cannot be linked. Lookup requires
`gh` with access to the project. Confirm the lookup and browser launch separately.

### Stacked branches

When `P` finds outgoing ancestor branches on the same remote, choose `1` for
the current branch or `2` for the stack. Review the tips and destination
before confirming. Stack pushes require atomic push support and never force.
After `p` pulls the current branch, review fast-forwards of other local
ancestor branches. Each branch update can be undone separately. The stack
excludes branches checked out in other worktrees, diverged branches, and
tips already merged into a local or remote main branch. The defaults are
`main` and `master`. Set `main_branches = ["trunk", "stable"]` at the top
of the config file to change them. On the first push of a branch, review
the same-name upstream and the destination URL along with any selected
ancestors. A change to the remote or tracking settings cancels the push.
A first push requires one non-mirror destination without embedded credentials.

### Custom patch

In commit files, press `l` on an added, modified or deleted regular text
file. Mark individual changes
with Space, toggle a hunk with `h`, or all changes with `a`. Use `y` to
copy a patch or `s` to save for this session. Add more files from the same
comparison. `Ctrl+X` opens the saved patch for review. Use `a` to apply it
to clean working files, `r` to reverse it, `y` to copy or `x` to reset.
The index stays unchanged. Applying part of an addition or reversing part
of a deletion creates a file containing just the selected lines. The opposite
direction keeps the unselected lines. Confirmations identify whole-file
creation and deletion. An ignored or occupied destination blocks creation.
Only complete text diffs up to 4,000 rows can be
selected and the combined patch is limited to 512 KiB and 5,000 lines.

For a patch from one non-merge commit on the current branch, use `i` to
move the selection into the index or `d` to delete it and replay later
commits. To split it into a new commit, use `b` for before or `n` for after.
To move it into an existing commit, select the destination in Commits
before opening `Ctrl+X`, then press `m`. These actions rewrite history.
Review the branch, source and destination before confirming. Start with
clean tracked files. The range must be linear and at most 100 commits.
A move can fail if later edits overlap the selection. Deletion may stop
for conflicts. Rewritten signatures change and empty commits can remain.

### List ranges

In Branches, Tags, Stash, Commits, remotes, worktrees, submodules and
history tables, toggle a range with `Alt+Z` or extend it with `Shift+↑` and
`Shift+↓`. Copy with `Y` in Commits and branch history or `y` elsewhere.
In commit files, Space marks the range for a later patch review. Other
single-row actions still use the cursor. Slash searches the current history
or blame page. In Files, `v` starts or finishes a range for batch operations.

### Commits and history

| Keys | Action |
| --- | --- |
| `/` / `Y` | Filter by subject, author, SHA or ref / copy SHA |
| `Enter` | Inspect changed files. Use `c` to check out a clean path to both index and worktree or `r` to restore only the working file |
| `l` | Log options. Toggle graph lanes with `g`, date or topological order with `o`, or all branches with `b` |
| `i` | Inspect a commit. Hover other rows in the popup without changing the diff. Copy the full patch with `P` (up to 8 MiB), parents with `p` or committer with `c` |
| `Alt+D` | Review the configured external diff tool for this commit |
| `Alt+A` | Set the author, reset to the current committer and date, or add a co-author |
| `Space` / `n` | Check out detached / switch to a new branch at the selection |
| `C` / `v` | Cherry-pick / revert |
| `r` / `f` | Reword / create a fixup commit |
| `A` / `F` | Amend the selected commit with staged changes / run Git autosquash from the selected commit |
| `g`, then `s` / `m` / `h` | Review a soft / mixed / hard reset to the selected commit. Hard reset discards tracked edits |
| `D` / `S` | Drop / squash into the parent |
| `<` / `>` | Move the commit up / down |
| `T` | Edit the rebase plan starting at this commit |
| `w` | Apply the commit's patch to the working tree |
| `m` / `x` | Mark the start and end of a range / clear marks. Marks survive a branch switch |
| `a` / `c` | Apply the marked patch / cherry-pick the marked commits |
| `B` / `G` / `Ctrl+B` | Mark a bad / good revision or reset bisect |

In a comparison or a commit's files, use `Tab` for the patch, `h` for file
history, `b` for blame and `y` to copy a path. In file history, `b` shows
blame at the selected revision and `y` copies the commit ID. Use `[` and `]`
to page through blame.

**Apply selected files.** In the changed-file list, use `Space` to mark
files or `a` to toggle all. Press `w` to review and apply their changes
together to the worktree. The index stays as it was. For example, compare
a feature branch with `Enter`, mark just its tests and press `w`.

**Remove changes from a commit.** Press `Enter` on the commit, then `d`
on one file or a marked group. Review the paths before confirming. This
and author edits require clean tracked files and linear history. Git creates
a replacement with `commit-tree` and replays later commits. Commit IDs
change, signatures can change and the replay can stop for conflicts.

**Split the latest commit.** Open HEAD with `Enter`, mark some of its
files and press `s`. Write the first commit's message. The remaining
files keep the old message. This rewrites local history and needs a clean
checkout, one parent and a complete list. Both commits preserve the
author and honor `commit.gpgSign`. Git's `commit-tree` skips commit hooks.

**Rebase.** In the plan, use `p` pick, `r` reword, `e` edit, `s` squash,
`f` fixup or `d` drop. Reorder with `<` and `>`. Run with `Enter` or `c`,
or cancel with `Esc`. The editor supports one reword message per plan and
keeps it separate from squash. History rewrites require a linear range.
Use Git directly for merge-preserving rewrites.

**Bisect.** Mark the known bad and good commits in Commits. Open `V`, test
the checked-out revision, then use `g`, `b` or `s` to mark it good, bad or
skipped. `y` copies the selected SHA and `r` resets the bisect. Custom terms
are read-only.

## Configuration

Optional settings live in `~/.config/lazysnake/config.toml`. The
[default key table](src/lazysnake/keymap.py) lists panel names and action IDs.
Dialog keys are shown in each dialog.

```toml
sidebar_width = 46
poll_seconds = 2.0
log_limit = 500
rename_similarity = 50
diff_renderers = ["numbered", "compact", "whitespace"]

[keys.files]
commit = "alt+c"

[keys.global]
undo = "ctrl+z"

[[custom]]
key = "!"
description = "Short status"
command = "git status -sb"
confirm = true
```

Custom shell commands execute in the repository. Only configure commands
you trust. Unrecognized key sections and duplicate keys in one panel
produce startup warnings. Recent repositories are stored in
`~/.config/lazysnake/repos.json`.

## Undo, performance and limits

Checkpointed actions take a local snapshot first. If capture fails, LazySnake
blocks the action. For ordinary file, hunk and line staging and unstaging, LazySnake
keeps the before and after index in memory under the Git writer lock. Undo
checks HEAD and staged entries, preserving later working-file edits. Nonstandard
and large indexes and conflicts use the full checkpoint path. Check the prompt
before confirming. A full checkpoint records the resulting repository state again
under the writer lock. Undo and redo refuse a changed HEAD, tree, stash, ref set
or operation state and check for ignored paths that a reset could overwrite.
The index comparison also checks skip-worktree, assume-unchanged and
intent-to-add entries. Full checkpoints normally require an exact index
match if the index listing exceeds 32 MiB. For fallback staging, LazySnake
must also compare entries outside the selection. If that listing exceeds
32 MiB, it blocks staging before the write or blocks undo after the write.
Other changes outside the selection during fallback staging also block undo.
Full checkpoints also hash regular working files without clean filters so
later changes to line endings are visible. A path listing or digest list
over 32 MiB blocks capture. These hashes guard later edits. The stored
Git objects still use the configured filters and checkout rules, so restoring
an earlier version can normalize its line endings. The extra read can be
costly in large repositories. LazySnake cannot lock out another program writing
during the operation. Avoid concurrent writers and keep backups of ignored files.

Full checkpoints include HEAD, ref tips, the exact index
(including conflict stages), merge and rebase state, tracked working files,
non-ignored untracked files and the stash list. A path staged with
`git add -f` is tracked even if an ignore rule matches it. Full checkpoints
include its working copy. A tracked ignored entry list over 16 MiB blocks
capture. Snapshots are stored
as Git objects under a private local ref, `refs/lazysnake/snapshots`.
This can use significant disk space for large untracked files. Ignore
secrets and build outputs **before** opening a repository. Avoid pushing
the snapshot ref, including via a mirror push.

Undo restores the active branch and recreates missing saved refs. It leaves
unrelated existing branch tips, newer refs and unrelated new untracked files
alone. The undo stack lasts for this session. Undo cannot recall a remote
push, restore a removed worktree or reverse arbitrary shell commands.
Remote URLs and upstream settings also stay changed after undo.

The async Git runner uses machine-readable output such as
`git status --porcelain=v2 -z`. Independent sidebar reads overlap, writes
are serialized, and lists mount up to 64 rows per page. An unchanged status
poll skips rebuilding the lists. Staging a file refreshes status and the
diff while reusing history when the branch and tip are unchanged and a
ref check is not due. Branches, tags and stashes changed outside
LazySnake are checked about every 30 seconds while idle. Use Refresh to
see them immediately. For large histories, adjust `log_limit`.

Search displays up to 200 matches, comparisons up to 1,000 paths, and
interactive diffs up to 2,000 rows. Byte caps may trim large previews sooner.
An untracked link shows its destination text. Previews skip paths whose
parent directory now resolves through a link inside the checkout.
Partial staging requires complete hunks. Selected-file patches are limited
to 8 MiB and regular files. Use Git directly for changes outside these limits.

## Development

```sh
uv sync --locked
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv build --out-dir dist
uv run --locked python scripts/build_zipapp.py
uv run --locked python -IS scripts/check_zipapp.py
```

The tests use temporary Git repositories, local bare remotes, linked worktrees
and Textual's headless Pilot. The manual CI workflow includes Linux, macOS
and Windows. Process-tree integration tests run on Linux. Explicit timeout
and cancellation use process groups on POSIX and `taskkill /T /F` on Windows.

Run `uv run --locked python scripts/benchmark.py` to measure first render
and four forced refreshes with 500 commits, a 2,500-line file and one
modified line. This headless check includes UI settling time and excludes
process startup, imports and fixture creation.

Run `uv run --locked python scripts/benchmark_actions.py` for timings through
the next paint after staging and unstaging. The script also checks the
index after each action. Add `--checkpoints --extra-files 1000` to measure a
full undo snapshot and a second capture with verification in a larger fixture.
The checkpoint measurements run after the UI closes. Run `uv run --locked python scripts/check_endurance.py`
for 65 cycles of line staging, unstaging and undo. Add `--tty` on POSIX
to drive a real terminal or `--poll-seconds 2` for the normal poll interval.
Use `--tty --zipapp dist/lazysnake.pyz` to test a standalone build.

For a side-by-side test on POSIX, install LazyGit locally and run
`uv run --locked python scripts/compare_lazygit.py`. Use `--lazygit PATH`
to pick a binary or add `--zipapp dist/lazysnake.pyz` to include the archive.
Each client gets its own disposable copy of the same 500-commit fixture.
Set `--commits` and `--extra-files` to test deeper history or a larger index.
Startup ends at the first changed line printed. Each Space press has two
endpoints, the index change and output of the new staging status label.
The script checks file contents, the final repository status and index
lock cleanup outside the timing window. Use `--untracked-lines 100000`
to switch between a one-line untracked file and a large one. Add
`--untracked-tabs` to use five tab-separated columns.
Add `--navigation` to time `j` and `k` until the new diff reaches the terminal.
Use `--immediate --reps 1` to send the first key when the initial changed
line appears. Use `--dirty-files 80` to time staging one file among 80 edits
and showing the next file's changed line. See the [paired measurements
and limits](docs/parity.md#comparing-speed).
Use `--long-diff` with either benchmark to exercise an 81-line insertion.

- [Git operations and parsers](src/lazysnake/git) handle repository data and snapshots.
- [Staging](src/lazysnake/staging.py) builds partial patches for `git apply --cached`.
- [Rebase](src/lazysnake/rebase.py) prepares the sequence and message editors.
- [The Textual app](src/lazysnake/ui/app.py) coordinates refresh, layout and undo.
- [Panel actions](src/lazysnake/ui/actions) connect user commands to Git.

## Troubleshooting

| Symptom | What to try |
| --- | --- |
| Cannot open the repository | Run `git status` in it and pass the path with `-C`. Install a current Git if a subcommand or option is unavailable |
| Editor does not open | Commit, amend and reword use the built-in dialog. For `E` set `EDITOR` or `VISUAL` |
| Copy over SSH does nothing | Check whether your terminal and multiplexer allow OSC 52 clipboard access |
| A key behaves differently in another panel | Check `?` for that panel's bindings and use the menu to run a global action |
| Terminal feels cramped | Hide the log with `@`. In short windows the focused panel expands. Use `1`–`5` to switch |
| A remote command needs authentication | Set up your Git credential helper or SSH agent in a terminal first |

## License

MIT — see [LICENSE](LICENSE).
