# Codex status lines in WSL

## WezTerm Fleet footer

For one interactive session, run `cc-codex ui --name wezterm-review` in the
project directory. Omit `--name` to keep automatic naming. On Windows,
Ctrl+Shift+L opens the launch menu. **Codex Fleet (Ubuntu)** asks for a
name and offers another try if it is taken. Enter accepts automatic naming.
The original **Codex (Ubuntu)** entry still uses the normal launcher.

For a new tab in the current workspace, use

```sh
cc-spawn --codex --fleet-ui --tab --from "$WEZTERM_PANE" --cwd "$PWD" --name wezterm-review
```

The UI launcher selects a local stdio provider for that invocation. Like
`cc-codex run` it applies the optional full-access marker unless the
arguments set permissions themselves, and passes the rest through. Only
`--ask` on cc-spawn selects the workspace sandbox. Neither command edits the
saved footer.

At 90 columns the footer leads with the address, remaining context and
progress. A status note takes the topic's place when present.

```text
@wezterm-review 75% left 2/3 ▸ test splits ⎇ main Astra high
```

Wider panes show the full line when it fits.

```text
Picker focus  2/3  ▸ test splits  wezterm  ⎇ main  Astra high    25% used · 75% left  64,600/258,400  @wezterm-review
```

* The topic and address share the pane colour, including pins. The address
  is the fleet name. A native rename updates the topic independently.
* The provider reads the displayed thread on every refresh. The address,
  branch, hold, progress, status and approval badge need a matching live
  registration. `cc-note` supplies the note fields. The private
  `cc-codex note` checkpoint stays off screen.
* Codex supplies the model, effort and native context percentage. The
  fraction uses the snapshot's token count and window when both exist.
  Yellow marks the checkpoint threshold and red the handover threshold.
  The provider only draws. Fleet warnings and transfers still use the
  separately measured request values in [context policy](context-evaluation.md).
* The provider checks the verified foreground terminal's width on refresh.
  It uses the compact layout at 90 columns or below, when the full line
  would overflow, or when the terminal size is unavailable. It shortens
  the note or topic and keeps the branch and model if they fit. If the
  priority fields and alerts alone exceed the width, Codex can wrap them.
  When a manual permission is pending the badge says **approval**.
  Automatic review says **reviewing**.

To use the provider with ordinary launches too, register it once in your
WSL shell with `codex mcp add wezterm-fleet -- "$HOME/.claude/bin/cc-codex" footer`.
In a new interactive Codex session, open `/statusline`, choose **Choose a
status line provider**, then **WezTerm Fleet**. To undo, select **Default
status line**, then run `codex mcp remove wezterm-fleet`. Skip registration
when only using `cc-codex ui`.

The provider targets the local CLI 0.179.0 statusline protocol. Run
`python3 -B tests/codex_ui.py` for the isolated launch, provider and
display checks. The native app-server test reads the actual resource with
a fixture snapshot. Final wrapping and colour rendering belong to the TUI.

## Built-in footer

Codex shows context used and remaining as percentages, then the model with
reasoning effort and the current directory. The tested setting is

```toml
[tui]
status_line = ["context-used", "context-remaining", "model-with-reasoning", "current-dir"] # wsl/codex-status-line
```

### Persistence

Run the installer once per Codex home. It writes `$CODEX_HOME/config.toml`,
defaulting to `~/.codex/config.toml`. Future interactive sessions using that
home pick up the setting across projects and shell restarts, unless a profile
or other configuration overrides it. No shell startup command, fleet hook or
WezTerm reload is needed. Check the line in a fresh interactive session.

### Install or undo

From this checkout with Python 3.11 or later, preview and install with

```sh
wsl/codex-status-line --dry-run
wsl/codex-status-line
```

To preview and restore the previous setting, use

```sh
wsl/codex-status-line --remove --dry-run
wsl/codex-status-line --remove
```

The installer reuses an existing `[tui]` table. It leaves an identical
unmarked setting alone. It saves a different array and its comments on
commented lines immediately below the managed line. Keep those lines together
for undo. If there was no config, undo leaves an empty file.

The installer checks the parsed TOML before replacing the file and rechecks
the original bytes just before writing. It refuses symlinks, malformed TOML
and unsupported layouts such as an inline `tui` table. It leaves other
settings, hook state, `hooks.json` and trust decisions alone.

### Verification on 19 December 2026

The installed Codex CLI 0.179.0 binary lists all four identifiers in its
embedded `StatuslineItemId` type. Two fresh runs of
`codex app-server --strict-config --print-startup-config` accepted the saved
configuration in a disposable Codex home. A misspelt key and a string in
place of the array both failed validation.

The original local `[tui]` table contained only
`screen_reader_detection_done = true`. Jacob applied the installer and
confirmed both percentages in the live TUI. A subsequent read-only preview
reported no change needed.

Isolated tests passed 44 byte-for-byte round trips, including multiline
arrays, comments, quoted keys, LF and CRLF. A copy of the local config kept
its hook state and file permissions. Repeated installs and removals left
unchanged files untouched. Tests also covered later edits above and below the
line, a displaced saved array and a concurrent change before replacement.
