"""A home with two live agents in its roster, whose panes are traps"""
A, B = (f'0000000{n}-0000-4000-8000-000000000000' for n in (1, 2))
# Any use of a pane is a failure, so these only take notes. The roster is the one read
TRAP = '#!/bin/bash\necho "$0 $*" >>"$HOME/touched"\nexit 1\n'
ROSTER = f'''#!/bin/bash
[[ $1 == --provider ]] && {{ [[ $2 == {B} || $2 == beta ]] && echo codex || echo claude; exit; }}
[[ $# == 0 ]] && {{ "$0" --row alpha; "$0" --row beta; exit; }}
case $2 in
alpha | {A}) printf '%s\\t' {A} alpha idle '' 7 /w 1 1; echo 1 ;;
beta | {B}) printf '%s\\t' {B} beta blocked question 8 /w 1 1; echo 1 ;;
*) exit 1 ;;
esac
'''


def machine(home):
    bin_ = home/'.claude/bin'
    bin_.mkdir(parents=True, exist_ok=True)
    (home/'.claude/sessions').mkdir(exist_ok=True)
    records = home/'.codex/fleet/records'
    records.mkdir(parents=True, exist_ok=True)
    (records/f'{B}.json').write_text('{}')
    for name, text in [('cc-roster', ROSTER)] + [(n, TRAP) for n in ('wz', 'wzcli', 'wezterm')]:
        (bin_/name).write_text(text)
        (bin_/name).chmod(0o755)
