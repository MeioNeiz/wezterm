#!/bin/bash
# PreToolUse (Bash): deny a pkill with more than one pattern. macOS stops reading options at
# the first pattern, so in `pkill -f "next-server" -n` the -n is a second pattern matching any
# command line with "-n" in it: every session started with --name died (23 Dec 2026).
# pgrep too, when the command also kills. killall is left alone: it matches exact names.
# Builtins only until pkill/pgrep appears: runs on every Bash call.
# macOS only (setup.sh): Linux reads options after the pattern too
# test: tests/pkill_guard.py
IFS= read -r -d '' input
[[ $input == *pkill* || ($input == *pgrep* && $input == *kill*) ]] || exit 0
printf '%s' "$input" | python3 -I -c '
import json, re, sys

cmd = str((json.load(sys.stdin).get("tool_input") or {}).get("command", ""))
START = re.compile(r"""(?:^|[;&|(){}\n`"\x27]|\b(?:sudo|then|do|else|exec|command|xargs|!)\s)\s*"""
                   r"""(?:/usr/bin/)?(pkill|pgrep)(?=\s)""")
REDIRECT = re.compile(r"\d*(?:>>?|<)\s*(?:&\d|[^\s;&|]+)|&>\s*\S+")
WORD = re.compile(r"""[ \t]*((?:"(?:\\.|[^"\\])*"|\x27[^\x27]*\x27|\\.|\$\([^)]*\)|[^\s;&|()<>"\x27`\\])+)""", re.S)
TAKES_VALUE = re.compile(r"-[a-z]*[FGPUdgtu]$|--(?:signal|pidfile|parent|euid|uid|group|pgroup|terminal|session|delimiter)$")
kills = re.search(r"\bp?kill\b", cmd)

def patterns(rest):
    rest = REDIRECT.sub(" ", rest.replace("\\\n", " "))
    pos, found, value, ended = 0, [], False, False
    while m := WORD.match(rest, pos):
        pos, word = m.end(), m[1]
        if word.startswith("#"):
            break
        if value:
            value = False
        elif found or ended or not word.startswith("-"):
            found.append(word)
        elif word == "--":
            ended = True
        else:
            value = bool(TAKES_VALUE.match(word))
    return found

for m in START.finditer(cmd):
    if m[1] == "pgrep" and not kills:
        continue
    found = patterns(cmd[m.end():])
    if len(found) > 1:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason":
                f"pkill guard: {m[1]} here gets {len(found)} patterns ({chr(32).join(found)}) and "
                "matches any process fitting ANY of them. On macOS an option after the pattern is "
                "a pattern too: a trailing -n once killed 12 Claude sessions. Put every option "
                "before one quoted pattern, e.g. pkill -n -f \"next dev -p 3107\". Better, "
                "kill the PID you started, or the one from lsof -ti :PORT."}}))
        break
'
exit 0
