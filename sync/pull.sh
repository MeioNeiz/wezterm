#!/usr/bin/env bash
# Run by the systemd timer setup.sh installs: follow origin, relink anything new.
# --ff-only refuses rather than merge over local edits; the unit then shows as failed
set -euo pipefail
cd "$(dirname "$0")/.."
git pull -q --ff-only
./setup.sh >/dev/null
