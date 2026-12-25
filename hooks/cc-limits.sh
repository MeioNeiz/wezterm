#!/bin/bash
# Refuses prompts (arg `prompt`, UserPromptSubmit) and tool calls (`tool`, PreToolUse) once
# this session's account has reached a cap in ~/.claude/account-limits (cc-account limits).
# Silent below it: nothing reaches the model, so a prompt under the cap costs no tokens.
# Toasts once a window at the warning and at the stop; at the stop it also ends an override
# lending this folder to the account, so the next session here starts on the folder's own.
# An account with a fallback (cc-account) moves the session there instead, resumed in place
# once its turn ends, so long as the fallback is below its own caps: the move only ever
# goes to an account with room, so two can never pass a session back and forth. With no
# pane to resume in (no WEZTERM_PANE) it stops, saying how to resume it by hand. A T3 agent
# goes on in its own thread: t3_move.
# Usage comes from the statusLine's per-account cache, so it lags by at most one response;
# a T3 agent has no statusLine, so its account's is brought up to date from T3's logs first.
# That lag lets a turn die on the server's own limit (`failed`, StopFailure): failed().

[[ -s $HOME/.claude/account-limits ]] || exit 0
source "$HOME/.claude/bin/cc-account" --lib
acct_load
[[ -n $ACCT_NAMES ]] || exit 0
acct_current
account=$ACCT
dir=${CLAUDE_PROJECT_DIR:-$PWD}

# No account has room: what is blocked goes out by itself once one has
t3_waits() {
	local why mark=$HOME/.claude/cache/limits/$account-t3-waits-${LIM_KEY:-0}
	if [[ ! -e $mark ]]; then
		: >"$mark"
		("$HOME/.claude/bin/wz" notify --sticky "T3 agents wait: $account is full" \
			"${LIM_STOP:-It hit its usage limit}. They go on by themselves once an account has room." \
			</dev/null >/dev/null 2>&1 &)
	fi
	case $1 in
	prompt)
		printf '{"decision":"block","reason":"%s"}\n' \
			"Usage cap: $LIM_STOP. This message is kept and goes out once an account has room."
		;;
	tool)
		why="Usage cap: $LIM_STOP. No tool but TaskStop, for servers and monitors you left"
		why+=" running, until an account has room. Then you"
		why+=" go on by yourself from your own notes. Do not retry or work round it. End this turn"
		why+=" now. Your last reply is your note: what is done and proven, what is not, what still"
		why+=" runs, the next step."
		printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse",%s,%s}}\n' \
			'"permissionDecision":"deny"' "\"permissionDecisionReason\":\"$why\""
		;;
	esac
}

