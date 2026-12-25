#!/usr/bin/env bash
# Run hourly by the systemd timer or launchd agent setup.sh installs: follow origin,
# relink anything new.
# --ff-only refuses rather than merge over local edits; the unit then shows as failed
set -euo pipefail
cd "$(dirname "$0")/.."
# Moves of T3 agents that a restart broke off. A unit of its own: what this one starts ends with it
if [ "$(uname)" = Linux ]; then
	systemd-run --user --collect -q -p KillMode=process --setenv=PATH="$HOME/.local/bin:$PATH" \
		/usr/bin/python3 -B "$PWD/fleet/t3_move.py" again || true
else
	python3 -B "$PWD/fleet/t3_move.py" again || true
fi
git pull -q --ff-only
./setup.sh >/dev/null
