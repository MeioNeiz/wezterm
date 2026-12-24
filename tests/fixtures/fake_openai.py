"""A stand-in for the Responses API, for a real Codex in a T3 under test: no network, no model.
`run COMMAND` calls the shell once and says what came back, `js CODE` any tool, `patch` changes
notes.txt and adds new.txt, `slow` answers for ten seconds, `hold
FILE` until that is in $HOME, `call [[NAMESPACE.TOOL, INPUT], ...]`
uses these directly, one after the other, as Codex's own agents need, anything else is an echo.
Requests go to $HOME/fake-openai.log."""
import json
import os
import re
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOG = Path(os.environ['HOME'])/'fake-openai.log'
MODEL = 'gpt-test'
PATCH = '''*** Begin Patch
*** Update File: notes.txt
@@
 one
-two
+zwei
 three
*** Add File: new.txt
+first
*** End Patch'''


def text_of(item):
    return ''.join(c.get('text', '') for c in item.get('content') or [] if isinstance(c, dict))


def task_of(item):
    """What an agent of Codex's own was given by the one it works for"""
    return ''.join(c.get('encrypted_content') or '' for c in item.get('content') or []
                   if isinstance(c, dict))


def hold(name):
    """Until the test lets it go"""
    end = time.time() + 60
    while not (LOG.parent/name).exists() and time.time() < end:
        time.sleep(0.05)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_):
        pass

    def note(self, **m):
        with LOG.open('a') as f:
            f.write(json.dumps(dict(m, path=self.path)) + '\n')

    def body(self, data, kind='application/json'):
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get('Upgrade'):  # no websocket: Codex then uses plain HTTP at once
            self.send_response(426)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        self.note()
        self.body(json.dumps({'object': 'list', 'data': [], 'models': []}).encode())

    def do_POST(self):
        ask = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or b'{}')
        items = ask.get('input') or []
        users = [text_of(i) for i in items if i.get('role') == 'user']
        at = max((n for n, i in enumerate(items) if i.get('role') == 'user' or task_of(i)),
                 default=-1)
        said = (task_of(items[at]) or text_of(items[at])) if at >= 0 else ''
        done = items[-1].get('type', '').endswith('_output') if items else False
        images = [c['image_url'][:22] for i in items for c in i.get('content') or []
                  if isinstance(c, dict) and c.get('type') == 'input_image']
        self.note(user=said, users=users, done=done, thread=ask.get('prompt_cache_key'), images=images)
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Connection', 'close')
        self.end_headers()
        rid = 'resp_' + uuid.uuid4().hex

        def event(kind, **m):
            self.wfile.write(f'event: {kind}\ndata: {json.dumps(dict(m, type=kind))}\n\n'.encode())
            self.wfile.flush()
        event('response.created', response={'id': rid})
        words = said.split('] ', 1)[-1] if said.startswith('[from ') else said
        if said.startswith('[T3 Code'):  # a task of delegate_task, wrapped
            held = re.search(r'hold [\w-]+', said)
            words = held[0] if held else words
        accept = re.search(r'run (cc-codex accept [0-9a-f-]{36})', words)
        brief = re.search(r'handover brief at (\S+)\. ', words)
        if accept and brief:
            told = Path(brief[1]).read_text()
            words = 'slow' if 'leave it unaccepted' in told else 'run $HOME/.claude/bin/' + accept[1]
            if after := re.search(r'accept after ([\w-]+)', told):
                hold(after[1])
        code = None
        if words.startswith('run '):
            call = json.dumps({'cmd': words[4:], 'yield_time_ms': 30000})
            code = f'text((await tools.exec_command({call})).output)'
        elif words.startswith('js '):
            code = words[3:]
        elif words.startswith('patch'):
            code = f'text(await tools.apply_patch({json.dumps(PATCH)}))'
        calls = json.loads(words[5:]) if words.startswith('call ') else []
        calls = calls[sum(i.get('type', '').endswith('_output') for i in items[at:]):]
        if calls:
            space, _, name = calls[0][0].rpartition('.')
            out = {'type': 'function_call', 'call_id': 'call_' + uuid.uuid4().hex, 'id': 'fc_' + rid[5:],
                   'name': name, 'namespace': space, 'arguments': json.dumps(calls[0][1])}
        elif code and not done:
            out = {'type': 'custom_tool_call', 'call_id': 'call_' + uuid.uuid4().hex, 'id': 'ctc_' + rid[5:],
                   'name': 'exec', 'namespace': 'functions', 'status': 'completed', 'input': code}
        else:
            if words.startswith('slow'):
                time.sleep(10)
            if words.startswith('hold '):
                hold(words.split()[1])
            got = items[-1].get('output') if done else ''
            got = got if isinstance(got, str) else '\n'.join(c.get('text', '') for c in got)
            reply = 'Got: ' + got if done else 'Echo: ' + said
            if said.startswith('Predict the human'):  # after `hint` a next prompt, else none
                reply = 'check the tests' if any(u.startswith('hint') for u in users[-2:]) else ''
            out = {'type': 'message', 'role': 'assistant', 'id': 'msg_' + rid[5:],
                   'content': [{'type': 'output_text', 'text': reply}]}
        event('response.output_item.done', item=out, output_index=0)
        event('response.completed', response={'id': rid, 'usage': {
            'input_tokens': 10, 'input_tokens_details': None, 'output_tokens': 10,
            'output_tokens_details': None, 'total_tokens': 20}})
        self.close_connection = True


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1])), Handler).serve_forever()
