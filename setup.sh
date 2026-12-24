#!/bin/bash
# Links this repo into place and registers its hooks with Claude. macOS or Linux, safe to
# rerun: replaces links, never a real file. Windows: setup-windows.ps1, config only.
set -eu
repo=$(cd "$(dirname "$0")" && pwd)
settings="$HOME/.claude/settings.json"

link() {
	local target=$1 path=$2
	if [ -L "$path" ] || [ ! -e "$path" ]; then
		mkdir -p "$(dirname "$path")"
		ln -sfn "$target" "$path"
	else
		echo "skipped $path: a real file is there; move it aside and rerun"
	fi
}

# Explicitly scoped installation for a machine with an existing Claude fleet.
if [[ ${1:-} == --codex-only ]]; then
	link "$repo/bin/cc-codex" "$HOME/.claude/bin/cc-codex"
	link "$HOME/.claude/bin/cc-codex" "$HOME/.local/bin/cc-codex"
	link "$repo/bin/cc-bridge-check" "$HOME/.claude/bin/cc-bridge-check"
	link "$HOME/.claude/bin/cc-bridge-check" "$HOME/.local/bin/cc-bridge-check"
	exec "$repo/bin/cc-codex" install
fi
if [[ ${1:-} == --sync ]]; then sync=true
elif [[ $# == 0 ]]; then sync=false
else echo "usage: setup.sh [--codex-only|--sync]" >&2; exit 2; fi

# cc-toast: the on-screen toast wz notify raises on macOS. A build product, so gitignored;
# rebuilt when the source is newer
if [ "$(uname)" = Darwin ] && [ -f "$repo/toast/cc-toast.swift" ]; then
	if ! command -v swiftc >/dev/null; then
		echo "cc-toast not built: needs swiftc (xcode-select --install); wz notify falls back"
	elif [ ! -x "$repo/bin/cc-toast" ] || [ "$repo/toast/cc-toast.swift" -nt "$repo/bin/cc-toast" ]; then
		swiftc -O "$repo/toast/cc-toast.swift" -o "$repo/bin/cc-toast" &&
			echo "built bin/cc-toast" || echo "cc-toast build failed; wz notify falls back"
	fi
fi

link "$repo/wezterm.lua" "$HOME/.wezterm.lua"
[ "$(uname)" = Darwin ] && link "$repo/aerospace.toml" "$HOME/.config/aerospace/aerospace.toml"
# the folder, not the file: Karabiner saves by replacing karabiner.json, which breaks a link
[ "$(uname)" = Darwin ] && link "$repo/karabiner" "$HOME/.config/karabiner"
link "$repo/statusline.sh" "$HOME/.claude/statusline.sh"
link "$repo/skills/fleet" "$HOME/.claude/skills/fleet"
link "$repo/fonts" "$HOME/.claude/fonts" # wezterm.lua font_dirs: the agent logos
for f in "$repo"/hooks/*; do
	link "$f" "$HOME/.claude/hooks/${f##*/}"
done
# both: wezterm.lua and the hooks call ~/.claude/bin by full path, only ~/.local/bin is on PATH
for f in "$repo"/bin/*; do
	link "$f" "$HOME/.claude/bin/${f##*/}"
	link "$HOME/.claude/bin/${f##*/}" "$HOME/.local/bin/${f##*/}"
done
# WSL: the GUI is the Windows wezterm.exe, driven through a `wezterm` of our own. Linux
# WezTerm through WSLg was tried: soft text and a bare frame
if grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null; then
	link "$repo/wsl/wezterm" "$HOME/.claude/bin/wezterm"
	link "$HOME/.claude/bin/wezterm" "$HOME/.local/bin/wezterm"
fi
if command -v codex >/dev/null &&
	{ [ "$(uname)" = Darwin ] || grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null; }; then
	"$repo/bin/cc-codex" install
