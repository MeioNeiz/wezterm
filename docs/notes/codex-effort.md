# Codex effort in WSL, 23 December 2026

Jacob wants Astra Medium for new sessions. Set model_reasoning_effort to
medium in ~/.codex/config.toml on the PC. Removed the unconditional High
argument from bin/cc-spawn so the shell and both fleet launchers inherit
one setting. Explicit --effort still wins. Existing tabs keep their selection.

Fleet.test_dry reproduced the High argument before the fix. It and
Fleet.test_fork_and_relaunch passed afterwards. bash -n passed. Codex
config/read returned medium for MeioSimEngine and WezTerm. No live launch
or session restart. Check the footer on the next ordinary fresh tab.
