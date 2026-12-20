# nvm's default alias can resolve through lts/* and lts/<name> to an exact
# installed version. Keep node, npm and global tools on PATH from the first
# command. Load nvm itself only when asked and skip its automatic "use".
# Let nvm handle ambiguous versions, inherited selections and custom prefixes.
if [[ -s $NVM_DIR/nvm.sh ]]; then
	() {
		local version='' dir
		if [[ -r $NVM_DIR/alias/default && $PATH != *"$NVM_DIR/"* &&
			-z ${PREFIX:-}${NPM_CONFIG_PREFIX:-}${npm_config_prefix:-} &&
			${NVM_SYMLINK_CURRENT:-} != true && ! -f ~/.npmrc && ! -f .npmrc ]]; then
			version=$(<"$NVM_DIR/alias/default")
			if [[ $version == 'lts/*' && -r "$NVM_DIR/alias/lts/*" ]]; then
				version=$(<"$NVM_DIR/alias/lts/*")
			fi
			if [[ $version == lts/[a-z]* && ${version#lts/} != *[^a-z]* && -r $NVM_DIR/alias/$version ]]; then
				version=$(<"$NVM_DIR/alias/$version")
			fi
		fi
		dir=$NVM_DIR/versions/node/$version
		if [[ $version == v<->.<->.<-> && -x $dir/bin/node ]]; then
			nvm() {
				unfunction nvm
				source "$NVM_DIR/nvm.sh" --no-use || return
				nvm "$@"
			}
			export NVM_BIN="$dir/bin" NVM_INC="$dir/include/node"
			path=("$NVM_BIN" "${path[@]}")
			[[ -z ${MANPATH:-} ]] || export MANPATH="$dir/share/man:$MANPATH"
		else
			source "$NVM_DIR/nvm.sh"
		fi
	}
fi
