#!/bin/sh
# Hook: record what this Claude pane is doing, for the tab bar, the board and the fleet.
# Record format and the states are in CLAUDE.md.
#
# The state is argv, not the payload, so this stays independent of hook field names.
# Three events need the payload too, each the only source of what it carries:
#   notify   only the message says why Claude stopped
#   done     background_tasks and session_crons tell finished from parked
#   errored  Stop does not fire when a turn dies on an API error
#
# Must stay silent (some hooks inject stdout into context) and never exit non-zero
# (exit 2 blocks several of these events).

# Drained even when unused, so Claude never writes into a closed pipe.
payload=$(cat)

[ -n "${WEZTERM_PANE:-}" ] || exit 0
state=$1
[ -n "$state" ] || exit 0

# A claude run from inside a session's Bash tool inherits WEZTERM_PANE but not a
# terminal: only the pane's own session has one. Unguarded, a nested run takes the pane,
# wiping its state and marking it ended. Hooks are detached, so the tty checked is the
# nearest claude ancestor's, one shell up at most. Permissive if ps says nothing.
resident() {
	set -- $(ps -o ppid=,tty=,comm= -p "$PPID" 2>/dev/null)
	case ${3##*/} in
	sh | bash | zsh | dash) set -- $(ps -o ppid=,tty=,comm= -p "$1" 2>/dev/null) ;;
	esac
	# no tty: ?? on macOS, ? on Linux
	[ "${2:-}" != "??" ] && [ "${2:-}" != "?" ]
}
resident || exit 0

detail=""

# First occurrence of a string field, empty if absent. First, because a nested object
# (a background task, a teammate) can carry its own session_id later in the payload.
field() {
	printf '%s' "$payload" | grep -o "\"$1\"[[:space:]]*:[[:space:]]*\"[$2]*\"" |
		head -1 | sed 's/^.*:[[:space:]]*"//; s/"$//'
}

