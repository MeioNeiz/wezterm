# Idle prompt checks on 23 December 2026

The MeioSim wake audit found that an unrestricted get-text could include lines
above the viewport. cursor_y indexes the visible pane. An older prompt could
either hide a real draft or make a blank prompt look occupied.

In fleet/codex_fleet.py, empty_composer now requests rows 0 through rows minus
one and refuses a cursor outside the pane. The state, hold and cold-session
checks still apply. No session state is inferred from the text.

The new tests in tests/send.py use an isolated mux. Before the fix an older
empty prompt allowed a paste over a simulated draft. The regression tests
cover both directions and refuse a missing or zero height. No live test paste.
MeioSim's checker separately handles a warm Claude leader with background
shells in docs/notes/meiosim-opus-coord/checker.py in that project.
