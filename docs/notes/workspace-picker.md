# Leader+w, 23 December 2026

The picker now records the origin on opening. A quick switch before the
focused status tick used to leave an older workspace first. The isolated
Fleet.test_workspace_picker reproduced this and now passes in both directions
with the real history code. Native and forced Windows ls-fonts loads passed.
Desktop check remaining when convenient is to switch twice with Leader+w
and Enter immediately after arriving in a workspace.

## 24 December, Windows

Reproduced an older workspace coming first when a delayed focus update
landed while the selector was open. Reassert the origin immediately before
recording the destination on selection. The fixture now holds its clock
steady so the one-second digest refresh cannot undo simulated events.
Fleet.test_workspace_picker passed twice each on Linux and with the Windows
executable using a temporary WSL home in the Lua fixture. Native Linux,
forced Windows and actual Windows ls-fonts loads passed, as did diff checks.
Windows points to this checkout. No forced reload or live navigation.
Desktop check remains Ctrl+Shift+R, then switch and reopen Leader+w.

## 24 December, after the first reload

Jacob still saw the problem after a confirmed 00:41 reload. Read-only
list-clients showed a client workspace different from the focused pane's
workspace in cli list. History had default first. This observation alone
does not prove the Lua value. Simulating a stale client name reproduced
the current row coming first on Windows. The status bar history writer,
picker and same-window guard now use the window's own mux workspace.
Linux and Windows picker fixtures pass, including selection of the stale
client name as a real destination. All three config loads and scoped diff
checks passed. Jacob confirmed Leader+w works on the Windows desktop.
