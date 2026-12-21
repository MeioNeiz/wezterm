# WSL typing, 19 December 2026

An unfinished command took 6.29 ms median to echo with installed zsh and
0.12 ms with minimal zsh. Removing mounted paths saved 4.11 ms with
highlighting active and virtually nothing with it off. The installed
highlighter falls back to `type -w` for unknown commands. The interaction
and faster argument typing implicate command lookup across mounted
Windows directories. Switching suggestions to history alone did not help.
This mechanism applies at the shell prompt, outside a running TUI.

## Local echo in milliseconds

Each row pools 70 keys. Jitter is the gap from median to p95. Percentiles
use nearest rank, so p99 equals the maximum at this sample size.

| Case | Median | p95 | Jitter | Max |
| --- | ---: | ---: | ---: | ---: |
| Installed | 6.288 | 7.473 | 1.185 | 8.239 |
| Minimal | 0.121 | 0.290 | 0.169 | 0.442 |
| Without /mnt paths | 2.183 | 2.937 | 0.754 | 3.194 |
| Without highlighting | 0.803 | 1.051 | 0.248 | 1.239 |
| Without both | 0.815 | 1.284 | 0.469 | 1.447 |
| Installed after `echo ` | 1.719 | 2.734 | 1.015 | 3.416 |
| History suggestions only | 6.391 | 8.448 | 2.057 | 9.413 |
| Codex, 25 ms | 2.403 | 3.049 | 0.646 | 3.439 |
| Codex, 80 ms | 2.438 | 3.224 | 0.786 | 3.336 |

All 630 echoes arrived within 10 ms in this run. The initial shell
sample before the second restart gave 6.00 ms installed and 0.11 ms
minimal medians. The table uses only the complete rerun.

## Reproduction and limits

Run on the measured WSL installation from the checkout root. Review the
installed startup files before rerunning as the shell test executes copies.

```sh
sha256sum ~/.zshrc
python3 tests/windows_typing.py
python3 tests/windows_typing.py --codex
```

WSL2 6.18.58.1, zsh 5.9, installed .zshrc SHA-256 prefix
`bc52d9bf286caffe`. The scratch login copied .zshenv, .zprofile, .profile,
.zshrc, nvm.sh and nvm aliases. It linked installed binaries, fzf-tab and
Node versions, with fresh history and no inherited agent environment.
A separate PTY check confirmed highlighting, suggestions, nvm and four
/mnt/c PATH entries, and verified the PATH and highlighting controls.
Minimal used `zsh -fil`. All other shells used `zsh -il`.

Each case used five new 120 by 35 PTYs, reversing case order each round.
After the prompt settled with kernel echo off, the driver sent
`qjxvkbmwzyfhrp`, one letter at a time. It timed each write through the
first read containing that letter after stripping terminal controls.
Distinct letters avoid counting a redraw of the previous prefix. Each
write waited for the previous echo and targeted 25 ms spacing unless
marked otherwise. No Enter or model turn. All lines stayed unfinished.

Native Codex 0.179.0 ran with --no-daemon in a separate temporary home
with an unused loopback provider, no credentials and no fleet hooks.
The driver answered cursor position queries, waited for the composer and
checked that each visible update contained only the expected letter
apart from whitespace. The scratch interface showed a warning at startup.

These short local samples include WSL scheduling. They exclude SSH, the
Windows input and paint path, scrolling, busy transcript redraws, managed
footers and Claude. They cannot resolve rare stalls or the GUI closures.
The remaining desktop check is key to visible glyph under comparable load.
