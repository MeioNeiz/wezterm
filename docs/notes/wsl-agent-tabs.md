# Background agent tabs on WSL, 19 December 2026

A direct spawn into a window selected the new tab in a private WezTerm mux.
The GUI's tabbeside action also needs to select the new tab to move it. A
later jump back could override a user switch and send typing to the agent.

With the installed WSL bridge, cc-spawn now appends agent tabs using
move-pane-to-new-tab. A waiting shell in a temporary workspace receives
the start signal through a private FIFO only after the move. A failed move
closes the shell, and a lost caller leaves a bounded wait. The agent gets
the same pane ID. No delayed tabbeside action. A quiet wz notification
points LEADER+T to the pane. Existing splits and shell tabs keep their
old behaviour. The Lua picker, saves and restore skip temporary workspaces
named __cc_spawn_ followed by ten alphanumerics.

## Verification

A private Linux WezTerm mux sampled the active tab and pane with stand-ins
for Claude and Codex. Both tests in tests/wsl_spawn.py passed, including
a different current tab, narrow split fallback, another workspace and a
failed move. Extra checks covered four simultaneous launches, a new
workspace and a foreground shell. During the concurrent check the mux
logged broken pipes. All four commands started and all four notices
arrived with focus unchanged. A simulated Windows receiver captured the
real WSL wrapper and wz notification with silent audio and no brief.

Fleet 28, WSL speed 2, bridge 14, coordinator 12 and handover 24 passed.
One sandbox-only coordinator test skipped. The picker and background
tests passed again after the final edits. Linux WezTerm loaded native
and forced Windows configurations. Bash syntax, ShellCheck warning
level and git diff --check passed.

## Activation

The linked WSL launcher applies on the next launch. Ctrl+Shift+R once
in Windows WezTerm loads the picker and save exclusions. No live session,
desktop banner or GUI reload was used in verification. At the next
authorised launch, confirm typing stays in the existing tab and Windows
shows the quiet banner.

## Recovery after the 03:18 shutdown

The previous turn had finished. The linked scripts and Lua changes survived
the restart, with no unfinished launches or leftover staging directories.
This thread resumed in pane 31. At 03:27:41 the WSL log recorded its tab
notice. A read-only Windows history check found one matching notification
with silent audio and notifications enabled. No delivery errors were logged
since the restart. The 03:28:00 focus snapshot showed a different pane and
no departure from pane 31. Sampling cannot exclude a brief switch.

Both private mux tests, the picker and notification failure tests passed
again. Native and forced Windows Lua loads, Bash syntax, ShellCheck and
git diff --check passed. No agent was relaunched or test banner sent.
Only visual confirmation of the banner and uninterrupted typing on the
desktop remains for an ordinary launch.