fi
if $sync; then
# sync: each commit pushes itself; an hourly pull (systemd, or launchd on macOS) reruns
# this script (sync/)
link "$repo/sync/post-commit" "$repo/.git/hooks/post-commit"
if [ "$(uname)" = Linux ] && systemctl --user show-environment >/dev/null 2>&1; then
	units="$HOME/.config/systemd/user"
	mkdir -p "$units"
	for u in "$repo"/sync/*.service "$repo"/sync/*.timer; do
		cmp -s "$u" "$units/${u##*/}" || cp "$u" "$units/"
	done
	systemctl --user daemon-reload
	systemctl --user enable --now -q wezterm-pull.timer
fi
# macOS: the same hourly pull from launchd, which expands no ~ and has a bare PATH
if [ "$(uname)" = Darwin ]; then
	agent="$HOME/Library/LaunchAgents/local.wezterm-pull.plist"
	want=$(cat <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key><string>local.wezterm-pull</string>
	<key>ProgramArguments</key><array><string>$repo/sync/pull.sh</string></array>
	<key>EnvironmentVariables</key><dict>
		<key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
	</dict>
	<key>StartInterval</key><integer>3600</integer>
	<key>RunAtLoad</key><true/>
	<key>StandardErrorPath</key><string>$HOME/Library/Logs/wezterm-pull.log</string>
</dict>
</plist>
PLIST
)
	if [ "$(cat "$agent" 2>/dev/null)" != "$want" ]; then
		mkdir -p "${agent%/*}"
		printf '%s\n' "$want" >"$agent"
		launchctl bootout "gui/$(id -u)/local.wezterm-pull" 2>/dev/null || true
		launchctl bootstrap "gui/$(id -u)" "$agent"
	fi
fi
fi
# Caps are shared by every machine. A machine's own copy predates that: kept beside it
lim="$HOME/.claude/account-limits"
if [ -f "$lim" ] && [ ! -L "$lim" ]; then
	mv "$lim" "$lim.local-$(date +%Y%m%d)"
	echo "moved $lim to $lim.local-$(date +%Y%m%d): the repo's account-limits replaces it"
fi
link "$repo/account-limits" "$lim"
# Every other account's config folder is links back into ~/.claude (cc-account); new
# entries Claude has made there since are linked on each run. Nothing without
# ~/.claude/accounts
"$HOME/.claude/bin/cc-account" link

for cmd in jq python3 git wezterm claude; do
	command -v "$cmd" >/dev/null || echo "missing: $cmd"
done
case ":$PATH:" in
*":$HOME/.local/bin:"*) ;;
*) echo "~/.local/bin is not on PATH, so bare cc-* calls will not resolve" ;;
esac

command -v jq >/dev/null || {
	echo "hooks not registered: needs jq"
	exit 0
}
[ -f "$settings" ] || echo '{}' >"$settings"

