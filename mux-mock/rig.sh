#!/bin/bash
# The fleet under its own wezterm-mux-server: scratch HOME with the repo's scripts and
# hooks linked in, an isolated socket, a stub claude. Never touches the live GUI or ~.
#   rig.sh up                 fresh HOME, server started
#   rig.sh down               stops this rig's server only
#   rig.sh run <cmd...>       as a process outside any pane
#   rig.sh at <pane> <cmd...> as if run inside that pane (WEZTERM_PANE)
#   rig.sh where              prints the rig dir
# MUX_MOCK moves the rig dir, MUX_COLS the width of its windows (80). It keeps its own pid file, so this runs beside a live server
set -u
CODE=$(cd "$(dirname "$0")" && pwd)
REPO=${CODE%/*}
RIG=${MUX_MOCK:-${TMPDIR:-/tmp}/cc-mux-mock}
RIG=${RIG%/}
H=$RIG/home
SOCK=$RIG/sock
PIDFILE=$RIG/pid
ENV=(env -i HOME="$H" USER="$USER" LANG=en_GB.UTF-8 TERM=xterm-256color SHELL=/bin/bash
	PATH="$RIG/bin:$H/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/Applications/WezTerm.app/Contents/MacOS"
	WEZTERM_CONFIG_FILE="$RIG/mux.lua" WEZTERM_UNIX_SOCKET="$SOCK")

server_pid() {
	local pid
	read -r pid 2>/dev/null <"$PIDFILE" || return 1
	# args: Linux cuts comm to 15 characters
	[[ $(ps -o args= -p "$pid" 2>/dev/null) == *wezterm-mux-server* ]] && echo "$pid"
}

case ${1:-} in
up)
	server_pid >/dev/null && { echo "rig.sh: this rig's server is up; rig.sh down first" >&2; exit 1; }
	mkdir -p "$RIG/bin"
	rm -rf "$H" "$SOCK"
	mkdir -p "$H/.claude/bin" "$H/.claude/hooks" "$H/.local/bin" "$H/proj/a" "$H/proj/b"
	cc -O -DSTUB="\"$CODE/stub-claude.sh\"" -o "$RIG/bin/claude" "$CODE/claude.c" || exit 1
	for f in "$REPO"/bin/*; do
		n=${f##*/}
		[[ $n == cc-toast ]] && continue
		ln -s "$f" "$H/.claude/bin/$n"
		ln -s "$f" "$H/.local/bin/$n"
	done
	# a toast is a line in toasts.log, never a panel on Jacob's screen
	printf '#!/bin/sh\necho "$(date +%%T) $*" >>"$HOME/toasts.log"\n' >"$H/.claude/bin/cc-toast"
	chmod +x "$H/.claude/bin/cc-toast"
	ln -s "$H/.claude/bin/cc-toast" "$H/.local/bin/cc-toast"
	for f in "$REPO"/hooks/*; do ln -s "$f" "$H/.claude/hooks/${f##*/}"; done
	ln -s "$REPO/statusline.sh" "$H/.claude/statusline.sh"
	# written before the server starts, or it comes up on the default socket
	cat >"$RIG/mux.lua" <<-EOF
		return {
			unix_domains = { { name = 'mock', socket_path = '$SOCK' } },
			default_prog = { '/bin/bash', '--noprofile', '--norc' },
			automatically_reload_config = false,
			initial_cols = ${MUX_COLS:-80},
		}
	EOF
	# not --daemonize: it leaves no pid file here on Linux
	(cd "$H" && exec nohup "${ENV[@]}" wezterm-mux-server >"$RIG/server.log" 2>&1 </dev/null) &
	echo $! >"$PIDFILE"
	for _ in $(seq 50); do [[ -S $SOCK ]] && break; sleep 0.1; done
	"${ENV[@]}" wezterm cli --no-auto-start list >/dev/null && echo "up: $SOCK"
	;;
down)
	if pid=$(server_pid); then
		kill "$pid"
		for _ in $(seq 50); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
	fi
	rm -f "$SOCK"
	;;
run) shift; cd "$H" && exec "${ENV[@]}" "$@" ;;
at) p=$2; shift 2; cd "$H" && exec "${ENV[@]}" WEZTERM_PANE="$p" "$@" ;;
where) echo "$RIG" ;;
*) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
