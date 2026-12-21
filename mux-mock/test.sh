#!/bin/bash
# Every fleet path against an isolated wezterm-mux-server, headless (rig.sh).
# ./test.sh [keep]: keep leaves the server up to poke at
R=$(cd "$(dirname "$0")" && pwd)/rig.sh
RIG=$("$R" where)
H=$RIG/home C=$RIG/home/.claude
pass=0 fail=0 failed=""
ok() { pass=$((pass + 1)); printf 'PASS  %s\n' "$1"; }
no() { fail=$((fail + 1)); failed+="  $1"$'\n'; printf 'FAIL  %s\n' "$1"; [[ -n ${2:-} ]] && printf '      %s\n' "$2"; }
check() { local d=$1; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else no "$d"; fi; }
at() { local p=$1; shift; "$R" at "$p" "$@"; }
cli() { "$R" run wezterm cli --no-auto-start "$@"; }
# until a command succeeds, up to $2 seconds
upto() { local n=$(($1 * 10)); shift; until "$@" >/dev/null 2>&1; do ((n-- > 0)) || return 1; sleep 0.1; done; }
state() { cut -f1 "$C/wezterm-state/$1" 2>/dev/null; }
is_state() { [[ $(state "$1") == "$2" ]]; }
pane_of() { at 0 cc-roster | awk -F'\t' -v n="$1" '$2 == n { print $5 }'; }
has_pane() { cli list --format json | jq -e --argjson p "$1" 'any(.pane_id == $p)'; }
screen() { cli get-text --pane-id "$1"; }

"$R" down 2>/dev/null
"$R" up || exit 1
S1=11111111-1111-4111-8111-111111111111 S2=22222222-2222-4222-8222-222222222222

echo "== spawn under the server, hooks keyed by its pane ids"
p1=$(cli spawn --new-window --workspace w1 --cwd "$H/proj/a" -- claude --session-id $S1 --name alpha -- first prompt)
p2=$(cli split-pane --pane-id "$p1" --right --cwd "$H/proj/b" -- claude --session-id $S2 --name beta)
upto 10 is_state "$p1" done
check "SessionStart map: wezterm-sessions/$p1 = alpha's sid" grep -qx $S1 "$C/wezterm-sessions/$p1"
check "SessionStart map: wezterm-sessions/$p2 = beta's sid" grep -qx $S2 "$C/wezterm-sessions/$p2"
check "pane-state: working then done on pane $p1, sid in field 4" \
	awk -F'\t' -v s=$S1 '$1 == "done" && $4 == s { f = 1 } END { exit !f }' "$C/wezterm-state/$p1"
check "cc-tint painted pane $p1 and $p2" test -s "$C/cache/cc-tint-painted/$p1" -a -s "$C/cache/cc-tint-painted/$p2"
check "statusLine wrote cache/context with expires_at" awk 'NF >= 4 && $4 > 0 { f = 1 } END { exit !f }' "$C/cache/context/$S1"
check "a hook with no tty up the tree (nested claude) leaves the map alone" bash -c "
	$R at $p2 sh -c 'echo {\\\"session_id\\\":\\\"99999999-9999-4999-8999-999999999999\\\"} | $C/hooks/wezterm-session-map.sh'
	grep -qx $S2 $C/wezterm-sessions/$p2"

echo "== readers"
check "cc-roster: alpha at pane $p1" test "$(pane_of alpha)" = "$p1"
check "cc-roster --row beta" bash -c "$R at 0 cc-roster --row beta | grep -q $S2"
at 0 cc-roster --digest >/dev/null
check "cc-roster --digest: both panes in fleet-digest" bash -c "grep -q '^$p1	$S1' $C/cache/fleet-digest && grep -q '^$p2	$S2' $C/cache/fleet-digest"
check "cc-fleet --tsv: workspace w1, both" bash -c "[ \$($R at 0 cc-fleet --tsv | awk -F'\t' '\$1 == \"w1\"' | wc -l) -eq 2 ]"
check "cc-fleet --brief runs" at 0 cc-fleet --brief
check "cc-peers lists both" bash -c "$R at 0 cc-peers | grep -q alpha && $R at 0 cc-peers | grep -q beta"
check "cc-board --tsv --all: 11 fields per row" bash -c "$R at 0 cc-board --tsv --all | awk -F'\t' 'NF != 11 { bad = 1 } END { exit bad || NR != 2 }'"
check "cc-board --once --all draws both" bash -c "CC_BOARD_SIZE=30x100 $R at 0 cc-board --once --all | grep -q beta"
check "cc-board --once w1" bash -c "$R at $p1 cc-board --once w1 | grep -q beta"