# Toast a deliberate notification. Detached, name lookup and all, so the hook stays fast;
# HUP ignored, since the hook can exit first
ping() {
	wz="$HOME/.claude/bin/wz"
	[ -x "$wz" ] || return 0
	(
		trap '' HUP
		ping_sid=$(field session_id '0-9a-fA-F-')
		who=""
		command -v jq >/dev/null 2>&1 && who=$(jq -r --arg s "$ping_sid" \
			'select(.sessionId == $s) | .name // empty' "$HOME"/.claude/sessions/*.json \
			2>/dev/null | head -1)
		who=${who:-pane $WEZTERM_PANE}
		case $1 in
		push_notification) set -- 0.8 "$who" "$2" ;;
		worker_permission_prompt) set -- 0.7 "$who: a worker wants approval" "$2" ;;
		quota_auto_resume_stale) set -- 0.7 "$who: usage limit reset, waiting for Enter" "$2" ;;
		quota_auto_resume_disabled) set -- 0.7 "$who: usage limit, will not resume" "$2" ;;
		auth_storage_failure) set -- 0.7 "$who: login could not be saved" "$2" ;;
		*) set -- 0.4 "$who: refused, fell back" "$2" --quiet ;;
		esac
		sticky=""
		[ "$1" = 0.8 ] && "$wz" help 2>&1 | grep -q -- '--sticky' && sticky=--sticky
		"$wz" notify --pane "$WEZTERM_PANE" --rank "$1" $sticky ${4:-} -- "$2" "$3"
	) </dev/null >/dev/null 2>&1 &
}

case $state in
notify)
	msg=$(printf '%s' "$payload" | jq -r '.message // empty' 2>/dev/null)
	# A session can say something on purpose: its PushNotification tool, a background
	# worker waiting on approval, a refusal that fell back to another model. A toast each,
	# ranked for LEADER+t. The type decides the state, never the message: a push that
	# mentions permission is not a prompt
	kind=$(field notification_type 'a-z_')
	case $kind in
	push_notification | worker_permission_prompt | model_refusal_fallback | \
		quota_auto_resume_stale | quota_auto_resume_disabled | auth_storage_failure)
		ping "$kind" "$msg"
		;;
	esac
	case $kind in
	permission_prompt | worker_permission_prompt)
		state=asking
		detail=$(printf '%s' "$msg" |
			sed -n 's/.*to use \([A-Za-z][A-Za-z0-9_-]*\).*/\1/p' | head -1)
		;;
	quota_auto_resume_stale | quota_auto_resume_disabled)
		# A rate_limit errored record reads as parked until the reset, since Claude
		# resumes it then (autoContinueAtUsageLimit). These two say it will not: stale
		# slept through the reset and waits for Enter, disabled never resumes
		state=errored
		detail=rate_limit_${kind#quota_auto_resume_}
		;;
	*)
		# the 60s idle nag: Stop already recorded the truth, so leave it standing
		exit 0
		;;
	esac
	;;
asking)
	# PermissionRequest: fires at once, where Notification waits ~6s and resets on every
	# keystroke. Nothing clears it: readers drop it once the title spins again, or once the
	# registry stops after it, since Esc on the dialog ends the turn without a Stop.
	detail=$(field tool_name 'A-Za-z0-9_-')
	;;
done)
	# A live entry in background_tasks: the turn ended with the session's own children
	# running. Entries carry a status, and a finished one must not park the pane. Nor does
	# an artifact's live-update subscription: every publish arms one ("live updates for
	# artifact <url> (auto-armed on publish)", type monitor) and it never ends, so each
	# session that published read busy for PARKED_MONITOR_MAX and ccx kept its handed-over
	# source open as long. jq, because a task's command can hold any bracket a grep would
	# stop at.
	if command -v jq >/dev/null 2>&1; then
		live=$(printf '%s' "$payload" | jq -r '
			[ .background_tasks[]? | select((.status // "running")
				| test("^(completed|done|failed|killed|stopped|cancell?ed|errored)$") | not)
				| select(.type == "monitor"
					and ((.description // "") | startswith("live updates for artifact "))
					| not) ]
			| if length > 0 then "live:" + ((.[0].type // "") | gsub("[\t\n]"; " "))
			  else empty end' 2>/dev/null)
		if [ -n "$live" ]; then
			state=parked
			detail=${live#live:}
		fi
	elif printf '%s' "$payload" |
		grep -q '"background_tasks"[[:space:]]*:[[:space:]]*\[[[:space:]]*{'; then
		# [^]] stops the match running past the array
		state=parked
		detail=$(printf '%s' "$payload" |
			sed -n 's/.*"background_tasks"[[:space:]]*:[[:space:]]*\[[^]]*"type"[[:space:]]*:[[:space:]]*"\([A-Za-z_ -]*\)".*/\1/p' |
			head -1)
	fi
	# A /loop, ScheduleWakeup or CronCreate starts the next turn itself: done would let the
	# pane go cold and read as closable while the loop is still running
	if [ "$state" = done ] && printf '%s' "$payload" |
		grep -q '"session_crons"[[:space:]]*:[[:space:]]*\[[[:space:]]*{'; then
		state=parked
		detail=cron
	fi
	;;
errored)
	# StopFailure. Docs say `error`, one report says `error_type`, so both are tried.
	detail=$(field error 'a-z_')
	[ -n "$detail" ] || detail=$(field error_type 'a-z_')
	[ -n "$detail" ] || detail=unknown
	;;
esac

sid=$(field session_id '0-9a-fA-F-')

# cc-hold blocks further prompts to a reserved source, including scheduled ones.
if [ "$state" = working ] && [ -n "$sid" ] && [ -f "$HOME/.codex/fleet/transfers/$sid" ]; then
	exit 0
fi

# The pane -> session map is rewritten on every event, not just SessionStart: anything
# that took it (a nested claude before the guard above, a crashed restart) is taken back
# on the resident session's next turn. Not on `ended`, the event that says it is leaving.
if [ -n "$sid" ] && [ "$state" != ended ]; then
	map="$HOME/.claude/wezterm-sessions"
	[ -d "$map" ] || mkdir -p "$map" 2>/dev/null
	printf '%s\n' "$sid" >"$map/.$WEZTERM_PANE.$$" 2>/dev/null &&
		mv -f "$map/.$WEZTERM_PANE.$$" "$map/$WEZTERM_PANE" 2>/dev/null
fi

dir="$HOME/.claude/wezterm-state"
[ -d "$dir" ] || mkdir -p "$dir" 2>/dev/null || exit 0
stamp=$(date +%s)
printf '%s\t%s\t%s\t%s\n' "$state" "$stamp" "$detail" "$sid" \
	>"$dir/$WEZTERM_PANE" 2>/dev/null || exit 0

# Only an explicit, verified leader --new creates this one-turn request.
# Any other edge cancels it, including a parked Stop or a new prompt.
request="$HOME/.codex/fleet/claude-stop/$sid"
if [ -n "$sid" ] && [ -f "$request" ]; then
	# Before the request is taken: a terminal that closes now would leave it taken and not done
	trap '' HUP
	if [ "$state" = "done" ] && printf '%s' "$payload" |
		jq -e --arg sid "$sid" '.session_id == $sid and
			(.agent_id | not) and (.stop_hook_active | not)' >/dev/null 2>&1
	then
		mv "$request" "$request.$$" 2>/dev/null || exit 0
		(
			exec "$HOME/.claude/bin/cc-codex" claude-stop "$sid" "$$" "$stamp"
		) </dev/null >/dev/null 2>&1 &
	else
		rm -f "$request" 2>/dev/null
	fi
fi
exit 0
