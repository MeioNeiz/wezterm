#!/bin/bash
# Where cc-spawn puts a pane and what wz reflow does, at the big monitor's width and the
# laptop's. Its own rig, so it runs beside test.sh
CODE=$(cd "$(dirname "$0")" && pwd)
R=$CODE/rig.sh
export MUX_MOCK=${TMPDIR:-/tmp}/cc-mux-layout
fail=0
cli() { "$R" run wezterm cli --no-auto-start "$@"; }
spawn() {
	local from=$1 name=$2
	shift 2
	"$R" at "$from" cc-spawn --name "$name" --cwd "$MUX_MOCK/home/proj/a" "$@" go 2>/dev/null |
		tail -1
}
# a tab a word, panes left to right by width: "143,142,142 429"
shape() {
	cli list --format json | jq -r --arg ws "$1" '[map(select(.workspace == $ws)) | to_entries
		| map(.value + {at: .key}) | group_by(.tab_id) | sort_by(.[0].at)[]
		| sort_by(.left_col) | map(.size.cols | tostring) | join(",")] | join(" ")'
}
is() {
	if [[ $2 == "$3" ]]; then echo "PASS  $1: $2"; else
		fail=1
		echo "FAIL  $1: got \"$2\", want \"$3\""
	fi
}
first() {
	cli spawn --new-window --workspace "$1" --cwd "$MUX_MOCK/home/proj/a" -- \
		claude --session-id "$(uuidgen | tr 'A-F' 'a-f')" --name "$1-0"
}

for cols in 429 211; do
	"$R" down 2>/dev/null
	MUX_COLS=$cols "$R" up >/dev/null || exit 1
	echo "== $cols columns"
	if ((cols == 429)); then
		three=142,142,143 two=214,214 one=429
		want_six="$three $three" want_left=143,142,142
	else
		three="" two=105,105 one=211
		want_six="$two $two $two" want_left=""
	fi
	p=$(first six)
	for i in 1 2 3 4 5; do spawn "$p" "six-$i" >/dev/null; done
	is "six spawned from one pane, back to back" "$(shape six)" "$want_six"
	tab_of() {
		cli list --format json | jq --argjson p "$1" '.[] | select(.pane_id == $p).tab_id'
	}
	last_tab=$(cli list --format json | jq '[.[] | select(.workspace == "six")][-1].tab_id')
	new=$(spawn "$p" six-7)
	anchor=$(cat "$MUX_MOCK"/home/.claude/fleet/actions.d/* 2>/dev/null |
		awk -F'\t' -v n="$new" '$1 == "tabbeside" && $2 == n { print $3 }')
	is "the seventh's tab goes after the full ones, not beside the spawner" \
		"$(tab_of "${anchor:-0}")" "$last_tab"
	p=$(first tabs)
	spawn "$p" tabs-1 --tab >/dev/null
	is "--tab fills" "$(shape tabs)" "$two"
	spawn "$p" tabs-2 --new-tab >/dev/null
	is "--new-tab does not" "$(shape tabs)" "$two $one"
	p=$(first ws)
	spawn 0 ws-1 --workspace ws >/dev/null
	is "--workspace fills" "$(shape ws)" "$two"
	if [[ -n $want_left ]]; then
		spawn "$p" ws-2 --left >/dev/null
		is "--left evens out too" "$(shape ws)" "$want_left"
	fi
	p=$(first shell)
	"$R" run wezterm cli --no-auto-start spawn --pane-id "$p" -- cat >/dev/null
	for i in 1 2 3; do spawn "$p" "shell-$i" >/dev/null; done
	[[ $cols == 429 ]] && want="$three $one $one" || want="$two $one $two"
	is "another tab's shell is never split" "$(shape shell)" "$want"
	p=$(first hand)
	cli split-pane --pane-id "$p" --bottom -- cat >/dev/null
	spawn "$p" hand-1 >/dev/null
	is "a stacked tab: beside the pane itself" "$(shape hand | tr ',' '\n' | sort -n |
		tr '\n' ' ')" "$(printf '%s\n' "${two/,*/}" "${two/*,/}" "$one" | sort -n | tr '\n' ' ')"
	p=$(first pack)
	for i in 1 2 3 4; do spawn "$p" "pack-$i" --new-tab >/dev/null; done
	win=$(cli list --format json | jq --argjson p "$p" '.[] | select(.pane_id == $p).window_id')
	"$R" at 0 wz reflow --window "$win" >/dev/null
	is "reflow alone does not pack" "$(shape pack)" "$one $one $one $one $one"
	"$R" at 0 wz reflow --fill --window "$win" >/dev/null
	got=$(shape pack)
	[[ $cols == 429 ]] && want="3 2" || want="2 2 1"
	is "reflow --fill packs five ($got)" \
		"$(for t in $got; do awk -F, '{ printf "%s ", NF }' <<<"$t"; done | sed 's/ $//')" "$want"
done
"$R" down
exit $fail
