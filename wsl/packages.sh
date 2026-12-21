#!/bin/bash
# WSL: what the Mac has from Homebrew for the shell the panes run (claude-config/wsl/zshrc).
# Run once as yourself, it asks for sudo; then setup.sh. WezTerm itself is the Windows one
set -eu

sudo apt-get update
# pulseaudio-utils + sound theme: wz notify's sound (paplay), through WSLg's audio
sudo apt-get install -y zsh zsh-autosuggestions zsh-syntax-highlighting zoxide eza bat \
	pulseaudio-utils sound-theme-freedesktop jq git python3 uuid-runtime

[ "$(getent passwd "$USER" | cut -d: -f7)" = /usr/bin/zsh ] ||
	sudo chsh -s /usr/bin/zsh "$USER"

# Debian names it batcat; fzf previews call bat
mkdir -p "$HOME/.local/bin"
ln -sfn /usr/bin/batcat "$HOME/.local/bin/bat"
fzf_tab="$HOME/.local/share/fzf-tab"
[ -d "$fzf_tab" ] || git clone --depth 1 https://github.com/Aloxaf/fzf-tab "$fzf_tab"
echo "done: now run setup.sh"
