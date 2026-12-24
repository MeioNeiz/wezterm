# WSL Studio, 23 December 2026

Run `cc-studio` in an existing WezTerm shell. The desktop client can stay closed.
Use `cc-studio --demo` for a disconnected walk-through, `--once` for a single frame.

| Key | Effect |
| --- | --- |
| Tab or left/right | Live, Attention, T3, Archive |
| / | Filter by project, name, folder, provider account when known or pane |
| Enter while filtering | Keep the filter. Esc clears it |
| Up/down or j/k | Select a row |
| Enter on a pane | Check the owner again, then focus the existing pane |
| Enter on a T3 thread | Open cc-t3-ui in this terminal. Ctrl+D on an empty draft returns |
| Enter on an archive | Show the cc-restore preview command. No automatic restore |
| m | Sort live or attention rows by resident memory |
| r | Read current state again |
| q | Leave Studio |

## What came from T3

Inspected the installed nightly 0.1.18-nightly.20261222.6627, its web client
(ChatView, ComposerSurface, ThreadDetailsItemsMenu), CLI help and the fleet's
T3 adapters. An isolated shell with two synthetic threads showed the conversation
list, settled work, thread transcript, project detail and composer on one screen.
A screenshot was taken after opening the tool reply. No live account or chat in it.

Studio keeps the list, selection, checkout detail and keyboard navigation together.
To give chat the whole terminal, Enter hands off to the existing full-screen client.
This reuses its queue, tool output, approval UI, drafts and connection recovery.
No extra database, provider credentials, event server or webview. The launcher
reads cc-roster and cc-t3 list --json at entry, on return from a chat and on r.
It reads archived records only on demand through fleet/archived.py. Same native
session ID in both lists means the existing pane wins. A native Claude or Codex
chat still has its own history. No T3 import, remote Mac relay or automatic wake.

The list is a snapshot. RAM is the main process's VmRSS in MiB on Linux. It
excludes child processes and counts shared pages. Never add rows to estimate
system use. Tallies and screen contents stay local. No new key bindings or hooks.

## Verification

Run `python3 -B tests/studio.py` from the WezTerm checkout. The full suite
uses tests/t3_server.py, a temporary HOME, loopback-only network namespace,
the installed T3 binary and a fake Claude. It opens a T3 thread through
Studio, reads tool output, sends one prompt, checks the reply, detaches,
returns to Studio and verifies the server received one copy. Unit coverage
includes reused panes, duplicate session IDs, account changes, no T3, memory
ordering, controls, screen widths and the archive preview. The terminal
emulator exercises the demo by keyboard. The Python 3.12 test fixture emits
a forkpty deprecation warning when the server client thread is active.

10 checks passed. The installed command listed the live roster in an isolated
PTY without any action. It used 16,668 KiB resident in that sample. The demo
image is an ANSI render from --demo --once. Windows GUI focus and a real
provider send remain untested. No WezTerm restart needed.
