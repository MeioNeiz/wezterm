# What a typed claude and codex start, on every machine: ~/.zshrc sources this file from the
# repo. Interactive zsh only, and nothing at the top level but functions.
# In place of its own claude() and codex(), and never copied:
#     source ~/personal/wezterm/shell/agents.zsh
# test: tests/typed.py

# A typed claude or codex is a T3 thread when ~/.config/wezterm/t3-default names it. Native:
# --native, flags and subcommands not known here, agents' shells, and whatever T3 cannot take
__t3_typed() {
	local provider=$1 on
	local -a opts accts words
	shift
	[[ -t 0 && -t 1 && -z ${CLAUDECODE:-}${CODEX_THREAD_ID:-}${T3CODE_THREAD_ID:-} ]] || return 1
	accts=(${${(f)"$(<$HOME/.claude/accounts)"}%%[[:space:]]*}) 2>/dev/null
	while (($#)); do
		case $1 in
		--codex) provider=codex ;;
		--model|--account|--effort)
			[[ -n ${2:-} ]] || return 1
			if [[ $1 != --effort && $2 == codex ]]; then provider=codex; else opts+=("$1" "$2"); fi
			shift ;;
		--?*) ((${accts[(Ie)${1#--}]})) || return 1; opts+=(--account "${1#--}") ;;
		*) [[ $# == 1 && $1 != -* && $1 == *[[:space:]]* ]] || return 1; words=(-- "$1") ;;
		esac
		shift
	done
	[[ $provider != codex || ${opts[(Ie)--account]} == 0 ]] || return 1
	on=$(<$HOME/.config/wezterm/t3-default) 2>/dev/null
	[[ " ${on//[,[:space:]]/ } " == *" $provider "* ]] || return 1
	command cc-t3-ui --new $provider "${opts[@]}" "${words[@]}"
	(($? != 3))
}

# claude: TERM_PROGRAM=kitty because WezTerm's mux holds output on an unclosed
# synchronized-update frame forever and the pane freezes; kitty is not on claude's list for
# those markers yet keeps the enhanced keyboard. Account from the folder (cc-account).
claude() {
	if ((${@[(Ie)--native]})); then
		set -- "${(@)@:#--native}"
	elif __t3_typed claude "$@"; then
		return
	fi
	local use_codex=false account="" effort="" model=""
	local -a original opts
	original=("$@")
	opts=()
	while (($#)); do
		case $1 in
		--codex) use_codex=true ;;
		--model|--account|--effort)
			[[ -n ${2:-} ]] || { echo "$1 needs a value" >&2; return 2; }
			case $1 in
			--effort) effort=$2 ;;
			--model) if [[ $2 == codex ]]; then use_codex=true; else model=$2; fi ;;
			--account) if [[ $2 == codex ]]; then use_codex=true; else account=$2; fi ;;
			esac
			shift ;;
		*) break ;;
		esac
		shift
	done
	if $use_codex; then
		if [[ -n $account ]]; then
			echo "cannot combine Codex with a Claude account" >&2
			return 2
		fi
		[[ -n $model ]] && opts+=(--model "$model")
		[[ -n $effort ]] && opts+=(-c "model_reasoning_effort=$effort")
		command cc-codex run "${opts[@]}" "$@"
		return
	fi
	set -- "${original[@]}"
	local -a args accts acct_env
	local acct="" a new=--new
	accts=(${${(f)"$(<$HOME/.claude/accounts)"}%%[[:space:]]*}) 2>/dev/null
	for a in "$@"; do
		if [[ $a == --?* && ${accts[(Ie)${a#--}]} -gt 0 ]]; then
			acct=${a#--}
		else
			args+=("$a")
			[[ $a == --(resume|continue|from-pr)* || $a == -([a-z]|)[rc]* ]] && new=""
		fi
	done
	acct_env=(${(f)"$("$HOME/.claude/bin/cc-account" env $acct $new --cwd "$PWD")"}) || return 1
	env "${acct_env[@]}" TERM_PROGRAM=kitty FORCE_HYPERLINK=1 \
		claude --dangerously-skip-permissions "${args[@]}"
}

# A local TUI owns the pane and its hook environment. Keep CLI utilities native.
codex() {
	if ((${@[(Ie)--native]})); then
		set -- "${(@)@:#--native}"
	elif __t3_typed codex "$@"; then
		return
	fi
	case ${1:-} in
	agents|exec|e|review|login|logout|mcp|plugin|app-server|remote-control|completion|update|doctor|sandbox|debug|queue|archive|delete|migrate-*|unarchive|exec-server|features|help|--version|-V|--help|-h)
		command codex "$@" ;;
	*) command cc-codex run "$@" ;;
	esac
}

