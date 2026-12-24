"""Measure key to local PTY echo, no server, account, model or Windows paint."""
import gc
import os
import select
import signal
import statistics
import sys
import tempfile
import threading
import time

from t3_server import Terminal, Thread
import t3_ui


class Loopback:
    def subscribe(self, *_):
        pass


def child(mode):
    t = Thread('sample')
    t.loaded = True
    text = 'History. ' * 185
    for i in range(6000):
        t.turnItems[i] = dict(ordinal=i, id=i, type='assistant_message', text=text)
    t.turnItems[5999]['text'] = 'Ready'
    app = t3_ui.App(Loopback(), t.id)
    app.thread, app.link = t, True
    app.drafts = t3_ui.Drafts('bench', t.id)
    times = {'gc': [], 'save': [], 'paint': [], 'cpu': []}

    def collect(phase, info):
        if phase == 'start':
            times['start'] = time.perf_counter()
        else:
            times['gc'].append(time.perf_counter() - times.pop('start'))

    def timed(method):
        def measure(*a, **kw):
            start = time.perf_counter()
            cpu = time.thread_time()
            result = method(*a, **kw)
            if method.__name__ == 'paint':
                times['cpu'].append(time.thread_time() - cpu)
            times[method.__name__].append(time.perf_counter() - start)
            return result
        return measure

    app.paint, app.save = timed(app.paint), timed(app.save)
    gc.callbacks.append(collect)
    if mode != 'idle':
        t.runs['a'] = dict(id='a', ordinal=1, status='running', requestedAt='')
        threading.Thread(target=stream, args=(app, mode), daemon=True).start()
    t3_ui.run(app)
    gc.callbacks.remove(collect)
    with open(os.path.join(os.environ['HOME'], 'profile'), 'w') as f:
        for key in ('save', 'gc', 'paint'):
            print(key, round(max(times[key] or [0])*1000, 2), end=' ', file=f)
        slowest = times['paint'].index(max(times['paint']))
        print('paint-cpu', round(times['cpu'][slowest]*1000, 2), end=' ', file=f)


def stream(app, mode):
    lead = ''.join(f'- **Step {n}** checked `lib/test` on branch number {n}.\n'
                   for n in range(790)) if mode == 'long' else ''
    for seq in range(1, 10000):
        time.sleep(.012)
        item = dict(id=5999, ordinal=5999, type='assistant_message', text=lead + f'Ready {seq}')
        app.post(('t3', 'thread sample', dict(kind='event', sequence=seq,
                  event=dict(type='turn-item.updated', payload=item))))


def measure(mode, home):
    cmd = [sys.executable, '-B', __file__, mode]
    term = Terminal(size=(35, 120), command=cmd,
                    env={'HOME': home, 'XDG_CACHE_HOME': home})
    samples = []
    try:
        term.until('Ready')
        time.sleep(.15)
        for i in range(100):
            # Only the input row contains this sequence. Ignore streamed output.
            key = str(i % 10)
            target = ('❯ ' + ('0123456789' * 10)[:i + 1]).encode()
            before = time.perf_counter()
            os.write(term.fd, key.encode())
            buf = b''
            while target not in buf.replace(b'\x1b[0m', b''):
                if not select.select([term.fd], [], [], 1)[0] or len(buf) > 500000:
                    raise RuntimeError(('no echo', i, buf[-250:]))
                buf += os.read(term.fd, 65536)
            elapsed = time.perf_counter() - before
            samples.append(elapsed * 1000)
            time.sleep(max(0, .025 - elapsed))
    finally:
        term.close(signal.SIGTERM)
    with open(os.path.join(home, 'profile')) as f:
        print('max ms', f.read(), end='')
    print(mode, '100 keys, ms',
          'median %.2f p95 %.2f p99 %.2f max %.2f' %
          (statistics.median(samples), sorted(samples)[94], sorted(samples)[98], max(samples)),
          flush=True)


if __name__ == '__main__':
    if len(sys.argv) > 1:
        child(sys.argv[1])
    else:
        for mode in ('idle', 'stream', 'long'):
            with tempfile.TemporaryDirectory() as home:
                measure(mode, home)
