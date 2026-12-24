# Automatic Codex CLI updates in WSL

23 December 2026. The startup check had found 0.180.0 while both the direct
binary link and nvm's npm launcher still ran 0.179.0. The fleet uses
`--no-daemon`. Its CLI and the background server have separate installations.

Installed OpenAI's [standalone CLI](https://learn.chatgpt.com/docs/codex/cli)
in `~/.codex/packages/standalone`. The nvm v24.13.1 Codex link now points
to `~/.local/bin/codex` so either PATH order works. The old npm package
remains available to running processes. The original link targets are in
`~/.local/state/codex-update/original-links`. Reinstalling the global npm
package can replace the nvm link. Check `whence -pa codex` if versions differ.

The user timer checks two minutes after systemd starts and hourly thereafter.
It runs the official installer for a newer stable release, with the installer's
selection guard. Pinning a release or replacing the standalone launcher stops
automatic changes. A failed download retries on the next timer tick.
The separate startup prompt is off via `check_for_update_on_startup = false`
in `~/.codex/config.toml`.

To refresh the local copies from this checkout after editing them, run

```sh
install -Dm755 wsl/codex-update ~/.local/libexec/codex-update
install -m644 wsl/codex-update.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now codex-update.timer
systemctl --user start codex-update.service
journalctl --user -u codex-update.service -n 10
```

To return to interactive checks, disable the timer with
`systemctl --user disable --now codex-update.timer` and remove the
`check_for_update_on_startup` line.

An isolated home stayed on a pinned 0.179.0, then upgraded to 0.180.0 when
set to follow stable. Four offline cases in `python3 tests/codex_update.py`
cover upgrade, equal and older versions, pre-release tags, partial downloads,
pins and a replaced launcher. ShellCheck and systemd unit validation passed.
The installed service exited successfully. A fresh login reported 0.180.0
via `codex`, `cc-codex run` and `claude --codex`. No live pane was restarted.
At the next release, check the service journal and the new CLI version.