# Per command: one an event already runs (however its path is spelt) is left alone, and
# only the missing ones are added, as a group of their own. A matcher is rewritten on any
# group holding one of these commands, or an edit here would never reach settings.json
tmp=$(mktemp)
jq --arg home "$HOME" --arg os "$(uname)" '
def hook($arg): { type: "command", command: ("\"$HOME/.claude/hooks/wezterm-pane-state.sh\" " + $arg) };
def limits($arg): { type: "command", command: ("\"$HOME/.claude/hooks/cc-limits.sh\" " + $arg), timeout: 5 };
def hold($arg): { type: "command", command: ("\"$HOME/.claude/hooks/cc-hold.sh\" " + $arg), timeout: 5 };
def nag($arg): { type: "command", command: ("\"$HOME/.claude/hooks/cc-context-nag.sh\" " + $arg), timeout: 5 };
def t3guard: { type: "command", command: "\"$HOME/.claude/hooks/cc-t3-guard.sh\"", timeout: 5 };
def pkillguard: { type: "command", command: "\"$HOME/.claude/hooks/cc-pkill-guard.sh\"", timeout: 5 };
def norm: gsub("\""; "") | sub("^~"; "$HOME") | split($home) | join("$HOME");
# A list, not an object: one event can want two groups with different matchers
[
	{ key: "SessionStart", value: { hooks: [
		{ type: "command", command: "\"$HOME/.claude/hooks/wezterm-session-map.sh\"" },
		{ type: "command", command: "\"$HOME/.claude/bin/cc-tint\"", timeout: 5 }
	] } },
	{ key: "UserPromptSubmit", value: { hooks: [hook("working"), limits("prompt"), hold("prompt"), nag("prompt"), t3guard] } },
	{ key: "PreToolUse", value: { hooks: [limits("tool")] } },
	{ key: "PreToolUse", value: { matcher: "SendMessage|Bash", hooks: [hold("tool")] } },
	(if $os == "Darwin" then { key: "PreToolUse", value: { matcher: "Bash", hooks: [pkillguard] } }
		else empty end),
	{ key: "PostToolUse", value: { hooks: [{ type: "command", command: "\"$HOME/.claude/hooks/cc-context-nag.sh\"", timeout: 5 }] } },
	{ key: "PreCompact", value: { hooks: [{ type: "command", command: "\"$HOME/.claude/hooks/cc-compact-guide.sh\"", timeout: 5 }] } },
	{ key: "Notification", value: { matcher: "permission_prompt|push_notification|worker_permission_prompt|model_refusal_fallback|quota_auto_resume_stale|quota_auto_resume_disabled|auth_storage_failure", hooks: [hook("notify")] } },
	{ key: "Stop", value: { hooks: [hook("done")] } },
	{ key: "SessionEnd", value: { hooks: [hook("ended")] } },
	{ key: "StopFailure", value: { hooks: [hook("errored"), limits("failed")] } },
	{ key: "PermissionRequest", value: { hooks: [hook("asking")] } }
] as $want
| reduce $want[] as $e (.;
	([.hooks[$e.key][]?.hooks[]? | select(.type == "command" and (.command | type) == "string") | .command | norm]) as $got
	| [$e.value.hooks[] | select((.command | norm) as $c | $got | any(.[]; . == $c) | not)] as $missing
	| if ($missing | length) == 0 then .
	  else .hooks[$e.key] = ((.hooks[$e.key] // []) + [$e.value + { hooks: $missing }]) end
	| if ($e.value | has("matcher")) then
		[$e.value.hooks[].command | norm] as $mine
		| .hooks[$e.key] |= map(if any(.hooks[]? | select(.type == "command" and (.command | type) == "string") | .command | norm; IN($mine[]))
			then .matcher = $e.value.matcher else . end)
	  else . end)
| .statusLine //= { type: "command", command: "\"$HOME/.claude/statusline.sh\"" }
# The line is fitted to the width of the pane, and a resize alone never re-renders it
| if (.statusLine.command // "" | test("statusline.sh")) then .statusLine.refreshInterval //= 2
  else . end
# !ccx after a gather (and !cd) would otherwise cost a turn replying to its output
| if has("respondToBashCommands") then . else .respondToBashCommands = false end
' "$settings" >"$tmp"

if cmp -s "$tmp" "$settings"; then
	rm "$tmp"
else
	cp "$settings" "$settings.bak"
	mv "$tmp" "$settings"
	echo "registered hooks in $settings (previous copy: settings.json.bak)"
fi
jq -e '.statusLine.command | test("statusline.sh")' "$settings" >/dev/null ||
	echo "statusLine left as it was: point it at ~/.claude/statusline.sh to get the pane line"

# cc-handovers: yesterday's handover digest at 08:30. Rewrites and reloads its own plist
if [ "$(uname)" = Darwin ] && [ -z "${SETUP_NO_LAUNCHD:-}" ]; then
	"$HOME/.claude/bin/cc-handovers" --install || echo "cc-handovers --install failed"
	# cc-privacy: a toast when an app other than AltTab, DockDoor, WezTerm lights the dot
	"$HOME/.claude/bin/cc-privacy" --install || echo "cc-privacy --install failed"
fi
