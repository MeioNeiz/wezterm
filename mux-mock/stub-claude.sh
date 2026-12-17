# Stub Claude Code for the mux mock: registry file, transcript, hooks, statusLine, an
# input box, turns read from the pane. A line typed (or wz send) is a prompt; /rename
# applies at once; /exit ends it.
H="$HOME/.claude"
sid="" name="" source=startup prompt="" turn=${STUB_TURN:-2}
while (($#)); do
	case $1 in
	--session-id) sid=$2; shift ;;
	--resume) sid=$2; source=resume; shift ;;
	--fork-session) source=fork; sid="" ;;
	--name) name=$2; shift ;;
	--effort | --model | --permission-mode | --worktree) shift ;;
	--) shift; prompt="$*"; break ;;
	-*) ;;
	*) prompt="$*"; break ;;
	esac
	shift
done
[[ -n $sid ]] || sid=$({ uuidgen 2>/dev/null || cat /proc/sys/kernel/random/uuid; } | tr A-Z a-z)
me=$PPID cwd=$PWD former="[]"
reg="$H/sessions/$me.json" tr="$H/projects/${cwd//[^A-Za-z0-9]/-}/$sid.jsonl"
mkdir -p "$H/sessions" "${tr%/*}"
started=$(($(date +%s) * 1000))
RULE=────────────────────────────

registry() { # status
	local now=$(($(date +%s) * 1000))
	jq -cn --argjson pid "$me" --arg s "$sid" --arg c "$cwd" --argjson st "$started" \
		--arg n "$name" --arg status "$1" --argjson t "$now" --argjson f "$former" \
		'{pid: $pid, sessionId: $s, cwd: $c, startedAt: $st, kind: "interactive",
		  status: $status, statusUpdatedAt: $t, updatedAt: $t, formerNames: $f}
		 + (if $n == "" then {} else {name: $n, nameSource: "user"} end)' >"$reg.tmp" &&
		mv "$reg.tmp" "$reg"
}
hook() { "$H/hooks/$1" "${@:2}" >>"$HOME/hook-out.log" 2>&1; }
payload() {
	jq -cn --arg s "$sid" --arg c "$cwd" --arg t "$tr" --arg src "$source" \
		'{session_id: $s, cwd: $c, transcript_path: $t, source: $src, background_tasks: []}'
}
statusline() {
	local exp=$(($(date +%s) + 3600))
	jq -cn --arg s "$sid" --arg c "$cwd" --arg t "$tr" --arg n "$name" --argjson e "$exp" \
		'{session_id: $s, cwd: $c, transcript_path: $t, session_name: $n,
		  workspace: {current_dir: $c}, model: {display_name: "Stub"},
		  context_window: {used_percentage: 12, context_window_size: 200000},
		  prompt_cache: {expires_at: $e, ttl: "1h", recache_tokens_if_cold: 24000,
		  hit_ratio: 0.9}}' | "$H/statusline.sh" >/dev/null 2>>"$HOME/hook-out.log"
}
say() { # role text
	jq -cn --arg r "$1" --arg x "$2" --arg s "$sid" --arg c "$cwd" \
		'{type: $r, sessionId: $s, cwd: $c, timestamp: (now | todate),
		  message: {role: $r, content: [{type: "text", text: $x}]}}' >>"$tr"
}
# Claude's input box, the cursor left on its prompt line: ccx reads it for an empty prompt
box() { printf '%s\n\342\235\257\302\240\n%s\033[1A\r\033[2C' "$RULE" "$RULE"; }
turn() {
	registry busy
	payload | hook wezterm-pane-state.sh working
	say user "$1"
	printf '\n\n'
	sleep "$turn"
	say assistant "stub reply to: $1"
	printf '\342\227\217 stub reply to: %s\n' "$1"
	registry idle
	payload | hook wezterm-pane-state.sh done
	statusline
	box
}
rename() {
	former=$(jq -cn --argjson f "$former" --arg n "$name" --arg s "$sid" \
		'$f + [{name: $n, until: (now * 1000 | floor), sessionId: $s}]')
	name=$1
	registry "$(jq -r .status "$reg")"
	jq -cn --arg n "$name" '{type: "custom-title", customTitle: $n}' >>"$tr"
	printf '\n\n  renamed to %s\n' "$name"
	box
}
bye() {
	payload | hook wezterm-pane-state.sh ended
	rm -f "$reg"
	exit 0
}
trap bye TERM HUP

registry idle
[[ -n $name ]] && jq -cn --arg n "$name" '{type: "custom-title", customTitle: $n}' >>"$tr"
payload | hook wezterm-session-map.sh
"$H/bin/cc-tint" </dev/null >>"$HOME/hook-out.log" 2>&1
statusline
printf 'stub claude %s (%s) pid %s pane %s\n' "${sid:0:8}" "${name:--}" "$me" \
	"${WEZTERM_PANE:-?}"
box
[[ -n $prompt ]] && turn "$prompt"
while IFS= read -r line; do
	line=${line%$'\r'}
	case $line in
	/exit) break ;;
	"/rename "*) rename "${line#/rename }" ;;
	?*) turn "$line" ;;
	esac
done
bye
