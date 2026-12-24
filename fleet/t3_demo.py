"""Local, interactive sample data for cc-t3-ui --demo. No provider or transport."""
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone

from t3_accounts import Accounts
from t3_client import Client

PATCH = """diff --git a/src/gear.zig b/src/gear.zig
--- a/src/gear.zig
+++ b/src/gear.zig
@@ -42,5 +42,6 @@ fn compare(a: Item, b: Item) bool {
     if (a.slot != b.slot) return true;
-    return a.variant != b.variant;
+    if (a.unique and a.id == b.id) return false;
+    return a.instance != b.instance;
 }
 
 const Pair = [2]Item;
diff --git a/tests/gear.zig b/tests/gear.zig
--- a/tests/gear.zig
+++ b/tests/gear.zig
@@ -11,1 +11,6 @@
 const expect = std.testing.expect;
+
+test "two rolls of a unique ring" {
+    try expect(!compare(arcane, frost));
+    try expect(compare(arcane, silver));
+}
"""


def stamp(seconds=0):
    return datetime.fromtimestamp(time.time() - seconds, timezone.utc).isoformat()


def sample_id(name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'cc-t3-ui/demo/' + name))


def demo_id(name, new=False):
    if not new and name not in ('claude', 'codex', 'permission', 'second'):
        return name
    return f'thread:project:{sample_id("project")}:{sample_id(name)}'


def samples():
    data = {}
    for tid, title, model in (
        ('claude', 'Gear search', 'claude-opus-5-6'),
        ('codex', 'Review the ring change', 'gpt-6.3-astra'),
        ('permission', 'Run the test suite', 'claude-opus-5-6'),
        ('second', 'Gear search', 'gpt-6.3-astra'),
    ):
        asking = tid == 'permission'
        provider = 'codex' if tid in ('codex', 'second') else 'claudeAgent'
        codex = provider == 'codex'
        thread = dict(id=demo_id(tid), title=title, projectId='meio', activeProviderThreadId='p',
                      modelSelection=dict(instanceId=provider, model=model, options=[
                          dict(id='reasoningEffort' if codex else 'effort', value='high')]),
                      runtimeMode='full-access', interactionMode='default',
                      pendingRuntimeRequest=asking,
                      updatedAt=stamp(len(data) * 120))
        data[tid] = dict(thread=thread, turnItems=[], runtimeRequests=[], messages=[],
                         runs=[dict(id='run', ordinal=1, requestedAt=stamp(18),
                                    status='waiting' if asking else 'completed')],
                         providerThreads=[dict(id='p', driver=provider, providerInstanceId=provider,
                            nativeThreadRef=dict(nativeId=sample_id('session/' + tid)),
                            contextUsage=dict(usedTokens=34120, maxTokens=200000))])

    def add(tid, kind, text='', **fields):
        items = data[tid]['turnItems']
        i = len(items)
        items.append(dict(id=str(i), ordinal=i, type=kind, status='completed',
                          text=text, runId='run', **fields))

    for tid in ('claude', 'codex'):
        data[tid]['checkpoints'] = [dict(id='cp', status='ready', appRunOrdinal=1,
            files=[dict(path='src/gear.zig', additions=2, deletions=1),
                   dict(path='tests/gear.zig', additions=5, deletions=0)])]
    add('claude', 'user_message', 'Why does the gear search put the same unique ring on both hands?')
    add('claude', 'assistant_message', 'I’ll reproduce it with two different rolls of the same ring.')
    add('claude', 'command_execution', input='rg -n "variant|unique" src/gear.zig',
        output='43:    return a.variant != b.variant;')
    add('claude', 'assistant_message',
        'The search compares **rolls**. The game checks the **item ID**. '
        'That lets two suffixes of the same unique ring through.')
    add('claude', 'file_change', fileName='src/gear.zig', additions=2, deletions=1)
    add('claude', 'file_change', fileName='tests/gear.zig', additions=5, deletions=0)
    add('claude', 'command_execution', input='tools/check.sh --test-filter ring',
        output='12 passed   0 failed   1.8s')
    add('claude', 'assistant_message',
        '**Fixed both hands.** The search keeps the better roll and tries the next ring '
        'for the other slot.\n\n- Two variants of the same unique item are rejected.'
        '\n- Two separate copies of a non-unique item still work.\n\n'
        'Press `Ctrl-T` to review the two files, or `Ctrl-P` to switch to the review.')
    add('codex', 'user_message', 'Review the ring change. Is there a case the tests missed?')
    add('codex', 'command_execution', input='git diff --stat',
        output='src/gear.zig      | 3 ++-\ntests/gear.zig    | 5 +++++')
    add('codex', 'assistant_message',
        '**One case still needs a test.** A single owned copy could fill both slots '
        'if we check only the unique flag.\n\n```zig\n'
        'try expect(!compare(silver, silver));\n```\n\n'
        'The new instance check should reject it. I’d pin that behaviour before merging.')
    add('permission', 'user_message', 'Check the full suite before merging.')
    add('permission', 'assistant_message', 'The focused checks passed. The full suite needs approval.')
    data['permission']['runtimeRequests'] = [
        dict(id='request', kind='command', status='pending', createdAt=stamp())]
    add('permission', 'approval_request', requestId='request',
        prompt='Allow tools/check.sh --all in this demo? No command will run.')
    add('second', 'assistant_message',
        'Two threads share this title. Use the T3 ID to address exactly one of them.')
    return {demo_id(name): value for name, value in data.items()}


