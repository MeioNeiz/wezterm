# Windows scrolling, 19 December 2026

The first upward wheel event **after middle-click** took 45 timer ticks to
produce one mouse report on a captured alternate screen. That is 1.50 s at
the requested 30 Hz. Normal scrollback took 16 ticks, about 0.53 s. This
delay comes from the autoscroll accumulator. Plain wheel input outside
autoscroll skips this code.

## What the checkout requests

`wezterm.lua` sets 50,000 lines of terminal scrollback, Windows OpenGL and
a 144 fps cap (395 to 405). The preferred domain is WSL-SSH with a
WSL:Ubuntu fallback (533 to 584). Neither the cap nor the configured history
depth measures how quickly an application redraws its own transcript.

Linux WezTerm 20261113-224433-2f9851c0 `show-keys` resolved the checkout's
mouse block (1765 to 1947) with the non-macOS modifier and default bindings.
Both wheel directions matched the following routes before middle-click.

| Screen | Mouse reporting | Plain wheel binding | Alt+wheel |
| --- | --- | --- | --- |
| Normal | Off | ScrollByCurrentEventWheelDelta | Half a terminal page |
| Normal | On | None listed | PageUp or PageDown key |
| Alternate | Off | None listed | PageUp or PageDown key |
| Alternate | On | None listed | PageUp or PageDown key |

An absent binding leaves handling to WezTerm and the app. The listing cannot
show which bytes arrive or whether a page key moves history, selection or
the prompt. More terminal scrollback would not enlarge an alternate screen
app's own history.

- Codex 0.179.0 help offers `--no-alt-screen` for inline terminal history.
  Both `fleet/codex_fleet.py` and `fleet/statusline.py` supply `--no-daemon`.
  Neither forces inline mode. Use the normal row for inline output with
  reporting off. Check the screen and reporting separately in other views.
- `bin/cc-spawn` sets no Claude screen mode or scroll speed. The Lua comments
  expect fullscreen Claude Code to use the alternate screen with SGR mouse
  reporting. The Lua divisor of three is an assumption about lines per
  report, independent of any actual Claude speed. Claude 2.1.353 help did
  not list a scroll speed or fullscreen switch. No live settings inspected.

## Reproduction

`python3 tests/windows_scroll.py` passed all four binding combinations and
eight timer cases. It loads just the mouse block in a temporary home, then
runs its callbacks with a synthetic 100 by 40 pane and simulated clock.
Middle-click changed the window's wheel bindings but produced no movement
in 60 ticks at level zero. Counts below cover 300 ticks after one or twelve
upward events, equivalent to ten seconds if timers run on time.

| Screen at start | Output unit | Level 1 | Level 12 |
| --- | --- | ---: | ---: |
| Normal, either reporting state | Terminal lines requested | 19 | 1,729 |
| Alternate, reporting off | UpArrow keys | 19 | 1,729 |
| Alternate, reporting on | SGR wheel reports at column 50, row 20 | 6 | 576 |

All level 12 cases emitted on tick one. The arrow path can change prompt
history in an app that treats UpArrow that way. Changing the active pane
stopped the timer and removed the override. Switching from normal to
alternate **within the same pane** at level 12 continued sending input on
the next tick, using the reporting state from the original middle-click.
This can send arrows into a newly opened view. No app response was tested.

## Windows checks still needed

1. Compare numbered normal output, inline Codex, the usual Codex view and
   fullscreen Claude at the same viewport size. Record domain, screen and
   mouse reporting for each. Measure plain wheel first, then Alt+wheel,
   separately at idle and during output. Record rows per notch and time to
   first visible change. Use disposable test views.
2. Separately time middle-click plus one notch. If the delay matches the
   replay, consider an immediate first step and stopping on a screen change.
   If plain scrolling stalls in normal output too, compare GUI event and
   frame timings before tuning app speed or history depth.

These tests measure routing and requested output only. Physical wheel
deltas, timer jitter, SSH, Windows rendering, actual app modes and visible
movement remain unmeasured. No live pane, GUI, settings or product changes.

## Fixed, 20 December 2026

Both autoscroll issues are fixed in `wezterm.lua`. A wheel notch during autoscroll
moves one step on the next tick (at most 33 ms), and the rate takes over from there.
A screen change in the autoscrolled pane (normal to alternate or back) stops autoscroll
and gives the wheel back. `tests/windows_scroll.py` checks both: level 1 now moves on
tick 1 in every mode, and every level 12 case stops on a screen change.

## Disabled, 20 December 2026

Autoscroll is now off (`AUTOSCROLL = false` in `wezterm.lua`). Every start and stop froze
the Windows GUI for seconds. The throttle swaps the wheel bindings with
`set_config_overrides`, which evaluates the whole config again on the GUI thread: about
0.45 s an evaluation on Windows (0.6 s for the config, 0.15 s empty, through wezterm.exe
show-keys), twice per reload. Middle-click is wezterm's paste again. Alt+wheel is unchanged.
To bring it back, the throttle needs an input that does not reload, such as a key table
(Up/Down for speed, Esc to stop).
