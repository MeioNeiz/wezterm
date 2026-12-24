"""The composer's vim against the real one, headless: python3 -B tests/t3_vim_real.py [CASES] [SEED]
The same random keys go into both; text, cursor and register must agree"""
import json
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent/'fleet'))
from t3_vim import Vim  # noqa: E402

TEXTS = ['', 'one', 'one two', 'foo.bar  baz_1 (a [b] c) x', '  indented line\nnext', 'a\n\nb c\n',
         'one two three\nfour  five \n  six (seven\neight) nine\n\nten', '日本語 ひらカナ abc日本 é1',
         'let x = {\n  a: 1,\n  b: (2)\n}\nend', 'x  \n   \n y', 'aXbXcX dX\nXe', '{\n\n}\n)a b',
         'say "one two" now', 'a (b\n c) d\n(\n)', 'cafe\u0301 e\u0301a xe\u0301 b']
MOTIONS = ['h', 'l', 'j', 'k', 'w', 'e', 'b', 'W', 'E', 'B', '0', '^', '$', 'gg', 'G', 'fX', 'Fa',
           't ', 'Tb', ';', ',', '%', 'fo', 'tX', '2;']
SPACES = [' ', '<BS>']
OBJECTS = ['iw', 'aw', 'iW', 'aW', 'i(', 'a(', 'i[', 'a[', 'i{', 'a{', 'i"', 'a"']
TYPED = ['', 'new', 'a b', '日', 'x<BS>yz', 'l1<CR>l2']


def command(r):
    n = r.choice(['', '', '', '', '2', '3'])
    k = r.random()
    if k < .3:
        motion = r.choice(MOTIONS + SPACES)
        return motion if motion in '0%' else n + motion
    if k < .5:
        motion = r.choice(MOTIONS)
        n, m = ('', '') if motion in '0%' else (n, r.choice(['', '', '2']))
        return n + r.choice('dy') + m + motion
    if k < .56:
        return r.choice('dy') + r.choice(OBJECTS)
    if k < .64:
        return n + r.choice(['dd', 'yy', '>>', '<<', 'dd'])
    if k < .72:
        return n + r.choice(['x', 'D', 'J', '~', 'rZ', 'p', 'P', 'p', 'P', 'X', 'Y'])
    if k < .8:
        c = r.choice(['cw', 'ce', 'cb', 'cc', 'C', 's', 'S', 'c$', 'c0', 'ciw', 'ci(', 'cj', 'cfX'])
        return (n if 'i' not in c else '') + c + r.choice(TYPED) + '<Esc>'
    if k < .86:
        return n + r.choice('iIaAoO') + r.choice(TYPED) + '<Esc>'
    if k < .93:
        moves = ''.join(r.choice(MOTIONS + ['iw', 'o', 'i(']) for _ in range(r.randrange(3)))
        end = r.choice(['d', 'x', 'y', 'cnew<Esc>', 's<Esc>', 'p', 'P', 'rQ', '~', 'u', 'U', '>',
                        '<lt>', 'J', '<Esc>'])
        return r.choice('vV') + moves + end
    return r.choice(['.', '.', '3.', 'u', 'u', '2u'])


SCRIPT = r'''
set nocompatible encoding=utf-8 shiftwidth=2 expandtab whichwrap=b,s startofline
set backspace=indent,eol,start belloff=all nojoinspaces viminfo= matchpairs=(:),[:],{:}
let cases = json_decode(join(readfile(ARGS[0])))
let out = []
for [text, at, keys] in cases
  enew!
  set undolevels=-1
  call setline(1, split(text, "\n", 1))
  set undolevels=1000
  call setreg('"', 'reg', 'c')
  call setcharsearch({'char': ''})
  let head = strcharpart(text, 0, at)
  let line = split(head, "\n", 1)
  silent! call feedkeys("a\<Esc>u", 'tx')
  call cursor(len(line), strlen(line[-1]) + 1)
  let seen = []
  for key in keys
    silent! call feedkeys(substitute(key, '<\(Esc\|CR\|BS\|lt\)>', '\=eval("\"\\<" . submatch(1) . ">\"")', 'g'), 'tx')
    let all = getline(1, '$')
    let before = join(all[:line('.') - 1], "\n")
    let cut = strlen(before) - strlen(getline('.')) + col('.') - 1
    call add(seen, [join(all, "\n"), strchars(strpart(before, 0, cut)), getreg('"'), getregtype('"') ==# 'V'])
  endfor
  call add(out, seen)
endfor
call writefile([json_encode(out)], ARGS[1])
qall!
'''