echo "== wz"
check "wz tree -c -a" bash -c "$R at 0 wz tree -c -a | grep -q alpha"
check "wz read alpha" bash -c "$R at 0 wz read alpha -t 5 | grep -q 'stub reply to: first prompt'"
check "wz grep -a" bash -c "$R at 0 wz grep -a 'first prompt' | grep -q '^$p1'"
check "wz top -a" at 0 wz top -a
check "wz last alpha: its last reply, from the transcript" bash -c "$R at 0 wz last alpha | grep -q 'stub reply to: first prompt'"
at 0 wz send --enter beta "hello from wz" >/dev/null 2>&1
upto 10 grep -q 'stub reply to: hello from wz' "$C/projects/"*/$S2.jsonl
check "wz send --enter beta: a turn ran" grep -q 'stub reply to: hello from wz' "$C/projects/"*/$S2.jsonl
check "wz wait beta --state idle" at 0 wz wait beta --state idle --timeout 5
check "wz key beta enter" at 0 wz key beta enter
check "wz send . from inside a pane resolves to its own" bash -c "$R at $p2 wz read . -t 1"
at 0 wz notify --pane "$p1" --rank 0.5 "mock title" "mock body" >/dev/null 2>&1
check "wz notify: notify-log names pane $p1 and its sid" grep -q "	$p1	0.5	mock title	$S1" "$C/cache/notify-log"
upto 5 grep -q 'mock title' "$H/toasts.log"
check "wz notify: cc-toast called with --pane $p1" grep -q -- "--pane $p1" "$H/toasts.log"
check "wz toasts" bash -c "$R at 0 wz toasts | grep -q 'mock title'"
check "wz go alpha headless (activate-pane, no client)" at 0 wz go alpha
check "wz events --daemon / --status / --stop" bash -c "($R at 0 wz events --daemon --interval 1 &); n=0; until $R at 0 wz events --status | grep -q running; do ((n++ < 50)) || exit 1; sleep 0.1; done; $R at 0 wz events --stop"

echo "== cold refusal"
cp "$C/cache/context/$S2" "$RIG/ctx.bak"
awk -F'\t' -v OFS='\t' '{ $4 = 1000; print }' "$RIG/ctx.bak" >"$C/cache/context/$S2"
check "wz send refuses a cold idle session" bash -c "! $R at 0 wz send beta 'should not arrive'"
check "wz send --force types anyway" at 0 wz send --force beta "ping"
cp "$RIG/ctx.bak" "$C/cache/context/$S2"

echo "== cc-spawn"
p3=$(at "$p1" cc-spawn --name gamma --cwd "$H/proj/a" "spawned prompt" 2>/dev/null | tail -1)
check "cc-spawn tab: new pane $p3" has_pane "${p3:--1}"
upto 10 is_state "$p3" done
check "cc-spawn tab: gamma ran its prompt" bash -c "$R at 0 wz last gamma | grep -q 'spawned prompt'"
check "cc-spawn tab: tabbeside queued for the GUI (server ids: $p3 beside $p1)" \
	bash -c "cat $C/fleet/actions.d/* | grep -q '^tabbeside	$p3	$p1'"
p4=$(at "$p1" cc-spawn --squeeze --right --name delta --cwd "$H/proj/b" "split prompt" 2>/dev/null | tail -1)
check "cc-spawn --squeeze --right: split pane $p4 in alpha's tab" bash -c "
	$R run wezterm cli --no-auto-start list --format json | jq -e --argjson a $p1 --argjson b ${p4:--1} \
	'(map(select(.pane_id == \$a))[0].tab_id) == (map(select(.pane_id == \$b))[0].tab_id)'"
