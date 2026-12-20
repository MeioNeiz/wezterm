#!/bin/bash
# PostToolUse. Provisional budgets use measured input and Claude's own percentage.
# A percentage can refer to the auto-compact window, so never infer exact tokens.
# Attended (Jacob typed into it within ATTENDED s; arg `prompt`, UserPromptSubmit, records
# when): same levels, but hand over with --keep so the source stays open while he uses it.
# Test: hooks/cc-context-nag.sh --test
if [[ ${1:-} == --test ]]; then
	self=$0 fails=0
	HOME=$(mktemp -d)
	export HOME
	mkdir -p "$HOME/.claude/cache/context" "$HOME/.claude/bin"
	ln -s "$(cd "$(dirname "$self")/../bin" && pwd)/cc-codex" "$HOME/.claude/bin/cc-codex"
	typed() {
		printf '{"session_id":"s1","prompt":"%s"}' "$1" | "$self" prompt
	}
	at() {
		printf '%s\t%s\t1\t-\t-\t-\t-\t-\t-\t-\t-\t%s\tclaude-opus-test\t0\tstatusLine\t-\t%s\n' "$1" "$2" "$(($1 * $2 / 100))" "$(date +%s)" >"$HOME/.claude/cache/context/s1"
		echo "{\"session_id\": \"s1\",\"tool_input\":{\"c\":\"\\\"session_id\\\":\\\"x\\\"\"}$3}" |
			"$self" | jq -r '.hookSpecificOutput.additionalContext // empty'
	}
	check() {
		local got
		got=$(at "$2" "$3" "${4:-}")
		[[ -z $1 && -z $got ]] || [[ -n $1 && $got == "$1"* ]] ||
			{ echo "at $2% of $3: want '$1' got '$got'"; fails=1; }
	}
	check "" 14 1000000
	check "Context at 150k (15%)." 15 1000000
	check "" 19 1000000
	check "" 21 1000000 ',"agent_id":"a1"'
	check "Context at 210k (21%):" 21 1000000
	check "" 22 1000000
	check "Context at 230k (23%):" 23 1000000
	check "Context at 250k (25%)," 25 1000000
	check "" 25 1000000
	check "Context at 260k (26%)," 26 1000000
	rm -f "$HOME/.claude/cache/context-nag/s1"
	check "" 40 200000
	check "Context at 150k (75%)" 75 200000
	rm -f "$HOME/.claude/cache/context-nag/s1"
	typed '<cross-session-message from=x>hi'
	check "Context at 150k (15%)." 15 1000000
	rm -f "$HOME/.claude/cache/context-nag/s1"
	CC_SPAWN_PROMPT=1 typed '# Handover'
	check "Context at 150k (15%). Save" 15 1000000
	rm -f "$HOME/.claude/cache/context-nag/s1"
	mkdir -p "$HOME/.claude/fleet/gathered"
	printf '9\ts1\tn\t1\n' >"$HOME/.claude/fleet/gathered/10"
	check "" 30 1000000
	rm "$HOME/.claude/fleet/gathered/10"
	CC_SPAWN_PROMPT=1 typed 'carry on'
	[[ $(at 15 1000000) == "Context at 150k"*"--new --keep"* ]] || { echo "attended: no --keep"; fails=1; }
	echo 1 >"$HOME/.claude/cache/context-nag/s1.typed"
	got=$(at 21 1000000)
	[[ $got == "Context at 210k"* && $got != *"--keep"* ]] || { echo "unattended: '$got'"; fails=1; }
	rm -rf "$HOME"
	((fails)) || echo "all pass"
	exit $fails
fi

ATTENDED=600
state=$HOME/.claude/cache/context-nag
read -r -d '' in

# A cross-session message, a task notice or a teammate also arrives as a prompt (as in
# cc-hold.sh); only what Jacob types counts
if [[ ${1:-} == prompt ]]; then
	sid=$(jq -r '.session_id // empty' <<<"$in" 2>/dev/null)
	p=$(jq -r '.prompt // empty' <<<"$in" 2>/dev/null)
	p=${p#"${p%%[![:space:]]*}"}
	case $p in
	"<cross-session-message"* | "<task-notification"* | "<teammate-message"* | \
		"[Cross-session"* | "Another Claude session sent"* | "") exit 0 ;;
	esac
	[[ -n $sid ]] || exit 0
	mkdir -p "$state" 2>/dev/null
	# cc-spawn's prompt (a handover brief, a task) comes in as the first one
	if [[ -n ${CC_SPAWN_PROMPT:-} && ! -e $state/$sid.typed ]]; then
		echo 0 >"$state/$sid.typed"
		exit 0
	fi
	date +%s >"$state/$sid.typed"
	exit 0
fi

[[ $in =~ \"session_id\":\ ?\"([^\"]+)\" ]] || exit 0
sid=${BASH_REMATCH[1]}
[[ ! -f $HOME/.codex/fleet/transfers/$sid ]] || exit 0
ctx=$HOME/.claude/cache/context/$sid
[[ -r $ctx ]] || exit 0
IFS=$'\t' read -r pct win _ _ _ _ _ _ _ _ _ used model _ _ _ stamp _ <"$ctx"
[[ $pct =~ ^[0-9]+$ && $win =~ ^[1-9][0-9]*$ && $used =~ ^[1-9][0-9]*$ && $stamp =~ ^[0-9]+$ ]] || exit 0
now=$(date +%s)
((now - stamp >= -5 && now - stamp <= 300)) || exit 0
read -r soft firm hard ps pf ph < <("$HOME/.claude/bin/cc-codex" levels "$sid" "$model" "$win" 2>/dev/null) || exit 0
k=$((used / 1000))
if ((used >= hard || pct >= ph)); then level=$((3000000 + k / 10))
elif ((used >= firm || pct >= pf)); then level=$((2000000 + (used > firm ? (used - firm) / 25000 : 0)))
elif ((used >= soft || pct >= ps)); then level=1000000
else
	[[ ! -f $state/$sid ]] || rm -f "$state/$sid"
	exit 0
fi
last=0
[[ -r $state/$sid ]] && read -r last previous <"$state/$sid"
[[ $last =~ ^[0-9]+$ && $previous == "$model/$win" ]] || last=0
((last < level)) || exit 0
[[ -z $(jq -r '.agent_id // empty' <<<"$in" 2>/dev/null) ]] || exit 0
# Handed over already (a source cc-handover listed, kept open for Jacob): nagged, it hands
# over again and again
for g in "$HOME"/.claude/fleet/gathered/*; do
	[[ $g == *.name || ! -f $g ]] && continue
	cut -f2 "$g" | grep -Fxq -- "$sid" && exit 0
done
typed=0
[[ -r $state/$sid.typed ]] && read -r typed <"$state/$sid.typed"
[[ $typed =~ ^[0-9]+$ ]] || typed=0
attended=false
((now - typed < ATTENDED)) && attended=true
mkdir -p "$state" 2>/dev/null

at="Context at ${k}k ($pct%)"
how="cc-handover --new"
$attended && how="cc-handover --new --keep (Jacob is using this session, so it stays open \
while he uses it; if he asks for the handover himself, plain --new)"
echo "$level $model/$win" >"$state/$sid"

if ((level == 1000000)); then
	msg="$at. Save decisions and outstanding checks. At a safe boundary consider $how."
elif ((level < 3000000)); then
	msg="$at: plan a handover. Save the worktree state and next action, then use $how if authorised."
else
	msg="$at, near the provisional limit. Checkpoint now and use $how at an authorised safe boundary."
fi
jq -n --arg m "$msg" '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $m}}'
exit 0
