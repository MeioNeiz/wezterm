"""Native footer, launcher and shared topic tests. No real homes or muxes."""
import fcntl
import json
import os
from pathlib import Path
import re
import select
import shutil
import struct
import subprocess
import termios
import time
import unicodedata
import unittest
import uuid

import fleet


class CodexUI(unittest.TestCase):
    def setUp(self):
        self.f = f = fleet.Fleet()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.resize(180)
        self.index = f.home/'.codex/session_index.jsonl'
        self.uri = 'ui://wezterm-fleet/footer'
        self.thread = dict(id=f.sid, name='Test the picker', workspace=dict(cwd=str(f.home)),
            model=dict(display_name='Astra', id='gpt-6.3-astra', reasoning_level='high'),
            usage=dict(context=dict(used_percentage=42, context_window_size=258400, used_tokens=114447)))

    def resize(self, columns):
        # Only the disposable foreground process created by Fleet.setUp.
        fd = os.open(f'/proc/{self.f.pid}/fd/0', os.O_RDONLY | os.O_NOCTTY)
        try:
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 24, columns, 0, 0))
        finally:
            os.close(fd)

    def compact_line(self, reply, columns):
        items = self.tree(reply)
        self.assertTrue(all(item['type'] in ('text', 'badge') for item in items))
        words = [item['children'][0] for item in items]
        line = ' '.join(words)
        width = sum(2 if unicodedata.east_asian_width(c) in 'FW' else 1 for c in line)
        width += 4 * sum(item['type'] == 'badge' for item in items)
        self.assertLessEqual(width, columns - 6, line)
        return line

    def test_split_priority_and_resize(self):
        f = self.f
        path = f.root/'live/11.json'
        fleet.put(path, {**json.loads(path.read_text()), 'name':'wezterm-bridge'})
        fleet.put(f.home/'.git/HEAD', 'ref: refs/heads/ui/split-layout\n')
        f.cmd('cc-note', 'progress', '12', '31', CODEX_THREAD_ID=f.sid)
        f.cmd('cc-note', 'status', '東京 試験 ' * 9, CODEX_THREAD_ID=f.sid)
        for width in (90, 64, 44, 0):
            self.resize(width)
            reply, = self.exchange(self.read(name='Wide title ' * 10))
            line = self.compact_line(reply, width or 90)
            self.assertTrue(line.startswith('@wezterm-bridge 58% left 12/31'), line)
            if width == 90:
                self.assertIn('東京', line)
                self.assertIn('…', line)
        self.resize(240)
        rich, = self.exchange(self.read())
        for word in ('114,447/258,400', '42% used', 'ui/split-layout', 'Astra high', '@wezterm-bridge'):
            self.assertIn(word, str(self.tree(rich)))

    def test_split_long_address_and_alerts(self):
        f = self.f
        self.resize(90)
        path = f.root/'live/11.json'
        name = 'project-' + 'x'*41
        fleet.put(path, {**json.loads(path.read_text()), 'name':name, 'status':'waiting', 'reviewer':'user'})
        fleet.put(f.cc/'fleet/notes.tsv', f'{f.sid}\t1\thold\t10/15\tchecking\n')
        full, empty = self.exchange(self.read(usage=dict(context=dict(
            used_percentage=100, used_tokens=258400, context_window_size=258400))), self.read(usage={}))
        items = self.tree(full)
        self.assertEqual([x['children'][0] for x in items[:3]], ['@'+name, '0% left', '10/15'])
        self.assertEqual(items[1]['props']['color'], '#f38ba8')
        self.assertIn('approval', str(items))
        self.assertIn('on hold', str(items))
        self.assertNotIn('% left', str(self.tree(empty)))

    def exchange(self, *calls):
        f = self.f
        payload = ''.join(json.dumps(dict(jsonrpc='2.0', id=i, method=method, params=params))+'\n'
                          for i, (method, params) in enumerate(calls))
        result = subprocess.run([f.bin/'cc-codex', 'footer'], cwd=f.home, env=f.env, text=True,
                                input=payload, capture_output=True, check=True, timeout=5)
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual([r['id'] for r in replies], list(range(len(calls))))
        self.assertFalse(result.stderr)
        return replies

    def read(self, **fields):
        return ('resources/read', dict(uri=self.uri, _meta={
            'com.openai/codex-statusline-state':dict(thread={**self.thread, **fields})}))

    def tree(self, reply):
        resource, = reply['result']['contents']
        self.assertEqual(resource['uri'], self.uri)
        self.assertEqual(resource['mimeType'], 'application/json')
        tree = json.loads(resource['text'])
        self.assertEqual(tree['type'], 'row')
        self.assertEqual(tree['props']['wrap'], 'wrap')
        self.assertEqual(tree['props']['rowGap'], 0)
        self.assertLess(len(resource['text'].encode()), 65536)
        return tree['children']

    def test_discovery_and_switch(self):
        f = self.f
        fleet.put(f.cc/'session-colours-auto', f'{f.sid}\tpink\n')
        fleet.put(f.cc/'session-colours', f'{f.sid}\tteal\n')
        fleet.put(f.cc/'fleet/notes.tsv', f'{f.sid}\t1\thold\t2/3\tcheck widths\n')
        fleet.put(f.home/'.git', 'gitdir: worktrees/ui\n')
        fleet.put(f.home/'worktrees/ui/HEAD', 'ref: refs/heads/ui/test\n')
        init, tools, first, second, illegal, again = self.exchange(('initialize', {}), ('tools/list', {}),
            self.read(), self.read(id=str(uuid.uuid4()), name='Other', usage={}),
            ('resources/read', {'uri':'file:///no'}), self.read())
        self.assertIn('resources', init['result']['capabilities'])
        tool, = tools['result']['tools']
        self.assertEqual(tool['_meta']['openai/ui']['entrypoints'],
                         [dict(type='statusline', resourceUri=self.uri)])
        self.assertEqual(illegal['error']['code'], -32602)
        items = self.tree(first)
        self.assertEqual(items, self.tree(again))
        self.assertEqual(items[0]['props']['color'], '#94e2d5')
        self.assertEqual(items[-1]['children'], ['@blue'])
        self.assertEqual(items[-1]['props']['color'], items[0]['props']['color'])
        for value in ('Test the picker','2/3','check widths','on hold','ui/test','Astra high',
                      '42%', '58% left', '114,447/258,400'):
            self.assertIn(value, str(items))
        other = str(self.tree(second))
        for value in ('@blue', 'check widths', 'on hold', '42%', 'ui/test'):
            self.assertNotIn(value, other)
        self.assertIn('Other', other)

    def test_stale_identity_and_context(self):
        f = self.f
        fleet.put(f.cc/'wezterm-sessions/11', f.claude)
        bad = self.read(name='A'*300+'\x1b', usage=dict(context={}))
        warning = self.read(usage=dict(context=dict(used_tokens=180000, context_window_size=258400)))
        empty = self.read(id='../../oops', name=None, workspace={}, model={}, usage={})
        missing, high, unregistered = map(self.tree, self.exchange(bad, warning, empty))
        self.assertNotIn('@blue', str(missing))
        self.assertNotIn('%', str(missing))
        self.assertLessEqual(len(missing[0]['children'][0]), 38)
        self.assertIn('69%', str(high))
        self.assertIn('#f9e2af', str(high))
        self.assertIn('Codex', str(unregistered))

    def test_palette(self):
        code = (fleet.REPO/'bin/cc-colour').read_text()
        source = (fleet.REPO/'fleet/statusline.py').read_text()
        for sh, py in [('ID_NAMES','HUES'), ('ID_HEXES','COLOURS'), ('ID_MUTED','MUTED')]:
            values = re.search(r'^'+sh+r'=\(([^)]+)\)', code, re.M)[1]
            self.assertIn(f"{py} = '{values}'.split()", source)

    def test_topic_across_views(self):
        f = self.f
        def row(title, sid=f.sid):
            return json.dumps(dict(id=sid, thread_name=title))+'\n'
        fleet.put(self.index, row('Old') + 'bad row\n' + row('Wrong', f.claude) +
                  row('Review\tcrème\n東京\x1b\x1f') + row('Partial').rstrip())
        topic = 'Review crème 東京'
        peers = f.cmd('cc-peers','--tsv')
        self.assertIn('Codex · '+topic, peers)
        self.assertNotIn('Wrong', peers)
        self.assertTrue(all(len(line.split('\t')) == 6 for line in peers.splitlines()))
        self.assertIn(topic, f.cmd('cc-fleet','--fresh','--tsv'))
        self.assertIn(topic, f.cmd('cc-board','--tsv','--all'))
        f.cmd('cc-roster','--digest')
        self.assertIn(f'#topic\t{f.sid}\t{topic}\n', (f.cc/'cache/fleet-digest').read_text())
        f.cmd('cc-roster','--row',topic,fail=True)
        self.assertEqual(f.cmd('cc-roster','--sid','blue').strip(), f.sid)
        fleet.put(self.index, row('New topic'))
        self.assertIn('New topic', f.cmd('cc-peers','--tsv'))
        self.assertIn('New topic', str(self.tree(self.exchange(self.read(name=None))[0])))
        fleet.put(self.index, row(''))
        self.assertIn('Codex · blue', f.cmd('cc-peers','--tsv'))

    def test_fleet_title(self):
        f = self.f
        fleet.put(f.bin/'codex', '#!/bin/bash\nprintf "%s\\n" "${WEZTERM_PANE:-none}" "$@" '
                  '>"$HOME/titler"\necho\necho "\\"Handover topic.\\""\n')
        (f.bin/'codex').chmod(0o755)
        f.hook('UserPromptSubmit', prompt='Read the explicit handover brief at x. Accept it.')
        title = f.root/'titles'/f.sid
        for _ in range(300):
            if title.exists():
                break
            time.sleep(.01)
        self.assertEqual(title.read_text(), 'Handover topic\n')
        argv = (f.home/'titler').read_text()
        self.assertTrue(argv.startswith('none\nexec\n--ephemeral\n'), argv)
        self.assertIn('Accept it.', argv)
        def row(name):
            return json.dumps(dict(id=f.sid, thread_name=name))+'\n'
        fleet.put(self.index, row('Accept handover brief'))
        self.assertIn('Codex · Handover topic', f.cmd('cc-peers','--tsv'))
        self.assertIn('Handover topic', str(self.tree(self.exchange(self.read())[0])))
        fleet.put(self.index, row('Accept handover brief') + row('Renamed by Jacob'))
        self.assertIn('Codex · Renamed by Jacob', f.cmd('cc-peers','--tsv'))
        title.unlink()
        (f.home/'titler').unlink()
        f.hook('UserPromptSubmit', prompt='later')
        time.sleep(.5)
        self.assertFalse(title.exists())

    def test_alerts(self):
        f = self.f
        f.hook('Stop', last_assistant_message='Private question?')
        f.hook('PermissionRequest', tool_name='Bash')
        path = f.home/'notifications'
        for _ in range(100):
            if path.exists() and len(path.read_text().splitlines()) >= 2:
                break
            time.sleep(.01)
        alerts = path.read_text()
        self.assertIn('Finished with a question', alerts)
        self.assertIn('Approval requested · Bash', alerts)
        self.assertNotIn('Private', alerts)
        self.assertIn('approval', str(self.tree(self.exchange(self.read())[0])))

    def test_board_sizes(self):
        f = self.f
        fleet.put(self.index, json.dumps(dict(id=f.sid, thread_name='Check picker '*12))+'\n')
        for height, width in [(14, 30), (24, 50), (24, 108)]:
            board = f.cmd('cc-board','--once','--all',CC_BOARD_SIZE=f'{height}x{width}')
            plain = re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', board)
            self.assertIn('Check', plain)
            self.assertLessEqual(len(plain.splitlines()), height)
            self.assertLessEqual(max(map(len, plain.splitlines())), width)

    def test_launch(self):
        f = self.f
        fleet.put(f.bin/'codex', '''#!/usr/bin/python3
import json, os, sys
print(json.dumps([os.getenv("CC_CODEX_NAME"), sys.argv[1:]]))
''')
        (f.bin/'codex').chmod(0o755)
        fleet.put(f.home/'.config/wezterm/codex-full-access','')
        name, args = json.loads(f.cmd('cc-codex','ui','--name','Repo-Audit','--','literal $test'))
        self.assertEqual(name, 'repo-audit')
        self.assertEqual(args[0], '--no-daemon')
        self.assertIn('tui.status_line_provider={server="wezterm-fleet",tool="statusline"}',args)
        self.assertEqual(args[-2:], ['--','literal $test'])
        self.assertIn('--dangerously-bypass-approvals-and-sandbox', args)
        _, asked = json.loads(f.cmd('cc-codex','ui','--sandbox','workspace-write'))
        self.assertNotIn('--dangerously-bypass-approvals-and-sandbox', asked)
        setting = 'tui.terminal_title=["thread-name","project-name"]'
        self.assertNotIn(setting, args)
        (f.bin/'wezterm').symlink_to('/bin/false')
        try:
            for mode in ('run', 'ui'):
                _, argv = json.loads(f.cmd('cc-codex', mode, 'resume', f.sid))
                self.assertEqual(argv[1:3], ['-c', setting])
                self.assertEqual(argv[-2:], ['resume', f.sid])
                _, plain = json.loads(f.cmd('cc-codex', mode, WEZTERM_PANE=''))
                self.assertNotIn(setting, plain)
        finally:
            (f.bin/'wezterm').unlink()
        for name in ['green','BLUE','123','not a name',f.sid]:
            f.cmd('cc-codex','ui','--name',name,fail=True)
        for reply, expected in [('blue\nnew-name\n','new-name'), ('\n',None)]:
            menu = subprocess.run([f.bin/'cc-codex','ui','--pick-name'], cwd=f.home,
                                  input=reply, text=True, capture_output=True, env=f.env, check=True)
            self.assertIn('Fleet name', menu.stdout)
            self.assertEqual(json.loads(menu.stdout.split('  ')[-1])[0], expected)
        f.cmd('cc-spawn','--fleet-ui','--dry-run','--name','bad','test',fail=True)
        opts = ('cc-spawn','--codex','--fleet-ui','--managed','--tab','--name','ui-test')
        self.assertIn('WezTerm Fleet footer', f.cmd(*opts,'--dry-run'))
        self.assertFalse(f.log())
        f.cmd(*opts)
        self.assertIn('cc-codex ui', f.log())
        self.assertNotIn('--sandbox', f.log())
        self.assertIn('--yolo', f.cmd(*opts, '--dry-run'))
        (f.home/'.config/wezterm/codex-full-access').unlink()
        for mode in ('ui', 'run'):
            _, normal = json.loads(f.cmd('cc-codex', mode))
            self.assertNotIn('--dangerously-bypass-approvals-and-sandbox', normal)

    @unittest.skipUnless(shutil.which('codex'), 'local CLI needed')
    def test_native_config(self):
        f = self.f
        env = dict(PATH=os.environ['PATH'], CODEX_HOME=str(f.home/'.codex'))
        f.cmd('cc-codex','ui','app-server','--strict-config','--print-startup-config',**env)
        server = json.loads(f.cmd('cc-codex','ui','mcp','get','wezterm-fleet','--json',**env))
        self.assertEqual(server['transport']['command'], str(f.bin/'cc-codex'))
        self.assertEqual(server['transport']['args'], ['footer'])
        self.assertFalse((f.home/'.codex/config.toml').exists())

    @unittest.skipUnless(shutil.which('codex'), 'local CLI needed')
    def test_native_resource_read(self):
        f = self.f
        env = dict(f.env, PATH=os.environ['PATH'], CODEX_HOME=str(f.home/'.codex'))
        with subprocess.Popen([f.bin/'cc-codex','ui','app-server'], cwd=f.home, env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              bufsize=0) as server:
            def request(i, method, params):
                msg = dict(jsonrpc='2.0', id=i, method=method, params=params)
                server.stdin.write((json.dumps(msg)+'\n').encode())
                while select.select([server.stdout], [], [], 8)[0]:
                    reply = json.loads(server.stdout.readline())
                    if reply.get('id') == i:
                        self.assertNotIn('error', reply)
                        return reply['result']
                self.fail(f'No response to {method}')
            try:
                request(0, 'initialize', dict(clientInfo=dict(name='fixture',version='1.0'),
                                             capabilities=dict(experimentalApi=True)))
                server.stdin.write(b'{"jsonrpc":"2.0","method":"initialized"}\n')
                data = request(1, 'mcpServerStatus/list', dict(serverName='wezterm-fleet'))['data']
                self.assertIn('statusline', data[0]['tools'])
                _, params = self.read()
                result = request(2, 'mcpServer/resource/read', dict(params, server='wezterm-fleet'))
                self.assertIn('@blue', str(self.tree({'result':result})))
                f.cmd('cc-note', 'progress', '2', '7', CODEX_THREAD_ID=f.sid)
                self.resize(90)
                result = request(3, 'mcpServer/resource/read', dict(params, server='wezterm-fleet'))
                line = self.compact_line({'result':result}, 90)
                self.assertTrue(line.startswith('@blue 58% left 2/7 '), line)
                self.assertIn('Astra high', line)
                self.resize(180)
                result = request(4, 'mcpServer/resource/read', dict(params, server='wezterm-fleet'))
                self.assertIn('114,447/258,400', str(self.tree({'result':result})))
            finally:
                server.terminate()


if __name__ == '__main__':
    unittest.main(verbosity=2)