# A T3 agent goes on on the fallback in its own thread: fleet/t3_move.py gives it one message
# there and keeps what is blocked here for it. `hard` at a cap. `soft` before one: a prompt at
# the warning, or right after a compaction, with little context to lose, at the warning or
# past the 5h target. Prints the refusal and exits, or returns and all is as without it
t3_move() {
	local kind=$1 input=$2 want="" sid mark new why text="" src how ask to=""
	[[ ${CLAUDE_CODE_ENTRYPOINT:-} == t3-code && -n ${T3CODE_THREAD_ID:-} ]] || return 0
	[[ $input =~ \"session_id\"[[:space:]]*:[[:space:]]*\"([0-9a-f-]{36})\" ]] || return 0
	sid=${BASH_REMATCH[1]}
	new=$HOME/.claude/cache/limits/compacted-$sid
	mark=$HOME/.claude/cache/limits/moving-$sid
	how=""
	[[ $kind == tool && -s $mark && -n $(find "$mark" -mmin -15 2>/dev/null) ]] &&
		read -r how to <"$mark"
	if [[ -n $LIM_STOP || $kind == failed ]]; then
		want=hard
	elif [[ $input =~ \"agent_id\"[[:space:]]*:[[:space:]]*\"[^\"] ]]; then
		return 0 # a subagent of its own is no reason to stop it
	elif [[ -e $new ]]; then
		rm -f "$new"
		acct_ahead "$account" "$dir"
		[[ -z $LIM_WARN ]] && ((AHEAD <= 0)) || want=soft
	elif [[ $kind == prompt && -n $LIM_WARN || $how == goes ]]; then
		want=soft
	fi
	[[ -n $want ]] || return 0
	ACCT_TO=${to:-}
	[[ -n $how ]] || acct_move "$account" "$dir" "$want"
	[[ -n $ACCT_TO || $want == hard ]] || return 0
	if [[ $kind == prompt ]]; then
		text=$(jq -r '.prompt // empty' <<<"$input" 2>/dev/null)
		[[ $want == soft && $text == "<task-notification"* ]] && return 0
	fi
	# Died on a limit the cache does not hold, so its figures say there is room
	ask=$kind
	[[ $kind != failed || -n $LIM_STOP ]] || ask=unseen
	if [[ -z $how ]]; then
		src=${BASH_SOURCE[0]}
		src=$(readlink "$src" || echo "$src")
		how=$(printf '%s' "$text" | python3 -B "${src%/hooks/*}/fleet/t3_move.py" ask "$ask" \
			"$want" "$account" "${ACCT_TO:--}" "$sid" 2>/dev/null) && [[ -n $how ]] || return 0
		mkdir -p "${mark%/*}" && [[ $kind == tool ]] && echo "$how $ACCT_TO" >"$mark"
	fi
	# It may stop what it started: that is what the move waits for
	[[ $kind == tool && $input =~ \"tool_name\"[[:space:]]*:[[:space:]]*\"(TaskStop|KillShell|KillBash)\" ]] && exit 0
	if [[ $how == waits ]]; then
		t3_waits "$kind"
		exit 0
	fi
	mark=$HOME/.claude/cache/limits/$account-t3-${LIM_KEY:-pace}
	if [[ ! -e $mark ]]; then
		: >"$mark"
		("$HOME/.claude/bin/wz" notify "T3 agents: $account to $ACCT_TO" \
			"${LIM_STOP:-${LIM_WARN:-$account is past its 5h target}}. They go on on $ACCT_TO." \
			</dev/null >/dev/null 2>&1 &)
	fi
	case $kind in
	prompt)
		printf '{"decision":"block","reason":"%s"}\n' \
			"This agent goes on on $ACCT_TO, as $account is at its limit. It gets this message there."
		;;
	tool)
		why="$account is at its limit, so you go on on $ACCT_TO in this same thread, with a fresh"
		why+=" context and your own notes. No more tools here, but TaskStop for servers and monitors"
		why+=" you left running; builds and tests are waited for. End this turn now. Your last reply"
		why+=" is your note: what is done and proven, what is not, what still runs, the next step."
		printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse",%s,%s}}\n' \
			'"permissionDecision":"deny"' "\"permissionDecisionReason\":\"$why\""
		;;
	esac
	exit 0
}

# Arg `failed`, StopFailure: a turn died. On a usage limit (the transcript's last API
# error, else the message text; a throttle shares error rate_limit and is left alone) the server
# has said what the cache could not yet: its window is written in as 100% to its reset, so
# every other session on the account and every new one sees the stop at once. Then the
# session moves to the fallback as above, if that is below its own caps: nothing else
# would, as no prompt or tool call comes until Jacob types, and Claude sits waiting for
# the reset (readers show "resumes HH:MM"). With no room anywhere, that wait stands
failed() {
	local input err sid transcript msg info="" kind="" reset="" now f r5 r5_at r7 r7_at
	local spend to name follow mark
	input=$(cat)
	IFS=$'\x1f' read -r err sid transcript msg < <(jq -r '[.error // .error_type // "",
		.session_id // "", .transcript_path // "",
		(.last_assistant_message // "" | tostring | gsub("[\n\u001f]"; " "))]
		| join("\u001f")' <<<"$input" 2>/dev/null)
	[[ $err == rate_limit && -n $sid ]] || return 0
	[[ -r $transcript ]] && info=$(tail -c 262144 "$transcript" |
		grep '"isApiErrorMessage":true' | tail -1 | jq -r 'select(.apiError ==
		"usage_limit_reached") | .apiErrorParams.rate_limit_info // {}
		| "\(.rateLimitType // "-") \(.resetsAt // "-")"' 2>/dev/null)
	if [[ -n $info ]]; then
		read -r kind reset <<<"$info"
	elif [[ $msg == *"hit your "*limit* ]]; then
		case $msg in
		*5-hour*) kind=five_hour ;;
		*week*) kind=seven_day ;;
		esac
	else
		return 0
	fi
	now=$(date +%s)
	if [[ $kind == five_hour || $kind == seven_day ]] && [[ $reset =~ ^[0-9]+$ ]] &&
		((reset > now)); then
		acct_suffix "$account"
		f="$HOME/.claude/cache/rate-limits$ACCT_SUFFIX"
		r5=- r5_at=- r7=- r7_at=- spend=-
		[[ -r $f ]] && IFS=$'\t' read -r _ r5 r5_at r7 r7_at spend <"$f"
		if [[ $kind == five_hour ]]; then
			r5=100 r5_at=$reset
		else
			r7=100 r7_at=$reset
		fi
		printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$now" "$r5" "$r5_at" "$r7" "$r7_at" \
			"${spend:--}" >"$f.$$" && mv -f "$f.$$" "$f"
	fi
	LIM_KEY="$account-failed-${reset:-0}"
	t3_move failed "$input"
	[[ ${CLAUDE_CODE_ENTRYPOINT:-} != t3-code ]] || return 0
	acct_fallback "$account" "$dir" resume
	to=$ACCT_FALLBACK
	[[ -n $to ]] || return 0
	acct_limits "$to" "$dir"
	[[ -z $LIM_STOP ]] || return 0
	# one move a session, shared with the refusals below: a switch already queued waits
	mark="$HOME/.claude/cache/limits/moving-$sid"
	[[ -z $(find "$mark" -mmin -15 2>/dev/null) ]] || return 0
	mkdir -p "${mark%/*}" && : >"$mark"
	follow="Resumed on $to: $account hit its usage limit and your last turn died"
	follow+=" unanswered. Carry on where you left off."
	if "$HOME/.claude/bin/cc-account" switch "$sid" --to "$to" --force --then "$follow" \
		</dev/null >/dev/null 2>&1; then
		name=$(jq -r --arg s "$sid" 'select(.sessionId == $s) | .name // empty' \
			"$HOME"/.claude/sessions/*.json 2>/dev/null | head -1)
		("$HOME/.claude/bin/wz" notify ${WEZTERM_PANE:+--pane "$WEZTERM_PANE"} \
			"Usage limit: ${name:-a session} to $to" \
			"Its turn died on $account's limit. Resuming it on $to." \
			</dev/null >/dev/null 2>&1 &)
	else
		rm -f "$mark"
	fi
}
if [[ ${1:-} == failed ]]; then
	failed
	exit 0
fi

# A tool call follows a response, so a figure still BLIND_AFTER old means T3 no longer gives
# one. T3 may write its log a moment late, hence twice, BLIND_AGAIN apart, in one stretch
# of work. The last figure's caps still hold; it warns once a window and stops nothing
readonly BLIND_AFTER=600 BLIND_AGAIN=60
stale() {
	at=0 r5_at=-
	[[ -r $file ]] && IFS=$'\t' read -r at _ r5_at _ <"$file"
	((now - at > BLIND_AFTER))
}
blind() {
	local now at r5_at file first=0 last=0 told=0 since=0 mark seen
	now=$(date +%s)
	mark="$HOME/.claude/cache/limits/blind-$account"
	acct_suffix "$account"
	file="$HOME/.claude/cache/rate-limits$ACCT_SUFFIX"
	if ! stale || { acct_t3_limits now; ! stale; }; then
		[[ ! -e $mark ]] || rm -f "$mark"
		return 0
	fi
	[[ -r $mark ]] && read -r first last told since _ <"$mark"
	((now - last <= BLIND_AFTER)) && [[ $since == "$at" ]] || first=$now told=0
	((now - first >= BLIND_AGAIN)) && told=1
	mkdir -p "${mark%/*}"
	echo "$first $now $told $at ${file##*/}" >"$mark.$$" && mv -f "$mark.$$" "$mark"
	seen="$HOME/.claude/cache/limits/$account-5h-$r5_at-blind"
	[[ $told == 1 && ! -e $seen ]] || return 0
	: >"$seen"
	("$HOME/.claude/bin/wz" notify "Usage limits not known: $account" \
		"Its T3 agents are working, but T3 gives no fresh figure. Caps use the last one." \
		</dev/null >/dev/null 2>&1 &)
}
if [[ ${CLAUDE_CODE_ENTRYPOINT:-} == t3-code ]]; then
	acct_t3_limits
	[[ ${1:-} != tool ]] || blind
fi

acct_limits "$account" "$dir"
if [[ ${CLAUDE_CODE_ENTRYPOINT:-} == t3-code ]]; then
	IFS= read -r -d '' input
	t3_move "${1:-}" "$input"
fi
[[ -n $LIM_KEY ]] || exit 0

moving=""
# A T3 thread that could not move stops: a resume here would be a second writer
if [[ -n $LIM_STOP && ${CLAUDE_CODE_ENTRYPOINT:-} != t3-code ]]; then
	acct_fallback "$account" "$dir" resume
	if [[ -n $ACCT_FALLBACK ]]; then
		stop=$LIM_STOP key=$LIM_KEY
		acct_limits "$ACCT_FALLBACK" "$dir"
		[[ -z $LIM_STOP ]] && moving=$ACCT_FALLBACK
		LIM_STOP=$stop LIM_KEY=$key
	fi
fi

# Once per session: every refused tool call of the turn lands here, and the switch is
# already waiting for that turn to end
room=$moving sid=""
if [[ -n $moving ]]; then
	input=$(cat)
	sid=$(jq -r '.session_id // empty' <<<"$input" 2>/dev/null)
	mark="$HOME/.claude/cache/limits/moving-$sid"
	if [[ -z $sid ]]; then
		moving=""
	elif [[ -z $(find "$mark" -mmin -15 2>/dev/null) ]]; then
		if [[ ${1:-} == prompt ]]; then
			then=$(jq -r '.prompt // empty' <<<"$input" 2>/dev/null)
		else
			then="Resumed on $moving: $account reached its usage cap mid-turn. Carry on where"
			then+=" you left off."
		fi
		mkdir -p "${mark%/*}" && : >"$mark"
		"$HOME/.claude/bin/cc-account" switch "$sid" --to "$moving" --force \
			${then:+--then "$then"} </dev/null >/dev/null 2>&1 || { rm -f "$mark"; moving=""; }
	fi
fi
resume=""
[[ -n $room && -z $moving && -n $sid ]] &&
	resume=" To carry on on $room: /exit, then \`claude --$room --resume $sid\`."

back=""
if [[ -n $LIM_STOP ]]; then
	acct_for "$dir"
	if [[ -n $ACCT_UNTIL && $ACCT == "$account" ]]; then
		"$HOME/.claude/bin/cc-account" use --end "$dir" >/dev/null 2>&1
		back=" ${ACCT_OVR_DIR/#$HOME/~} is back on $ACCT_BASE: new sessions there start on it."
	fi
fi

seen="$HOME/.claude/cache/limits/$LIM_KEY"
if [[ ! -e $seen ]]; then
	mkdir -p "${seen%/*}" && : >"$seen"
	find "${seen%/*}" -type f -mtime +8 -delete 2>/dev/null
	notify=("$HOME/.claude/bin/wz" notify)
	[[ -n ${WEZTERM_PANE:-} ]] && notify+=(--pane "$WEZTERM_PANE")
	if [[ -n $moving ]]; then
		notify+=("Usage cap: $account to $moving" "$LIM_STOP. Moving to $moving.$back")
	elif [[ -n $LIM_STOP ]]; then
		notify+=(--sticky "Usage cap: $account stopped" "$LIM_STOP.$back$resume")
	else
		notify+=("Usage warning: $account" "$LIM_WARN")
	fi
	("${notify[@]}" </dev/null >/dev/null 2>&1 &)
fi

[[ -n $LIM_STOP ]] || exit 0
if [[ -n $moving ]]; then
	case ${1:-} in
	prompt)
		why="Usage cap: $LIM_STOP. Moving this session to $moving: it resumes here and runs"
		why+=" this prompt then."
		printf '{"decision":"block","reason":"%s"}\n' "$why"
		;;
	tool)
		why="Usage cap: $LIM_STOP. This session is moving to $moving and resumes in place"
		why+=" once this turn ends: end it now with a one-line status, then it carries on."
		printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse",%s,%s}}\n' \
			'"permissionDecision":"deny"' "\"permissionDecisionReason\":\"$why\""
		;;
	esac
	exit 0
fi
case ${1:-} in
prompt)
	printf '{"decision":"block","reason":"%s"}\n' \
		"Usage cap: $LIM_STOP.$back${resume:- cc-account limits shows where it stands.}"
	;;
tool)
	why="Usage cap: $LIM_STOP. Every tool call is refused until it resets."
	why+=" Do not retry or work round it: stop and tell Jacob.$resume"
	printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse",%s,%s}}\n' \
		'"permissionDecision":"deny"' "\"permissionDecisionReason\":\"$why\""
	;;
esac
exit 0
