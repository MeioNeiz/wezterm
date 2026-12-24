#!/usr/bin/python3
"""A stand-in for Anthropic's API, for the real Claude under test: fake_anthropic.py PORT LOG.
The last thing the user said picks the reply: slower, a long one; on, a command, then a long
one; mcp__SERVER__TOOL, that tool; call [[TOOL, INPUT], ...], these in one go; hold NAME, an echo
once NAME is a file beside LOG; refuse, an
error; else an echo. After `hint` it suggests
a next prompt. LOG gets the user's texts of every request, as the
model would read them"""
import json
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT, LOG = int(sys.argv[1]), sys.argv[2]
lock = threading.Lock()


def said(messages):
    """The user's own words in order, without what Claude Code adds to them"""
    out = []
    for m in messages:
        if m['role'] != 'user':
            continue
        blocks = m['content'] if isinstance(m['content'], list) else [
            {'type': 'text', 'text': m['content']}]
        for b in blocks:
            if b['type'] == 'tool_result':
                out.append('<tool result>')
            elif b['type'] == 'text':
                out.append(b['text'])
    return out


class Api(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.answer({'data': []})

    def do_HEAD(self):
        self.answer({})

    def answer(self, body, code=200):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header('content-type', 'application/json')
        self.send_header('content-length', str(len(raw)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(raw)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('content-length') or 0)) or '{}')
        if not self.path.startswith('/v1/messages') or 'count_tokens' in self.path:
            return self.answer({'input_tokens': 10})
        texts, main = said(body['messages']), bool(body.get('tools'))
        row = dict(at=time.time(), main=main, model=body.get('model'), stream=body.get('stream'),
                   said=texts)
        with lock, open(LOG, 'a') as f:
            f.write(json.dumps(row) + '\n')
        last = next((t for t in reversed(texts) if not t.startswith('<')), '')
        word = last.split()[0] if last.split() else ''
        ran = '<tool result>' in texts[len(texts) - texts[::-1].index(last):] if last else False
        if not body.get('stream'):
            return self.answer(dict(self.start(body), content=[{'type': 'text', 'text': 'ok'}],
                                    stop_reason='end_turn'))
        if word == 'refuse':
            return self.answer({'type': 'error', 'error': {
                'type': 'invalid_request_error', 'message': 'not this one'}}, 400)
        self.send_response(200)
        self.send_header('content-type', 'text/event-stream')
        self.send_header('connection', 'close')
        self.end_headers()
        try:
            if last.startswith('[SUGGESTION MODE'):
                before = [t for t in texts if not t.startswith(('<', '['))][-1:]
                self.reply(body, ['check the tests'] if before and before[0].startswith('hint')
                           else [])
            elif main and word == 'on' and texts[-1] != '<tool result>':
                self.reply(body, tool={'command': 'sleep 600', 'description': 'Wait'})
            elif main and word.startswith('mcp__') and texts[-1] != '<tool result>':
                self.reply(body, tool={}, name=word)
            elif main and word == 'call' and not ran:
                self.reply(body, calls=json.loads(last[5:]))
            elif main and word in ('slower', 'on'):
                self.reply(body, (f'part {i}.\n\n' for i in range(300)), .1)
            else:
                end = time.time() + 60
                while word == 'hold' and time.time() < end and \
                        not Path(LOG).with_name(last.split()[1]).exists():
                    time.sleep(.05)
                self.reply(body, [f'Echo: {last[-60:]}'])
        except (BrokenPipeError, ConnectionResetError):
            with lock, open(LOG, 'a') as f:
                f.write(json.dumps(dict(at=time.time(), cut=last)) + '\n')
        self.close_connection = True

    def start(self, body):
        return {'id': 'msg_' + uuid.uuid4().hex[:20], 'type': 'message', 'role': 'assistant',
                'model': body.get('model'), 'content': [], 'stop_reason': None,
                'stop_sequence': None, 'usage': {'input_tokens': 10, 'output_tokens': 1}}

    def event(self, kind, **fields):
        self.wfile.write(f'event: {kind}\ndata: {json.dumps(dict(fields, type=kind))}\n\n'.encode())
        self.wfile.flush()

    def reply(self, body, chunks=(), delay=0, tool=None, name='Bash', calls=()):
        calls = calls or ([[name, tool]] if tool is not None else [])
        self.event('message_start', message=self.start(body))
        for i, (name, given) in enumerate(calls):
            self.event('content_block_start', index=i, content_block={
                'type': 'tool_use', 'id': 'toolu_' + uuid.uuid4().hex[:20], 'name': name,
                'input': {}})
            self.event('content_block_delta', index=i,
                       delta={'type': 'input_json_delta', 'partial_json': json.dumps(given)})
            self.event('content_block_stop', index=i)
        if not calls:
            self.event('content_block_start', index=0, content_block={'type': 'text', 'text': ''})
            for c in chunks:
                self.event('content_block_delta', index=0, delta={'type': 'text_delta', 'text': c})
                time.sleep(delay)
            self.event('content_block_stop', index=0)
        self.event('message_delta', delta={'stop_reason': 'tool_use' if calls else 'end_turn',
                                           'stop_sequence': None}, usage={'output_tokens': 10})
        self.event('message_stop')


ThreadingHTTPServer(('127.0.0.1', PORT), Api).serve_forever()