MAC = dict(kind='claude', id=sample_id('session/mac'), name='ring-review', host='mac')


class Known(Accounts):
    def __init__(self):
        super().__init__(None)
        self.names = dict(claudeAgent='personal', codex='codex')
        self.homes = dict(personal='/home/demo/.claude', work='/home/demo/.claude-work')

    def load(self, folders):
        pass

    def new(self, folder):
        return 'personal'

    def paused(self, account, folder):
        return False


class Demo:
    def __init__(self):
        self.data = samples()
        self.base = 'offline-demo'
        self.accounts = Known()
        self.active, self.began, self.images = {}, time.time(), {}
        self.lock = threading.RLock()
        self.mail = [dict(id=sample_id(f'mail/{i}'), at=time.time() - ago, text=text, state=state,
                          to=MAC, **{'from': dict(kind='t3', id=demo_id('claude'), host='pc',
                                                  name='Gear search')})
                     for i, (ago, state, text) in enumerate((
                         (1500, 'read', 'Which rings does the Mac build test on both hands?'),
                         (400, 'on mac, unread', 'The two-roll case is fixed in src/gear.zig.'),
                         (20, 'waiting for mac', 'Please run the ring tests there too.')))]

    def subscribe(self, name, tag, args):
        if name == 'shell':
            threads = [p['thread'] for p in self.data.values()]
            projects = [dict(id='meio', title='MeioSim', workspaceRoot='/demo/MeioSim')]
            self.on_event(name, dict(kind='snapshot', snapshot=dict(
                threads=threads, projects=projects)))
        elif name == 'thread ' + args['threadId']:
            self.publish(args['threadId'])

    def unsubscribe(self, name):
        pass

    def publish(self, tid):
        import copy
        with self.lock:
            self.on_event('thread ' + tid, dict(kind='snapshot', snapshotSequence=0,
                          projection=copy.deepcopy(self.data[tid])))

    def recipients(self, shell, but):
        from t3_view import shell_state
        return [dict(name=t['title'], target='t3:' + t['id'], on='t3', kind='t3', host='pc',
                     state=shell_state(t), where='Demo', seen=None)
                for t in shell.rows() if t['id'] != but] + [
            dict(name=MAC['name'], target=MAC['id'] + '@mac', on='pane', kind='claude',
                 host='mac', state='idle', where='MeioSim', seen=self.began - 300)]

    def ledger(self, me):
        with self.lock:
            for m in self.mail:
                if m.get('sent') and time.time() - m['at'] > 4:
                    m['state'] = 'on mac, unread'
            return [dict(m) for m in self.mail if m['from']['id'] == me['id']]

    def sample_mail(self, me, target, text, mid):
        from agent_mail import MailError
        from t3_view import Shell
        me = dict(me, host='pc')
        if '@' in target:
            if target not in (f"{MAC['id']}@mac", f"{MAC['name']}@mac"):
                raise MailError(f'the demo has only {MAC["name"]}@mac')
            m = dict(id=mid, at=time.time(), text=text, state='waiting for mac', to=MAC,
                     sent=True, **{'from': me})
            with self.lock:
                self.mail.append(m)
            return dict(m)
        shell = Shell()
        shell.threads = {k: p['thread'] for k, p in self.data.items()}
        try:
            tid = shell.find(demo_id(target.removeprefix('t3:')))['id']
        except ValueError as error:
            raise MailError(str(error)) from None
        thread = self.data[tid]['thread']
        self.command('message.dispatch', mid, threadId=tid,
                     text=f"[from {me['name']}] {text}")
        return dict(id=mid, at=time.time(), text=text, state='demo only',
                    to=dict(name=thread['title'], kind='t3', id=tid, host='pc'),
                    **{'from': me})

    def models(self):
        def model(instance, slug, name, option, values, default):
            return dict(instance=instance, driver=instance, model=slug, name=name,
                        provider='Codex' if instance == 'codex' else 'Claude', options=[
                            dict(id=option, label='Reasoning', type='select', default=default,
                                 values=values)])
        levels = ['low', 'medium', 'high', 'xhigh']
        return [model('claudeAgent', 'claude-opus-5-6', 'Claude Opus 5.6', 'effort',
                      [*levels, 'max'], 'medium'),
                model('claudeAgent', 'claude-sonnet-5-6', 'Claude Sonnet 5.6', 'effort',
                      [*levels, 'max'], 'medium'),
                model('codex', 'gpt-6.3-astra', 'GPT-6.3 Astra', 'reasoningEffort', levels,
                      'medium')]

    selection = staticmethod(Client.selection)

    def launch(self, project, title, selection, command_id, text=None, runtime='full-access',
               interaction='default'):
        tid = demo_id('new/' + command_id, True)
        with self.lock:
            if tid not in self.data:
                thread = dict(id=tid, title=title, projectId=project, modelSelection=selection,
                              runtimeMode=runtime, interactionMode=interaction,
                              updatedAt=stamp())
                self.data[tid] = dict(thread=thread, turnItems=[], runtimeRequests=[],
                                      messages=[], runs=[], providerThreads=[])
                self.shell_row(tid)
        return tid

    def shell_row(self, tid):
        self.on_event('shell', dict(kind='thread.updated', location='active',
                                    thread=self.data[tid]['thread'].copy()))

    def change(self, tid, **fields):
        with self.lock:
            self.data[tid]['thread'].update(fields)
            self.publish(tid)
            self.shell_row(tid)

    def set_model(self, tid, selection):
        self.change(tid, modelSelection=selection)

    def set_runtime(self, tid, mode):
        self.change(tid, runtimeMode=mode)

    def rename(self, tid, title=''):
        self.command('thread.metadata.update', threadId=tid, title=title)

    def set_interaction(self, tid, mode):
        self.change(tid, interactionMode=mode)

    def persist(self, tid, mid, images):
        with self.lock:
            out = [dict(type='image', id=f'{mid}/{i}', name=name, mimeType=kind,
                        sizeBytes=len(data)) for i, (name, kind, data) in enumerate(images)]
            self.images.update(zip([a['id'] for a in out], [data for *_, data in images]))
        return out

    def attachment(self, aid, seconds=0):
        return self.images[aid]

    def diff(self, tid, start, end):
        return [('', PATCH if tid in (demo_id('claude'), demo_id('codex')) else '')]

    def command(self, command, cid=None, *, threadId, **fields):
        with self.lock:
            tid = threadId
            p = self.data[tid]
            if command == 'runtime-request.respond':
                p['runtimeRequests'][0]['status'] = 'answered'
                p['thread']['pendingRuntimeRequest'] = False
                p['runs'][0]['status'] = 'completed'
                p['turnItems'][-1].update(status='completed', prompt='Demo only. No command ran.')
                self.on_event('shell', dict(kind='thread.updated', location='active',
                                            thread=p['thread'].copy()))
            elif command == 'run.interrupt':
                self.active.pop(tid, None)
                p['runs'][-1]['status'] = 'interrupted'
            elif command == 'thread.metadata.update':
                p['thread']['title'] = fields.get('title') or 'A name from T3'
                self.shell_row(tid)
            elif command == 'message.dispatch':
                if p['runs'] and p['runs'][-1]['status'] in ('running', 'waiting'):
                    raise ValueError('Demo busy. Wait or answer with Tab.')
                self.active[tid] = cid
                i = len(p['turnItems'])
                p['turnItems'] += [dict(id=str(i), ordinal=i, type='user_message',
                                        text=fields['text'],
                                        attachments=fields.get('attachments') or []),
                                   dict(id=str(i+1), ordinal=i+1, type='assistant_message', text='')]
                p['runs'].append(dict(id=cid, ordinal=len(p['runs']) + 1,
                                      requestedAt=stamp(), status='running'))
                threading.Thread(target=self.stream, args=(tid, cid), daemon=True).start()
            self.publish(tid)

    def stream(self, tid, cid):
        reply = ('This is the offline demo. You can switch threads while I type. '
                 'Open Run the test suite to try a permission, or press Ctrl-T for a diff.')
        for word in reply.split():
            time.sleep(.08)
            with self.lock:
                if self.active.get(tid) != cid:
                    return
                self.data[tid]['turnItems'][-1]['text'] += word + ' '
                self.publish(tid)
        with self.lock:
            if self.active.get(tid) == cid:
                self.active.pop(tid)
                self.data[tid]['runs'][-1]['status'] = 'completed'
                self.publish(tid)


def run_demo(ui, thread):
    with tempfile.TemporaryDirectory() as cache:
        app = ui.App(Demo(), demo_id(thread or 'claude'), mail=True)
        app.demo, app.cache_root = True, cache
        app.link = True
        app.guard = lambda *args: lambda: None
        error = ui.run(app)
        if error:
            raise SystemExit(error)
