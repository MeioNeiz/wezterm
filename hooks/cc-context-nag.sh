#!/bin/bash
# PostToolUse. Provisional budgets use measured input and Claude's own percentage.
# A percentage can refer to the auto-compact window, so never infer exact tokens.
# Attended (Jacob typed into it within ATTENDED s; arg `prompt`, UserPromptSubmit, records
# when): workers use --keep. A named transfer always retains the leader.
# Jacob has authorised these handovers. Softer wording ("consider", "if authorised") was
# tried on 21 Dec 2026: sessions got every warning and ran on past 300k.
# With auto-compact on (settings.json) the same task carries on through compaction, leaders
# included: one message at the first level, and the hand-over-now one only past
# COMPACT_LATE, where compaction should have run. Why: research/questions/handover-or-compact.md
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
	check "Context at 210k (21%): hand over now" 21 1000000
	check "" 22 1000000
	check "Context at 230k (23%):" 23 1000000
	check "Context at 250k (25%), past where recall measurably degrades: stop work" 25 1000000
	check "" 25 1000000
	check "Context at 260k (26%)," 26 1000000
	rm -f "$HOME/.claude/cache/context-nag/s1"
	check "" 40 200000
	check "Context at 150k (75%)" 75 200000
	rm -f "$HOME/.claude/cache/context-nag/s1"
	typed '<cross-session-message from=x>hi'
	typed '[from meiosim-opus-coord-11] checkpoint and stop'
	[[ ! -e $HOME/.claude/cache/context-nag/s1.typed ]] || { echo "peer counted as chat"; fails=1; }
	check "Context at 150k (15%)." 15 1000000
	rm -f "$HOME/.claude/cache/context-nag/s1"
	CC_SPAWN_PROMPT=1 typed '# Handover'
	check "Context at 150k (15%). Answers get worse" 15 1000000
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
	echo '{"autoCompactEnabled": true}' >"$HOME/.claude/settings.json"
	rm -f "$HOME/.claude/cache/context-nag/s1"
	check "" 14 1000000
	check "Context at 150k (15%). Same task: carry on" 15 1000000
	check "" 21 1000000
	check "" 36 1000000
	check "Context at 420k (42%), and auto-compact" 42 1000000
	check "" 42 1000000
	check "" 5 1000000
	check "Context at 160k (16%). Same task: carry on" 16 1000000
	rm -rf "$HOME"
	((fails)) || echo "all pass"
	exit $fails
fi

ATTENDED=600
COMPACT_LATE=410000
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
		"[from "*"] "* | "[Cross-session"* | "Another Claude session sent"* | "") exit 0 ;;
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

sid=$(jq -er 'select(.agent_id == null or .agent_id == "") | .session_id' \
	<<<"$in" 2>/dev/null) || exit 0
[[ $sid =~ ^[a-zA-Z0-9-]+$ ]] || exit 0
[[ ! -f $HOME/.codex/fleet/transfers/$sid ]] || exit 0
[[ ! -e $HOME/.claude/fleet/hold/$sid && ! -e $HOME/.codex/fleet/claude-stop/$sid ]] || exit 0
ctx=$HOME/.claude/cache/context/$sid
[[ -r $ctx ]] || exit 0
IFS=$'\t' read -r pct win _ _ _ _ _ _ _ _ _ used model _ _ _ stamp _ <"$ctx"
[[ $pct =~ ^[0-9]+$ && $win =~ ^[1-9][0-9]*$ && $used =~ ^[1-9][0-9]*$ && $stamp =~ ^[0-9]+$ ]] || exit 0
now=$(date +%s)
((now - stamp >= -5 && now - stamp <= 300)) || exit 0
cwd=$(jq -r '.cwd // empty' <<<"$in" 2>/dev/null)
read -r soft firm hard ps pf ph role < <(
	"$HOME/.claude/bin/cc-codex" levels "$sid" "$model" "$win" "${cwd:-$PWD}" 2>/dev/null
) || exit 0
k=$((used / 1000))
auto=false
[[ -z ${DISABLE_AUTO_COMPACT:-} ]] &&
	grep -Eq '"autoCompactEnabled": *true' "$HOME/.claude/settings.json" 2>/dev/null && auto=true
if $auto && ((used >= COMPACT_LATE)); then level=$((3000000 + k / 10))
elif $auto && ((used >= soft || pct >= ps)); then level=1000000
elif ! $auto && ((used >= hard || pct >= ph)); then level=$((3000000 + k / 10))
elif ! $auto && ((used >= firm || pct >= pf)); then level=$((2000000 + (used > firm ? (used - firm) / 25000 : 0)))
elif ! $auto && ((used >= soft || pct >= ps)); then level=1000000
else
	[[ ! -f $state/$sid ]] || rm -f "$state/$sid"
	exit 0
fi
last=0
[[ -r $state/$sid ]] && read -r last previous <"$state/$sid"
profile="$model/$win/$role/$soft/$firm/$hard/$ps/$pf/$ph"
[[ $last =~ ^[0-9]+$ && $previous == "$profile" ]] || last=0
((last < level)) || exit 0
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
echo "$level $profile" >"$state/$sid"

if $auto && ((level == 1000000)); then
	msg="$at. Same task: carry on, do not hand over for size. Auto-compact will summarise this session \
and you continue in it. Before then keep your notes current: decisions as settled with where the proof is, \
what Jacob ruled out or has not yet approved, the next step. Send bulk reading to a subagent."
	if [[ $role == coordinator ]]; then
		msg="$msg You keep the lead through compaction: run cc-codex coord review after it."
	else
		msg="$msg A genuinely different task goes to a fresh session: $how."
	fi
elif $auto && [[ $role != unknown && $role != coordinator ]]; then
	msg="$at, and auto-compact should have run by now. Write the state to your notes, then $how \
(fleet skill), and tell Jacob compaction did not run."
elif [[ $role == unknown ]]; then
	msg="$at. Checkpoint now. Check the coordinator ledger before any handover."
elif [[ $role == coordinator ]]; then
	msg="$at. Save decisions, outstanding checks and next steps in project notes."
	if ((level >= 2000000)); then
		msg="$msg Hand over now: finish active checks, start no others, run \
cc-handover --new --tab --claude and end the turn. \
A clean Stop dispatches once. Stay inactive. Only the named receiver may accept, \
review and take over."
	fi
elif ((level == 1000000)); then
	msg="$at. Answers get worse as context grows. Finish the task in hand but start no other \
in this session: at the next natural break (step committed, state in notes) hand over with the fleet skill, \
$how (the successor keeps your name). Carry on past it only when a restart \
costs more than it saves, such as mid-debug with what you know not yet written down."
elif ((level < 3000000)); then
	msg="$at: hand over now. Write the state to your notes, then $how \
(fleet skill). Carry on only for a concrete reason, and say it in your next reply."
else
	msg="$at, past where recall measurably degrades: stop work and hand over now. Write the \
state to your notes, then $how \
(fleet skill). Tell Jacob why if you cannot."
fi
jq -n --arg m "$msg" '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $m}}'
exit 0
