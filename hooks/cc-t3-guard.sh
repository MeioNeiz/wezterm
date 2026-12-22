#!/bin/bash
# Hook, UserPromptSubmit: refuses a T3 Code message while a terminal has the same chat
# open. Both talking splits the transcript, silently and for good (docs/notes/t3.md).
#
# Exit 2 refuses the prompt, stderr is what T3 shows. Any doubt lets it through: a hook
# that breaks must never stop a session.

[[ ${CLAUDE_CODE_ENTRYPOINT:-} == t3-code ]] || exit 0

PATH="$PATH:/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin"
payload=$(cat)
# A quote inside the prompt is escaped, so only the real field can match
[[ $payload =~ \"session_id\"[[:space:]]*:[[:space:]]*\"([0-9a-f-]{36})\" ]] || exit 0
sid=${BASH_REMATCH[1]}

files=()
while IFS= read -r f; do
	files[${#files[@]}]=$f
done < <(grep -lF -- "$sid" "$HOME"/.claude/sessions/*.json 2>/dev/null)
((${#files[@]})) || exit 0

# The file outlives a killed session and its pid can be reused, so procStart must be the
# process's own: lstart on macOS (local or UTC), clock ticks on Linux. No procStart to
# compare: a claude under that pid will do
same_process() {
	local pid=$1 want=$2 now stat
	kill -0 "$pid" 2>/dev/null || return 1
	if [[ $want =~ ^[0-9]+$ && -r /proc/$pid/stat ]]; then
		stat=$(<"/proc/$pid/stat")
		# after the last ")": a command name can hold spaces
		set -- ${stat##*)}
		[[ ${20:-} == "$want" ]]
		return
	fi
	if [[ $want == *:*:* ]]; then
		for now in "$(LC_ALL=C ps -o lstart= -p "$pid")" "$(TZ=UTC LC_ALL=C ps -o lstart= -p "$pid")"; do
			[[ $(echo $now) == $(echo $want) ]] && return 0
		done
		return 1
	fi
	[[ $(ps -o comm= -p "$pid") == *claude* ]]
}

# "WezTerm, workspace main, tab 3", from the terminal's tty; the tty alone without WezTerm
where_open() {
	local tty=$1 found=""
	WHERE="a terminal"
	[[ $tty == *[0-9]* ]] || return
	WHERE="a terminal ($tty)"
	found=$(WZCLI_TIMEOUT=2 "$HOME/.claude/bin/wzcli" list --format json 2>/dev/null |
		jq -r --arg tty "/dev/$tty" '
			(map(select(.tty_name == $tty)) | first) as $p | select($p)
			| ([.[] | select(.window_id == $p.window_id) | .tab_id] | unique | index($p.tab_id) + 1) as $n
			| "WezTerm, workspace \($p.workspace), tab \($n)"' 2>/dev/null)
	[[ -n $found ]] && WHERE=$found
}

# Left running, T3's process later puts the chat back on the refused message, and what the
# terminal says next is lost to T3. Ended now, T3 starts one afresh from the file. Never
# mid-work: with a job in the background it does not go idle, and is left alone
end_t3_process() {
	local f pid start end=$((SECONDS + 10))
	for f in "${files[@]}"; do
		IFS=$'\x1f' read -r pid start < <(jq -r --arg sid "$sid" '
			select(.sessionId == $sid and .entrypoint == "t3-code" and .pid)
			| "\(.pid)\u001f\(.procStart // "")"' "$f" 2>/dev/null)
		[[ $pid =~ ^[0-9]+$ ]] && same_process "$pid" "$start" || continue
		while ((SECONDS < end)); do
			sleep 0.5
			[[ $(jq -r .status "$f" 2>/dev/null) == idle ]] || continue
			same_process "$pid" "$start" && kill "$pid"
			break
		done
	done
}

while IFS=$'\x1f' read -r pid start name; do
	[[ $pid =~ ^[0-9]+$ ]] && same_process "$pid" "$start" || continue
	where_open "$(ps -o tty= -p "$pid" 2>/dev/null | tr -d ' ')"
	echo "Not sent: this chat is open in $WHERE${name:+, as \"$name\"}. Carry on there," \
		"or close it there and send this again." >&2
	end_t3_process </dev/null >/dev/null 2>&1 &
	exit 2
done < <(
	# one jq a file: a half-written one stops jq before it reaches the rest
	for f in "${files[@]}"; do jq -r --arg sid "$sid" '
	select(.sessionId == $sid and .entrypoint != "t3-code" and .pid)
	| [(.pid | tostring), (.procStart // "" | tostring), (.name // "")]
	| join("\u001f")' "$f" 2>/dev/null; done)
exit 0
