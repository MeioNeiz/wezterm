#!/usr/bin/python3
"""A stand-in `claude` for a T3 server under test: stream-json, no network, no model.
The prompt's first word picks what it does: slow, slower, long, tool, wait, on, run (a shell
command), escape, ask, form, approve, server (an MCP server asks), agent (a subagent of its own),
delegate (one of T3's, given the rest), fail; else an echo. T3
passes a streaming reply on by paragraph, so slow writes paragraphs. Every prompt goes to
$HOME/fake-claude.log, for counting deliveries; one that starts with lost is lost the first
time. $HOME/fake-limits, if there, is the rate_limit_info it reports."""
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

ARGS = sys.argv[1:]
HOME = os.environ['HOME']
if '--version' in ARGS:
    print('2.1.355 (Claude Code)')
    sys.exit()
if 'auth' in ARGS:
    print(json.dumps({'loggedIn': True, 'authMethod': 'claude.ai', 'apiProvider': 'firstParty',
                      'email': 'fake@example.invalid', 'subscriptionType': 'max'}))
    sys.exit()


def option(name):
    for i, a in enumerate(ARGS):
        if a == name:
            return ARGS[i + 1]
        if a.startswith(name + '='):
            return a.split('=', 1)[1]


SID = option('--resume') or option('--session-id') or str(uuid.uuid4())
MODEL = option('--model') or 'claude-opus-5-6'
prompts, answers = queue.Queue(), {}
stop, moved = threading.Event(), threading.Event()
wlock = threading.Lock()
servers = {}  # MCP, as T3 gives them
answered = {}  # the message the running turn is for


def out(**m):
    with wlock:
        sys.stdout.write(json.dumps(m) + '\n')
        sys.stdout.flush()


def log(**m):
    with open(f'{HOME}/fake-claude.log', 'a') as f:
        f.write(json.dumps({'pid': os.getpid(), 'sid': SID, **m}) + '\n')


def write_down(text):
    """What it has read, where the real one keeps it"""
    path = Path(HOME, '.claude/projects/fake', f'{SID}.jsonl')
    path.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    with path.open('a') as f:
        f.write(json.dumps(dict(type='user', timestamp=now,
                                message=dict(role='user', content=text)),
                           separators=(',', ':')) + '\n')


def lost_on_its_way(text):
    """The first time, a prompt that starts with lost"""
    with open(f'{HOME}/fake-claude.log') as f:
        return text.startswith('lost') and json.dumps({'lost': text})[1:-1] not in f.read()


def stage(prompt, state):
    """T3 keeps a turn open for a message it was given until this says it was started"""
    if prompt:
        out(type='command_lifecycle', command_uuid=prompt, state=state, session_id=SID,
            uuid=str(uuid.uuid4()))


def reader():
    for line in sys.stdin:
        m = json.loads(line)
        if m['type'] == 'control_request':
            kind = m['request']['subtype']
            body = {}
            if kind == 'initialize':
                body = {'commands': [], 'agents': [], 'output_style': 'default',
                        'available_output_styles': ['default'],
                        'models': [{'value': 'default', 'displayName': 'Default',
                                    'description': 'fake'}],
                        'account': {'email': 'fake@example.invalid', 'subscriptionType': 'max'},
                        'pid': os.getpid()}
            elif kind == 'mcp_set_servers':
                servers.update(m['request'].get('servers', {}))
                body = {'added': list(m['request'].get('servers', {})), 'removed': [],
                        'errors': {}}
            elif kind == 'interrupt':
                stop.set()
            elif kind == 'background_tasks':
                moved.set()
            out(type='control_response', response={
                'subtype': 'success', 'request_id': m['request_id'], 'response': body})
        elif m['type'] == 'control_response':
            r = m['response']
            box = answers.get(r['request_id'])
            if box:
                box.put(r.get('response') or {'behavior': 'deny', 'message': r.get('error')})
        elif m['type'] == 'user':
            content = m['message']['content']
            text = content if isinstance(content, str) else ''.join(
                c.get('text', '') for c in content)
            if lost_on_its_way(text):
                log(lost=text)
                continue
            log(prompt=text)
            stage(m.get('uuid'), 'queued')
            prompts.put((text, m.get('uuid')))
    prompts.put(None)


