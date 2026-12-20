# WSL responsiveness, 19 December 2026

## Activation

Reload the linked Windows configuration once with Ctrl+Shift+R when
convenient. The existing snapshot writer can finish its normal 30 minute
lifetime. Until its replacement starts, the new GUI recognises the old
format and keeps using direct reads for the new fields. No WSL shutdown,
SSH restart, VM settings change or pane restart is needed.

For the standalone Ubuntu shell, preview with
`wsl/install-fleet-zsh --speed --dry-run` and apply with
`wsl/install-fleet-zsh --speed`. The installer checks the expected lines,
parses the result with zsh, prints a private backup path and replaces
~/.zshrc atomically. Open a new shell to use it. To undo, restore the
printed backup to ~/.zshrc, preserving any later local edits.

The installer leaves the launchers, suggestions, Tab completion, shell
markers and Windows command access in place. It uses Ubuntu's compinit
when available. It reads the local default nvm alias chain for an exact
installed Node version, puts its bin directory on PATH and loads nvm on
first request. Ambiguous aliases and inherited nvm paths use normal nvm
startup. For bare command names, the syntax highlighter skips mounted
Windows drives during lookup. A Windows-only command with no extension
can look unknown while typing. Explicit filenames such as powershell.exe
and command execution still use the complete PATH.

## Evidence and decisions

The Windows GUI timing log showed 12,000 tab-title events in some 10 second
periods, a 168 ms actions.d scan and a 9.1 second status callback during
a burst of overlapping ticks. Event timings include waiting on the GUI.
The nested helper times overlap and cannot be added. WSL also showed bursts
of writeback pressure during other work. No other job was altered.

The Windows fancy bar now checks only the current tab's panes on a cache
hit. Shared words from a different tab can catch up on the next status
heartbeat. Detailed event timing is opt-in with WEZTERM_TIMING=1 in the GUI
process environment at launch. The fallback timer rearms after completion.
The moving WSL snapshot supplies the queue hint, colours and account limits
together. A direct poke bypasses the empty hint. Only macOS uses the toast
stack, so Windows skips its directory check.

| Local test | Before | After |
| --- | ---: | ---: |
| Interactive login to prompt, median | 376 ms | 86 ms |
| Key to PTY echo, median | 6.4 ms | 2.7 ms |
| Key to PTY echo, 95th percentile | 8.9 ms | 3.9 ms |
| 12,000 Lua title cache lookups, median | 238 ms | 30 ms |

Ten alternating pairs of disposable zsh login shells used a scratch HOME,
copies of the installed startup files, the local nvm aliases and a warm
completion dump. Each received 15 distinct letters of an unfinished
command at 25 ms intervals. The Lua benchmark used Linux WezTerm, twenty
synthetic Windows tabs, 600 redraws and a spinning title with a fixed
clock second, three runs per version. These isolate shell and callback
costs. They omit SSH transport, Windows painting and display latency.

## Verification and next check

`python3 tests/wsl_speed.py` exercises installer safety, nvm fallback,
the real snapshot writer, timer overlap, queue hints and tab cache
invalidation in temporary homes. Linux WezTerm loaded both native and
forced Windows configurations with timing off and on. A separate disposable
PTY verified Node, npm, nvm use, Windows command lookup, unchanged PATH
after highlighting, history and completion suggestions and prompt markers.

All 28 tests in `python3 tests/fleet.py` and both speed tests passed.
The standalone shell installer passed its dry run. No edits to the live
~/.zshrc, GUI reload or input to existing sessions. The remaining check is
typing, scrolling and switching tabs on the Windows desktop during busy
output after activation. Compare Windows GUI logs under comparable load
if stalls persist.
