"""What agents say to each other, found in a thread: a message that came in, and a command
that only sends one. Reading alone, t3_view draws it"""
import json
import re
from pathlib import Path

FROM = re.compile(r'\[from ([^\]\n]{1,80})\] ')
# Ids of messages that say something and are nobody's receipt. While one waits, the next goes
# in it after an empty line (t3_spawn.add)
PLAIN = ('wz-', 'done-')
NEXT = re.compile(r'\n\n(?=' + FROM.pattern + ')')
# As t3_spawn and codex_fleet write a turn's end
ENDED = re.compile(r'(finished with a question|finished|stopped on an error|interrupted|cancelled)'
                   r'(?:: |$)')
# agent_mail's own last line, for the agent
HOW = re.compile(r'\n\n(\(Another agent, [^\n]*\))\s*$')
# Only what means the same to every shell. A quoted heredoc is how Claude writes a long text
HERE = r'"\$\(cat <<(?P<q>[\'"])(?P<tag>\w+)(?P=q)\n(?P<here>.*?)\n(?P=tag)\n\s*\)"'
PART = re.compile(HERE + r"|'(?P<single>[^']*)'"
                  r'|"(?P<double>(?:[^"\\$`]|\\.)*)"'
                  r'|(?P<bare>(?:[\w@%+=:,./~-]|\\[^\n])+)', re.S)
# What a send says when nobody got it
LOST = re.compile(r'no receipt from .*|.* has not been given it.*')
GAP = re.compile(r'(?:[ \t]|\\\n)+')
SHELL = re.compile(r'(?:(?:/usr(?:/local)?|/opt/homebrew)?/bin/)?(?:zsh|bash|sh) -l?c ')


def parts(text, mid):
    """What each agent said in the message with this id"""
    if not str(mid).startswith(PLAIN):
        return [text]
    starts = [0, *(m.end() for m in NEXT.finditer(text)), len(text) + 2]
    return [text[a:b - 2] for a, b in zip(starts, starts[1:])]


def heard(text):
    """(who, how their turn ended, what they say, the note for the agent, what stood before
    the last [from)"""
    m, before = FROM.match(text), ''
    if not m:
        return '', '', text, '', ''
    who = m[1]
    while (again := FROM.match(text, m.end())) and again[1] == who:
        before, m = text[:again.start()], again
    said, note = text[m.end():], HOW.search(text)
    if note:
        said = said[:note.start() - m.end()]
    end = ENDED.match(said)
    return who, end[1] if end else '', said[end.end():] if end else said, \
        note[1] if note else '', before


def lost(told, tool):
    """(a word or two, why) when a message that was sent did not arrive, going by what the
    sending `tool` or command answered. ('', '') when nothing says so"""
    if isinstance(told, list):
        told = '\n'.join(x.get('text') or '' for x in told if isinstance(x, dict))
    if tool:
        try:
            told = json.loads(told) if isinstance(told, str) else told
        except ValueError:
            return '', ''
        if isinstance(told, dict) and told.get('success') is False:
            return 'not delivered', str(told.get('message') or told.get('error') or '')
        return '', ''
    m = LOST.search(told if isinstance(told, str) else '')
    return ('not confirmed', m[0]) if m else ('', '')


def words(command):
    """One plain command as its arguments, or None when a shell might do more with it"""
    command = re.sub(r'\s+2>&1$', '', command.strip())
    out, at = [], 0
    while at < len(command):
        word, start = '', at
        while m := PART.match(command, at):
            kind = m.lastgroup
            part = m[kind]
            if kind == 'double':
                part = re.sub(r'\\([$`"\\\n])', lambda c: c[1].strip('\n'), part)
            elif kind == 'bare':
                part = re.sub(r'\\(.)', r'\1', part)
            word, at = word + part, m.end()
        if at == start:
            return None
        out.append(word)
        gap = GAP.match(command, at)
        if not gap and at < len(command):
            return None
        at = gap.end() if gap else at
    return out


def inside(command):
    """Codex puts a shell around every command it runs"""
    if not SHELL.match(command):
        return command
    got = words(command)
    return got[2] if got and len(got) == 3 else command


def sent(command):
    """(to whom, the text) of a command that is one wz send or cc-mail send, else None"""
    command = inside(command or '')
    # Ours alone: any other program of that name may do something else
    ours = rf'\s*(?:(?:~|{re.escape(str(Path.home()))})/\.(?:claude|local)/bin/)?(?:wz|cc-mail)'
    if not re.match(ours + r'\s+send\s', command):
        return None
    got = words(command)
    if not got:
        return None
    tool, args, rest = got[0].rsplit('/', 1)[-1], got[2:], []
    takes = {'wz': {'--timeout'}, 'cc-mail': {'--id'}}.get(tool)
    flags = {'wz': {'--enter', '--receipt', '--idle', '--force'}, 'cc-mail': {'--force'}}.get(tool)
    if takes is None:
        return None
    while args:
        word = args.pop(0)
        if word == '--':
            rest += args
            break
        if word in takes and args:
            args.pop(0)
        elif word.startswith('-') and (tool == 'cc-mail' or not rest):
            if word not in flags:
                return None
        else:
            rest.append(word)
            if tool == 'wz':
                rest += args
                break
    if len(rest) < 2 or rest[0] == '.' or rest[1:] == ['-']:
        return None
    text = ' '.join(rest[1:])
    # Some put their own name on it, which wz does too
    own = FROM.match(text)
    return rest[0].removeprefix('t3:'), text[own.end():] if own else text