def message(blocks, mid, reason=None, parent=None):
    planted = f'{HOME}/fake-limits'
    if os.path.exists(planted):
        with open(planted) as f:
            out(type='rate_limit_event', rate_limit_info=json.load(f), session_id=SID,
                uuid=str(uuid.uuid4()))
    out(type='assistant', parent_tool_use_id=parent, session_id=SID, uuid=str(uuid.uuid4()),
        **answered, message={'id': mid, 'type': 'message', 'role': 'assistant', 'model': MODEL,
                 'content': blocks, 'stop_reason': reason, 'stop_sequence': None,
                 'usage': {'input_tokens': 10, 'output_tokens': 10,
                           'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 0}})


def event(**e):
    out(type='stream_event', parent_tool_use_id=None, session_id=SID, uuid=str(uuid.uuid4()),
        event=e, **answered)


def say(chunks, delay=0.0):
    mid = 'msg_' + uuid.uuid4().hex[:20]
    event(type='message_start', message={'id': mid, 'type': 'message', 'role': 'assistant',
                                         'model': MODEL, 'content': [], 'stop_reason': None,
                                         'usage': {'input_tokens': 10, 'output_tokens': 1}})
    event(type='content_block_start', index=0, content_block={'type': 'text', 'text': ''})
    said = ''
    for c in chunks:
        if stop.is_set():
            break
        said += c
        event(type='content_block_delta', index=0, delta={'type': 'text_delta', 'text': c})
        stop.wait(delay)
    message([{'type': 'text', 'text': said}], mid)
    event(type='content_block_stop', index=0)
    event(type='message_delta', delta={'stop_reason': 'end_turn', 'stop_sequence': None},
          usage={'output_tokens': 10})
    event(type='message_stop')
    return said


def tool(name, given, result, error=False):
    tid = 'toolu_' + uuid.uuid4().hex[:20]
    message([{'type': 'tool_use', 'id': tid, 'name': name, 'input': given}],
            'msg_' + uuid.uuid4().hex[:20], 'tool_use')
    text = result(tid) if callable(result) else result
    out(type='user', parent_tool_use_id=None, session_id=SID, uuid=str(uuid.uuid4()),
        message={'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': tid,
                                              'content': text, 'is_error': error}]})
    return text


def until(name):
    """For a test to say when"""
    while not (Path.home()/name).exists() and not stop.wait(0.05):
        pass


def agent(title):
    """A subagent as Claude Code has it: at work till the test makes a file with its title"""
    def works(tid):
        task = dict(session_id=SID, task_id='a' + uuid.uuid4().hex[:16], tool_use_id=tid)

        def step(subtype, **more):
            out(type='system', subtype=subtype, uuid=str(uuid.uuid4()), **task, **more)
        step('task_started', description=title, task_type='local_agent', prompt=f'Do {title}')
        step('task_progress', description=f'Reading {title}.md', last_tool_name='Read',
             usage=dict(total_tokens=10, tool_uses=1, duration_ms=10))
        message([{'type': 'text', 'text': f'I am at {title}.'}], 'msg_' + uuid.uuid4().hex[:20],
                parent=tid)
        until(title)
        step('task_notification', status='stopped' if stop.is_set() else 'completed',
             output_file='', summary=f'{title} is done')
        return f'{title} is done'
    return tool('Agent', dict(description=title, prompt=f'Do {title}',
                              subagent_type='general-purpose'), works)


def t3_tool(name, given):
    """Through the MCP server T3 gives its agents"""
    server, said = servers['t3-code'], {}

    def ask(method, more=None, **params):
        body = json.dumps(dict(jsonrpc='2.0', method=method, params=params, **more or {}))
        with urllib.request.urlopen(urllib.request.Request(
                server['url'], body.encode(), {'Content-Type': 'application/json', **said,
                'Accept': 'application/json, text/event-stream', **server.get('headers', {})}),
                timeout=60) as r:
            if session := r.headers.get('mcp-session-id'):
                said['mcp-session-id'] = session
            rows = r.read().decode()
        rows = [x.removeprefix('data:') for x in rows.splitlines() if x.startswith(('data:', '{'))]
        return json.loads(rows[-1]) if rows else {}
    ask('initialize', dict(id=1), protocolVersion='2025-06-18', capabilities={},
        clientInfo=dict(name='fake', version='1'))
    ask('notifications/initialized')
    got = ask('tools/call', dict(id=2), name=name, arguments=given)
    log(tool=name, got=got)
    return json.dumps(got)


def permission(name, given):
    return lambda tid: asked(subtype='can_use_tool', tool_name=name, input=given, tool_use_id=tid)


def asked(**request):
    """What T3 answers"""
    rid = str(uuid.uuid4())
    answers[rid] = queue.Queue()
    out(type='control_request', request_id=rid, request=request)
    while not stop.is_set():
        try:
            got = answers[rid].get(timeout=0.1)
        except queue.Empty:
            continue
        log(answer=got)
        return json.dumps(got)
    out(type='control_cancel_request', request_id=rid)
    return 'interrupted'


def server(kind):
    """An MCP server's own question, as Claude Code 2.1.358 passes it on"""
    fields = {'always': {'keep': {'type': 'string', 'enum': ['once', 'session']}},
              'form': {'name': {'type': 'string'}}}.get(kind, {})
    return asked(subtype='elicitation', mcp_server_name='tickets', display_name='Tickets',
                 message='Close ticket 7?', mode='url' if kind == 'link' else 'form',
                 **({'url': 'https://example.invalid/sign-in', 'elicitation_id': 'e'}
                    if kind == 'link' else
                    {'requested_schema': {'type': 'object', 'properties': fields,
                                          'required': list(fields)}}))


def turn(text):
    # T3 marks what no user typed
    if text.startswith('[T3 Code: '):
        text = text.split(']', 1)[1].strip()
    accept = re.search(r'handover brief at (\S+)\. .*run (cc-codex accept [0-9a-f-]{36})', text)
    if accept:
        text = 'slow' if 'leave it unaccepted' in Path(accept[1]).read_text() else \
            'run $HOME/.claude/bin/' + accept[2]
    word = text.split()[0].lower() if text.split() else ''
    if word == 'hold':  # until the test lets it go
        while not (Path.home()/text.split()[1]).exists() and not stop.wait(0.05):
            pass
        return say(['let go'])
    if word == 'slow':
        return say([f'part {i}.\n\n' for i in range(60)], 0.1)
    if word == 'slower':
        return say([f'part {i}.\n\n' for i in range(300)], 0.1)
    if word == 'long':
        return say([f'Line {i} of a long reply.\n' for i in range(200)])
    if word == 'tool':
        tool('Bash', {'command': 'ls -la', 'description': 'List files'}, 'total 0\nREADME.md')
        return say(['Listed the files.'])
    if word == 'wait' or text.startswith('on '):  # on goes on after it, as the real one does
        def held(_):
            while not (moved.is_set() or stop.is_set()):
                time.sleep(0.05)
            return 'Moved to the background.' if moved.is_set() else 'Stopped.'
        got = tool('Bash', {'command': 'sleep 600', 'description': 'Wait'}, held)
        return say([got] + ([f'part {i}.\n\n' for i in range(300)] if word != 'wait' else []), 0.1)
    if word == 'run':
        got = subprocess.run(text[4:], shell=True, capture_output=True, text=True)
        return say([f'exit {got.returncode}: {got.stdout}{got.stderr}'])
    if word == 'agent':
        return say([agent(text[6:])])
    if word == 'delegate':
        t3_tool('delegate_task', dict(task=text[9:], title=text[9:].title()))
        return say(['Delegated.'])
    if word == 'escape':
        return say(['before \x1b]2;owned\x07\x1b[2Jafter \u202etxet'])
    if word == 'ask':
        given = {'questions': [
            {'question': 'Which colour?', 'header': 'Colour', 'multiSelect': False, 'options': [
                {'label': 'Red', 'description': 'warm'}, {'label': 'Blue', 'description': 'cool'}]}]}
        return say(['You said ' + tool('AskUserQuestion', given,
                                       permission('AskUserQuestion', given))])
    if word == 'form':
        given = {'questions': [
            {'question': 'Which fruit?', 'header': 'Fruit', 'multiSelect': True, 'options': [
                {'label': n, 'description': ''} for n in ('Apple', 'Pear', 'Plum')]},
            {'question': 'Which size?', 'header': 'Size', 'multiSelect': False, 'options': [
                {'label': n, 'description': n} for n in ('Small', 'Large')]}]}
        return say(['You said ' + tool('AskUserQuestion', given,
                                       permission('AskUserQuestion', given))])
    if re.fullmatch('server( always| link| form)?', text):
        return say(['Server: ' + server(text.split()[-1])])
    if word == 'approve':
        given = {'command': 'touch danger', 'description': 'Make a file'}
        if text.endswith('long'):
            given['command'] += ' '.join(f' --flag-{n}=value' for n in range(90)) + ' # THE END'
        return say(['Permission: ' + tool('Bash', given, permission('Bash', given))])
    return say(['Echo: ', text])


# As Claude's own Bash tool has it
os.environ['CLAUDE_CODE_SESSION_ID'] = SID
threading.Thread(target=reader, daemon=True).start()
log(start=ARGS)
while True:
    item = prompts.get()
    if item is None:
        break
    text, prompt = item
    stop.clear()
    answered.clear()
    if prompt:
        answered.update(user_message_uuid=prompt, user_message_uuids=[prompt])
    write_down(text)
    stage(prompt, 'started')
    begun = time.time()
    out(type='system', subtype='init', cwd=os.getcwd(), session_id=SID, uuid=str(uuid.uuid4()),
        tools=['Bash', 'AskUserQuestion'], mcp_servers=[], model=MODEL, slash_commands=[],
        permissionMode='default', apiKeySource='none', output_style='default', agents=[],
        skills=[], plugins=[], claude_code_version='2.1.355')
    said = turn(text)
    failed = text.lower().startswith('fail')
    halted = stop.is_set()
    out(type='result', subtype='error_during_execution' if halted or failed else 'success',
        is_error=halted or failed, duration_ms=int((time.time() - begun) * 1000),
        duration_api_ms=1, num_turns=1, result=said, session_id=SID, uuid=str(uuid.uuid4()),
        stop_reason=None if halted else 'end_turn', total_cost_usd=0,
        usage={'input_tokens': 10, 'output_tokens': 10, 'cache_creation_input_tokens': 0,
               'cache_read_input_tokens': 0},
        modelUsage={}, permission_denials=[], errors=['fake failure'] if failed else [], **answered)
    stage(prompt, 'cancelled' if halted else 'completed')