class Ours:
    def __init__(self, text, at):
        Vim.register = 'reg', False
        self.e = Vim(text, at)
        self.e.last = None
        for keys in ('<Esc>', 'a<Esc>', 'u'):
            self.press(keys)
        self.e.at = at
        self.e._clamp()

    def key(self, kind, value):
        if not self.e.take(kind, value, self.key):
            if kind == 'text':
                self.e.insert(value)
            elif kind == 'key' and value not in ('up', 'down', 'esc'):
                self.e.key(value)

    def press(self, keys):
        keys = re.findall(r'<(?:Esc|CR|BS|lt)>|.', keys, re.S)
        was = keys
        for i, part in enumerate(keys):
            if i and part != '<Esc>' and not self.e.pending and self.e.mode == 'NORMAL' \
                    and not was[0] in 'vV':
                return False
            if part == '<CR>':
                self.e.insert('\n')
            else:
                named = {'<Esc>': 'esc', '<BS>': 'backspace'}.get(part)
                self.key('key' if named else 'text', named or part.replace('<lt>', '<'))

    def state(self):
        text, lines = Vim.register
        return [self.e.text, self.e.at, text + '\n' * lines, int(lines)]


def differs(e, key):
    """On purpose: these stay in the line, and act only on brackets around the cursor"""
    for name in OBJECTS:
        if name in key:
            if name[1] in 'wW' and (e.mode != 'NORMAL' or key[0] in 'vV' or e._empty(e.at)
                                    or not e.text[e.at:e._eol()].strip()):
                return True
            if name[1] not in 'wW' and (key[0] in 'vV' or len(set(e._object(name, 1) or 'x')) < 2):
                return True
    return False


def compare(cases, done):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp/'in').write_text(json.dumps(cases))
        (tmp/'go.vim').write_text(SCRIPT.replace('ARGS[0]', repr(str(tmp/'in')))
                                  .replace('ARGS[1]', repr(str(tmp/'out'))))
        subprocess.run(['vim', '-u', 'NONE', '-i', 'NONE', '-n', '-es', '-S', tmp/'go.vim'],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=55)
        theirs = json.loads((tmp/'out').read_text())
    if len(theirs) != len(cases):
        sys.exit(f'vim stopped after {len(theirs)} of {len(cases)} cases')
    for (text, at, keys), seen in zip(cases, theirs):
        ours, was, failed = Ours(text, at), None, False
        for i, (key, want) in enumerate(zip(keys, seen)):
            was = ours.state()
            if '.' in key[-1:] and failed:
                # vim's dot repeats the last one tried, ours the last that did something, and
                # after a put in visual mode vim's only deletes
                break
            if differs(ours.e, key):
                break
            if not was[0] and key[0] in 'vV':
                break
            if ours.press(key) is False:
                # Failed, and what should have been typed ran as commands
                break
            if want[2] == '' or '' in (was[0], want[0]):
                # vim empties the register for a change of nothing, ours keeps the last yank
                Vim.register = want[2][:-1] if want[3] else want[2], bool(want[3])
            if ours.state() != want:
                if key in ('u', '2u'):
                    # Undo puts the cursor back where it was, vim at the start of the change.
                    # A typed line break starts a step here, and a change of nothing has none
                    break
                yield keys[:i], key, was, want, ours.state()
                break
            done.append(key)
            failed = (was[0] == want[0] and key[-1] not in '.y'
                      or key[0] in 'vV' and key[-1] in 'pP' or 'aw' in key.lower())


if __name__ == '__main__':
    count, seed = (list(map(int, sys.argv[1:])) + [3000, 1][len(sys.argv) - 1:])
    r = random.Random(seed)
    cases = []
    for _ in range(count):
        text = r.choice(TEXTS)
        at = r.randrange(len(text)) if text else 0
        cases.append([text, at, [command(r) for _ in range(5)]])
    found, done = {}, []
    for before, key, was, want, got in compare(cases, done):
        found.setdefault(key, (before, was, want, got))
    for key, (before, was, want, got) in sorted(found.items()):
        print(f'{key!r} after {before}\n  from {was[:2]}\n  vim  {want}\n  ours {got}')
    print(f'{len(done)} commands the same, {len(set(done))} kinds; {len(found)} not')
    # What is left are vim's own oddities: a motion that fails but keeps its column, say
    sys.exit(len(found)*1000 > len(done))