p5=$(at 0 cc-spawn --window --workspace w3 --name eps --cwd "$H/proj/a" "window prompt" 2>/dev/null | tail -1)
check "cc-spawn --window --workspace w3" bash -c "$R run wezterm cli --no-auto-start list --format json | jq -e --argjson p ${p5:--1} 'any(.pane_id == \$p and .workspace == \"w3\")'"
check "cc-spawn refuses a name a live session holds" bash -c "! $R at $p1 cc-spawn --name beta --cwd $H/proj/a"
p6=$(at 0 cc-spawn --window --workspace w3 --shell --cwd "$H/proj/a" 2>/dev/null | tail -1)
check "cc-spawn --shell into an existing workspace (a tab)" has_pane "${p6:--1}"

echo "== cc-handover --new"
upto 10 is_state "$p1" done
at "$p1" cc-handover alpha --new --why "mock test" >"$RIG/handover.out" 2>&1 &
hpid=$!
upto 60 bash -c "! kill -0 $hpid"
check "cc-handover --new exits 0" wait $hpid
succ=$(awk -F'\t' -v s=$S1 '$2 == s { print $5 }' "$C/fleet/succession" | tail -1)
check "succession: alpha -> pane ${succ:-?}" test -n "$succ"
upto 90 bash -c "! $R run wezterm cli --no-auto-start list --format json | jq -e 'any(.pane_id == $p1)'"
check "source pane $p1 closed once stopped" bash -c "! $R run wezterm cli --no-auto-start list --format json | jq -e 'any(.pane_id == $p1)'"
upto 20 test "$(pane_of alpha)" = "${succ:-x}"
check "successor at pane $succ took the name alpha" test "$(pane_of alpha)" = "${succ:-x}"
check "brief and scrollback written" bash -c "ls $C/fleet/handover/alpha-*.md $C/fleet/handover/alpha-*.scrollback.txt"
check "wz successor $S1" bash -c "$R at 0 wz successor $S1 | grep -q '^$succ'"
check "successor got the brief as its first prompt" bash -c "grep -q 'You are picking this work up fresh' $C/projects/*/\$(cat $C/wezterm-sessions/$succ).jsonl"
check "the source was renamed alpha-old before it closed" grep -q '"customTitle":"alpha-old"' "$C/projects/"*/$S1.jsonl

echo "== pane moves and closes"
check "wz break $p4 (move-pane-to-new-tab)" at 0 wz break "$p4"
check "wz join $p4 beside beta" at 0 wz join "$p4" beta --right
check "wz reflow headless refuses: no client, no screen" bash -c "! $R at 0 wz reflow --dry-run"
check "wz reflow --window 1 --dry-run" at 0 wz reflow --window 1 --dry-run
check "wzcli kill-pane of w3's last pane keeps a shell there" bash -c "
	for p in \$($R run wezterm cli --no-auto-start list --format json | jq -r '.[] | select(.workspace == \"w3\") | .pane_id'); do
		$R run \$HOME/.claude/bin/wzcli kill-pane --pane-id \$p 2>/dev/null; done; true
	$R run wezterm cli --no-auto-start list --format json | jq -e 'any(.workspace == \"w3\")'"
check "wz rmws w3 deletes it" bash -c "$R at 0 wz rmws w3 --force && ! $R run wezterm cli --no-auto-start list --format json | jq -e 'any(.workspace == \"w3\")'"
check "cc-fleet kill via --reap dry is harmless" bash -c "$R at 0 cc-fleet --stale >/dev/null"
rm -f "$C/cache/reap-stamp"
at 0 cc-roster --digest >/dev/null
check "digest reaps the closed source's state file" test ! -e "$C/wezterm-state/$p1"

echo "== a client attaching changes nothing for scripts"
check "list-clients headless: empty" bash -c "[ \"\$($R run wezterm cli --no-auto-start list-clients --format json | jq length)\" = 0 ]"

echo
printf '%d passed, %d failed\n%s' "$pass" "$fail" "$failed"
[[ ${1:-} == keep ]] || "$R" down
