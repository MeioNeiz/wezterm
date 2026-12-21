"""Choose a provider before a fresh launch. Never inspect prompts or live sessions."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


BIN = Path.home()/'.claude/bin'
DEFAULTS = {'chat': 'codex', 'lead': 'claude', 'worker': 'codex'}
PROVIDERS = ('claude', 'codex')


def check(cwd, *args, env=None):
    return subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=3)


def claude_login(cwd):
    env = os.environ.copy()
    account = BIN/'cc-account'
    if account.is_file():
        # Ask the same folder selector as cc-spawn. Never evaluate shell output.
        result = check(cwd, account, 'env', '--new')
        lines = result.stdout.splitlines()
        if result.returncode:
            return 'unknown'
        if lines == ['-u', 'CLAUDE_CONFIG_DIR']:
            env.pop('CLAUDE_CONFIG_DIR', None)
        elif len(lines) == 1 and lines[0].startswith('CLAUDE_CONFIG_DIR=/'):
            env['CLAUDE_CONFIG_DIR'] = lines[0].split('=', 1)[1]
        elif lines:
            return 'unknown'

    result = check(cwd, 'claude', 'auth', 'status', '--json', env=env)
    data = json.loads(result.stdout)
    if isinstance(data, dict):
        if data.get('loggedIn') is True and not result.returncode:
            return 'signed in'
        if data.get('loggedIn') is False:
            return 'signed out'
    return 'unknown'


def codex_login(cwd):
    result = check(cwd, 'codex', 'login', 'status')
    # The CLI may include account details on stderr. Never forward its output.
    for line in (result.stdout + '\n' + result.stderr).splitlines():
        if not result.returncode and (line == 'Logged in' or line.startswith('Logged in ')):
            return 'signed in'
        if line.strip() == 'Not logged in':
            return 'signed out'
    return 'unknown'


def status(cwd, provider):
    if not shutil.which(provider):
        return 'CLI missing'
    try:
        return (claude_login if provider == 'claude' else codex_login)(cwd)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 'unknown'


def setting(cwd, key, default):
    key = 'fleet.' + key
    if not shutil.which('git'):
        return default
    try:
        result = check(cwd, 'git', 'config', '--get', key)
    except subprocess.TimeoutExpired:
        raise ValueError('timed out reading ' + key) from None
    if result.returncode == 1:
        return default
    value = result.stdout.strip()
    if result.returncode or value not in PROVIDERS:
        raise ValueError(f'expected claude or codex for {key}')
    return value


def choose(cwd, role, *, provider=None, states=None):
    provider = provider or setting(cwd, 'provider', None)
    preferred = provider or setting(cwd, role, DEFAULTS[role])
    candidates = [preferred]
    if not provider:
        candidates.extend(p for p in PROVIDERS if p != preferred)
    if states is None:
        states = {}
    for name in candidates:
        if name not in states:
            states[name] = status(cwd, name)
        if states[name] == 'signed in':
            return name
    detail = ', '.join(f'{p} {states[p]}' for p in candidates)
    raise ValueError('no confirmed login (' + detail + ')')


def main():
    parser = argparse.ArgumentParser(
        description='Preview local logins or open one fresh tab in this workspace.',
        epilog='Set a preference with git config fleet.lead codex (also chat, worker). '
               'Use git config fleet.provider claude for Claude-only automatic routing. '
               'A role selects a provider and tab name only. No leadership transfer.')
    parser.add_argument('role', nargs='?', choices=DEFAULTS)
    parser.add_argument('--provider', choices=PROVIDERS, help='require this provider')
    parser.add_argument('--name', help='override the project-role tab name')
    parser.add_argument('--ask', action='store_true', help='request permission prompts')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('brief', nargs='*', help='optional opening prompt after --')
    args = parser.parse_intermixed_args()
    cwd = Path.cwd()
    if not args.role:
        if args.name or args.provider or args.ask or args.brief:
            parser.error('choose a role for a new tab')
        only = setting(cwd, 'provider', None)
        states = {p: status(cwd, p) if not only or only == p else 'disabled'
                  for p in PROVIDERS}
        print(' | '.join(f'{p} {s}' for p, s in states.items()))
        if 'signed in' in states.values():
            for role in DEFAULTS:
                print(role, choose(cwd, role, provider=only, states=states))
        else:
            print('No confirmed login.')
        print('Login status does not verify plan or quota.')
        return

    provider = choose(cwd, args.role, provider=args.provider)
    pane = os.environ.get('WEZTERM_PANE')
    if not pane and not args.dry_run:
        raise ValueError('open a team tab from WezTerm')
    base = re.sub('[^a-z0-9_.-]+', '-', cwd.name.lower()).strip('-') or 'project'
    name = args.name or f'{base}-{args.role}'
    cmd = [str(BIN/'cc-spawn'), '--tab', '--from', pane or '0', '--cwd', str(cwd),
           '--name', name]
    if args.dry_run:
        cmd.append('--dry-run')
    if args.ask:
        cmd.append('--ask')
    if provider == 'codex':
        cmd.append('--codex')
    if args.brief:
        cmd.extend(['--', *args.brief])
    else:
        cmd.append('--interactive')
    print(f'{name} via {provider}', file=sys.stderr, flush=True)
    os.execv(cmd[0], cmd)
