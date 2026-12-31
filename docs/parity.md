# LazyGit workflow coverage

Track behavior against [LazyGit v0.69.0](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md), Git blob
`757f156f46c044dbd8e135341bcbbb0031a8c65b`. The reference contains **342 binding rows
in 23 contexts** and 181 distinct action labels. A row can list several
keys. The same label can refer to different objects. For example, lines
343–367 repeat the actions at 249–273 for the other side of a diff.

[Previously limited workflows](#evidence-for-the-30-previously-limited-rows) ·
[Performance and verification](#comparing-speed)

## Reading the inventory

- **Mapped** means the user can achieve the primary result through a built-in
  workflow. The key or number of steps may differ.
- **Limited** means a related workflow exists with missing behavior, a different
  scope or an unconfirmed interaction.
- **Open** means no corresponding built-in workflow was located in that context.
  A custom shell command alone does not close a gap.

Numbers below are **inclusive line numbers in the linked reference**. Every
binding row belongs to exactly one column. These are source-level mappings.
The totals describe the keyboard document. Product equivalence and test
outcomes require separate verification. The evidence links identify relevant
source and focused tests. Some tests cover only a subset of their section.

For actual keys see the [local keymap](../src/lazysnake/keymap.py),
[usage guide](../README.md#keybindings) and `?` in the active panel. For example,
Files → Space stages the selected file in both clients. LazySnake uses
`Ctrl+Y` for redo and `r` to refresh. In Commits, `C` requests a
cherry-pick in LazySnake. Check the active panel before using familiar keys.

| Context | Rows | Mapped | Limited | Open |
| --- | ---: | --- | --- | --- |
| [Global keybindings](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L9-L38) | 30 | 9-38 | — | — |
| [List panel navigation](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L44-L55) | 12 | 44-55 | — | — |
| [Commit files](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L61-L76) | 16 | 61-76 | — | — |
| [Commit message](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L82-L87) | 6 | 82-87 | — | — |
| [Commit summary](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L93-L94) | 2 | 93-94 | — | — |
| [Commits](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L100-L139) | 40 | 100-139 | — | — |
| [Confirmation panel](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L145-L147) | 3 | 145-147 | — | — |
| [Files](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L153-L182) | 30 | 153-182 | — | — |
| [Input prompt](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L188-L189) | 2 | 188-189 | — | — |
| [Local branches](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L195-L222) | 28 | 195-222 | — | — |
| [Main panel (merging)](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L228-L241) | 14 | 228-241 | — | — |
| [Main panel (normal)](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L247-L273) | 27 | 247-273 | — | — |
| [Menu](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L279-L281) | 3 | 279-281 | — | — |
| [Reflog](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L287-L303) | 17 | 287-303 | — | — |
| [Remote branches](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L309-L324) | 16 | 309-324 | — | — |
| [Remotes](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L330-L337) | 8 | 330-337 | — | — |
| [Secondary](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L343-L367) | 25 | 343-367 | — | — |
| [Stash](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L373-L382) | 10 | 373-382 | — | — |
| [Status](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L388-L393) | 6 | 388-393 | — | — |
| [Sub-commits](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L399-L417) | 19 | 399-417 | — | — |
| [Submodules](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L423-L431) | 9 | 423-431 | — | — |
| [Tags](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L437-L449) | 13 | 437-449 | — | — |
| [Worktrees](https://github.com/jesseduffield/lazygit/blob/v0.69.0/docs/keybindings/Keybindings_en.md?plain=1#L455-L460) | 6 | 455-460 | — | — |
| **Total** | 342 | 342 | 0 | 0 |

## Evidence for the 30 previously limited rows

The [handoff](https://github.com/vkeerthivikram/lazysnake/blob/f549b26dc3b204fc0ed17014f00dc3f28a015b8c/docs/parity.md)
listed 312 mapped and 30 limited rows. The groups below account for those
30 once each. They link to focused tests. The rest of this inventory describes
the behavior in each context, including differences from LazyGit.

| Upstream lines | Primary result in LazySnake | What to check |
| --- | --- | --- |
| 13, 14 | Review stacked push and pull, including first upstream setup | [Bare remotes, branch changes and inactive fast-forwards](../tests/test_remote.py) |
| 21 | Assemble and review historical patches. Copy, apply, reverse, remove, split or move the selection | [Added and deleted lines, collisions, history and undo](../tests/test_custom_patch.py) |
| 28, 35 | Jump to a file header and toggle display of whitespace changes | [Focus preservation and read-only filtered diffs](../tests/test_diff_tools.py) |
| 37, 38 | Use the branch reflog to undo and redo tip changes across sessions | [Unchanged working files and index, guarded session undo](../tests/test_snapshot_undo.py) |
| 48–51 | Select ranges in either direction and search lists | [Visible ranges](../tests/test_changed_files.py) and [history page search](../tests/test_file_history.py) |
| 63 | Check out a historical regular file into the index and working tree | [Stale checkout protection](../tests/test_changed_files.py) |
| 65, 163, 237 | Open a confirmed working document from history, Files or conflict resolution | [Association and replacement checks](../tests/test_changed_files.py) and [conflict editor](../tests/test_conflict_editor.py) |
| 70 | Focus a historical diff and act on individual lines or hunks | [Patch selection](../tests/test_custom_patch.py) and [folder filtering](../tests/test_changed_files.py) |
| 71, 135, 270, 299, 364, 413 | Read a commit message in a popup and inspect another message on hover | [Preserve the source selection](../tests/test_commit_tools.py) |
| 122 | Change commit ordering and graph visibility | [Compare graph and ordering to Git](../tests/test_commit_tools.py) |
| 123, 202, 262, 356 | Look up a commit's PR, open a creation form or link to a published line | [Remote checks, pinned commits and line coordinates](../tests/test_host_links.py) |
| 236 | Find the origin commit and highlight the matching lines of a conflict side | [Repeated blocks, deletions, CRLF and timestamp ties](../tests/test_conflict_editor.py) |
| 255, 349 | Edit either side of a hunk externally, then review the proposed index change | [Editor and index isolation](../tests/test_patch_editor.py) |

Tests use local repositories and synthetic data. They exercise link construction
and launch decisions with simulated handlers. They do not verify a live
desktop association, GitHub's rendering of line anchors, account permissions
or remote server policy. No claim of identical UI or unrestricted Git behavior
follows from the 342 mappings.

## Local behavior and evidence

### Moving around the application

**Global keybindings.** Recent repositories, scroll, diff context, refresh, cancel,
command search, quit and three screen modes are available. `Alt+L` opens log options.
`m` opens operation controls except where a local binding takes priority. `:` reviews a
shell command, outside undo. Suspend needs terminal support. Edit config and restart to
reload. Push offers a reviewed atomic push of the current branch and
up to 32 outgoing ancestor branches on the same remote. This includes
the first push of a branch without an upstream. Review the destination,
same-name tracking branch and selected tips together. Pull can set up a
same-name upstream and then offers fast-forwards of inactive stacked branches
after fetching. Each local update uses a separate guarded ref transaction.
Divergence, other worktrees and nonstandard push mappings require separate
review. Stack detection omits `main`, `master` and tips already merged into
either local or tracking branch. Use `main_branches` to configure these names.
See [stack plans](../src/lazysnake/git/stack.py) and
[bare remote tests](../tests/test_remote.py). `(` and `)` adjust rename detection.
`Alt+V` compares revisions and `R` reverses the pair inside the comparison. Patch,
filter and changed-file options vary by view. Alt+J chooses a rendered file
header without moving the source cursor in multi-file commit and stash
previews and history tables. Alt+I toggles whitespace filtering. Set
`ignore_whitespace = true` to start with the filtered preview. Partial
operations always require the full diff. On repeat visits, the Files panel
can reuse up to eight complete unstaged previews between status reads.
Each is limited to 512 rows and 128 KiB of patch text. The file, index,
local config metadata and context must still match. This is a display
optimization only. Hunk and line mutations recheck the actual Git diff.
See [navigation tests](../tests/test_diff_tools.py). Session
checkpoints compare raw regular-file bytes as well as normalized trees,
index entries, refs and operation state against a post-action snapshot.
New force-added paths retain both their staged content and working copy.
Other ignored files in the same directory stay outside the checkpoint.
Ctrl+E then Alt+U or Alt+Y
reviews undo or redo across sessions using the last 500 current-branch reflog
entries. This moves only the branch tip, leaving the index and worktree intact.
Detached HEAD, expired records and active operations are excluded. See
[tip moves](../src/lazysnake/git/reflog_move.py) and [undo tests](../tests/test_snapshot_undo.py). Whole-file, hunk and line staging usually
capture just the index. Cycle numbered, compact and visible-whitespace diffs with the vertical
bar and backslash keys. See [renderer tests](../tests/test_diff_options.py).

Code [app](../src/lazysnake/ui/app.py), [actions/application](../src/lazysnake/ui/actions/application.py),
[actions/remote](../src/lazysnake/ui/actions/remote.py),
[actions/commits](../src/lazysnake/ui/actions/commits.py),
[actions/history](../src/lazysnake/ui/actions/history.py) · Tests [index undo](../tests/test_index_undo.py),
[jump history](../tests/test_jump_history.py), [application actions](../tests/test_application_actions.py),
[streaming](../tests/test_streaming.py), [sequencer](../tests/test_sequencer.py),
[snapshot undo](../tests/test_snapshot_undo.py), [navigation](../tests/test_navigation.py),
[diff options](../tests/test_diff_options.py)

**List panel navigation.** Paged lists handle both page directions, Home and End. Use
Alt+Z or Shift+arrows for ranges in Branches, Tags, Stash, Commits, remote,
worktree and submodule lists and history tables. Copy acts on visible entries in
display order. Space marks the range in Commit files. Filtering resets the
range. Slash filters the list or finds the next match on a file history or
blame page. See [range tests](../tests/test_changed_files.py) and
[search tests](../tests/test_file_history.py). `H` and `L` pan all five sidebar lists by ten
cells, including wide filenames and two-line commit rows. Auxiliary dialogs keep
their own navigation. See [terminal cell tests](../tests/test_startup.py).
Files supports `v` and
Shift+arrows. Number keys choose panels. `{` and `}` cycle related lists in three
groups. Files groups worktrees and submodules, Branches groups remotes and tags, and
Commits groups the reflog.

Code [paged](../src/lazysnake/ui/paged.py), [panels](../src/lazysnake/ui/panels.py),
[app](../src/lazysnake/ui/app.py) · Tests [navigation](../tests/test_navigation.py),
[batch files](../tests/test_batch_files.py), [list tabs](../tests/test_list_tabs.py)

**Status.** Press `0` for repository details, then `0` to focus the preview.
`a` and `A` cycle branch scope. `Enter` opens recent repositories, `e` edits
configuration and `u` explicitly checks the latest GitHub release.
[Status tests](../tests/test_status_actions.py) substitute a local release response.

Code [panels](../src/lazysnake/ui/panels.py), [actions/worktree](../src/lazysnake/ui/actions/worktree.py),
[actions/application](../src/lazysnake/ui/actions/application.py) · Tests
[application actions](../tests/test_application_actions.py),
[worktrees and remotes](../tests/test_worktrees_and_remotes.py)

**Menu.** Open the actions menu with ?, type to filter, confirm with Enter and cancel
with Esc.

Code [commands](../src/lazysnake/ui/commands.py) · Tests [navigation](../tests/test_navigation.py)

**Confirmation panel.** Press `y` or choose Confirm. Esc or `n` cancels. Enter activates
the focused button, which defaults to Cancel. Ctrl+O copies the prompt.

Code [modals](../src/lazysnake/ui/modals.py) · Tests
[application actions](../tests/test_application_actions.py), [navigation](../tests/test_navigation.py),
[partial discard](../tests/test_partial_discard.py)

**Input prompt.** Enter submits a one-line value. Esc cancels without applying an edit.

Code [modals](../src/lazysnake/ui/modals.py) · Tests [grep staging](../tests/test_grep_staging.py)

### Working with files

**Files.** Stage and discard, commit, amend, edit, fetch, search, fold folders and run a
configured diff tool. `Alt+F` filters by status. `a` stages only visible paths when
filtered. `y` copies paths and `i` edits `.gitignore`. `Ctrl+O` adds names, absolute paths
and selected or repository-wide diffs. `I` also offers local exclusion across worktrees.
Ignore rechecks the rules file after capture and refuses edits to an ignored
`.gitignore`. See [concurrent edit and cancellation tests](../tests/test_snapshot_undo.py).
`Alt+S` offers five stash modes including unstaged tracked edits without moving HEAD.
Diff copying and unstaged-only stash reject patches over 8 MiB.
See [Files menu tests](../tests/test_file_menus.py).
Alt+Left and Alt+Right revisit selections by path. In Files and Diff, `C`
opens a temporary message in the Git editor, `Alt+H` reviews a commit that skips
pre-commit and commit-msg hooks, and `Alt+X` suggests fixup targets from staged lines or
recent path history. `g` and `Alt+R` review reset to upstream and HEAD. `O`
opens a regular working file with its desktop association. Common documents
and media require confirmation. For other types and executable files, type
`OPEN` to acknowledge possible execution. Links and paths outside the repository
are excluded. Tests simulate the desktop handler. See
[viewer](../src/lazysnake/ui/file_options.py).

Code [actions/files](../src/lazysnake/ui/actions/files.py), [panels](../src/lazysnake/ui/panels.py),
[commit flow](../src/lazysnake/ui/commit_flow.py) · Tests [diff tools](../tests/test_diff_tools.py),
[jump history](../tests/test_jump_history.py), [file tree](../tests/test_file_tree.py),
[batch files](../tests/test_batch_files.py), [partial discard](../tests/test_partial_discard.py),
[commit flow](../tests/test_commit_flow.py)

**Main panel (normal).** Tab changes side, `v` marks ranges, Space acts on a hunk, `l`
acts on a logical line and `d` discards. `Ctrl+F` picks a file, `g` jumps to a line and
`M` finds a similar changed line on the other side. `B` inspects the origin of a deleted,
context or replacement line. For a range it chooses the newest committer timestamp.
It compares character pairs within a replacement block and considers all removed
lines if no close match exists or the selection needs over 4,096 comparisons.
`Alt+Left` returns from the highlighted commit line. `Alt+Right` revisits it from
the same selection until the patch or HEAD changes. This covers one return trip.
Copy lines, search or commit. `e` edits eligible unstaged hunks inside
the app. `Alt+E` opens a temporary hunk body in the configured editor on either
side. The staged side starts from the index and proposes HEAD. F2 reviews
the result before applying only to the index. `E` edits the working file externally. Whitespace filtering is read-only.
Whole-file context falls back on oversized input. Sidebar jumps use panel selections.
The three commit alternatives under Files work here too. `Alt+O` links verified HEAD
lines. `a` switches persistent hunk/line mode for Space and discard. `u` displays
the HEAD message. Use Alt+O then g on either side to find the open GitHub PR
for the tracked branch at the exact HEAD. The link targets the committed line
on the right side of the published diff. Additions absent from HEAD have no
published line. GitHub may omit unchanged lines and large diffs. The anchor format
is undocumented and live browser rendering is unverified.

Code [panels](../src/lazysnake/ui/panels.py), [actions/files](../src/lazysnake/ui/actions/files.py),
[diff tools](../src/lazysnake/ui/diff_tools.py), [patch editor](../src/lazysnake/ui/patch_editor.py),
[commit flow](../src/lazysnake/ui/commit_flow.py), [host links](../src/lazysnake/ui/host_links.py) · Tests
[diff tools](../tests/test_diff_tools.py), [interaction](../tests/test_interaction.py),
[line selection](../tests/test_line_selection.py), [partial discard](../tests/test_partial_discard.py),
[patch editor](../tests/test_patch_editor.py), [commit flow](../tests/test_commit_flow.py)

**Secondary.** One diff widget handles staged and unstaged changes. Tab preserves the
path when both sides exist. Only one side is visible at a time. See the main diff for
shared limits.

Code [panels](../src/lazysnake/ui/panels.py) · Tests [diff tools](../tests/test_diff_tools.py),
[interaction](../tests/test_interaction.py), [partial discard](../tests/test_partial_discard.py),
[line selection](../tests/test_line_selection.py), [commit flow](../tests/test_commit_flow.py)

**Main panel (merging).** Step between conflict blocks, files and sides. Resolve either
or both sides, undo or redo a choice, preview, edit externally and stage. `i` locates
origins when the selected side matches a unique block and its commit can be verified.
For repeated text, selecting the same side for every block must reconstruct
its entire indexed file before positional attribution is allowed. The
verified tip wins a tie in committer timestamps. Line ending normalization
for lookup leaves the conflict file and index untouched.
Alt+Left and Alt+Right revisit blocks. `O` opens the working document, with the
same confirmation as Files. Use `h/l` and `I` to open the newest verified
origin and highlight the corresponding lines. For an empty side the lookup
requires unique base text and searches up to 64 non-merge file revisions
within a 2 MiB history limit.

Code [conflicts](../src/lazysnake/ui/conflicts.py),
[actions/conflicts](../src/lazysnake/ui/actions/conflicts.py),
[row history](../src/lazysnake/ui/row_history.py) · Tests
[conflict editor](../tests/test_conflict_editor.py), [snapshot undo](../tests/test_snapshot_undo.py)

**Commit files.** Filter paths, fold folders, copy paths and patches or include selected
files in a patch. `o` previews the historical file internally and `O` opens the current document with the Files confirmation. `e` edits the current
tracked file. `D` runs a configured diff tool. `c` checks out the selected regular file to both the index and working tree,
matching the pinned checkout command. `r` restores an eligible clean or absent
path without changing the index and uses the older version for deletions. In a single
commit, `d` reviews removal of selected file changes and replays later commits.
Enter focuses the diff. Press `l` to choose individual lines or whole hunks
of added, modified or deleted regular text files. Space toggles a line,
`h` toggles a hunk and `s` saves. Ctrl+X reviews the custom patch for copy,
reset, application or reversal on clean paths. Applying an addition or
reversing a deletion creates only the selected lines at an absent,
non-ignored destination. Undo checks for later changes before removing
any created files. For a selection from a single non-root commit, the
menu can remove it,
move it into the index or another commit, or split a new commit before
or after its source. Moves build objects with temporary indexes and
compare the reviewed tip before publication. Each intervening tree must
preserve the selected lines and context at their original positions.
A move stops if a later change would shift the patch or make it apply
to another copy of the same block. Deletion uses Git replay.
Clean tracked files and a linear range of up to 100 commits are required.
See [patch moves](../src/lazysnake/git/patch_move.py) and
[custom patch tests](../tests/test_custom_patch.py).

Code [comparison](../src/lazysnake/ui/comparison.py),
[actions/history](../src/lazysnake/ui/actions/history.py) · Tests
[changed files](../tests/test_changed_files.py), [comparison](../tests/test_comparison.py),
[commit selection](../tests/test_commit_selection.py)

### Editing history

**Commits.** The todo editor covers pick, edit, squash, fixup, reword and reorder for
linear history. `f` creates a fixup and `Alt+F` folds a commit into its parent. Reset,
bisect, tag and linked worktree actions use selected commits. Alt+Left and Alt+Right
revisit panel selections. `l` changes graph scope and filters. Use `g` to hide or show lanes and
`o` for date or topological ordering. `y` marks individual picks, `Alt+Y` selects commits unique to this branch, `c`
reviews and `x` clears. `Alt+M` moves a linear suffix to a new branch. The move checks
local remote-tracking refs without fetching. Use `Ctrl+B` to replay onto a local
branch or leave the base blank to stack. `Ctrl+G` toggles between the selected
suffix and all unpublished work. A conflict leaves the source tip in place.
See [move tests](../tests/test_move_base.py). The
inspector copies hashes, metadata and complete patches including binary changes.
`Alt+D` reviews the configured difftool.
`Alt+O` links a commit. In provider links, g requests confirmation before using
GitHub CLI to find PRs associated with the selected SHA. Choose a result and
confirm the browser URL. In a single commit's file list press l and
Alt+O on a line. The lookup uses the selected commit even if HEAD has moved.
Deleted lines link to the left side, additions and context to the right.
The file permalink for a deletion uses the parent. Line selection and PR
lookup can share the same picker. Arbitrary comparisons and merges do not
provide a single-commit PR link. No automatic lookup runs during navigation.
`Alt+C` folds a commit into its parent and keeps the child message. `Alt+B`
marks the base for the next branch rebase. `Alt+E` opens a reviewed editor and
returns the message for approval before rewriting history. `Alt+A` sets or resets
the author or adds a co-author on linear history. See
[replacement tests](../tests/test_replacement.py), [history workflow tests](../tests/test_status_actions.py)
and [commit flow tests](../tests/test_commit_flow.py).

Code [actions/commits](../src/lazysnake/ui/actions/commits.py),
[commit tools](../src/lazysnake/ui/commit_tools.py), [modals](../src/lazysnake/ui/modals.py),
[host links](../src/lazysnake/ui/host_links.py) · Tests [commit tools](../tests/test_commit_tools.py),
[history actions](../tests/test_history_actions.py), [rebase editor](../tests/test_rebase_editor.py),
[patch mode](../tests/test_patch_mode.py), [bisect view](../tests/test_bisect_view.py)

**Commit message.** The commit inspector supports full messages up to 1 MiB. Esc, Enter
or `u` returns. Hover a commit in the inspector to read its message without moving
the original cursor or diff. Reflog and branch histories supply their own lists.
Scroll with `j`/`k` and `H`/`L`.

Code [commit tools](../src/lazysnake/ui/commit_tools.py) · Tests
[commit tools](../tests/test_commit_tools.py)

**Commit summary.** The message editor saves the subject and body together with F2 or
Ctrl+S. Esc cancels. Enter inserts a newline.

Code [modals](../src/lazysnake/ui/modals.py) · Tests [launch](../tests/test_launch.py)

**Reflog.** `Ctrl+E` opens HEAD movements. Search, inspect a patch or log, recover a
branch, check out, create a worktree, bisect or reset. `C` marks a pick, `Ctrl+A`
selects the current branch, `c` reviews picks and `x` clears them. Copy SHA, action or
selected details. `D` opens the configured diff tool. `M` moves a linear suffix of the
current branch, subject to the Commits limits. `Alt+O` opens links for the selected
commit.

Code [history](../src/lazysnake/ui/history.py), [host links](../src/lazysnake/ui/host_links.py) · Tests
[reflog](../tests/test_reflog.py)

**Sub-commits.** Use `h` on a branch or tag. The secondary log supports filtering,
files, patches, message inspection, SHA copy, cherry-pick marks, branching, linked
worktrees, reset, detached checkout and bisect. Alt+Left and Alt+Right revisit rows.
`Alt+M` moves a linear suffix on the current branch. `Ctrl+R` clears picks and
`Ctrl+A` marks the branch. `Alt+O` shows commit links. `Ctrl+T` requests difftool.

Code [branch](../src/lazysnake/ui/branch.py), [actions/branch](../src/lazysnake/ui/actions/branch.py),
[host links](../src/lazysnake/ui/host_links.py) · Tests
[branch workflows](../tests/test_branch_workflows.py), [refs](../tests/test_refs.py)

### Working with refs and repositories

**Local branches.** Switch by row, name or previous branch, create, rename, delete,
rebase, merge, fast-forward, filter, sort, browse history, tag, create a worktree, reset
or bisect. `F` reviews a forced local checkout that discards tracked edits. `v` toggles
an extra ref in the graph. `Alt+U` sets or clears tracking. Within that menu
`r` resets the selection to its upstream and `f` advances it. A divergent
advance needs the old local tip in the upstream reflog. Inactive branches
use a guarded ref update and cannot be checked out in another worktree.
See [upstream tests](../tests/test_upstream.py). `Alt+F` starts or finishes
local Git Flow branches and keeps the source branch. `Alt+M` moves unpublished work with
the limits described under Commits. `Alt+O` searches by branch or opens a numbered
request. Press c for the creation form using the selected upstream.
Source, base and title are editable before opening. As in the pinned branch action,
the provider handles submission. `y` in the
links menu copies the chosen URL. Browser actions support eligible github.com and
gitlab.com remotes. Submission and live status stay with the host.

Code [actions/branch](../src/lazysnake/ui/actions/branch.py), [branch](../src/lazysnake/ui/branch.py),
[actions/remote](../src/lazysnake/ui/actions/remote.py), [actions/flow](../src/lazysnake/ui/actions/flow.py),
[host links](../src/lazysnake/ui/host_links.py) · Tests [git flow](../tests/test_git_flow.py),
[branch workflows](../tests/test_branch_workflows.py), [ref workflows](../tests/test_ref_workflows.py),
[remote](../tests/test_remote.py), [remote manager](../tests/test_remote_manager.py),
[refs](../tests/test_refs.py), [commit tools](../tests/test_commit_tools.py)

**Remote branches.** Track, branch, create worktrees, merge, rebase, filter, sort,
inspect history, bisect, reset, set upstream, compare externally or request deletion
with a lease. `v` toggles a ref in the graph.

Code [actions/branch](../src/lazysnake/ui/actions/branch.py), [branch](../src/lazysnake/ui/branch.py) · Tests
[branch workflows](../tests/test_branch_workflows.py), [ref workflows](../tests/test_ref_workflows.py),
[worktrees and remotes](../tests/test_worktrees_and_remotes.py), [refs](../tests/test_refs.py),
[remote manager](../tests/test_remote_manager.py), [commit tools](../tests/test_commit_tools.py)

**Remotes.** Copy or filter remote names, show their branches, add and remove remotes or
fetch just one. `r` renames a local remote and `e` edits a single fetch URL.
`F` adds a local remote for an
existing fork on a supported host.

Code [remotes](../src/lazysnake/ui/remotes.py), [actions/remote](../src/lazysnake/ui/actions/remote.py) ·
Tests [ref workflows](../tests/test_ref_workflows.py), [remote manager](../tests/test_remote_manager.py)

**Tags.** Copy, check out, create, delete, push, filter, create worktrees, bisect,
reset, open a diff tool and browse commits. `v` adds or removes that tag from the graph.

Code [actions/tags](../src/lazysnake/ui/actions/tags.py),
[actions/commits](../src/lazysnake/ui/actions/commits.py) · Tests
[ref workflows](../tests/test_ref_workflows.py), [tags](../tests/test_tags.py),
[refs](../tests/test_refs.py), [commit tools](../tests/test_commit_tools.py)

**Stash.** Copy a stash ref, apply, pop, drop, branch, create a linked worktree, filter
or inspect the tracked and untracked trees. The branch and worktree routes restore the
index and keep the stash. `N` instead creates a branch with one commit at the
original base, including the stash's untracked and ignored files.
`r` renames a stash using a locked file-backed reflog up to 8 MiB. Reftable
repositories are unsupported for rename. See [rename tests](../tests/test_stash_rename.py).

Code [actions/stash](../src/lazysnake/ui/actions/stash.py), [stash files](../src/lazysnake/ui/stash_files.py)
· Tests [ref workflows](../tests/test_ref_workflows.py), [stash options](../tests/test_stash_options.py),
[batch files](../tests/test_batch_files.py)

**Submodules.** Open, add, remove, filter or change the URL. `d` deinitializes, `D`
stages removal, `i` combines initialization and update of one module, and `u` updates
all recursively. `I` registers just the selected module without fetching. `Ctrl+O`
copies the configured name and `y` copies its path. `b` reviews initialization,
update, recursive initialization and update, or deinitialization across all modules.
Bulk deinitialization refuses dirty checkouts and does not use force. Submodule
configuration and checkouts are outside undo.

Code [actions/worktree](../src/lazysnake/ui/actions/worktree.py), [modals](../src/lazysnake/ui/modals.py) ·
Tests [ref workflows](../tests/test_ref_workflows.py), [submodules](../tests/test_submodules.py)

**Worktrees.** Use `W` to add, switch, remove, filter or open the directory in an
editor. `Ctrl+O` copies the directory name and `y` its full path. Removing an external
worktree is outside session undo.

Code [actions/worktree](../src/lazysnake/ui/actions/worktree.py), [modals](../src/lazysnake/ui/modals.py) ·
Tests [ref workflows](../tests/test_ref_workflows.py),
[worktrees and remotes](../tests/test_worktrees_and_remotes.py)

## Updating the inventory

When a workflow changes, move its upstream line numbers between columns,
update the evidence and rerun the relevant tests. Check both paths for a
mutation. Verify the resulting Git state on success, then change the target
between selection and confirmation and verify that unrelated data survives.
For a new upstream version, rebuild the line ranges before comparing totals.

From the repository root, the check below verifies row accounting without a
network request. It checks for duplicates, gaps and stale totals. It cannot
establish functional equivalence.

```sh
uv run --no-sync python - <<'PY'
import re
from pathlib import Path

def numbers(cell):
    for part in cell.split(","):
        if part.strip() != "—":
            first, _, last = part.strip().partition("-")
            yield from range(int(first), int(last or first) + 1)

totals = [0, 0, 0, 0]
sections = 0
covered = set()
recorded = None
for row in Path("docs/parity.md").read_text(encoding="utf-8").splitlines():
    if row.startswith("| **Total**"):
        assert recorded is None
        recorded = [int(n) for n in row.split("|")[2:-1]]
    elif row.startswith("| ["):
        label, count, *cells = (part.strip() for part in row.split("|")[1:-1])
        first, last = map(int, re.search(r"#L(\d+)-L(\d+)", label).groups())
        groups = [list(numbers(cell)) for cell in cells]
        assert len(groups) == 3 and int(count) == last - first + 1
        assert sorted(n for group in groups for n in group) == list(range(first, last + 1)), label
        assert covered.isdisjoint(range(first, last + 1))
        covered.update(range(first, last + 1))
        sections += 1
        totals[0] += int(count)
        for i, group in enumerate(groups, 1):
            totals[i] += len(group)
assert recorded == totals and sections == 23 and len(covered) == 342
print("Rows, mapped, limited, open", *totals)
PY
```

## Comparing speed

Record both program versions, OS, Python and Git versions, fixture, terminal
size, sample count and units. Keep the source package and zipapp results
separate. [Run the comparisons](../README.md#development) on the same machine
with the same Git executable.

- [Terminal](../scripts/compare_lazygit.py) compares clients on POSIX. The
  default uses separate 500-commit repositories in 125×42 terminals. Each
  client gets six startups and 18 stage/unstage pairs in alternating session
  order. Startup ends when the changed line reaches the terminal. Each Space
  press measures time to index publication and time to the first matching
  staging label in terminal output. The latter can precede a complete redraw.
  File content checks run outside the timer. Use `--commits` and
  `--extra-files` to change the history and tracked file counts.
  Add `--navigation` to compare j/k through the changed text of each new
  preview. Both clients start on the first file in a flat two-file list.
  Use `--navigation --long-diff` to alternate between a one-line change and
  an 81-line insertion. Keep the next and previous samples separate.
  Use `--walk --reps 10` for 11 edited tracked files in a flat list.
  Ten j presses visit ten new files, then ten k presses retrace the path.
  This includes ordinary polling and eviction of older previews.
  Use `--burst --reps 70` to send all 70 keys for each direction in one
  terminal write. Use `--untracked-lines 100000` with and without
  `--untracked-tabs` for a large preview. For the two larger repository
  scenarios pass `--commits 5000 --extra-files 1000` with and without
  `--navigation`. These flags apply to the terminal comparison.
  Use `--immediate --reps 1` to send the first key as soon as the changed
  line arrives. The `ready-*` readings run from launch through the result
  of that key. Subsequent keys use the usual settling interval.
  Use `--dirty-files 80` for one Space among 80 edited tracked files.
  Compare index publication with the arrival of the next file's changed
  line. This second check requires the actual preview content.
- [Headless](../scripts/benchmark_actions.py) measures LazySnake after imports.
  Staging and forced refresh timings include the subsequent Textual paint.
  Use these to investigate UI latency separately from the terminal results.
- [Endurance](../scripts/check_endurance.py) checks repeated edits and actions,
  repository integrity, an unchanged HEAD and absence of a leaked index lock.

These checks leave other workflows, repository sizes, operating systems and
latency under sustained input to be measured separately.

### December 31, 2026 performance and verification

**Full performance parity remains open.** In the standard comparison,
0 of 31 median endpoints matched LazyGit for either build. Both reached
90% of its speed on one endpoint, the next 100,000-line tabbed preview.
The biggest gaps were launch and crossing a list page during a burst.
The pinned inventory still covers 342 workflows in 23 sections, with
342 mapped, zero limited and zero open. This inventory measures workflow
coverage. The terminal measurements below cover a smaller set of actions.

[Revision comparison](#comparing-the-two-revisions-on-the-same-host) ·
[First input](#acting-on-the-first-visible-diff) ·
[Busy worktrees](#time-to-the-next-edit-after-staging) ·
[Portable builds](#a-portable-archive-with-four-bytecode-caches) ·
[Undo safety](#which-edits-undo-can-safely-restore) ·
[Verification](#verification-and-failures) ·
[Roadmap](#performance-roadmap)

#### Standard terminal comparison

- [LazySnake 0.1.0 at 5834e8f](https://github.com/vkeerthivikram/lazysnake/commit/5834e8f47c79ed8317f2acf3c40d20658ab51fb6)
  ran from a clean Git export and a freshly built portable archive.
  Both used CPython 3.14.10 and locked Textual 8.2.8 on Debian 13
  x86-64 with Git 2.56.1. The source command used `python -m lazysnake`
  and the archive used `python -IS dist/lazysnake.pyz`.
- [LazyGit v0.69.0](https://github.com/jesseduffield/lazygit/releases/tag/v0.69.0)
  reported commit `2edbc5edcdf0fe93cdb046454191a621ed71dcbb`.
  The Linux executable's SHA-256 was
  `35348a00bc531511fcdb90648547abb1c71973f0ebdd7521e1e1e9bd53be7790`.
- Each client ran alone in a 125×42 pseudo-terminal with a fresh disposable
  repository, the same Git settings, synthetic edits, keystrokes and
  completion checks. The six rounds alternated LazyGit, source, archive
  with the reverse order. The next comparison rotates all three positions
  plus both earlier builds. The standard fixtures use 500 commits, or
  5,000 commits and 1,002 tracked files for the two big cases.
- Each client made six starts per scenario and 18 observations per action.
  The walk used 60 steps each way and each burst was a single write of
  70 keys, six times per direction. All 162 sessions exited 0 on the first
  attempt. All 1,530 readings were retained. Checks covered the ordering,
  reported medians, repository contents, status and index locks.
- Startup ends at the first changed line in terminal output. Stage and
  unstage end at index publication. Their `-status` rows end at the matching
  label, which can arrive before a full repaint. Navigation ends at the
  changed line in the destination preview. The usual settling period
  precedes each input here.
- Tables give **median / nearest-rank p90 in milliseconds**. With six
  observations p90 is the maximum. Ratios divide LazySnake latency by
  LazyGit latency in the same comparison. Lower is faster. A median at
  or below 1.00× matches LazyGit. A ratio of 1.11× is about 90% speed.
  The standard table uses the command's medians rounded to 0.1 ms.

| Scenario and endpoint | LazyGit | Source | Archive | Source ratio | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| index startup | 213.7 / 275.1 | 1119.9 / 1186.1 | 1297.8 / 1413.5 | 5.24× | 6.07× |
| index stage | 8.9 / 16.5 | 17.5 / 22.9 | 19.0 / 26.3 | 1.97× | 2.13× |
| index unstage | 11.5 / 30.8 | 18.3 / 29.8 | 20.9 / 27.2 | 1.59× | 1.82× |
| index stage-status | 12.6 / 25.6 | 43.2 / 64.6 | 52.4 / 104.7 | 3.43× | 4.16× |
| index unstage-status | 17.1 / 49.2 | 48.7 / 66.8 | 56.7 / 96.0 | 2.85× | 3.32× |
| navigation startup | 205.8 / 344.2 | 1043.4 / 1421.7 | 1365.2 / 1711.8 | 5.07× | 6.63× |
| navigation next | 14.2 / 44.9 | 23.5 / 56.9 | 22.6 / 39.9 | 1.65× | 1.59× |
| navigation previous | 12.0 / 32.0 | 22.3 / 62.5 | 20.3 / 38.1 | 1.86× | 1.69× |
| long startup | 170.1 / 203.6 | 1020.5 / 1098.5 | 1123.3 / 1255.3 | 6.00× | 6.60× |
| long next | 12.7 / 17.8 | 28.4 / 49.8 | 30.6 / 50.5 | 2.24× | 2.41× |
| long previous | 11.5 / 30.9 | 22.2 / 42.2 | 23.3 / 43.3 | 1.93× | 2.03× |
| big startup | 219.9 / 323.9 | 1166.1 / 1292.5 | 1322.2 / 1469.3 | 5.30× | 6.01× |
| big stage | 11.6 / 27.6 | 28.5 / 57.8 | 27.4 / 48.7 | 2.46× | 2.36× |
| big unstage | 11.8 / 31.8 | 28.0 / 45.1 | 25.6 / 38.5 | 2.37× | 2.17× |
| big stage-status | 17.3 / 34.5 | 60.8 / 109.9 | 58.6 / 102.6 | 3.51× | 3.39× |
| big unstage-status | 17.1 / 37.6 | 63.5 / 95.2 | 60.0 / 77.9 | 3.71× | 3.51× |
| big-navigation startup | 230.5 / 263.0 | 1094.9 / 1261.0 | 1224.2 / 1488.7 | 4.75× | 5.31× |
| big-navigation next | 12.7 / 19.2 | 18.7 / 50.4 | 24.1 / 48.3 | 1.47× | 1.90× |
| big-navigation previous | 12.1 / 18.1 | 16.0 / 35.7 | 20.0 / 29.2 | 1.32× | 1.65× |
| walk startup | 184.2 / 241.4 | 1080.6 / 1340.5 | 1138.8 / 1267.5 | 5.87× | 6.18× |
| walk first | 10.5 / 14.5 | 20.8 / 34.7 | 21.9 / 37.1 | 1.98× | 2.09× |
| walk return | 9.7 / 16.0 | 20.9 / 34.4 | 18.9 / 43.0 | 2.15× | 1.95× |
| burst startup | 206.6 / 242.0 | 1195.0 / 1490.8 | 1421.3 / 1923.7 | 5.78× | 6.88× |
| burst forward | 22.5 / 25.6 | 170.2 / 204.5 | 170.2 / 255.3 | 7.56× | 7.56× |
| burst return | 21.8 / 27.2 | 161.3 / 206.1 | 189.1 / 241.6 | 7.40× | 8.67× |
| untracked startup | 186.9 / 247.1 | 918.1 / 1006.8 | 1006.6 / 1114.6 | 4.91× | 5.39× |
| untracked next | 22.9 / 41.5 | 28.7 / 43.2 | 28.9 / 40.6 | 1.25× | 1.26× |
| untracked previous | 10.9 / 19.7 | 22.7 / 31.1 | 21.3 / 25.1 | 2.08× | 1.95× |
| tabbed startup | 174.6 / 203.4 | 892.1 / 1002.5 | 991.5 / 1069.2 | 5.11× | 5.68× |
| tabbed next | 28.4 / 41.7 | 28.7 / 41.2 | 30.3 / 49.4 | 1.01× | 1.07× |
| tabbed previous | 8.9 / 16.2 | 23.0 / 31.4 | 20.4 / 23.7 | 2.58× | 2.29× |

On the tabbed preview, source reached 99.0% and the archive 93.7% of
LazyGit's median speed. The maxima were 53.2 and 60.0 ms against 48.7 ms.
In the small staging fixture the source published the index in 17.5 ms
and the status label arrived in 43.2 ms. The archive label had a median
absolute deviation of 8.7 ms and peaked at 105.0 ms. The source next-file
sample peaked at 118.8 ms despite a 23.5 ms median. The archive's forward
burst had a 42.2 ms median absolute deviation and a 255.3 ms maximum.

The separate headless check started after imports. In a 500-commit,
two-file repository the first frame took 313.5 ms. Across ten observations
the medians were 8.1 ms for an unchanged poll, 58.2 ms for forced refresh,
66.6 ms for stage and 74.7 ms for unstage including the Textual repaint.
Full checkpoint capture and verification took 80.3 and 91.0 ms respectively.
These timings use a different clock and completion rule from the terminal.

#### Comparing the two revisions on the same host

The preceding alternating order leaves source in the middle every time.
For a separate comparison, ten rounds put each of five clients in every
position twice, and every ordered pair of consecutive clients occurred
twice per scenario. The two older builds came from
[`ae5e33a`](https://github.com/vkeerthivikram/lazysnake/commit/ae5e33a94b451468531798299f3bb7c2cabd4eea).
The two newer builds came from `5834e8f`. All five clients ran through
the unchanged older measurement function, with the same Python executable
for the four LazySnake builds, identical lockfiles and the same pinned
LazyGit binary. The launcher verified each import path and Textual version.

All 90 blocks finished on the first attempt. All 450 sessions exited 0,
yielding 4,250 observations. Each client had ten starts per scenario,
30 measurements per action, 100 steps per walk direction and ten bursts
each way. Ratios here use unrounded observations. No samples were removed.

| Scenario and endpoint | LazyGit | Old source | Old archive | New source | New archive |
| --- | ---: | ---: | ---: | ---: | ---: |
| index startup | 199.1 / 245.9 | 989.8 / 1072.9 (4.97×) | 1103.6 / 1344.9 (5.54×) | 913.1 / 970.7 (4.59×) | 1089.9 / 1185.7 (5.47×) |
| index stage | 7.1 / 12.7 | 11.6 / 17.2 (1.63×) | 10.5 / 16.4 (1.48×) | 18.0 / 24.3 (2.52×) | 16.9 / 20.1 (2.37×) |
| index unstage | 8.9 / 13.3 | 12.4 / 16.9 (1.40×) | 12.1 / 17.0 (1.36×) | 19.0 / 24.8 (2.14×) | 17.6 / 24.5 (1.98×) |
| index stage-status | 13.2 / 22.8 | 47.0 / 60.2 (3.56×) | 40.9 / 55.0 (3.10×) | 43.7 / 59.7 (3.31×) | 41.2 / 56.4 (3.12×) |
| index unstage-status | 13.5 / 19.1 | 42.3 / 52.0 (3.13×) | 39.3 / 52.9 (2.91×) | 48.3 / 56.9 (3.58×) | 43.9 / 71.7 (3.25×) |
| navigation startup | 189.0 / 210.2 | 1006.8 / 1055.0 (5.33×) | 1163.1 / 1255.7 (6.16×) | 955.7 / 1243.4 (5.06×) | 1205.5 / 1243.8 (6.38×) |
| navigation next | 12.0 / 19.5 | 26.6 / 57.7 (2.21×) | 25.9 / 45.0 (2.15×) | 20.9 / 32.6 (1.73×) | 22.0 / 33.6 (1.83×) |
| navigation previous | 9.7 / 14.4 | 22.3 / 29.2 (2.30×) | 24.3 / 36.2 (2.50×) | 18.2 / 32.0 (1.87×) | 17.3 / 33.1 (1.79×) |
| burst startup | 199.4 / 248.2 | 1098.9 / 1191.6 (5.51×) | 1288.7 / 1637.5 (6.46×) | 1039.0 / 1113.2 (5.21×) | 1185.8 / 1316.8 (5.95×) |
| burst forward | 22.9 / 37.0 | 135.6 / 153.6 (5.91×) | 143.3 / 150.9 (6.25×) | 126.3 / 161.1 (5.51×) | 158.8 / 274.0 (6.92×) |
| burst return | 19.5 / 30.7 | 143.4 / 179.9 (7.37×) | 147.7 / 177.4 (7.59×) | 135.9 / 167.0 (6.98×) | 154.0 / 188.5 (7.91×) |
| big startup | 202.3 / 239.6 | 1006.5 / 1209.9 (4.98×) | 1145.0 / 1297.5 (5.66×) | 997.8 / 1211.3 (4.93×) | 1152.2 / 1354.6 (5.70×) |
| big stage | 13.9 / 32.6 | 18.6 / 34.6 (1.34×) | 18.4 / 33.5 (1.33×) | 23.7 / 43.0 (1.71×) | 21.9 / 37.8 (1.58×) |
| big unstage | 11.0 / 19.1 | 20.0 / 27.6 (1.81×) | 17.8 / 26.4 (1.62×) | 23.1 / 45.5 (2.10×) | 22.1 / 26.4 (2.00×) |
| big stage-status | 19.1 / 38.4 | 58.7 / 83.7 (3.07×) | 56.8 / 82.4 (2.96×) | 58.3 / 81.3 (3.05×) | 56.6 / 76.3 (2.96×) |
| big unstage-status | 16.0 / 24.3 | 57.2 / 82.4 (3.57×) | 57.2 / 67.8 (3.57×) | 56.4 / 83.4 (3.52×) | 54.2 / 70.8 (3.39×) |
| big-navigation startup | 204.9 / 225.9 | 986.5 / 1070.0 (4.82×) | 1284.5 / 1385.2 (6.27×) | 986.5 / 1164.7 (4.82×) | 1177.6 / 1325.4 (5.75×) |
| big-navigation next | 13.4 / 20.1 | 28.1 / 52.7 (2.09×) | 25.5 / 55.7 (1.90×) | 20.3 / 40.7 (1.51×) | 17.9 / 49.8 (1.33×) |
| big-navigation previous | 11.4 / 18.8 | 20.2 / 42.6 (1.77×) | 23.2 / 39.6 (2.04×) | 15.7 / 29.2 (1.38×) | 17.3 / 30.1 (1.52×) |
| long startup | 192.7 / 233.7 | 954.1 / 1046.3 (4.95×) | 1094.6 / 1364.9 (5.68×) | 918.3 / 1079.5 (4.77×) | 1061.6 / 1314.8 (5.51×) |
| long next | 14.0 / 24.9 | 28.0 / 40.0 (2.00×) | 25.9 / 41.8 (1.85×) | 27.5 / 44.2 (1.96×) | 26.6 / 43.0 (1.90×) |
| long previous | 10.0 / 17.3 | 21.6 / 36.6 (2.15×) | 20.6 / 40.5 (2.05×) | 22.1 / 31.9 (2.20×) | 22.8 / 38.1 (2.27×) |
| walk startup | 203.3 / 253.3 | 1063.3 / 1165.5 (5.23×) | 1112.8 / 1220.4 (5.47×) | 972.2 / 1227.3 (4.78×) | 1183.1 / 1240.4 (5.82×) |
| walk first | 10.9 / 19.9 | 31.8 / 51.3 (2.92×) | 27.0 / 52.0 (2.47×) | 23.3 / 39.7 (2.14×) | 23.4 / 40.7 (2.15×) |
| walk return | 10.9 / 20.7 | 25.6 / 46.3 (2.35×) | 25.6 / 45.9 (2.35×) | 21.8 / 34.2 (2.00×) | 21.2 / 35.3 (1.94×) |
| untracked startup | 203.2 / 229.1 | 838.5 / 993.9 (4.13×) | 1076.3 / 1158.7 (5.30×) | 939.6 / 1110.5 (4.62×) | 1055.9 / 1106.1 (5.20×) |
| untracked next | 21.2 / 29.7 | 33.3 / 50.7 (1.57×) | 26.5 / 35.4 (1.25×) | 28.4 / 38.9 (1.34×) | 28.2 / 43.4 (1.33×) |
| untracked previous | 9.5 / 17.3 | 22.4 / 41.0 (2.36×) | 22.4 / 30.1 (2.36×) | 22.9 / 28.5 (2.42×) | 19.9 / 27.2 (2.11×) |
| tabbed startup | 186.4 / 207.1 | 876.3 / 1011.0 (4.70×) | 1122.4 / 1137.2 (6.02×) | 878.0 / 1031.8 (4.71×) | 1020.2 / 1129.0 (5.47×) |
| tabbed next | 30.6 / 44.7 | 34.0 / 51.9 (1.11×) | 36.3 / 47.2 (1.19×) | 32.9 / 50.3 (1.08×) | 38.1 / 49.6 (1.25×) |
| tabbed previous | 10.3 / 20.7 | 21.6 / 38.0 (2.10×) | 23.6 / 46.1 (2.29×) | 23.1 / 30.0 (2.25×) | 23.0 / 29.4 (2.23×) |

Relative to the older revision, **20 of 31 source medians and 16 of 31
archive medians improved**. The p90 improved on 15 and 17 endpoints
respectively. Neither build matched LazyGit on any median. Only the
source reached 90% speed on the tabbed preview in this comparison.
Differences across run orders are a reason to keep both experiments.

For the following paired counts each round contributes one median per
client and action. This gives each fresh process equal weight. The counts
describe these samples and do not establish statistical significance.

- First visits on the walk improved in 8 of 10 pairs for each build.
  The paired median savings were 5.4 ms from source and 4.5 ms from the
  archive. In the bigger repository the next preview improved in 9 of 10
  source pairs and 8 of 10 archive pairs.
- Index publication for stage was slower in 10 of 10 source pairs and
  9 of 10 archive pairs in the small repository. Median paired costs were
  7.7 and 5.4 ms. This includes the new HEAD identity check. The stage
  label followed a different pattern, with source medians going from
  47.0 to 43.7 ms and the archive from 40.9 to 41.2 ms.
- The forward burst improved in 7 of 10 source pairs but only 3 of 10
  archive pairs. The new archive had a 29.4 ms median absolute deviation
  and a 332.8 ms maximum on that action. The return improved in 6 of 10
  source pairs and 3 of 10 archive pairs. The ordinary untracked preview
  improved in only 1 of 10 archive pairs.
- The old source had an unusually slow 1,871.7 ms small-repository startup.
  Even with that observation retained, comparing median startup within
  rounds gave a 70.1 ms source saving, with 8 of 10 pairs faster.

#### Acting on the first visible diff

The first key went straight to the terminal when the first changed line
appeared. The `ready-*` rows measure from process launch through the
indicated first result. Other action rows start with that keypress.
Unstage and the reverse direction use the normal settling interval.
Each case used six starts per client with alternating order.

All 72 sessions exited 0. All 396 readings and the time from launch
through the first result were checked. On the small repository the
source took about 1.44 seconds from launch through the stage label,
the archive 1.53 seconds and LazyGit 0.26 seconds. A visible first
line does not mean every initial task has finished. The table uses
the reported samples at 0.1 ms precision to compute medians and ratios.

| Scenario and endpoint | LazyGit | Source | Archive | Source ratio | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| index startup | 199.7 / 247.8 | 1267.8 / 1491.8 | 1382.5 / 1535.2 | 6.35× | 6.92× |
| index stage | 30.3 / 45.2 | 121.8 / 161.2 | 78.5 / 118.4 | 4.02× | 2.59× |
| index unstage | 9.6 / 20.7 | 24.2 / 65.0 | 22.0 / 56.4 | 2.52× | 2.29× |
| index stage-status | 47.6 / 85.5 | 158.4 / 205.8 | 129.8 / 174.1 | 3.33× | 2.73× |
| index unstage-status | 12.9 / 36.4 | 67.9 / 159.1 | 57.3 / 99.3 | 5.27× | 4.44× |
| index ready-index | 231.5 / 276.4 | 1393.8 / 1576.1 | 1479.1 / 1626.2 | 6.02× | 6.39× |
| index ready-status | 261.9 / 306.2 | 1440.7 / 1613.3 | 1532.5 / 1677.1 | 5.50× | 5.85× |
| navigation startup | 181.9 / 237.5 | 1151.7 / 1362.3 | 1344.0 / 1495.6 | 6.33× | 7.39× |
| navigation next | 27.9 / 40.2 | 91.0 / 115.9 | 102.2 / 186.8 | 3.27× | 3.67× |
| navigation previous | 13.1 / 14.6 | 18.1 / 21.5 | 16.2 / 18.5 | 1.38× | 1.24× |
| navigation ready-next | 204.7 / 277.7 | 1254.2 / 1455.2 | 1435.2 / 1610.9 | 6.13× | 7.01× |
| burst startup | 203.7 / 237.1 | 1200.0 / 1469.7 | 1521.0 / 1994.1 | 5.89× | 7.47× |
| burst forward | 71.7 / 77.7 | 214.6 / 280.7 | 219.4 / 243.3 | 2.99× | 3.06× |
| burst return | 19.4 / 25.0 | 184.1 / 223.3 | 196.9 / 260.0 | 9.46× | 10.12× |
| burst ready-forward | 274.4 / 310.6 | 1407.0 / 1711.3 | 1741.0 / 2214.4 | 5.13× | 6.34× |
| big startup | 253.1 / 396.1 | 1240.0 / 1558.4 | 1254.8 / 1676.2 | 4.90× | 4.96× |
| big stage | 44.9 / 77.2 | 197.6 / 219.2 | 170.3 / 313.9 | 4.40× | 3.79× |
| big unstage | 24.3 / 56.4 | 34.2 / 41.2 | 28.7 / 30.9 | 1.41× | 1.18× |
| big stage-status | 66.0 / 91.9 | 251.2 / 309.2 | 219.6 / 385.6 | 3.81× | 3.33× |
| big unstage-status | 28.6 / 63.2 | 68.4 / 89.1 | 65.3 / 96.1 | 2.39× | 2.28× |
| big ready-index | 300.4 / 443.0 | 1451.9 / 1771.5 | 1413.3 / 1866.5 | 4.83× | 4.70× |
| big ready-status | 330.8 / 454.7 | 1524.7 / 1848.3 | 1467.0 / 1938.2 | 4.61× | 4.43× |

#### Time to the next edit after staging

A separate experiment compared Files row reuse against the preceding
implementation at `13c88da` before the later mouse and fallback changes.
For each count of changed files it used all six orders of the three clients
in disposable 500-commit repositories. Each of the 54 sessions staged
one file and verified its index bytes, every remaining unstaged path and
its contents, the lock and the exit code. The next endpoint required the
next file's changed line. It improved in 17 of 18 pairs. Startup was
slower in 14 of those 18 pairs. The last two columns compare the new
source with the old source within each round. Negative values mean less
elapsed time.

| Dirty files and endpoint | LazyGit | Before | After | Median paired change | Faster pairs |
| --- | ---: | ---: | ---: | ---: | ---: |
| 25 startup | 192.1 / 283.6 | 962.0 / 1044.6 (5.01×) | 1050.6 / 1184.6 (5.47×) | +74.5 | 2/6 |
| 25 stage | 10.1 / 13.3 | 24.1 / 83.4 (2.39×) | 22.9 / 30.6 (2.27×) | -1.2 | 3/6 |
| 25 next | 19.0 / 30.0 | 135.5 / 219.2 (7.14×) | 100.6 / 118.2 (5.31×) | -29.1 | 6/6 |
| 80 startup | 218.5 / 304.7 | 1028.6 / 1077.1 (4.71×) | 1050.0 / 1308.0 (4.80×) | +31.7 | 1/6 |
| 80 stage | 10.3 / 116.0 | 18.7 / 34.2 (1.82×) | 15.9 / 111.3 (1.55×) | -2.6 | 4/6 |
| 80 next | 37.3 / 135.8 | 194.7 / 293.5 (5.23×) | 99.2 / 223.5 (2.66×) | -103.5 | 5/6 |
| 250 startup | 229.2 / 253.0 | 1027.7 / 1069.8 (4.48×) | 1058.1 / 1238.9 (4.62×) | +19.8 | 1/6 |
| 250 stage | 12.9 / 16.1 | 18.3 / 26.5 (1.42×) | 19.0 / 22.8 (1.48×) | +0.0 | 3/6 |
| 250 next | 24.8 / 36.0 | 172.7 / 188.1 (6.98×) | 101.3 / 142.7 (4.09×) | -71.4 | 6/6 |

The checked-in `--dirty-files` comparison below uses the final runtime
code, including the later guards. Each size had six rounds in alternating
order. All 54 sessions exited 0. For example, among 80 edited files the
source changed the index in 33.8 ms, but took 129.9 ms to show the next
edit. The corresponding LazyGit medians were 13.2 and 30.3 ms. This
preview check is stricter than watching for the staging label.

| Edits and endpoint | LazyGit | Source | Archive | Source ratio | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| 25 startup | 222.3 / 250.8 | 1190.3 / 1662.5 | 1361.6 / 1644.8 | 5.35× | 6.13× |
| 25 stage | 15.3 / 28.4 | 28.4 / 53.5 | 21.1 / 61.2 | 1.86× | 1.38× |
| 25 stage-preview | 33.6 / 42.3 | 130.0 / 167.6 | 102.5 / 172.9 | 3.87× | 3.05× |
| 80 startup | 204.6 / 237.6 | 1229.9 / 1440.7 | 1410.2 / 1678.0 | 6.01× | 6.89× |
| 80 stage | 13.2 / 63.3 | 33.8 / 103.7 | 29.6 / 84.5 | 2.56× | 2.24× |
| 80 stage-preview | 30.3 / 102.5 | 129.9 / 219.8 | 130.1 / 211.3 | 4.29× | 4.29× |
| 250 startup | 254.1 / 313.9 | 1168.6 / 1295.6 | 1395.0 / 1517.1 | 4.60× | 5.49× |
| 250 stage | 16.7 / 30.3 | 23.2 / 49.2 | 28.2 / 42.9 | 1.39× | 1.69× |
| 250 stage-preview | 31.8 / 56.6 | 110.2 / 152.2 | 146.5 / 186.6 | 3.47× | 4.61× |

#### A portable archive with four bytecode caches

The optional `--all-pythons` build needs all four CPython versions
installed locally. Its bootstrap selects the interpreter's matching
cache. The default build still works on other supported interpreters
through the source fallback. This comparison uses navigation in the
two-file, 500-commit repository. On each Python version the four clients
each occupied every launch position twice in eight rounds. The matching
build uses that minor's bytecode. The 3.14 build falls back to source on
the three older interpreters. On 3.14 the two single-version labels
refer to the same archive, a useful indication of run-to-run variation.
Each cell gives the median and p90 in milliseconds. With eight starts
the p90 is also the maximum.

The archive with four caches occupied 23,173,924 bytes compared with
10,552,372 bytes for the single 3.14 build in this comparison. The check
verified 449 bytecode hashes and the CLI entry for each interpreter.
All 128 terminal sessions exited 0. On 3.11–3.13 the median startup
fell from 3.45–3.55 seconds with the ordinary archive to 1.32–1.49
seconds with all four caches. A build for just the target interpreter
was faster still at 1.02–1.21 seconds. The extra caches are useful when
distributing one archive for multiple Python versions.

| CPython and endpoint | LazyGit | Matching build | 3.14 build | All four caches |
| --- | ---: | ---: | ---: | ---: |
| 3.11 startup | 193.8 / 297.3 | 1182.1 / 1595.1 (6.10×) | 3448.7 / 3893.2 (17.79×) | 1396.4 / 2406.8 (7.20×) |
| 3.11 next | 14.5 / 31.4 | 49.7 / 64.6 (3.43×) | 67.3 / 87.2 (4.63×) | 45.5 / 57.4 (3.13×) |
| 3.11 previous | 9.6 / 13.8 | 28.6 / 56.6 (2.98×) | 33.1 / 44.4 (3.45×) | 30.1 / 35.4 (3.13×) |
| 3.12 startup | 197.6 / 237.6 | 1210.4 / 1349.9 (6.12×) | 3552.1 / 5589.7 (17.97×) | 1486.2 / 2322.2 (7.52×) |
| 3.12 next | 12.9 / 40.6 | 35.5 / 50.9 (2.74×) | 56.7 / 85.4 (4.38×) | 47.7 / 211.6 (3.68×) |
| 3.12 previous | 11.1 / 27.6 | 15.5 / 25.6 (1.40×) | 18.8 / 36.1 (1.69×) | 23.8 / 28.4 (2.15×) |
| 3.13 startup | 177.1 / 213.5 | 1021.2 / 1419.5 (5.77×) | 3479.9 / 4846.0 (19.65×) | 1319.2 / 1524.7 (7.45×) |
| 3.13 next | 12.6 / 18.4 | 31.4 / 62.0 (2.48×) | 44.7 / 149.3 (3.54×) | 25.5 / 40.8 (2.02×) |
| 3.13 previous | 7.5 / 45.5 | 15.5 / 45.6 (2.08×) | 15.6 / 21.2 (2.09×) | 15.7 / 44.1 (2.11×) |
| 3.14 startup | 172.6 / 189.8 | 1208.5 / 1436.8 (7.00×) | 1190.6 / 1356.4 (6.90×) | 1217.9 / 1306.0 (7.06×) |
| 3.14 next | 12.0 / 16.2 | 45.7 / 81.9 (3.82×) | 30.2 / 51.8 (2.52×) | 36.9 / 93.2 (3.09×) |
| 3.14 previous | 10.6 / 18.8 | 15.9 / 21.4 (1.50×) | 14.8 / 61.3 (1.40×) | 13.5 / 18.0 (1.27×) |

#### The page boundary and interpreter versions

The 62 and 63 key bursts used the same 71 edited files as the 70-key
run. Only the input length and the expected marker changed. Each table
keeps startup separate. The first pairs each Python version with the
ordinary 3.14 archive, which loads source on older Python versions. The
second compares this fallback with an archive built for the interpreter
under test. All cases used the same pinned LazyGit executable and six
starts per client.

| Scenario and endpoint | LazyGit | Source | 3.14 archive | Source ratio | 3.14 archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| burst62 startup | 252.2 / 257.1 | 1192.7 / 1572.7 | 1268.4 / 1579.3 | 4.73× | 5.03× |
| burst62 forward | 28.3 / 38.0 | 118.8 / 255.7 | 103.8 / 135.8 | 4.20× | 3.67× |
| burst62 return | 27.7 / 43.0 | 112.1 / 216.3 | 112.6 / 191.8 | 4.05× | 4.06× |
| burst63 startup | 203.7 / 237.8 | 1114.4 / 1242.2 | 1286.5 / 1381.9 | 5.47× | 6.32× |
| burst63 forward | 21.9 / 25.0 | 111.7 / 148.5 | 118.8 / 126.9 | 5.10× | 5.42× |
| burst63 return | 25.4 / 31.3 | 165.0 / 310.3 | 155.4 / 179.2 | 6.50× | 6.12× |
| 3.11-index startup | 204.9 / 250.3 | 1145.2 / 1412.5 | 3269.3 / 3880.7 | 5.59× | 15.96× |
| 3.11-index stage | 7.5 / 11.9 | 20.3 / 31.9 | 21.1 / 29.5 | 2.71× | 2.81× |
| 3.11-index unstage | 9.0 / 18.0 | 23.1 / 38.7 | 22.0 / 28.5 | 2.57× | 2.44× |
| 3.11-index stage-status | 11.5 / 18.1 | 57.5 / 70.7 | 71.0 / 91.7 | 5.00× | 6.17× |
| 3.11-index unstage-status | 13.7 / 34.4 | 58.5 / 77.1 | 58.9 / 71.4 | 4.27× | 4.30× |
| 3.11-navigation startup | 192.8 / 323.8 | 1147.9 / 1278.2 | 3219.4 / 3696.6 | 5.95× | 16.70× |
| 3.11-navigation next | 13.0 / 18.1 | 29.7 / 41.6 | 34.4 / 74.1 | 2.28× | 2.65× |
| 3.11-navigation previous | 12.2 / 34.9 | 28.9 / 38.1 | 30.6 / 120.2 | 2.37× | 2.51× |
| 3.12-index startup | 221.8 / 269.8 | 1022.6 / 1242.5 | 3308.5 / 3711.5 | 4.61× | 14.92× |
| 3.12-index stage | 8.4 / 13.1 | 20.4 / 52.9 | 18.9 / 24.2 | 2.43× | 2.25× |
| 3.12-index unstage | 10.6 / 21.7 | 18.3 / 21.8 | 20.2 / 48.3 | 1.73× | 1.91× |
| 3.12-index stage-status | 13.8 / 20.8 | 50.3 / 103.2 | 53.5 / 75.1 | 3.64× | 3.88× |
| 3.12-index unstage-status | 18.3 / 38.7 | 47.6 / 56.5 | 51.5 / 88.7 | 2.60× | 2.81× |
| 3.12-navigation startup | 183.7 / 226.5 | 993.3 / 1088.0 | 3031.8 / 3497.8 | 5.41× | 16.50× |
| 3.12-navigation next | 14.8 / 24.2 | 18.3 / 42.3 | 19.2 / 42.8 | 1.24× | 1.30× |
| 3.12-navigation previous | 10.1 / 16.7 | 19.4 / 36.9 | 17.7 / 24.4 | 1.92× | 1.75× |
| 3.13-index startup | 172.5 / 282.5 | 1012.3 / 1236.7 | 3308.6 / 4553.0 | 5.87× | 19.18× |
| 3.13-index stage | 8.0 / 26.4 | 18.2 / 23.0 | 18.3 / 25.3 | 2.27× | 2.29× |
| 3.13-index unstage | 9.5 / 16.4 | 16.7 / 25.3 | 17.5 / 32.9 | 1.76× | 1.84× |
| 3.13-index stage-status | 13.5 / 36.9 | 47.6 / 71.1 | 51.6 / 81.1 | 3.53× | 3.82× |
| 3.13-index unstage-status | 16.4 / 27.4 | 42.9 / 63.1 | 47.3 / 73.3 | 2.62× | 2.88× |
| 3.13-navigation startup | 172.4 / 191.2 | 936.4 / 1077.3 | 3171.2 / 3689.6 | 5.43× | 18.39× |
| 3.13-navigation next | 11.6 / 17.6 | 16.3 / 36.9 | 16.9 / 57.5 | 1.41× | 1.46× |
| 3.13-navigation previous | 10.0 / 22.7 | 16.0 / 20.2 | 18.1 / 29.0 | 1.60× | 1.81× |

| Scenario and endpoint | LazyGit | 3.14 archive | Matched archive | 3.14 archive ratio | Matched archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| 3.11-archives startup | 175.6 / 191.7 | 2763.8 / 2853.4 | 1065.5 / 1280.9 | 15.74× | 6.07× |
| 3.11-archives next | 12.1 / 22.4 | 49.9 / 57.0 | 42.1 / 81.4 | 4.12× | 3.48× |
| 3.11-archives previous | 10.2 / 15.3 | 30.0 / 33.0 | 27.3 / 35.2 | 2.94× | 2.68× |
| 3.12-archives startup | 184.5 / 209.0 | 3071.1 / 4242.4 | 1073.3 / 1458.2 | 16.65× | 5.82× |
| 3.12-archives next | 13.5 / 22.2 | 50.5 / 56.6 | 24.4 / 132.8 | 3.74× | 1.81× |
| 3.12-archives previous | 13.2 / 20.0 | 15.8 / 17.9 | 17.4 / 31.6 | 1.20× | 1.32× |
| 3.13-archives startup | 181.6 / 290.5 | 3349.4 / 3466.1 | 1059.3 / 1129.5 | 18.44× | 5.83× |
| 3.13-archives next | 12.6 / 14.1 | 35.5 / 84.6 | 38.3 / 57.1 | 2.82× | 3.04× |
| 3.13-archives previous | 12.0 / 41.6 | 15.8 / 17.0 | 15.5 / 18.2 | 1.32× | 1.29× |

One 63-key block stopped after five successful launches when the
sixth launch, LazyGit in round two, did not emit the expected forward
marker within eight seconds. That run remains incomplete. The table
uses a fresh complete 18-session repeat with the same input, target,
client order and timeout. The 62-key block and interpreter comparisons
passed on the first attempt. The two tables cover 198 complete sessions
and 1,350 readings. The initial incomplete block is excluded as a whole.

The source return rose from 112.1 to 165.0 ms across the page boundary
and the archive return from 112.6 to 155.4 ms. Forward time did not
show the same pattern on both builds. A separate headless 500-commit
fixture with 1,002 tracked files took 374.3 ms to start after imports.
Over ten observations each, median poll, refresh, stage and unstage
took 12.1, 70.0, 83.0 and 81.2 ms. A full capture took 142.5 ms.
A fresh capture plus verification took 147.5 ms.

#### What changed and why

- `5bf649f` repaints changed diff rows and titles while keeping the scrollbar,
  cursor and focus state current. A wake-up after a render batch requests
  one cell instead of invalidating the whole pane. In a diagnostic trace,
  updating a title emitted 206 characters, down from 6,881. Character
  count describes output volume. It does not measure a complete paint.
- `cb5b769` rejects staging against a different branch or commit, even when
  a ref-only update leaves the index byte-for-byte unchanged. The check runs
  after writing the private copy and before publication, with a final index
  check and no intervening await through undo recording. The fallback also
  checks HEAD. Four stale-state tests failed on the baseline. On a small
  repository the added check raised median stage / unstage from 10.8 / 13.0
  to 16.3 / 17.0 ms in an alternating comparison. This cost remains in
  every subsequent measurement.
- `ffcf9f5` asks Git for both the object ID and full symbolic name for a
  named branch. Unborn and detached states still use porcelain. With
  15,002 tracked files the isolated check fell from 20.3 to 5.5 ms. In
  eight paired sessions, stage fell from 123.7 to 106.2 ms and its label
  from 216.9 to 188.4 ms. Unstage rose from 124.1 to 138.5 ms and its
  label from 224.7 to 235.0 ms. Four of eight unstage pairs improved.
- `02b2735` gets the stylesheet through the existing package loader. Lookup
  in the archive dropped from 10.8–12.5 to 0.10–0.15 ms across Python
  versions. In 24 terminal launches the overall median was essentially
  unchanged at 1,001 vs 1,004 ms.
- `13c88da` counts untracked lines in 64 KiB reads, retaining bounded
  prefixes of display rows. Text decoding still handles universal newlines,
  replacement characters and split UTF-8 sequences. On each Python version
  432 synthetic files matched both the old reader and an independent line
  oracle. On 3.14 a two-million-character line went from 1.38 to 0.57 ms.
  Across 40 ordinary 100,000-line previews per variant, the next file took
  30.0 vs 27.6 ms and returning took 23.4 vs 21.6 ms. The slowest next
  preview rose from 70.8 to 156.4 ms.
- `99495ce` keeps mounted file rows only when the entry and side match
  and the retained rows have the same order. The cursor and action target
  change synchronously. Removed rows cannot take the place of a new target
  during asynchronous removal. The comparison above measures the next
  file after staging in a busy working tree.

#### Experiments left out

- Starting status earlier let it finish before mounting. Layout and preview
  scheduling absorbed most of the time saved. In 108 ordinary launches
  and 12 instrumented launches, three of four fixture medians regressed.
  Waiting briefly for the first preview also gave mixed immediate-action
  results. The normal input path and startup behavior remain intact.
- A flatter layout matched text, geometry and focus across 50 states at
  five terminal sizes. Combining it with a narrower cursor repaint took
  the 70-key burst from 128.6 to 113.1 ms forward and from 122.8 to
  140.4 ms back, including a 341.4 ms return. Binding caching and delayed
  previews also had inconsistent effects around the page boundary.
- Removing a path guard failed two of four safety checks. The guard stays.
  Disabling Git index preloading for single literal paths helped only four
  of eight large-repository stage pairs and two of eight unstage pairs.
  Git retains control of index preloading.
- Raising the wait for a quick Git result from 6 to 12 ms improved the
  initial 70-key burst sample. A second 112-session comparison found
  that the forward trip took 23.1 ms longer and the return took 7.1 ms
  less by median paired difference. The stage and unstage labels each
  slowed in six of eight small-repository pairs. The wait remains 6 ms.

#### Which edits undo can safely restore

The ordinary Files path applies Git's changes to a private index. Before
publishing, it checks that the reviewed HEAD still names the same branch
and commit, then checks the index again. A tag named `HEAD` can make Git
omit the full symbolic name. In that case the check uses porcelain.
A rejected selection preserves redo.

Some indexes, including those selected by `GIT_INDEX_FILE`, require a
full checkpoint and a real Git write. In four reproductions at `ec4b8bd`,
another process staged an already edited file or changed its
assume-unchanged flag during a stage or unstage. Undo discarded the
other process's change. Worktree bytes alone could not detect it.

At `e39d042`, fallback staging compares the logical index records outside
the selected paths across both captures. It reuses Git's NUL-delimited
listing, including flags and conflict stages. An unrelated change blocks
undo. A truncated listing above 32 MiB blocks the action before it starts
or blocks undo if the write has already happened. The full checkpoint
also checks the worktree and refs. Regression tests cover normal undo and
redo, rename pairs, marked files, hunks, stage all, unstage all and
truncation on either capture.

These checks do not lock out other Git clients. A concurrent writer to
the **same selected path** during fallback staging can still be hard to
distinguish from the approved action. Changes after the checkpoint are
checked separately before undo or redo. Avoid simultaneous writers during
a mutation. A future design should capture the intended result separately
and compare it with the actual write before enabling undo.

The Files panel also rejects queued clicks on detached rows and clicks
from before a row was reassigned. Both cases reproduced before `ec4b8bd`.

#### Verification and failures

[The hosted matrix at 5834e8f](https://github.com/vkeerthivikram/lazysnake/actions/runs/53028160957)
passed all eight jobs. Each Linux job on CPython 3.11–3.14 passed 892
tests. On 3.14, macOS passed 890 with two skips and Windows passed 886
with six skips. Lint and build passed. Cross-platform CI checks correctness.
The timings above were collected only on Linux.

- The earlier `e39d042` matrix exposed a test double that rejected the
  new index scope before simulating an editor save. It failed on all six
  hosted test jobs and in four local Linux runs, each with 891 other
  tests passing. `7dbfda1` forwards the scope and checks its path.
- At `7dbfda1`, Windows read a staged hunk while Git was finishing
  `apply --index`. A separate Linux reproduction saw the new file with
  the old index in 8 of 20 reverse applies. Both were correct after Git
  exited in all 20. `5834e8f` waits for the discard action to finish and
  checks both final contents. Neither test fix changes the shipped code.
- An earlier macOS failure involved waiting on a superseded poll while
  applying a historical patch. The test now waits for the submitted action
  itself. A separate intermediate macOS job was cancelled before it ran.
- The non-editable 3.11 wheel passed 892 tests in 1,667.60 seconds and
  the non-editable 3.14 source distribution passed 892 in 1,500.03 seconds.
  Both resolved to the installed package before and after the suite.
  Test groups ran with a Linux child subreaper to collect orphaned
  processes. Ten further 3.11 wheel runs used isolated Python without
  that wrapper. Each delayed-pipe shutdown finished under an 18-second
  timeout, reported a cancelled worker, zero workers left and the child
  gone, and exited 0 without pending tasks or warnings.
- In the local source matrix at `5834e8f`, 3.12 and 3.13 each passed
  892 tests. Both 3.11 and 3.14 passed 891 and failed one. The push
  test for a branch and tag sharing a name waited on every worker,
  including an unrelated poll superseded by the push. Two of five
  isolated 3.14 repetitions reproduced the cancelled poll.
  `db8cd2c` waits for the submitted push and checks its result on both
  success and stale review. Both cases passed on all four minors, all
  five 3.14 repeats passed, and the 17-test remote suite passed.
  [All eight hosted jobs at db8cd2c](https://github.com/vkeerthivikram/lazysnake/actions/runs/53044018466)
  passed with the same counts as `5834e8f`. The two revisions differ
  only in that test file. Push tests used disposable local bare remotes.
- Ruff lint and format, strict mypy and packaging passed. All 89 Python
  sources matched the checkout in the wheel, sdist and portable archive.
  Both the common 3.14 archive and locally built matching archives passed
  launch, editor, stage and undo checks across all four interpreters.
- All twelve endurance runs completed 65 cycles each, for 780 cycles.
  Eleven used real terminals, covering the two archive configurations
  on four Python versions, 3.14 source and the 3.11 wheel and 3.14 sdist
  executables. The remaining run used the 3.14 headless Pilot. Each
  finished with unchanged HEAD, no index lock and a clean `git fsck`.
- Separate terminal checks covered later CRLF edits, independent index
  changes and hidden files in 16 source and archive runs. In the first
  concurrent run, two other 3.11 archive checks timed out waiting for
  the **initial** file or commit text. Both processes were still running
  at nine seconds. The combined command therefore exited 1. Running
  the historical patch and reflog checks serially with the same scripts
  and deadlines passed all 56 sessions across the four Python versions.
  This confirms the serial cases. The loaded startup timeouts remain
  a limitation.
- Three more runs on each of 3.11 and 3.14 passed all 146 tests per run.
  These covered subprocess cancellation, full and index undo, the poll
  storm, a timeout after the parent shell exits, untracked scan
  cancellation, hidden edits and stale conflict review.

#### Performance roadmap

1. **Launch and first input.** Profile import time, stylesheet parsing,
   the first layout and the first actionable diff together. Earlier
   status completion alone left the preview waiting for layout. Keep
   the immediate Space and navigation checks, along with startup error
   handling and an ordinary cold process for each client.
2. **Long navigation bursts.** Measure page removal, mounting and layout
   against the 62, 63 and 70 key cases in both directions. Reduce row
   construction and invalidation before changing event dispatch. Verify
   the exact cursor, preview, selection, mouse target and subsequent
   action after each burst and resize.
3. **Safe index updates and feedback.** The extra check for a changed
   branch or commit costs a Git round trip. Investigate how to share
   verified information without widening the window between review
   and publication. Keep the final index check, stale HEAD rejection,
   full fallback verification and undo protections. Measure publication,
   label, next-file preview and complete repaint independently.
4. **Portable builds and tail latency.** Compare archive lookup and
   first layout on each Python version, including mixed interpreter
   deployments. Repeat on macOS and Windows with equivalent terminal
   checks before generalizing the Linux results. Track p90, maxima,
   no-op polls, cancellations and failed sessions along with medians.

### December 29, 2026 performance and verification

**Full speed parity remains open.** In the standard nine scenarios, neither
deliverable matched LazyGit on any of the 31 median endpoints. Only the
100,000-line tabbed preview reached 90% of LazyGit's speed on both builds.
Even there, the higher latencies at the 90th percentile matter. The
inventory still has 342 mapped rows in 23 sections, zero limited and zero
open. Mapping a workflow says nothing about its speed.

#### Standard paired terminal results

- [LazySnake 0.1.0 at 6fc62c1](https://github.com/vkeerthivikram/lazysnake/commit/6fc62c1eaf1450d9bca16b59c4351947c5e9f3ac)
  used a clean export, locked dependencies and a portable archive launched
  with `python -IS`. The Linux x86-64 host ran Debian 13, Python 3.14.10,
  Textual 8.2.8 and Git 2.56.1.
- [LazyGit v0.69.0](https://github.com/jesseduffield/lazygit/releases/tag/v0.69.0)
  reported commit `2edbc5edcdf0fe93cdb046454191a621ed71dcbb`. Its Linux
  x86-64 release tarball matched SHA-256
  `d4455e225c3bf0647175fec5469ba0bd0e356f165d6606c0ea7691d7d1f08108`.
- Used the [terminal script](../scripts/compare_lazygit.py) and flags above,
  with separate disposable repositories and identical Git configuration,
  terminal size (125×42), inputs and completion checks. Clients ran one at
  a time. Order was LazyGit, source, archive on odd sessions and reversed
  on even sessions. The separate comparison below rotates all positions.
- Every scenario included six starts per client, 18 samples per action
  except for 60 steps each way on the walk and six whole bursts per
  direction. All 162 sessions exited 0 on the first attempt. Checked the
  order, counts and reported medians against 1,530 readings. No outlier
  removal. Each run checked file contents, index state, status and locks.
- Each time is **median / p90 in milliseconds**. The nearest-rank p90 is
  the maximum with six samples. Ratios divide each reported LazySnake
  median by the corresponding LazyGit median. Smaller is faster. A ratio
  of 1.00× is equal time and 1.11× corresponds to about 90% speed.
- Startup ends at the changed line in terminal output. Stage and unstage
  end at index publication. The `-status` rows end at the matching label
  in output. A label can arrive before the full preview is painted.
  Navigation ends at the destination's changed text. The big scenarios
  use 5,000 commits and 1,002 tracked files. Other scenarios use 500
  commits, with 11 and 71 extra tracked files for walk and burst.

| Scenario and endpoint | LazyGit | Source | Archive | Source ratio | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| index startup | 115.1 / 212.7 | 773.9 / 1125.0 | 790.1 / 877.4 | 6.72× | 6.86× |
| index stage | 7.7 / 14.5 | 11.5 / 18.2 | 11.5 / 17.9 | 1.49× | 1.49× |
| index unstage | 9.1 / 16.3 | 12.6 / 44.4 | 12.5 / 16.5 | 1.38× | 1.37× |
| index stage-status | 10.9 / 20.1 | 33.4 / 58.2 | 35.2 / 48.0 | 3.06× | 3.23× |
| index unstage-status | 12.8 / 34.3 | 38.5 / 82.8 | 34.5 / 51.5 | 3.01× | 2.70× |
| navigation startup | 127.1 / 183.2 | 853.6 / 1141.2 | 868.3 / 1515.3 | 6.72× | 6.83× |
| navigation next | 11.2 / 41.1 | 23.4 / 57.4 | 21.1 / 101.1 | 2.09× | 1.88× |
| navigation previous | 11.8 / 24.0 | 22.6 / 34.9 | 19.1 / 49.0 | 1.92× | 1.62× |
| long startup | 120.9 / 162.2 | 755.9 / 884.4 | 1057.6 / 1149.5 | 6.25× | 8.75× |
| long next | 11.8 / 21.6 | 23.1 / 41.2 | 25.8 / 47.7 | 1.96× | 2.19× |
| long previous | 11.3 / 18.3 | 19.3 / 40.6 | 18.1 / 49.2 | 1.71× | 1.60× |
| big startup | 121.6 / 222.7 | 661.6 / 848.7 | 770.0 / 826.7 | 5.44× | 6.33× |
| big stage | 10.4 / 29.6 | 14.3 / 61.5 | 13.6 / 27.8 | 1.38× | 1.31× |
| big unstage | 11.5 / 29.0 | 14.2 / 20.2 | 13.4 / 19.0 | 1.23× | 1.17× |
| big stage-status | 12.2 / 35.3 | 44.1 / 96.4 | 43.3 / 63.5 | 3.61× | 3.55× |
| big unstage-status | 17.6 / 35.5 | 43.4 / 52.4 | 41.3 / 50.5 | 2.47× | 2.35× |
| big-navigation startup | 144.6 / 212.9 | 739.4 / 925.9 | 785.2 / 916.0 | 5.11× | 5.43× |
| big-navigation next | 12.7 / 42.1 | 19.7 / 38.5 | 18.4 / 36.5 | 1.55× | 1.45× |
| big-navigation previous | 10.6 / 18.2 | 16.4 / 25.7 | 16.5 / 22.4 | 1.55× | 1.56× |
| walk startup | 111.7 / 137.7 | 861.9 / 1023.5 | 813.5 / 917.8 | 7.72× | 7.28× |
| walk first | 9.4 / 15.9 | 23.2 / 43.3 | 24.0 / 44.1 | 2.47× | 2.55× |
| walk return | 10.4 / 15.4 | 20.8 / 36.6 | 20.5 / 35.8 | 2.00× | 1.97× |
| burst startup | 111.6 / 141.0 | 797.6 / 876.6 | 848.3 / 952.0 | 7.15× | 7.60× |
| burst forward | 17.1 / 29.7 | 114.1 / 178.9 | 102.9 / 118.0 | 6.67× | 6.02× |
| burst return | 17.0 / 22.9 | 112.4 / 156.7 | 102.2 / 183.1 | 6.61× | 6.01× |
| untracked startup | 137.4 / 190.6 | 658.0 / 691.3 | 762.4 / 990.5 | 4.79× | 5.55× |
| untracked next | 18.9 / 43.6 | 23.5 / 42.2 | 23.5 / 39.7 | 1.24× | 1.24× |
| untracked previous | 9.2 / 11.7 | 20.2 / 58.3 | 18.2 / 32.3 | 2.20× | 1.98× |
| tabbed startup | 110.8 / 139.8 | 635.1 / 781.4 | 740.4 / 872.0 | 5.73× | 6.68× |
| tabbed next | 26.0 / 37.4 | 27.3 / 60.3 | 28.3 / 53.8 | 1.05× | 1.09× |
| tabbed previous | 9.8 / 27.2 | 15.0 / 19.2 | 18.2 / 33.0 | 1.53× | 1.86× |

The tabbed forward medians correspond to 95.2% and 91.9% relative speed,
but the maxima were 86.7 and 91.8 ms against 38.5 ms for LazyGit.
The next-file archive sample peaked at 120.3 ms, with a median of
21.1 ms and median absolute deviation of 4.2 ms. On the 70-key return,
median absolute deviations were 3.0, 11.3 and 6.8 ms in table order.
In the earlier full run at `f486d2a`, tabbed forward took 33.6, 29.8 and
38.7 ms. Its single faster source median did not repeat. Shared host load
varies and differences between separate batches cannot isolate a change.

#### Rotating launch order across revisions

A second comparison ran the original and current versions side by side
with the same LazyGit executable. For **each build, 19 of 31 medians and
15 of 31 p90s improved** relative to `73ca3d6`. The 70-key return fell from
206.9 to 129.9 ms for source and 213.9 to 120.7 ms for the archive, about
37% and 44% respectively. Opening a large untracked file was also faster.
The archive edged past LazyGit on tabbed forward, 26.5 against 26.9 ms,
but that small difference was below its 2.6 ms median absolute deviation.
No other median reached 90% speed in this comparison.

**Short-file navigation regressed.** Going back one short tracked file took 19.3 ms
instead of 14.4 ms from source and 18.3 instead of 17.3 ms from the
archive. Both directions of the walk were slower. Big-repository staging
from source reached the index sooner but its label arrived later. One
source burst forward took 444.9 ms, raising p90 from 238.0 to 261.3 ms
despite a lower median. The 10 new source bursts had a median absolute
deviation of 20.3 ms forward and 19.9 ms back.

<details>
<summary>All 31 endpoints for both builds of both revisions with balanced order</summary>

Used clean exports of `73ca3d6` (old) and `6fc62c1` (new). Verified the
two benchmark scripts and lockfile were identical, the source imports
resolved to their own exports, and the archives contained the same
LazySnake sources as their respective exports. Both used the same Python
executable and Textual version. No code or inputs in the measured clients
changed between the standard and rotated comparisons.

Each block used the same fixture and the terminal script's measurement
function for five clients. Number the clients 0–4 in table order. The first
block used 0, 1, 4, 2, 3. For each of the next four, add one to each client
number modulo five. Repeat those five sequences in reverse within each
block. This puts each client in each position twice and each ordered
adjacent pair together twice per scenario. All 90 blocks succeeded on the
first attempt, 450 sessions and 4,250 readings. A setup check that tried
to create the same temporary config directory twice was corrected before
these measurements began.

Each client had 10 startups per scenario and 30 samples per ordinary
action, 100 per walk direction and 10 per burst direction. Cells show
median / p90 in milliseconds with the ratio of unrounded medians to
LazyGit in parentheses. Timings within a session share an application
process. These are descriptive comparisons on one host.

| Scenario and endpoint | LazyGit | Old source | Old archive | New source | New archive |
| --- | ---: | ---: | ---: | ---: | ---: |
| index startup | 127.6 / 141.0 | 797.9 / 865.0 (6.25×) | 885.9 / 1000.6 (6.94×) | 787.3 / 919.8 (6.17×) | 886.1 / 968.3 (6.95×) |
| index stage | 7.0 / 8.8 | 10.7 / 21.6 (1.52×) | 12.9 / 18.4 (1.84×) | 10.8 / 23.6 (1.54×) | 11.3 / 19.4 (1.61×) |
| index unstage | 9.4 / 19.9 | 11.8 / 19.8 (1.26×) | 11.4 / 15.0 (1.21×) | 11.2 / 14.0 (1.20×) | 11.5 / 17.7 (1.23×) |
| index stage-status | 10.7 / 15.5 | 36.8 / 58.4 (3.44×) | 38.0 / 51.8 (3.55×) | 36.5 / 55.2 (3.41×) | 35.3 / 56.9 (3.30×) |
| index unstage-status | 13.7 / 30.8 | 41.2 / 47.4 (3.00×) | 37.1 / 47.1 (2.70×) | 36.0 / 46.8 (2.62×) | 37.9 / 46.9 (2.76×) |
| navigation startup | 119.8 / 128.5 | 803.7 / 873.8 (6.71×) | 967.5 / 1252.8 (8.07×) | 775.5 / 831.7 (6.47×) | 958.7 / 1021.2 (8.00×) |
| navigation next | 12.3 / 23.6 | 18.0 / 32.0 (1.46×) | 17.1 / 35.8 (1.39×) | 19.8 / 39.5 (1.61×) | 19.5 / 42.4 (1.58×) |
| navigation previous | 10.0 / 15.2 | 14.4 / 26.4 (1.43×) | 17.3 / 25.8 (1.72×) | 19.3 / 27.6 (1.92×) | 18.3 / 24.8 (1.82×) |
| burst startup | 131.9 / 152.9 | 927.0 / 1037.4 (7.03×) | 1082.2 / 1176.8 (8.20×) | 817.9 / 924.8 (6.20×) | 963.9 / 1256.2 (7.31×) |
| burst forward | 19.9 / 26.3 | 152.8 / 238.0 (7.69×) | 141.4 / 178.8 (7.11×) | 123.8 / 261.3 (6.23×) | 114.1 / 153.5 (5.74×) |
| burst return | 19.8 / 37.4 | 206.9 / 239.2 (10.43×) | 213.9 / 289.2 (10.79×) | 129.9 / 153.9 (6.55×) | 120.7 / 141.9 (6.08×) |
| big startup | 149.4 / 224.9 | 767.3 / 948.0 (5.14×) | 936.6 / 1008.2 (6.27×) | 770.5 / 908.1 (5.16×) | 837.6 / 1063.4 (5.61×) |
| big stage | 11.1 / 26.5 | 15.7 / 27.3 (1.41×) | 15.9 / 30.8 (1.43×) | 13.7 / 35.6 (1.23×) | 15.0 / 34.8 (1.35×) |
| big unstage | 13.4 / 26.6 | 16.4 / 21.7 (1.22×) | 16.1 / 20.8 (1.20×) | 16.4 / 23.6 (1.22×) | 15.7 / 19.8 (1.17×) |
| big stage-status | 15.4 / 40.0 | 47.7 / 68.2 (3.09×) | 49.7 / 77.1 (3.22×) | 52.5 / 72.6 (3.40×) | 45.0 / 76.0 (2.92×) |
| big unstage-status | 17.8 / 48.2 | 49.7 / 61.5 (2.80×) | 51.3 / 56.8 (2.89×) | 46.7 / 61.3 (2.63×) | 45.4 / 60.2 (2.56×) |
| big-navigation startup | 140.6 / 156.1 | 834.8 / 892.5 (5.94×) | 879.6 / 964.3 (6.25×) | 729.6 / 1035.7 (5.19×) | 977.8 / 1142.0 (6.95×) |
| big-navigation next | 13.0 / 26.6 | 18.9 / 37.6 (1.46×) | 16.2 / 34.2 (1.25×) | 19.1 / 47.2 (1.47×) | 19.6 / 42.2 (1.51×) |
| big-navigation previous | 10.3 / 13.1 | 15.0 / 30.3 (1.46×) | 16.8 / 26.4 (1.63×) | 17.5 / 33.8 (1.70×) | 19.4 / 26.8 (1.89×) |
| long startup | 120.7 / 179.5 | 767.0 / 875.5 (6.35×) | 929.8 / 1222.7 (7.70×) | 792.0 / 1040.1 (6.56×) | 898.1 / 989.2 (7.44×) |
| long next | 12.4 / 23.1 | 28.3 / 50.4 (2.28×) | 25.9 / 46.1 (2.08×) | 23.9 / 40.9 (1.92×) | 22.6 / 40.5 (1.81×) |
| long previous | 11.3 / 23.1 | 23.5 / 41.3 (2.07×) | 22.8 / 29.6 (2.01×) | 21.0 / 36.2 (1.85×) | 18.2 / 29.9 (1.61×) |
| walk startup | 132.0 / 161.8 | 835.6 / 933.3 (6.33×) | 964.2 / 1092.4 (7.31×) | 831.8 / 993.4 (6.30×) | 939.9 / 1180.4 (7.12×) |
| walk first | 10.7 / 18.2 | 22.5 / 43.7 (2.10×) | 23.5 / 41.3 (2.19×) | 24.7 / 49.9 (2.30×) | 25.8 / 42.9 (2.40×) |
| walk return | 10.3 / 17.9 | 21.6 / 35.5 (2.09×) | 20.5 / 36.3 (1.98×) | 22.3 / 45.9 (2.16×) | 22.5 / 39.6 (2.18×) |
| untracked startup | 129.5 / 147.5 | 805.6 / 916.7 (6.22×) | 950.7 / 1010.9 (7.34×) | 800.1 / 912.2 (6.18×) | 844.7 / 1006.4 (6.52×) |
| untracked next | 19.9 / 29.4 | 33.1 / 55.5 (1.67×) | 30.0 / 45.5 (1.51×) | 26.9 / 40.9 (1.36×) | 25.3 / 42.5 (1.27×) |
| untracked previous | 10.7 / 16.8 | 19.2 / 31.7 (1.80×) | 19.6 / 29.6 (1.84×) | 20.6 / 29.9 (1.93×) | 19.7 / 26.2 (1.84×) |
| tabbed startup | 125.0 / 139.0 | 732.8 / 878.4 (5.86×) | 882.1 / 1139.3 (7.06×) | 715.5 / 820.7 (5.72×) | 889.2 / 957.6 (7.11×) |
| tabbed next | 26.9 / 39.6 | 46.2 / 54.7 (1.72×) | 46.7 / 58.3 (1.73×) | 31.5 / 48.4 (1.17×) | 26.5 / 39.1 (0.99×) |
| tabbed previous | 10.8 / 19.0 | 19.5 / 33.1 (1.82×) | 21.0 / 27.7 (1.95×) | 18.7 / 39.7 (1.74×) | 18.0 / 29.4 (1.67×) |

</details>

#### Refresh and paint after imports

The [headless benchmark](../scripts/benchmark_actions.py) used
`--samples 10 --checkpoints`, with and without `--extra-files 1000`.
Each repository had 500 commits. These are LazySnake-only medians in
milliseconds. Each startup is a single observation after imports. Stage,
unstage and refresh include Textual paint. The two-file unstage series
included a 154.7 ms observation. Full snapshot capture and verification
are separate checks, outside the index-only Space path.

| Files | Startup | Poll | Refresh | Stage | Unstage | Capture | Verify |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 228.8 | 6.5 | 53.5 | 51.0 | 67.5 | 55.7 | 63.0 |
| 1,002 | 292.2 | 10.0 | 53.1 | 53.8 | 65.1 | 88.6 | 101.4 |

#### Page boundary and archive fallback

The 63rd `j` crosses a 64-row page because the first row is a heading.
Keeping the same 71 changed paths and varying only the number of keys
and expected destination, the median return rose from 77.4 to 106.3 ms
for source and 82.9 to 134.1 ms for the archive. LazyGit took 16.6 and
16.5 ms. Row reuse reduces the cost of crossing a page but layout and
scrolling remain significant.

For Python 3.11–3.13, a matching build cut archive startup by 61–66%
relative to the portable source fallback. All 908 packaged Python sources
matched byte for byte. The bytecode magic numbers matched the intended
interpreters. The 3.14 build is portable across all four interpreters.
For frequent use on one interpreter, [build on that version](../README.md#quick-start).
Check navigation separately. For example, the first step had a 168 ms
maximum in six sessions on the matched 3.12 archive.

<details>
<summary>Boundary tests and Python 3.11–3.13 comparisons with the 3.14 archive</summary>

The boundary rows use Python 3.14.10. The other rows use 3.11.18, 3.12.16
and 3.13.18. The index and navigation fixtures use the standard counts,
with a separate reference run on each version. The 144 sessions exited 0
and yielded 1,188 readings. Times are median / p90 in milliseconds.

| Scenario and endpoint | LazyGit | Source | 3.14 archive | Source ratio | 3.14 archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| burst62 startup | 112.6 / 140.2 | 781.8 / 1106.7 | 885.2 / 1021.3 | 6.94× | 7.86× |
| burst62 forward | 17.8 / 30.4 | 92.6 / 103.3 | 70.2 / 92.4 | 5.20× | 3.94× |
| burst62 return | 16.6 / 22.7 | 77.4 / 101.5 | 82.9 / 117.6 | 4.66× | 4.99× |
| burst63 startup | 122.5 / 150.4 | 874.9 / 1323.8 | 978.5 / 1111.1 | 7.14× | 7.99× |
| burst63 forward | 14.7 / 21.4 | 107.7 / 150.9 | 116.8 / 168.3 | 7.33× | 7.95× |
| burst63 return | 16.5 / 29.1 | 106.3 / 141.0 | 134.1 / 199.5 | 6.44× | 8.13× |
| 3.11-index startup | 122.5 / 284.1 | 758.1 / 899.4 | 2269.8 / 2536.9 | 6.19× | 18.53× |
| 3.11-index stage | 6.5 / 11.1 | 10.9 / 20.8 | 12.7 / 19.5 | 1.68× | 1.95× |
| 3.11-index unstage | 8.1 / 14.0 | 13.3 / 43.9 | 12.3 / 16.2 | 1.64× | 1.52× |
| 3.11-index stage-status | 9.9 / 14.8 | 42.7 / 79.5 | 48.8 / 67.4 | 4.31× | 4.93× |
| 3.11-index unstage-status | 13.4 / 19.6 | 46.3 / 92.7 | 42.4 / 55.7 | 3.46× | 3.16× |
| 3.11-navigation startup | 110.3 / 116.7 | 689.8 / 739.4 | 1977.9 / 2226.2 | 6.25× | 17.93× |
| 3.11-navigation next | 9.5 / 17.5 | 30.9 / 43.4 | 34.4 / 110.4 | 3.25× | 3.62× |
| 3.11-navigation previous | 9.9 / 15.4 | 30.9 / 38.1 | 30.7 / 65.8 | 3.12× | 3.10× |
| 3.12-index startup | 123.5 / 157.0 | 727.4 / 883.4 | 2409.8 / 3277.7 | 5.89× | 19.51× |
| 3.12-index stage | 7.6 / 16.4 | 10.2 / 19.5 | 11.0 / 18.1 | 1.34× | 1.45× |
| 3.12-index unstage | 9.8 / 39.4 | 11.3 / 14.7 | 12.6 / 26.2 | 1.15× | 1.29× |
| 3.12-index stage-status | 10.7 / 20.5 | 32.5 / 43.7 | 39.7 / 67.1 | 3.04× | 3.71× |
| 3.12-index unstage-status | 13.2 / 51.0 | 33.5 / 43.9 | 38.2 / 106.2 | 2.54× | 2.89× |
| 3.12-navigation startup | 122.0 / 177.6 | 703.5 / 859.7 | 2389.0 / 2484.9 | 5.77× | 19.58× |
| 3.12-navigation next | 10.5 / 21.5 | 19.3 / 35.9 | 17.5 / 40.7 | 1.84× | 1.67× |
| 3.12-navigation previous | 10.8 / 28.3 | 16.8 / 35.1 | 16.9 / 21.8 | 1.56× | 1.56× |
| 3.13-index startup | 131.3 / 158.7 | 610.6 / 803.1 | 2365.8 / 2964.4 | 4.65× | 18.02× |
| 3.13-index stage | 7.3 / 11.0 | 10.5 / 11.9 | 9.8 / 14.5 | 1.44× | 1.34× |
| 3.13-index unstage | 9.0 / 16.3 | 12.6 / 19.2 | 11.5 / 14.7 | 1.40× | 1.28× |
| 3.13-index stage-status | 10.6 / 19.6 | 32.2 / 37.0 | 40.4 / 73.5 | 3.04× | 3.81× |
| 3.13-index unstage-status | 12.5 / 23.2 | 33.6 / 45.9 | 39.3 / 56.3 | 2.69× | 3.14× |
| 3.13-navigation startup | 137.0 / 213.0 | 656.8 / 886.9 | 2455.8 / 2700.8 | 4.79× | 17.93× |
| 3.13-navigation next | 10.6 / 16.7 | 19.4 / 45.9 | 19.2 / 24.0 | 1.83× | 1.81× |
| 3.13-navigation previous | 11.1 / 20.5 | 17.5 / 44.7 | 18.8 / 28.9 | 1.58× | 1.69× |

</details>

<details>
<summary>Matched archive versus fallback on each interpreter</summary>

Same two-file navigation fixture. The two archive commands both use
`python -IS`. Six sessions per client and one `j` / `k` pair per session
gave 54 clean exits and 162 readings. Times are median / p90 in milliseconds.

| Scenario and endpoint | LazyGit | 3.14 archive | Matched archive | 3.14 archive ratio | Matched archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| 3.11-archives startup | 116.9 / 168.7 | 1974.0 / 2316.1 | 768.8 / 984.0 | 16.89× | 6.58× |
| 3.11-archives next | 9.4 / 11.4 | 93.7 / 123.2 | 44.4 / 49.0 | 9.97× | 4.72× |
| 3.11-archives previous | 8.7 / 11.5 | 30.2 / 32.9 | 28.7 / 36.0 | 3.47× | 3.30× |
| 3.12-archives startup | 114.1 / 130.2 | 2307.3 / 2628.3 | 833.5 / 995.6 | 20.22× | 7.30× |
| 3.12-archives next | 8.8 / 15.4 | 28.7 / 84.7 | 26.7 / 168.0 | 3.26× | 3.03× |
| 3.12-archives previous | 8.8 / 19.5 | 18.4 / 39.6 | 17.9 / 20.4 | 2.09× | 2.03× |
| 3.13-archives startup | 112.4 / 159.4 | 2381.5 / 2610.0 | 817.7 / 973.7 | 21.19× | 7.27× |
| 3.13-archives next | 10.3 / 26.8 | 45.0 / 48.1 | 28.2 / 45.8 | 4.37× | 2.74× |
| 3.13-archives previous | 10.8 / 26.1 | 16.7 / 18.1 | 21.7 / 30.1 | 1.55× | 2.01× |

</details>

#### Verification on Linux, macOS and Windows

A fresh export of `6fc62c1` passed Ruff checks, Ruff formatting, strict mypy
and the wheel and sdist build. All 89 Python sources matched in the wheel,
sdist and archive. Each supported interpreter passed the archive checks
for the UI assets, rebase editors, launch, stage and confirmed undo with
both the 3.14 build and its own build. The other three interpreters used
the source fallback in the 3.14 build.

| Linux installation | Python | Passed | Time in seconds |
| --- | --- | ---: | ---: |
| Source | 3.11.18 | 842 | 1,473.20 |
| Source | 3.12.16 | 842 | 1,400.15 |
| Source | 3.13.18 | 842 | 1,362.83 |
| Source | 3.14.10 | 842 | 1,372.25 |
| Non-editable wheel | 3.11.18 | 842 | 1,018.58 |
| Non-editable sdist | 3.14.10 | 842 | 921.72 |

The two installed suites checked the import path before and after pytest.
All six returned 0 within a 40-minute limit per suite. The four source
suites ran together, separately from the installed pair. A Linux subreaper
outside pytest collected orphaned descendants in the container and
propagated exit codes. Paired benchmarks ran separately without it.

[GitHub Actions run 52604056853](https://github.com/vkeerthivikram/lazysnake/actions/runs/52604056853)
passed all eight jobs on this exact code revision. Each Ubuntu job on
3.11–3.14 passed 842 tests. macOS 3.14 passed 840 and skipped two.
Windows 3.14 passed 836 and skipped six. Lint and build passed.

- Repeated 121 runner, timeout, cancellation, poll-storm, undo and stale
  review tests three times each on 3.11 and 3.14. All six runs passed.
- Eleven 80×24 terminal sessions and one headless run completed 65 cycles
  each, 780 in total. The terminal checks covered source, installed wheel,
  installed sdist, the 3.14 archive on four interpreters and each matching
  build. Each run checked file and index contents, unchanged HEAD, a
  clean repository, no leaked index lock and `git fsck`.
- Another 72 launches covered both source and the 3.14 archive on every
  interpreter. Each combination used one session for edits during index
  undo/redo, one for an edited ignored file, five for cross-session tip
  recovery and a stale prompt, and two for reviewed historical patches.
  All exited 0. Checks included later CRLF saves and separate staged and
  unstaged edits to a neighbouring path.
- Ten more isolated Python 3.11 wheel launches held a real subprocess pipe
  open during shutdown. All returned 0 under individual 18-second bounds,
  with no remaining worker or child PID. These ran without the subreaper.

<details>
<summary>Component measurements, rejected changes and failures found during validation</summary>

#### Isolating the changes

The smaller trials below compared individual changes with the preceding
implementation or the listed base. They used separate disposable fixtures.
The two full comparisons above cover both deliverables and all scenarios.
Elapsed times include variation in host load.

- **Startup imports.** Six source launches per build in ABBABAABABBA order
  put the median at 711.17 ms on `73ca3d6` and 675.82 ms with the deferred
  history, patch and argument parsing imports. The ranges overlapped at
  651.61–783.88 and 596.52–800.52 ms. In eight separate processes, the
  deferred work cost 18.10 ms of median CPU time. Opening these features
  still loads their dependencies and performs the same review checks.
- **Navigation.** In four paired 70-key trials, the original source took
  130.83 ms forward and 191.02 ms back. Sharing the waiting preview and
  reusing flat file rows took 87.54 and 120.35 ms. LazyGit took 20.34
  and 15.85 ms. Both directions improved in all four pairs, though the return
  still varied from 76.55 to 178.80 ms. A first attempt at sharing workers
  regressed to 1,520.86 and 1,710.41 ms in the terminal and a separate
  navigation trial timed out. Textual enables eager tasks in normal runs on
  Python 3.12+. The worker could finish before registration and leave
  the next move waiting for a poll. `58cf603` yields once before sampling.
  Regression tests cover both scheduling modes, mouse and keyboard input,
  cursor visibility after resizing, history, ranges, stage, undo and keeping
  an open confirmation tied to its original file.
- **Rapid key handling.** The first correction to eager scheduling handled
  single steps more slowly. With six sessions per version and six steps per
  direction, sharing only workers still waiting to sample the selection
  (`5a60723`) took 19.15 ms next and 18.32 ms previous, down from 28.64 and
  26.78 ms on `93b082e`. The maxima changed from 48.51 and 33.98 ms to 47.20
  and 43.59 ms. Over six whole 70-key bursts per direction the medians went
  from 115.56 to 102.60 ms and 163.27 to 144.73 ms. The maximum return
  increased from 208.35 to 221.76 ms. Every key still reaches Textual's
  binding and action handling, including remaps and immediate commands.
- **Page width.** A one-row last page gained two columns when its scrollbar
  disappeared. Reserving the scrollbar across pages of the same list
  reduced the median return from 192.61 to 133.05 ms in six source sessions
  per version. The forward median barely changed at 118.07 and 118.77 ms.
  The maximum return increased from 227.39 to 309.34 ms. The new version was
  faster on four of the six returns in ABBA, BAAB, ABBA order. A separate
  instrumented trial of six sessions per build found a median of three
  screen layout calls in each direction before the change, two forward
  and 2.5 back after it. Filtering to one page releases the reserved space.
  Fixed row heights gave mixed results and were dropped.
- **Status and paint.** Comparing `87e46c0` with just the title and command
  log changes in ABBA and BAAB order gave 24 samples per action and build.
  Stage to index went from 9.55 to 10.45 ms and stage to label from 29.15
  to 30.30 ms. Unstage to index went from 12.15 to 12.20 ms and unstage
  to label from 36.55 to 31.85 ms. Median startup went from 604.20 to
  674.20 ms. In a separate headless comparison of 20 actions per direction
  and build, app CPU through diff and paint fell from 36.58 to 32.44 ms
  for stage and 40.24 to 35.07 ms for unstage. Corresponding elapsed times
  were 68.80 to 60.29 and 64.24 to 63.78 ms. The index lock, stale checks
  and verification before status feedback are unchanged.
- **Untracked text.** Formatting 2,000 unique rows and accessing the first
  42 in 12 trials per version took 3.92 to 0.56 ms for plain text, 9.94 to
  1.77 ms with tabs, 96.99 to 8.86 ms for wide text and 15.17 to 2.84 ms
  for long lines. This excludes reading the file and terminal paint. A
  comparison with the previous renderer checked controls, tabs, Unicode,
  truncation, styles and cell width.
- **Diff size changes.** A fixed vertical scrollbar reserves space even on
  short patches. On the 81-line fixture, four source sessions per build and
  20 moves each way put the forward median at 29.09 ms before and 26.85 ms
  after, with return at 29.58 and 26.15 ms. The maxima rose from 36.80
  to 41.42 ms and from 44.90 to 56.43 ms. Wide or scrolled previews still
  request a full layout.
- **Rejected startup changes.** Storing fallback sources uncompressed raised
  the archive from 10,520,408 to 14,405,711 bytes for a noisy import-time
  difference of 688.67 to 651.24 ms in eight launches per build. Kept
  compressed fallback sources and checked bytecode. A first-frame delay
  looked faster on interactive startup but both installed suites stalled
  at the real pipe shutdown case after 632 passes. An isolated run exited
  124 with the delay and passed on both preceding builds. Removed the
  delay at `93b082e` and kept the test for input during slow startup.

#### Shutdown and regression evidence

The prior Python 3.11 installed-wheel run stalled while a submodule worker
was sealing an undo checkpoint. A delayed subprocess pipe reproduced a
shutdown hang independently. Textual requests worker cancellation before
loop shutdown. The app now joins workers together for up to three seconds,
requests cancellation again if necessary and waits up to two more seconds
before reporting a stall. This protects pipe setup and partial undo
rollback from immediate loop teardown. The original unchanged registration
case passed twice on the corrected wheel. The separate real-pipe repro
exited 0 with no remaining child PID. A deliberately abandoned launch
during externally forced loop shutdown can still hang outside this orderly
app path. A fallback that left Python pipe warnings was discarded.

After removal of the startup delay, the isolated shutdown and input checks
passed three times each on 3.11 and 3.14. The complete non-editable wheel
on 3.11.18 and source distribution on 3.14.10 passed 841 tests apiece at
`93b082e` in 1,022.40 and 931.03 seconds respectively. The 40-minute timeout
was external to pytest. Large Linux suite runs used an outer subreaper to
collect orphaned descendants in the container. The isolated app reproducer
ran without it.

Two Windows failures appeared in successive hosted runs. In
[52580609384](https://github.com/vkeerthivikram/lazysnake/actions/runs/52580609384)
pytest included 128 KiB of test data in the environment variable naming
the active case. Short parameter IDs retain the input and the assertions.
In [52584177400](https://github.com/vkeerthivikram/lazysnake/actions/runs/52584177400)
a late poll tried to read focus after shutdown removed the last screen.
A deterministic regression reproduced the same `ScreenStackError` before
`9e9d748`. A detached preview now skips painting or restoring focus.
The poll-storm test and worker error reporting remain active. All eight
jobs passed on
[5a60723](https://github.com/vkeerthivikram/lazysnake/actions/runs/52591708731).

A separate Linux 3.13 run at that revision had 841 passes and one failure
in the descendant check. A PID can disappear after opening
`/proc/<pid>/stat` and before reading it. Opening a real child status file,
waiting for exit and then reading it produced `ProcessLookupError` three
times. The test now accepts this specific disappearance alongside a missing
file at open. It still checks the helper started, rejects a surviving
process and leaves other errors visible. Both descendant tests passed
three times on each interpreter after the correction.

Windows on `b6d81a0` had two intermittent assertions around conflict
scrolling and a custom shell shortcut. Both passed unchanged on
[the next build](https://github.com/vkeerthivikram/lazysnake/actions/runs/52596695482).
The tests now wait for the chosen conflict text to be on screen and
record command requests directly. They check that the command is never
dispatched under a modal and writes exactly the expected output after
dismissal. Both passed three times on each supported Python.

Linux 3.14 on `f486d2a` caught an extra read of a new selection. An unchanged
status poll still compared the current file with the selection at the
previous poll. An explicit poll during a blocked read reproduced premature
cancellation. The preview now records the file stamp when it starts the
read. The test forces polls during and after navigation, verifies that the
next key cancels the blocked read and checks that another edit with unchanged
porcelain status still refreshes the preview. The poll, cancellation and
poll-storm tests passed three times each on 3.11 and 3.14, followed by 97
focused tests on each version.

</details>

#### Remaining performance work

1. **First usable frame.** Profile interpreter and Textual imports, mounting,
   status and first diff independently. One instrumented six-session trial
   measured 261 ms of median elapsed time importing the app after repository
   discovery, then 114 ms from starting the refresh to entering the first
   diff update. Cold Python startup and UI work both need attention. Any
   change needs a slow-repository input test and a bounded shutdown test.
2. **Rapid navigation.** Count key dispatch, list layout and compositor
   passes on both sides of a page boundary. The instrumented 70-key trial
   still had a median of four forward paint timer calls. Reduce redundant
   layout while preserving shortcuts, mouse targets, history and selection
   changes on every key. Check the 62-, 63- and 70-key cases together.
3. **Staging feedback.** Separate Git execution, verified index publication,
   status collection and repaint. The small-repository stage median from
   source was 11.5 ms to index publication and 33.4 ms to the visible label.
   Trace unnecessary rendering before attempting changes to Git commands.
   Preserve the index lock, stale-review checks and verified undo data.
4. **Repeatability.** Run the same endpoints on dedicated machines, including
   Windows and macOS. Current terminal comparisons are Linux-only. Optimize
   the slow cases as well as medians, especially the first preview after
   launch and the return from a large untracked file.

### Verified code at `d10cf31` on 2026-12-27

**The speed target remains open.** Across nine terminal scenarios, none of
the 31 median endpoints reached 90% of LazyGit's speed for either build.
Closest was unstage in the larger repository, at 83% from source and 82%
from the archive. A previous run on `dffe7dd` reached 91.5% from source on
that endpoint. A single run near the threshold does not establish a
repeatable advantage. Startup, status feedback and rapid navigation are
still expensive even when the index changes quickly.

- [LazySnake 0.1.0 at d10cf31](https://github.com/vkeerthivikram/lazysnake/commit/d10cf31145b04dd70cba3ce75b98494d64efff5e)
  ran from a clean export with locked dependencies and as a portable
  archive with `python -IS`. The Cloud host ran Debian 13 x86-64, Python
  3.14.11, Textual 8.2.8 and Git 2.56.1.
- [LazyGit v0.69.0](https://github.com/jesseduffield/lazygit/releases/tag/v0.69.0)
  reported commit `2edbc5edcdf0fe93cdb046454191a621ed71dcbb`. The Linux
  x86-64 release tarball matched SHA-256
  `d4455e225c3bf0647175fec5469ba0bd0e356f165d6606c0ea7691d7d1f08108`.
- Each client received the same inputs and repository contents in its own
  125×42 terminal. Default fixtures used 500 commits and two tracked files.
  Larger fixtures used 5,000 commits and 1,002 tracked files. Walk and burst
  fixtures added 11 and 71 tracked files respectively. The archive and
  LazyGit exchanged first and last position on alternating runs. Source
  stayed in the middle. Six sessions per client gave six startups and 18
  measurements per action per scenario, except for 60 steps per direction
  in the walk and six whole bursts per direction.
- All nine retained comparisons exited 0. Checked session order, sample
  counts and medians against 1,530 readings from 162 sessions. On the
  first plain 100,000-line attempt, LazyGit still ran four seconds after
  `q` in the final session. Discarded that entire fixture and repeated it
  with unchanged limits. Successful runs verify exit status, file and index
  contents, repository status and absence of a leftover index lock.
- Times are medians in milliseconds. Ratios divide each LazySnake time by
  its LazyGit counterpart. Lower is better. At 90% relative speed the time
  ratio is 1/0.90, about 1.11×. Shared host load varies between sessions.
  Results describe these fixtures only.

| Scenario and endpoint | LazyGit ms | Source ms | Source ratio | Archive ms | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single file startup | 63.0 | 662.3 | 10.51× | 690.0 | 10.95× |
| Stage to index | 4.1 | 7.3 | 1.78× | 6.6 | 1.61× |
| Unstage to index | 6.0 | 8.3 | 1.38× | 7.4 | 1.23× |
| Stage to status | 6.0 | 29.0 | 4.83× | 24.9 | 4.15× |
| Unstage to status | 8.2 | 30.7 | 3.74× | 27.4 | 3.34× |
| Two files startup | 64.3 | 601.6 | 9.36× | 839.9 | 13.06× |
| Next to changed line | 9.6 | 16.8 | 1.75× | 18.6 | 1.94× |
| Previous to changed line | 8.4 | 13.4 | 1.60× | 12.4 | 1.48× |
| Long diff startup | 54.7 | 641.1 | 11.72× | 705.3 | 12.89× |
| Next to long diff | 8.8 | 21.9 | 2.49× | 21.4 | 2.43× |
| Previous to short diff | 8.7 | 18.1 | 2.08× | 20.3 | 2.33× |
| Larger repository startup | 69.9 | 729.9 | 10.44× | 757.6 | 10.84× |
| Large stage to index | 9.8 | 12.9 | 1.32× | 12.1 | 1.23× |
| Large unstage to index | 10.2 | 12.3 | 1.21× | 12.4 | 1.22× |
| Large stage to status | 12.3 | 36.8 | 2.99× | 38.5 | 3.13× |
| Large unstage to status | 15.4 | 41.6 | 2.70× | 39.2 | 2.55× |
| Larger navigation startup | 62.0 | 682.8 | 11.01× | 845.7 | 13.64× |
| Large next to changed line | 11.2 | 21.6 | 1.93× | 15.3 | 1.37× |
| Large previous to changed line | 10.0 | 15.8 | 1.58× | 16.6 | 1.66× |
| Eleven edited files startup | 63.6 | 668.7 | 10.51× | 741.3 | 11.66× |
| First visit via j | 7.7 | 20.1 | 2.61× | 20.0 | 2.60× |
| Return via k | 7.5 | 18.3 | 2.44× | 19.9 | 2.65× |
| Burst startup | 63.0 | 783.8 | 12.44× | 807.9 | 12.82× |
| 70 keys forward | 15.5 | 135.0 | 8.71× | 142.7 | 9.21× |
| 70 keys back | 27.0 | 202.9 | 7.51× | 195.0 | 7.22× |
| Untracked startup | 54.2 | 521.6 | 9.62× | 632.6 | 11.67× |
| Next to 100,000 lines | 16.1 | 25.9 | 1.61× | 28.1 | 1.75× |
| Return to one line | 6.6 | 16.9 | 2.56× | 16.5 | 2.50× |
| Tabbed file startup | 70.3 | 588.2 | 8.37× | 729.4 | 10.38× |
| Next to 100,000 tab-separated lines | 21.9 | 45.4 | 2.07× | 49.4 | 2.26× |
| Return from tabbed file | 6.7 | 18.9 | 2.82× | 17.6 | 2.63× |

### Where the time goes

In six separate instrumented source launches, the CLI through argument
processing took a median 53.6 ms, asyncio and Git runner imports 77.5 ms,
repository discovery 4.4 ms, importing Textual's App 237.1 ms and remaining
UI imports 113.2 ms. The first refresh request through delivery to the
diff widget took 112.9 ms. The median from the launcher's first timestamp
to that delivery was 703.1 ms. This excludes interpreter startup and the
terminal write. These independent medians need not add up.

A separate source diagnostic timed 18 stage and 18 unstage actions over
six sessions. The median from entering the action handler to publishing
the index was 4.8 ms for stage and 6.1 ms for unstage. Git itself took
4.2 and 5.0 ms. After publication, the status read took 3.1 and 3.8 ms.
From updating the Files list to sending the label to the terminal driver
took another 12.2 and 13.4 ms. These internal intervals exclude delivery
of the key and receipt of the label by the terminal. An initial diagnostic
misattributed a prior poll's completion to the next action. Repeated the
whole diagnostic after associating each status read with its starting
action. The paired benchmarks ran without instrumentation.

For the separate headless test, ran
`scripts/benchmark_actions.py --samples 10 --checkpoints` with and without `--extra-files 1000`. Both used 500
commits, 125×42 cells and ten samples per action. Forced refresh, stage and
unstage wait for updated content and a Textual paint. Full capture includes
raw file checks. Verification takes another full capture and checks for
intervening edits. Both are measured after closing the UI. Ordinary Space
uses an index checkpoint.

| Tracked files | Poll ms | Refresh ms | Stage ms | Unstage ms | Capture ms | Verify ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 5.7 | 57.0 | 63.5 | 70.7 | 42.0 | 46.2 |
| 1,002 | 8.5 | 50.8 | 67.9 | 66.6 | 76.7 | 79.2 |

A boundary experiment kept the 71 edited files of the 70-key fixture.
Only the input length and expected destination changed. Row zero holds a
heading, so the 63rd `j` enters the next 64-row page. Each direction used
six whole bursts per client. Going back across the boundary mounts the
first page again. The return timing increased for both builds. Navigation
within a single page also remains slower than LazyGit.

| Burst | LazyGit ms | Source ms | Source ratio | Archive ms | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| 62 keys forward | 18.3 | 91.9 | 5.02× | 118.7 | 6.49× |
| 62 keys return | 16.3 | 114.0 | 6.99× | 101.7 | 6.24× |
| 63 keys forward | 15.4 | 127.4 | 8.27× | 121.6 | 7.90× |
| 63 keys return | 12.5 | 190.0 | 15.20× | 216.7 | 17.34× |

### Python versions and the portable archive

A single 3.14-built archive ran successfully on all four supported
interpreters. Other Python minor versions loaded the source fallback.
For the fastest portable launch on a known interpreter, [build with that
Python minor version](../README.md#quick-start). Rebuilding cut startup by
59–65% in the following controlled experiment, with no consistent gain
after startup.

Each navigation batch compared LazyGit with two isolated archives on the
same Python. The 3.14 build took the source slot in the harness. The archive
built with the active interpreter took the archive slot. All 908 Python
sources matched byte for byte. Checked the startup bytecode magic numbers,
then tested rebase, launch, stage and undo for each matched build. Each
client had six startups and one j/k pair per session. All 54 sessions
exited cleanly. The table reports startup only.

| Runtime | LazyGit ms | 3.14 build ms | Ratio | Matched build ms | Ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| 3.11.18 | 76.7 | 2187.3 | 28.52× | 896.6 | 11.69× |
| 3.12.16 | 57.4 | 2241.2 | 39.05× | 775.9 | 13.52× |
| 3.13.5 | 58.6 | 1912.6 | 32.64× | 700.1 | 11.95× |

<details>
<summary>Source and 3.14-built archive on Python 3.11, 3.12 and 3.13</summary>

The standard single-file index and two-file navigation fixtures ran again
on each of these Linux interpreters. The same 3.14-built archive was used
throughout. Counts and endpoints match the main table. Each batch had its
own LazyGit baseline. All 108 sessions exited 0. The checkouts had locked
environments for their individual Python versions. The launcher warned
that those environments differed from the development default of 3.14.
Each run used its existing interpreter, verified with `python -V`.

| Runtime and endpoint | LazyGit ms | Source ms | Source ratio | Archive ms | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| 3.11 index startup | 74.6 | 636.0 | 8.53× | 1647.9 | 22.09× |
| 3.11 index stage | 4.6 | 9.5 | 2.07× | 8.3 | 1.80× |
| 3.11 index unstage | 5.8 | 8.6 | 1.48× | 8.7 | 1.50× |
| 3.11 index stage to status | 7.7 | 34.3 | 4.45× | 54.8 | 7.12× |
| 3.11 index unstage to status | 9.1 | 35.2 | 3.87× | 33.0 | 3.63× |
| 3.11 navigation startup | 56.0 | 666.4 | 11.90× | 1989.8 | 35.53× |
| 3.11 navigation next | 7.9 | 27.7 | 3.51× | 35.3 | 4.47× |
| 3.11 navigation previous | 6.9 | 24.3 | 3.52× | 26.2 | 3.80× |
| 3.12 index startup | 57.8 | 660.1 | 11.42× | 1979.0 | 34.24× |
| 3.12 index stage | 4.0 | 7.9 | 1.98× | 7.9 | 1.98× |
| 3.12 index unstage | 5.5 | 8.7 | 1.58× | 8.3 | 1.51× |
| 3.12 index stage to status | 8.5 | 26.0 | 3.06× | 29.4 | 3.46× |
| 3.12 index unstage to status | 8.1 | 29.2 | 3.60× | 27.6 | 3.41× |
| 3.12 navigation startup | 66.7 | 675.7 | 10.13× | 2020.5 | 30.29× |
| 3.12 navigation next | 8.9 | 15.9 | 1.79× | 13.7 | 1.54× |
| 3.12 navigation previous | 8.5 | 16.2 | 1.91× | 13.5 | 1.59× |
| 3.13 index startup | 58.7 | 622.2 | 10.60× | 2097.7 | 35.74× |
| 3.13 index stage | 4.3 | 6.8 | 1.58× | 7.3 | 1.70× |
| 3.13 index unstage | 6.2 | 9.5 | 1.53× | 9.2 | 1.48× |
| 3.13 index stage to status | 8.0 | 24.4 | 3.05× | 32.1 | 4.01× |
| 3.13 index unstage to status | 8.7 | 27.8 | 3.20× | 29.5 | 3.39× |
| 3.13 navigation startup | 64.8 | 571.2 | 8.81× | 1888.3 | 29.14× |
| 3.13 navigation next | 9.2 | 15.1 | 1.64× | 16.2 | 1.76× |
| 3.13 navigation previous | 9.1 | 14.1 | 1.55× | 13.0 | 1.43× |

</details>

### Next performance work

1. **Startup.** Profile module imports before mounting the UI. Defer unused
   screens and formatters, then measure through the first real changed line
   for both the checkout and the archive. Keep help and version independent
   of the UI. Keep source fallback for other interpreters.
2. **Rapid input.** Profile row creation and layout in
   [PagedList](../src/lazysnake/ui/paged.py). Try reusing mounted rows
   across a page change. Verify mouse selection, keyboard focus, range
   selection, filtering, resize and immediate Enter or Space before comparing
   the 62-, 63- and 70-key runs again.
3. **Visible staging feedback.** Measure redraw scheduling after the verified
   status read and time spent painting the Files panel. Preserve index
   locking and the undo entry. A speculative label could misreport a failed
   Git operation.
4. **Full snapshots.** Profile subprocesses and file reads independently
   over larger trees. Preserve comparisons of raw working bytes, ignored
   paths, refs and index flags. Recheck cancellation and later editor saves
   under concurrent polling before accepting a speedup.

### Verification scope

The Linux suite at `d10cf31` passed **822 tests on each of Python 3.11.18,
3.12.16, 3.13.5 and 3.14.11** in separate clean exports. Locked sync, Ruff
lint and format checks, strict mypy, wheel and source builds passed.
The wheel installed on 3.11 and the source distribution on 3.14. The
3.14-built archive passed isolated rebase, launch, stage and undo checks
on every interpreter.

Ten real 80×24 terminal runs and a four-size Pilot run each passed 65
cycles. The terminal runs covered source on 3.14, the 3.14-built archive
on all four interpreters, matched archives on 3.11–3.13, and both installed
console commands. All checked HEAD, index lock cleanup and `git fsck`.
Three further passes of 118 tests each covered cancellation, concurrent
polling, stale reviews and undo.

Two additional terminal scenarios ran on source and the portable archive
under each Python version. While confirmation was open, an external edit
changed a file and created a neighbor. Undo and redo restored only the
reviewed index entry. Staging the neighbor externally blocked a subsequent
undo. In the other scenario, a later save to a newly ignored file blocked
full undo and preserved both the hidden file and the ignore rule.

The [manual CI workflow](../.github/workflows/ci.yml) had no run for
`d10cf31` at verification. The [earlier successful run](https://github.com/vkeerthivikram/lazysnake/actions/runs/52155575031)
covered `38efa65` across Ubuntu, macOS and Windows, with all eight jobs green.
Windows and macOS still need a fresh run on the updated code.

<details>
<summary>Earlier measurements, profiles and rejected experiments</summary>

### Cloud checkpoint on 2026-12-27

LazySnake `a8c4950` compared with the LazyGit v0.69.0 Linux release
(`2edbc5edcdf0fe93cdb046454191a621ed71dcbb`). Debian 13 x86-64,
CPython 3.14.10, Textual 8.2.8, Git 2.56.1. Ran the terminal script above
with the same archive built from this revision via `--zipapp dist/lazysnake.pyz`.
Used default counts, 500 commits and 125×42 for each of the three scenarios.
Each invocation exited 0. Startup has six observations per client per scenario.
Action medians use 18 observations per direction. Ratios are LazySnake elapsed
time divided by LazyGit elapsed time. A 90% speed target corresponds to at
most 1.11× elapsed time. Lower is better.

| Scenario and endpoint | LazyGit ms | Source ms | Source ratio | Archive ms | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single file startup | 92.1 | 705.3 | 7.66× | 628.1 | 6.82× |
| Stage to index | 7.6 | 11.5 | 1.51× | 11.6 | 1.53× |
| Unstage to index | 9.1 | 12.9 | 1.42× | 11.5 | 1.26× |
| Two files startup | 99.8 | 566.8 | 5.68× | 630.0 | 6.31× |
| Next to changed line | 8.2 | 22.4 | 2.73× | 22.4 | 2.73× |
| Previous to changed line | 10.6 | 23.9 | 2.25× | 18.9 | 1.78× |
| Long diff startup | 66.8 | 544.7 | 8.15× | 552.4 | 8.27× |
| Next to long diff | 9.5 | 26.7 | 2.81× | 26.5 | 2.79× |
| Previous to short diff | 8.1 | 21.3 | 2.63× | 22.1 | 2.73× |

The headless script at the same revision with `--samples 10` exited 0.
After imports, one startup took 204.0 ms. Medians including paint were
55.5 ms for staging, 53.7 ms for unstaging and 35.5 ms for forced refresh.
The unchanged poll took 6.1 ms. These are separate LazySnake measurements.
The terminal index benchmark excludes redraw and cannot establish paint parity.

**Performance roadmap.** Profile Python and Textual imports separately from
mounting lists and the first Git status. Measure the input-to-diff path with
both short and long changes, distinguishing subprocess time from frame
scheduling. Keep real index checks, cancellation cleanup and undo validation
in place. Repeat paired runs after each change and measure additional
repository sizes before drawing broader conclusions. Shared cloud CPU load
varies between sessions. These samples miss the 90% target in every row.

### Larger repositories and visible staging feedback

Repeated the comparison on `181a9d6` in the same environment with the same
release, terminal, session counts and action counts. The two larger scenarios
add `--commits 5000 --extra-files 1000` for 1,002 tracked files in total.
All five comparisons exited 0. Status measures the first matching label,
while index measures the changed blob ID. Times and elapsed ratios are medians
and ratios of the reported medians, respectively.

| Scenario and endpoint | LazyGit ms | Source ms | Source ratio | Archive ms | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single file startup | 84.4 | 720.1 | 8.53× | 781.0 | 9.25× |
| Stage to index | 6.5 | 10.2 | 1.57× | 9.7 | 1.49× |
| Unstage to index | 6.7 | 11.0 | 1.64× | 9.7 | 1.45× |
| Stage to status | 9.6 | 41.3 | 4.30× | 40.4 | 4.21× |
| Unstage to status | 9.1 | 41.1 | 4.52× | 40.9 | 4.49× |
| Two files startup | 78.0 | 746.2 | 9.57× | 912.4 | 11.70× |
| Next to changed line | 8.9 | 19.8 | 2.22× | 21.7 | 2.44× |
| Previous to changed line | 11.1 | 17.8 | 1.60× | 20.3 | 1.83× |
| Long diff startup | 84.1 | 682.7 | 8.12× | 863.0 | 10.26× |
| Next to long diff | 10.1 | 26.7 | 2.64× | 30.0 | 2.97× |
| Previous to short diff | 8.0 | 23.8 | 2.98× | 27.7 | 3.46× |
| Larger repository startup | 100.1 | 590.7 | 5.90× | 811.6 | 8.11× |
| Large stage to index | 8.2 | 12.0 | 1.46× | 12.2 | 1.49× |
| Large unstage to index | 11.3 | 12.6 | 1.12× | 14.4 | 1.27× |
| Large stage to status | 12.4 | 46.7 | 3.77× | 44.1 | 3.56× |
| Large unstage to status | 16.2 | 43.5 | 2.69× | 40.2 | 2.48× |
| Larger navigation startup | 102.5 | 556.5 | 5.43× | 693.1 | 6.76× |
| Large next to changed line | 12.9 | 26.4 | 2.05× | 28.1 | 2.18× |
| Large previous to changed line | 10.6 | 24.9 | 2.35× | 25.6 | 2.42× |

Source staging took another 31 ms between the two median endpoints in
the smaller repository. The separate ten-sample headless run exited 0,
with 40.0 ms stage and 38.4 ms unstage including paint, 33.3 ms forced
refresh and 6.7 ms unchanged poll. One startup after imports took 132.1 ms.
Even the closest result, large unstage to index at 1.12×, missed the
90% target. Repeated navigation includes return visits to the same files.
Measure cold visits separately before generalizing to longer file lists.

### First visits, return visits and staging feedback

Repeated the five scenarios above on `34d9b51` and added a sixth with
`--walk --reps 10`. All exited 0, including the source and portable archive
checks against the same LazyGit v0.69.0 binary. The walk used 500 commits,
13 tracked files and 11 changes. Each client started six times. There were
60 samples in each direction for the walk and 18 for each other action.
All terminal sizes, software versions, settling periods and order rotation
were unchanged. The ratios below use the displayed median milliseconds.

| Scenario and endpoint | LazyGit ms | Source ms | Source ratio | Archive ms | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single file startup | 66.6 | 631.6 | 9.48× | 602.8 | 9.05× |
| Stage to index | 5.7 | 7.8 | 1.37× | 8.3 | 1.46× |
| Unstage to index | 6.6 | 9.2 | 1.39× | 9.0 | 1.36× |
| Stage to status | 8.9 | 28.2 | 3.17× | 27.8 | 3.12× |
| Unstage to status | 9.4 | 30.8 | 3.28× | 27.6 | 2.94× |
| Two files startup | 65.6 | 581.1 | 8.86× | 659.6 | 10.05× |
| Next to changed line | 8.3 | 16.0 | 1.93× | 16.2 | 1.95× |
| Previous to changed line | 7.2 | 10.1 | 1.40× | 14.2 | 1.97× |
| Long diff startup | 72.7 | 595.8 | 8.20× | 639.0 | 8.79× |
| Next to long diff | 9.5 | 22.5 | 2.37× | 26.0 | 2.74× |
| Previous to short diff | 7.9 | 17.6 | 2.23× | 19.9 | 2.52× |
| Larger repository startup | 79.2 | 528.9 | 6.68× | 637.8 | 8.05× |
| Large stage to index | 10.9 | 14.6 | 1.34× | 12.6 | 1.16× |
| Large unstage to index | 9.2 | 13.3 | 1.45× | 12.2 | 1.33× |
| Large stage to status | 13.8 | 39.3 | 2.85× | 33.7 | 2.44× |
| Large unstage to status | 12.1 | 36.9 | 3.05× | 35.1 | 2.90× |
| Larger navigation startup | 78.1 | 522.1 | 6.69× | 680.4 | 8.71× |
| Large next to changed line | 9.4 | 17.0 | 1.81× | 14.7 | 1.56× |
| Large previous to changed line | 8.4 | 10.6 | 1.26× | 12.5 | 1.49× |
| Eleven edited files startup | 67.7 | 599.8 | 8.86× | 713.7 | 10.54× |
| First visit via j | 7.7 | 17.3 | 2.25× | 18.2 | 2.36× |
| Return via k | 7.8 | 16.2 | 2.08× | 17.6 | 2.26× |

No median met the 90% goal. The closest was the archive's large stage
to index at 86.5% of LazyGit speed. Source startup was still 6.68–9.48×
as long. Returning over a longer list also cost more than alternating
between two files. The eight-entry preview cache is cleared on status
refresh, so a return visit can still require a Git read.

A separate source experiment alternated the previous build, the updated
build twice and the previous build again. Each batch ran three sessions
of five stage/unstage pairs against the same release. Grouping the command
log repaint with status for up to 6 ms reduced median time to the stage
label from 35.5 to 27.0 ms and to the unstage label from 39.0 to 29.8 ms
across 30 pairs per build. CPU load varied. The matching header can still
precede the updated diff.

The ten-sample headless check on `34d9b51` exited 0. Median stage and
unstage including paint took 42.4 and 47.9 ms, unchanged poll 5.5 ms and
forced refresh 44.3 ms. One startup after imports took 173.4 ms. These
measurements exclude interpreter startup and imports.

**Next measurements.** Separate interpreter startup, framework imports,
UI construction and initial diff delivery. Profile the first visit to each
file under sustained input and measure the cost of preparing long diffs.
Investigate additional layout passes after the status label appears. Keep
the writer lock, post-action checks and stale patch validation enabled.
Full-checkpoint raw file reads need separate measurement on large trees.

### Startup profile and full-checkpoint cost

A diagnostic launcher at `7d567e1` recorded six fresh source launches in
the navigation fixture. Median time importing Textual's App was 165.1 ms.
Asyncio and the Git runner took 66.9 ms together and the remaining UI
imports took 59.7 ms. Repository discovery took 3.5 ms. From scheduling
the first refresh to handing the diff to its widget took 79.0 ms. These
are instrumented intervals, measured separately from the paired terminal
benchmark. Waiting up to 16 ms at mount for a first preview made little
difference in a separate 12-start comparison per build (509.7 versus
505.9 ms). That change was discarded.

At `de6b911`, ran `scripts/benchmark_actions.py --samples 10 --checkpoints`
with and without `--extra-files 1000` on the same Linux host. Both runs
exited 0. They used 500 commits and default CPU affinity. Times are median
milliseconds. Full capture includes hashing working files before filters.
Verification measures another full capture and the check for intervening
edits or ignored path collisions in an unchanged fixture. These measurements
run after the UI exits. Ordinary staging uses an index-only checkpoint.

| LazySnake operation | 2 tracked files | 1,002 tracked files |
| --- | ---: | ---: |
| Unchanged status poll | 4.4 | 6.8 |
| Forced refresh including paint | 27.3 | 51.9 |
| Stage including paint | 35.6 | 73.7 |
| Unstage including paint | 33.8 | 64.0 |
| Full capture | 34.9 | 74.9 |
| Capture and verify | 38.9 | 88.4 |

A separate paired run at `de6b911` used CPU affinity 0–1 for all three
clients to reduce process pressure. The 500-commit index scenario exited
0 with the same release, 125×42 terminal, six sessions and 18 action
pairs per client. The host had limited process slots. LazyGit did not
finish rendering the first diff in some navigation sessions. Those runs
were excluded. Use the complete six scenarios at `34d9b51` for the earlier
default-affinity comparison. The two environments should not be pooled.

| Endpoint | LazyGit ms | Source ms | Source ratio | Archive ms | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single file startup | 93.6 | 437.7 | 4.68× | 629.8 | 6.73× |
| Stage to index | 5.9 | 10.7 | 1.81× | 11.0 | 1.86× |
| Unstage to index | 7.6 | 9.5 | 1.25× | 9.2 | 1.21× |
| Stage to status | 8.7 | 32.2 | 3.70× | 30.2 | 3.47× |
| Unstage to status | 12.2 | 28.4 | 2.33× | 27.1 | 2.22× |

### Rapid navigation under process pressure

Use `scripts/compare_lazygit.py --burst --reps 70` with the pinned binary
to send 70 consecutive j keys in one write and then 70 k keys in another.
Each measurement covers the whole traversal through its destination diff.
The fixture checks that the index and edited files remain unchanged.
An exclusive preview worker alone could leave cancelled Git children
exiting as new readers started. A shared lock now waits for that cleanup
and lets superseded selections drop out of the queue.

A source-only diagnostic with 500 commits and 73 tracked files previously
hit process exhaustion during the return traversal. With serialization,
four 125×42 sessions exited successfully (median 364.2 ms forward and
449.5 ms back). These are stress-test results on the constrained host,
without a paired LazyGit timing.

### Paired terminal checkpoint at `38efa65`

After a Cloud worker restart restored process capacity, all six scenarios
from `34d9b51` and the 70-key burst exited 0. The same software, 125×42
terminal, six alternating sessions per client, fixtures and sample counts
were used. Each burst session measured one complete traversal per direction.
Times are median milliseconds. Ratios divide elapsed time by LazyGit's
time using the displayed values. Treat the earlier constrained diagnostic
separately.

| Scenario and endpoint | LazyGit ms | Source ms | Source ratio | Archive ms | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single file startup | 72.8 | 620.0 | 8.52× | 626.1 | 8.60× |
| Stage to index | 5.6 | 8.4 | 1.50× | 8.0 | 1.43× |
| Unstage to index | 6.1 | 10.8 | 1.77× | 9.7 | 1.59× |
| Stage to status | 8.4 | 31.4 | 3.74× | 27.8 | 3.31× |
| Unstage to status | 8.9 | 30.9 | 3.47× | 30.5 | 3.43× |
| Two files startup | 69.7 | 554.9 | 7.96× | 668.8 | 9.60× |
| Next to changed line | 9.4 | 17.7 | 1.88× | 12.7 | 1.35× |
| Previous to changed line | 9.0 | 12.5 | 1.39× | 11.8 | 1.31× |
| Long diff startup | 82.3 | 568.0 | 6.90× | 631.6 | 7.67× |
| Next to long diff | 10.4 | 18.0 | 1.73× | 19.1 | 1.84× |
| Previous to short diff | 9.2 | 15.1 | 1.64× | 18.6 | 2.02× |
| Larger repository startup | 78.3 | 488.9 | 6.24× | 615.9 | 7.87× |
| Large stage to index | 7.8 | 14.3 | 1.83× | 12.1 | 1.55× |
| Large unstage to index | 10.1 | 12.1 | 1.20× | 12.2 | 1.21× |
| Large stage to status | 10.8 | 34.4 | 3.19× | 38.4 | 3.56× |
| Large unstage to status | 13.4 | 35.4 | 2.64× | 35.7 | 2.66× |
| Larger navigation startup | 76.7 | 510.0 | 6.65× | 629.5 | 8.21× |
| Large next to changed line | 9.9 | 14.4 | 1.45× | 16.2 | 1.64× |
| Large previous to changed line | 8.1 | 11.6 | 1.43× | 12.4 | 1.53× |
| Eleven edited files startup | 79.9 | 554.2 | 6.94× | 696.4 | 8.72× |
| First visit via j | 8.1 | 18.5 | 2.28× | 17.8 | 2.20× |
| Return via k | 8.5 | 16.4 | 1.93× | 17.1 | 2.01× |
| Burst startup | 79.4 | 618.4 | 7.79× | 707.2 | 8.91× |
| 70 keys forward | 12.4 | 185.2 | 14.94× | 175.2 | 14.13× |
| 70 keys back | 12.3 | 221.4 | 18.00× | 195.7 | 15.91× |

The closest result was large unstage to index at 83.5% of LazyGit speed
for source. All medians missed the 90% goal. Startup and rapid navigation
showed the largest relative gaps. A separate instrumented source run
counted 143 file-list index notifications and five preview reads for 140
keys including the initial render. Measure the cost of styling intermediate
rows before changing input dispatch. Keep every cursor move, range and
history entry, and verify the destination before staging.

### Coalescing file highlights

On a different Linux Cloud worker with CPython 3.14.11, Git 2.56.1 and
Textual 8.2.8, four batches ran in baseline, changed, changed, baseline
order. Each paired three source sessions with the pinned LazyGit release
using the same 125×42 terminal and `--burst --reps 70` fixture. All exited
0. The baseline was `d4b5651`. With one pending style update per row,
the selection changes immediately, while a row visited and left within
one event-loop turn can skip styling the intermediate state.

| 70-key traversal | Baseline ms | Changed ms | LazyGit in changed batches ms | Changed ratio |
| --- | ---: | ---: | ---: | ---: |
| Forward | 298.85 | 206.90 | 19.30 | 10.72× |
| Back | 360.35 | 250.40 | 19.75 | 12.68× |

These are medians of six one-decimal samples per direction and build.
The source improvement was about 31% both ways. Timing varied across
sessions. Keep these results separate from the other worker. Page
remounting and per-key event processing still need work. Tests cover
the highlight after crossing pages and queuing Space immediately after
a direction change, including undo after another edit.

### Paired terminal checkpoint at `186d606`

On the second Debian 13 x86-64 Cloud worker, repeated all seven
`38efa65` scenarios using Python 3.14.11, Textual 8.2.8 and Git 2.56.1
with the checksum-verified LazyGit v0.69.0 Linux x86-64 release
(`2edbc5edcdf0fe93cdb046454191a621ed71dcbb`). Each command exited 0.
The terminal was 125×42 for every client. Each scenario used six sessions
per client in alternating order. Walk measured 60 steps per direction,
burst six complete 70-key traversals per direction, and the other scenarios
18 samples per action. Ratios use the displayed medians. Measurements
from different Cloud workers are not directly comparable.

| Scenario and endpoint | LazyGit ms | Source ms | Source ratio | Archive ms | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single file startup | 87.9 | 800.7 | 9.11× | 823.9 | 9.37× |
| Stage to index | 6.3 | 10.4 | 1.65× | 11.3 | 1.79× |
| Unstage to index | 8.7 | 10.5 | 1.21× | 10.6 | 1.22× |
| Stage to status | 10.7 | 47.4 | 4.43× | 38.2 | 3.57× |
| Unstage to status | 11.7 | 40.6 | 3.47× | 38.8 | 3.32× |
| Two files startup | 85.2 | 665.3 | 7.81× | 895.8 | 10.51× |
| Next to changed line | 11.3 | 21.7 | 1.92× | 18.4 | 1.63× |
| Previous to changed line | 13.1 | 15.2 | 1.16× | 18.5 | 1.41× |
| Long diff startup | 172.8 | 880.8 | 5.10× | 997.0 | 5.77× |
| Next to long diff | 20.2 | 35.4 | 1.75× | 33.9 | 1.68× |
| Previous to short diff | 19.9 | 29.5 | 1.48× | 31.1 | 1.56× |
| Larger repository startup | 153.0 | 721.9 | 4.72× | 883.0 | 5.77× |
| Large stage to index | 15.7 | 16.5 | 1.05× | 14.1 | 0.90× |
| Large unstage to index | 14.2 | 14.5 | 1.02× | 16.0 | 1.13× |
| Large stage to status | 18.9 | 60.1 | 3.18× | 59.1 | 3.13× |
| Large unstage to status | 19.2 | 53.3 | 2.78× | 56.2 | 2.93× |
| Larger navigation startup | 84.1 | 712.8 | 8.48× | 900.5 | 10.71× |
| Large next to changed line | 16.4 | 24.0 | 1.46× | 21.8 | 1.33× |
| Large previous to changed line | 18.9 | 18.2 | 0.96× | 20.1 | 1.06× |
| Eleven edited files startup | 79.2 | 842.8 | 10.64× | 969.8 | 12.24× |
| First visit via j | 11.3 | 26.3 | 2.33× | 25.9 | 2.29× |
| Return via k | 13.2 | 23.5 | 1.78× | 25.4 | 1.92× |
| Burst startup | 95.4 | 1196.1 | 12.54× | 1179.1 | 12.36× |
| 70 keys forward | 29.0 | 303.6 | 10.47× | 276.1 | 9.52× |
| 70 keys back | 19.7 | 358.8 | 18.21× | 369.5 | 18.76× |

On the 5,000-commit, 1,002-file fixture, source index publication reached
95.2% of LazyGit speed for stage and 97.9% for unstage. Archive stage and
both clients' previous-file navigation also met the 90% target on that
fixture. No other endpoint did. This result varied between machines and
runs, including for the baseline client. It does not imply overall speed
parity. In particular the status label took 2.78–4.43× as long for source
and first visits still require a Git read.

The separate headless ten-sample run with `--checkpoints` exited 0. Median
unchanged poll, forced refresh, stage and unstage including paint took 7.1,
99.9, 99.4 and 92.1 ms respectively. Full capture and capture plus verify
took 65.9 and 72.0 ms. This predates the tracked ignored entry check.
The next priorities are measuring redundant layout work after publication,
page construction on sustained navigation and startup imports. Repeat the
comparison after each change with the index lock and undo guards enabled.

### Large untracked previews

Use `scripts/compare_lazygit.py --untracked-lines 100000` with the pinned
release. The 500-commit fixture keeps both tracked files clean and adds
two untracked files with one and 100,000 lines respectively. Each step
waits for the destination's distinctive text in the terminal. After exit
the harness checks both new files, sample.txt and the staged diff.

On the second Cloud worker described above, four alternating batches used
the same benchmark on `45ae595` and the preview change. The order was
baseline, changed, changed, baseline. Each batch paired three sessions
per client with three forward and return visits per session. All exited 0.
The medians below use six starts and 18 visits per build. Compare each
build to its own LazyGit timings because host load varied.

| Endpoint | LazyGit before ms | Source before ms | Ratio | LazyGit after ms | Source after ms | Ratio |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Startup to one-line file | 163.55 | 1044.05 | 6.38× | 106.60 | 900.55 | 8.45× |
| Next to 100,000 lines | 26.70 | 220.00 | 8.24× | 24.80 | 53.10 | 2.14× |
| Return to one line | 16.35 | 69.95 | 4.28× | 15.25 | 40.55 | 2.66× |

Large preview elapsed time fell about 76%. The display still retains
2,000 lines, truncates overlong lines at 4,096 characters and reports
the exact omitted count. Counting continues in blocks and checks for
cancellation between reads. Non-wrapping previews now defer Textual strip
allocation until rows are viewed. The total still includes a file scan,
row formatting, scroll extent calculation and terminal paint. Startup
varied considerably and no startup improvement is inferred from this run.

### Keyboard scrolling after `c28318e`

A diagnostic CPU profile of 140 keyboard movements showed repeated
ListView scroll calculations, layout and rendering. The Files panel now
updates the selection, ranges and jump history synchronously while
combining the scroll and highlight work for pending keys on the same page.
Page crossings and mouse jumps still use the normal ListView path.
[Input tests](../tests/test_startup.py) check the selected row and preview,
an immediate stage and undo, ranges and a direct selection before repaint.

On the second Cloud worker, ran eight batches of `--burst --reps 70 --runs 3`
against the pinned Linux release. A was `c28318e`, B included the scroll
change. Batch order was ABBA then BAAB. All eight exited 0. Medians in
milliseconds cover 12 source and 12 LazyGit sessions per build. Each
direction is one write of 70 keys through the destination's changed line.

| Endpoint | LazyGit A | Source A | Ratio A | LazyGit B | Source B | Ratio B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Startup | 70.90 | 787.95 | 11.11× | 75.35 | 759.75 | 10.08× |
| Forward | 15.95 | 188.25 | 11.80× | 14.50 | 135.80 | 9.37× |
| Back | 19.60 | 254.95 | 13.01× | 16.80 | 198.10 | 11.79× |

Source elapsed time fell 28% forward and 22% back. LazyGit also varied.
Changing pages still creates a fresh set of mounted widgets and Textual
still dispatches each key. Both directions remain well below 90% of
LazyGit's measured speed.

### Stage and unstage layout after `7e954e0`

On the same second worker, a separate diagnostic counted Textual screen
layout passes while running seven headless stage/unstage pairs. The status
widget requested layout for every count change. Skipping this alone left a
layout per action because the command log also grew. With both changes,
13 of the 14 actions avoided a full layout. Counts that may wrap and long
or cleared log output still request layout. [Rendering tests](../tests/test_startup.py)
cover resize, scrollbar range, wrapped headers and clearing the log.

Four ABBA batches of three sessions with six pairs per session used the
standard 500-commit fixture and the pinned Linux release. All exited 0.
A was `7e954e0`, B used the layout change. Numbers are median milliseconds
across six launches and 36 samples per operation. The first experiment
that still requested layout took 27.85/33.25 ms to show stage/unstage,
versus 27.50/31.50 ms for its baseline, and was discarded.

| Endpoint | LazyGit A | Source A | Ratio A | LazyGit B | Source B | Ratio B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Startup | 90.05 | 688.50 | 7.65× | 58.90 | 672.25 | 11.41× |
| Stage to index | 6.45 | 7.15 | 1.11× | 4.45 | 6.80 | 1.53× |
| Unstage to index | 7.40 | 8.05 | 1.09× | 5.90 | 8.60 | 1.46× |
| Stage to status | 10.35 | 28.50 | 2.75× | 7.55 | 27.20 | 3.60× |
| Unstage to status | 10.85 | 30.50 | 2.81× | 9.40 | 28.25 | 3.01× |

The relative timings varied with host load. This change only affects
rendering. The index and checkpoint logic stayed the same. A separate
headless ABBA run measured parent process CPU with `time.process_time()`
from posting Space until the updated diff passed the paint check in
`benchmark_actions.py`. Four runs of 20 pairs gave 40 samples per action
per build. Median CPU fell from 30.98 to 29.76 ms for stage and from
34.27 to 31.31 ms for unstage. These exclude child CPU and are separate
from the terminal timings. Status still needs a Git read and a Textual
frame after publication.

### Cancellable untracked formatting after `037e617`

Reading a file in a thread still left tab expansion, control escaping and
width calculation on the UI thread. The same worker now does both jobs,
checking cancellation between retained rows. Printable ASCII tabs use
eight-column stops including the line number. Wide text still uses Rich.
[Tests](../tests/test_fixes.py) cover navigation during formatting, stopping
mid-file, width, controls and stale links.

A separate CPU diagnostic ran the old and new formatters in ABBA order
on Python 3.14.11. Each process formatted 2,000 rows, numbered 0 through
1,999, with five fields (`rowN`, `demo`, `alpha`, `beta`, `end`) and a reported
total of 100,000 lines. Measured `time.process_time()` around formatting
and calculating the maximum display width, discarding one warm-up then
retaining five samples per separator in each process. Output digests
and widths matched (39 cells with spaces, 51 with tabs). Median CPU for
ten samples per build fell from 155.16 to 16.70 ms for tab-separated text
and 13.11 to 7.75 ms with spaces. This excludes file I/O and terminal output.
Use `--untracked-lines 100000 --untracked-tabs` for the separate terminal
comparison. The benchmark also checks final porcelain status and lock cleanup.

### Paired terminal checkpoint at `4842ce0`

Eight scenarios on the second Debian 13 x86-64 Cloud worker used source
and portable builds from `4842ce0fcf08e9115dbe623af4dc4fab4609874a`,
Python 3.14.11, Textual 8.2.8, Git 2.56.1 and the checksum-verified
LazyGit v0.69.0 Linux release `2edbc5edcdf0fe93cdb046454191a621ed71dcbb`.
All scenarios exited 0. Checked 144 sessions and 1,404 sample values
against the recorded medians and alternating client order. Each measurement
uses the same terminal, files, history and input within a scenario.

The table gives median milliseconds in a 125×42 PTY. Ratios divide
each displayed LazySnake median by the corresponding LazyGit median.
Lower is faster. The 90% speed target requires a time ratio at or below
1/0.90, approximately 1.111. This run did not reach it at any endpoint.

| Scenario and endpoint | LazyGit ms | Source ms | Source ratio | Archive ms | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single file startup | 54.1 | 708.8 | 13.10× | 783.5 | 14.48× |
| Stage to index | 4.9 | 7.2 | 1.47× | 6.9 | 1.41× |
| Unstage to index | 6.1 | 7.7 | 1.26× | 7.7 | 1.26× |
| Stage to status | 7.1 | 27.1 | 3.82× | 27.4 | 3.86× |
| Unstage to status | 9.1 | 28.6 | 3.14× | 26.7 | 2.93× |
| Two files startup | 65.0 | 705.0 | 10.85× | 789.7 | 12.15× |
| Next to changed line | 9.1 | 18.0 | 1.98× | 15.6 | 1.71× |
| Previous to changed line | 8.2 | 14.5 | 1.77× | 17.9 | 2.18× |
| Long diff startup | 67.3 | 723.0 | 10.74× | 938.7 | 13.95× |
| Next to long diff | 10.2 | 26.8 | 2.63× | 24.2 | 2.37× |
| Previous to short diff | 10.4 | 25.5 | 2.45× | 24.0 | 2.31× |
| Larger repository startup | 123.4 | 672.8 | 5.45× | 805.2 | 6.53× |
| Large stage to index | 9.6 | 13.4 | 1.40× | 12.3 | 1.28× |
| Large unstage to index | 10.6 | 12.4 | 1.17× | 12.8 | 1.21× |
| Large stage to status | 12.7 | 42.1 | 3.31× | 41.4 | 3.26× |
| Large unstage to status | 13.2 | 41.5 | 3.14× | 39.0 | 2.95× |
| Larger navigation startup | 67.1 | 633.8 | 9.45× | 872.0 | 13.00× |
| Large next to changed line | 10.9 | 20.1 | 1.84× | 16.0 | 1.47× |
| Large previous to changed line | 9.9 | 14.0 | 1.41× | 13.9 | 1.40× |
| Eleven edited files startup | 107.0 | 972.1 | 9.09× | 1095.6 | 10.24× |
| First visit via j | 12.2 | 28.5 | 2.34× | 25.8 | 2.11× |
| Return via k | 11.4 | 24.8 | 2.18× | 23.7 | 2.08× |
| Burst startup | 122.8 | 1168.6 | 9.52× | 1367.3 | 11.13× |
| 70 keys forward | 20.4 | 190.2 | 9.32× | 192.7 | 9.45× |
| 70 keys back | 18.1 | 280.9 | 15.52× | 312.7 | 17.28× |
| Untracked startup | 83.3 | 656.0 | 7.88× | 1001.4 | 12.02× |
| Next to 100,000 lines | 21.4 | 40.3 | 1.88× | 43.0 | 2.01× |
| Return to one line | 8.8 | 34.1 | 3.88× | 32.0 | 3.64× |

The closest result was source unstage on 5,000 commits and 1,002 tracked
files, at 85.5% of LazyGit's measured speed. A prior run reached the
target on that fixture, but it did not reproduce here. The separate
ten-sample headless check exited 0. Median unchanged poll, forced refresh,
stage and unstage through paint took 4.4, 28.2, 34.3 and 63.2 ms. Full
capture took 32.0 ms. A new capture plus verification took 33.8 ms.


### Measuring tabbed previews and return visits

Two experiments on the second Cloud worker used separate disposable
500-commit repositories, a one-line untracked file and another untracked
file of 100,000 lines. Every batch included three runs per client in
alternating order with three forward and three return steps per session.
For each comparison, four batches in ABBA order gave six starts and 18
steps per direction per build. The tabbed fixture uses five ASCII fields
after the initial marker. All twelve batches exited 0.

First, A used `037e617` and B used `644b4cd`, with the same benchmark
script from B. Then A used `dffe7dd` and B used the preview rendering
change in `d10cf31`. B shares style resolution during one frame, updates a fixed
scrollbar's range without laying out the whole screen when the lines fit,
and lets a fast file read share a frame with the cursor. Slow reads
still release the frame after six milliseconds. The
[navigation tests](../tests/test_navigation.py) cover wide and tall
previews, a resize, returning from a scrolled view, and entering a
preview before Git finishes reading it.

| Fixture and direction | LazyGit A ms | Source A ms | Ratio A | LazyGit B ms | Source B ms | Ratio B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Worker, tabbed forward | 28.35 | 95.60 | 3.37× | 23.25 | 38.15 | 1.64× |
| Worker, tabbed back | 7.75 | 26.45 | 3.41× | 7.95 | 33.80 | 4.25× |
| Rendering, tabbed forward | 23.10 | 45.65 | 1.98× | 21.85 | 45.55 | 2.08× |
| Rendering, tabbed back | 10.45 | 33.90 | 3.24× | 8.20 | 19.00 | 2.32× |
| Rendering, plain forward | 15.35 | 32.20 | 2.10× | 14.85 | 22.55 | 1.52× |
| Rendering, plain back | 7.10 | 31.35 | 4.42× | 7.15 | 16.95 | 2.37× |

The worker reduced time to the tabbed file, but the return got slower.
The next change addressed the return. Tabbed forward time was essentially
unchanged in the rendering comparison. All measurements include reading
the files again. There is no fixture-specific preview cache.

### Paired terminal checkpoint at `dffe7dd`

Repeated the same eight scenarios as `4842ce0` with the additional tabbed
preview, now also checking repository status and lock cleanup after every
client. All nine scenarios exited 0. Verified 162 sessions and 1,530 sample
values. One endpoint reached 90% in this run, source unstage in the large
fixture, at 91.5% of LazyGit speed. Visible status remained slower.

| Scenario and endpoint | LazyGit ms | Source ms | Source ratio | Archive ms | Archive ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single file startup | 62.1 | 551.0 | 8.87× | 642.8 | 10.35× |
| Stage to index | 4.5 | 6.7 | 1.49× | 6.8 | 1.51× |
| Unstage to index | 5.5 | 7.8 | 1.42× | 8.2 | 1.49× |
| Stage to status | 6.8 | 24.1 | 3.54× | 26.6 | 3.91× |
| Unstage to status | 8.3 | 25.0 | 3.01× | 27.1 | 3.27× |
| Two files startup | 52.7 | 532.0 | 10.09× | 626.3 | 11.88× |
| Next to changed line | 8.4 | 14.7 | 1.75× | 15.2 | 1.81× |
| Previous to changed line | 8.1 | 12.5 | 1.54× | 15.3 | 1.89× |
| Long diff startup | 60.4 | 569.8 | 9.43× | 807.0 | 13.36× |
| Next to long diff | 9.0 | 25.6 | 2.84× | 24.2 | 2.69× |
| Previous to short diff | 8.5 | 19.2 | 2.26× | 24.0 | 2.82× |
| Larger repository startup | 69.9 | 542.0 | 7.75× | 680.8 | 9.74× |
| Large stage to index | 7.6 | 11.7 | 1.54× | 11.1 | 1.46× |
| Large unstage to index | 8.6 | 9.4 | 1.09× | 11.1 | 1.29× |
| Large stage to status | 9.7 | 36.4 | 3.75× | 34.6 | 3.57× |
| Large unstage to status | 12.8 | 30.2 | 2.36× | 29.7 | 2.32× |
| Larger navigation startup | 57.5 | 598.7 | 10.41× | 648.4 | 11.28× |
| Large next to changed line | 8.3 | 16.9 | 2.04× | 16.3 | 1.96× |
| Large previous to changed line | 9.7 | 14.6 | 1.51× | 13.6 | 1.40× |
| Eleven edited files startup | 65.1 | 627.7 | 9.64× | 645.5 | 9.92× |
| First visit via j | 7.2 | 17.4 | 2.42× | 17.2 | 2.39× |
| Return via k | 7.0 | 15.6 | 2.23× | 15.9 | 2.27× |
| Burst startup | 77.8 | 851.0 | 10.94× | 884.5 | 11.37× |
| 70 keys forward | 16.9 | 148.3 | 8.78× | 166.5 | 9.85× |
| 70 keys back | 16.5 | 213.5 | 12.94× | 222.5 | 13.48× |
| Untracked startup | 70.8 | 644.2 | 9.10× | 732.5 | 10.35× |
| Next to 100,000 lines | 16.6 | 33.2 | 2.00× | 32.7 | 1.97× |
| Return to one line | 7.4 | 30.4 | 4.11× | 28.7 | 3.88× |
| Tabbed file startup | 58.9 | 553.5 | 9.40× | 660.6 | 11.22× |
| Next to 100,000 tab-separated lines | 21.1 | 39.8 | 1.89× | 37.3 | 1.77× |
| Return from tabbed file | 9.8 | 27.2 | 2.78× | 31.5 | 3.21× |

In the separate ten-sample headless run, median poll, forced refresh, stage
and unstage through paint took 4.1, 28.0, 32.8 and 42.7 ms. Capture and a
new capture plus verification took 32.9 and 32.8 ms respectively.

</details>
