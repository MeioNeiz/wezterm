"""Images in the box of the T3 UI, without a server: python3 -B tests/t3_pictures.py
The clipboard is a script of the test's own, never the one of whoever runs this."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO/'fleet'), str(REPO/'tests')]
import t3_images  # noqa: E402
import t3_safety  # noqa: E402
import t3_ui  # noqa: E402
import t3_vim  # noqa: E402
from t3_client import T3Error, Uncertain, wait_until  # noqa: E402
from t3_images import FIRST, LARGEST, MARK, image_paths, local, marked, spelled  # noqa: E402
from t3_input import Editor, Keys  # noqa: E402
import t3_client  # noqa: E402
import t3_ui_unit as unit  # noqa: E402
from t3_demo import demo_id, stamp  # noqa: E402
from t3_ui_unit import Pointer, Started  # noqa: E402
from t3_view import ANSI, draw, width  # noqa: E402

# A real one, 2 by 2: Codex leaves out what it cannot read
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFElEQVR4nGP4z8DAAM'
                       'IM////ZwAAHu8E/KPItPcAAAAASUVORK5CYII=')
A, B = chr(FIRST), chr(FIRST + 1)


def fake(home, *rows, code=0, wait=''):
    """What Windows says: the script in the place of wsl/wezterm"""
    said = home/'said'
    said.write_text(''.join(kind + (' ' + base64.b64encode(data).decode() if data else '') +
                            '\r\n' for kind, data in rows))
    script = home/'wezterm'
    held = f'while [ ! -e {home}/{wait} ]; do sleep .02; done\n' * bool(wait)
    script.write_text(f'#!/bin/sh\necho "$1" >>{home}/asked\n{held}cat {said}\nexit {code}\n')
    script.chmod(0o755)
    return script


class Words(unittest.TestCase):
    def test_what_is_shown_and_sent(self):
        self.assertEqual(spelled(f'{A} and {B}'), '[Image 1] and [Image 2]')
        for text, marks in ((f'see {A} and {B}', [A, B]), (A, [A])):
            self.assertEqual(marked(spelled(text), marks), text)
        self.assertEqual(marked('from the web app', [A, B]), f'from the web app {A} {B}')
        self.assertEqual(marked('', [A]), A)
        self.assertEqual(marked(f'theirs {A}', []), 'theirs \ufffd')

    def test_the_terminal_cannot_type_one(self):
        for data in (B.encode(), f'\x1b[200~x{B}\x1b[201~'.encode()):
            (_, got), = Keys().feed(data)
            self.assertFalse(MARK.search(got), data)
            self.assertIn('\ufffd', got)

    def test_every_way_a_path_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            one, two = Path(tmp)/'a b.png', Path(tmp)/'c.JPG'
            for p in (one, two):
                p.write_bytes(PNG)
            (Path(tmp)/'notes.txt').write_text('x')
            for text in (f'{one}', f'"{one}" ', f"'{one}'", str(one).replace(' ', '\\ '),
                         'file://' + str(one).replace(' ', '%20'),
                         '"' + f'//wsl.localhost/Ubuntu{one}'.replace('/', '\\') + '"',
                         f'\\\\wsl$\\Ubuntu{one}'.replace('/', '\\')):
                self.assertEqual([p for _, p in image_paths(text)], [one], text)
            both = image_paths(f'"{one}" {two} ')
            self.assertEqual([p for _, p in both], [one, two])
            self.assertEqual([word for word, _ in both], [f'"{one}"', str(two)])
            self.assertEqual(len(image_paths(f'"{one}"\n"{two}"')), 2)
            for text in (f'look at {two}', f'{two} please', f'{tmp}/notes.txt', f'{tmp}/no.png',
                         'c.JPG', '', '/', f'{two} {tmp}/notes.txt', 'x' * 9000):
                self.assertEqual(image_paths(text), [], text[:50])

    def test_windows_paths(self):
        for text, want in ((r'C:\Users\j x\a.png', '/mnt/c/Users/j x/a.png'),
                           ('file:///D:/a%20b.png', '/mnt/d/a b.png'),
                           (r'\\wsl.localhost\Ubuntu\home\j\a.png', '/home/j/a.png'),
                           ('file://wsl.localhost/Ubuntu/home/a.png', '/home/a.png')):
            self.assertEqual(str(local(text)), want)


class Boxes(unittest.TestCase):
    def boxes(self):
        return Editor(), t3_vim.Vim()

    def test_one_key_takes_it_whole(self):
        for e in self.boxes():
            for key, at, left in (('backspace', 5, 'see  now'), ('delete', 4, 'see  now'),
                                  ('c-w', 5, 'see  now'), ('m-d', 4, 'see  now')):
                e.set(f'see {A} now', at)
                e.key(key)
                self.assertEqual(e.text, left, key)
                e.undo()
                self.assertEqual(e.text, f'see {A} now', key)
            for key, at, to in (('left', 5, 4), ('right', 4, 5), ('c-left', 5, 4),
                                ('c-right', 3, 5)):
                e.set(f'see {A} now', at)
                e.key(key)
                self.assertEqual(e.at, to, key)

    def test_vim_has_it_as_a_word_of_its_own(self):
        e = t3_vim.Vim(f'a.{A}.b', 2)
        e._normal()
        for ch in 'dw':
            e.take('text', ch, e.take)
        self.assertEqual(e.text, 'a..b')

    def test_rows_are_as_wide_as_they_are_drawn(self):
        for e in self.boxes():
            e.set(f'some words {A}{B} and {A} more of them, {A * 9} to the end')
            for limit in range(10, 60):
                for a, b in e.layout(limit):
                    self.assertLessEqual(width(e.shown(a, b).rstrip()), limit)
            for limit in (1, 4):  # must end, whatever it looks like
                self.assertEqual(''.join(e.text[a:b] for a, b in e.layout(limit)), e.text)
            shown = ANSI.sub('', ''.join(e.shown(a, b) for a, b in e.layout(20)))
            self.assertEqual(shown, spelled(e.text))

    def test_what_a_late_answer_changes_leaves_the_cursor_alone(self):
        for e in self.boxes():
            for at, new, want in ((8, '', 7), (8, f'{A} {B}', 10), (1, '', 1)):
                e.set(f'see {A} now', at)
                e.swap(A, new)
                self.assertEqual((e.text, e.at), (f'see {new} now', want))


@unittest.skipUnless(sys.platform == 'darwin', 'a Mac')
class MacClipboard(unittest.TestCase):
    """On a pasteboard of its own: Jacob's is neither read nor changed"""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.board = f"NSPasteboard.pasteboardWithName('t3-test-{os.getpid()}')"
        script = t3_images.MAC.replace('$.%s', f'$.{self.board}') + '//%s'
        for name, value in (('MAC', script), ('ON_MAC', True)):
            p = patch.object(t3_images, name, value)
            p.start()
            self.addCleanup(p.stop)

    def put(self, script):
        subprocess.run(['/usr/bin/osascript', '-l', 'JavaScript', '-e', "ObjC.import('AppKit');"
                        f'const p = $.{self.board}; p.clearContents; {script}'],
                       check=True, capture_output=True)

    def file(self, name):
        (self.home/name).write_bytes(PNG)
        return json.dumps(str(self.home/name))

    def test_a_picture_as_png_or_tiff(self):
        path = self.file('a.png')
        self.put(f"p.setDataForType($.NSData.dataWithContentsOfFile({path}), 'public.png')")
        [(name, data)] = t3_images.from_clipboard()
        self.assertRegex(name, r'^clipboard-\d{6}\.png$')
        self.assertEqual(data, PNG)
        self.put(f"p.setDataForType($.NSImage.alloc.initWithContentsOfFile({path})"
                 ".TIFFRepresentation, 'public.tiff')")
        self.assertTrue(t3_images.from_clipboard()[0][1].startswith(b'\x89PNG'))

    def test_files_from_finder(self):
        urls = ','.join(f'$.NSURL.fileURLWithPath({self.file(n)})' for n in ('a b.png', 'é.png'))
        self.put(f'p.writeObjects($([{urls}]))')
        names = [unicodedata.normalize('NFC', n) for n, _ in t3_images.from_clipboard()]
        self.assertEqual(names, ['a b.png', 'é.png'])

    def test_no_picture_says_no_more_than_its_kind(self):
        for script, words in (("p.setStringForType($('secret'), 'public.utf8-plain-text')",
                               'only text: cmd-v pastes it'), ('', 'no image on the clipboard')):
            self.put(script)
            with self.assertRaises(T3Error) as why:
                t3_images.from_clipboard()
            self.assertIn(words, str(why.exception))
            self.assertNotIn('secret', str(why.exception))


class Box(Started):
    def app(self, tid='claude'):
        app = super().app(tid)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.windows(('image', PNG))
        # Before the cache goes: a reading thread still writes there
        self.addCleanup(lambda: [r.wait(5) for r in list(app.image_reads.values())])
        return app

    def windows(self, *rows, **kw):
        for p in (patch.object(t3_images, 'WINDOWS', fake(self.home, *rows, **kw)),
                  patch.object(t3_images, 'ON_MAC', False)):
            p.start()
            self.addCleanup(p.stop)

    def process(self, app):
        while not app.events.empty():
            event = app.events.get()
            if event[0] == 'done':
                event[1](event[2])
            else:
                app.on_t3(event[1], event[2])

    def read(self, app):
        self.assertTrue(wait_until(lambda: all(
            r.is_set() for r in list(app.image_reads.values())), 10))
        self.process(app)

    def paste(self, app, *names, data=PNG):
        for name in names:
            (self.home/name).write_bytes(data)
        app.key('paste', ' '.join(f'"{self.home/name}"' for name in names))
        self.read(app)

    def last(self, app):
        return [i for i in app.client.data[app.thread.id]['turnItems']
                if i['type'] == 'user_message'][-1]

    def send(self, app):
        app.key('key', 'enter')
        self.run_jobs(app)
        return self.last(app)

    def box(self, app):
        return spelled(app.editor.text)

    # in

    def test_ctrl_v_takes_the_clipboards_and_it_is_sent(self):
        app = self.app()
        app.key('text', 'what is ')
        app.key('key', 'c-v')
        self.assertEqual(self.box(app), 'what is [Image 1]')
        self.assertIn('Reading the clipboard', app.footer(90))
        self.read(app)
        self.assertRegex(ANSI.sub('', app.footer(90)), r'clipboard-\d{6}\.png, 1 KB')
        self.assertTrue(any('❯ what is [Image 1]' in row for row in self.plain(app)))
        app.key('text', '?')
        sent = self.send(app)
        self.assertEqual(sent['text'], 'what is [Image 1]?')
        (a,), rows = sent['attachments'], self.plain(app)
        self.assertEqual((a['mimeType'], a['sizeBytes']), ('image/png', len(PNG)))
        self.assertEqual(app.client.attachment(a['id']), PNG)
        self.assertTrue(any(f"Image 1: {a['name']}" in row for row in rows))
        self.assertEqual(app.editor.text, '')
        self.assertEqual((self.home/'asked').read_text(), '--desktop-toast\n')

    def test_in_vims_normal_mode_too(self):
        app = self.app()
        app.editor = t3_vim.Vim('look here')
        app.key('key', 'esc')
        app.key('key', 'c-v')
        self.assertIn('[Image 1]', self.box(app))
        self.read(app)
        self.assertIn('[Image 1]', self.box(app))
        self.windows(('none', b''))
        app.editor.set('look here')
        app.key('key', 'c-v')
        self.read(app)
        self.assertEqual((app.editor.text, app.editor.mode), ('look here', 'NORMAL'))
        self.assertLess(app.editor.at, len('look here'))

    def test_a_drive_that_hangs_gives_the_message_back(self):
        app = self.app()
        self.windows(('image', PNG), wait='go')
        self.addCleanup((self.home/'go').touch)
        app.key('key', 'c-v')
        app.key('key', 'enter')
        with patch.object(t3_ui.threading.Event, 'wait', return_value=False):
            self.run_jobs(app)
        self.assertEqual((self.box(app), app.sending), ('[Image 1]', []))
        self.assertIn('still being read', app.footer(120))
        (self.home/'go').touch()
        self.read(app)
        self.assertEqual(len(self.send(app)['attachments']), 1)

    def test_enter_waits_for_the_clipboard(self):
        app = self.app()
        self.windows(('image', PNG), wait='go')
        app.key('key', 'c-v')
        app.key('text', ' look')
        app.key('key', 'enter')
        self.assertEqual(app.editor.text, '')
        self.assertTrue(any('[Image 1] look' in row for row in self.plain(app)))
        (self.home/'go').touch()
        self.run_jobs(app)
        self.assertEqual(len(self.last(app)['attachments']), 1)

    def test_files_copied_in_explorer(self):
        app = self.app()
        for name in ('one.png', 'two.gif'):
            (self.home/name).write_bytes(PNG)
        self.windows(*[('file', str(self.home/n).encode())
                       for n in ('one.png', 'two.gif', 'c.txt')])
        app.key('text', 'ab')
        app.key('key', 'left')
        app.key('key', 'c-v')
        # Sent before the box knows that there are two
        sent = self.send(app)
        self.assertEqual(sent['text'], 'a[Image 1] [Image 2]b')
        self.assertEqual([a['name'] for a in sent['attachments']], ['one.png', 'two.gif'])

    def test_why_there_is_none(self):
        app = self.app()
        for rows, code, words in (
                ([('text', b'')], 0, 'no image on the clipboard, only text'),
                ([('none', b'')], 0, 'no image on the clipboard'),
                ([('file', b'C:\\x\\report.pdf')], 0, 'only report.pdf'),
                ([('image', b'BM' + b'0' * 99)], 0, 'is not a png, jpeg, gif or webp'),
                ([('image', PNG + b'0' * LARGEST)], 0, 'and T3 takes 10.0 MB'),
                ([], 1, 'Windows did not give the clipboard')):
            self.windows(*rows, code=code)
            app.editor.set('mine')
            app.key('key', 'c-v')
            self.read(app)
            self.assertEqual(app.editor.text, 'mine', words)
            self.assertIn(words, app.footer(120))
        with patch.object(t3_images, 'WINDOWS', self.home/'none'):
            app.key('key', 'c-v')
            self.read(app)
            self.assertIn('from Windows or a Mac only', app.footer(120))

    def test_a_message_without_the_image_it_was_for_is_not_sent(self):
        app = self.app()
        self.windows(('text', b''))
        before = len(app.client.data[app.thread.id]['turnItems'])
        app.key('text', 'look ')
        app.key('key', 'c-v')
        app.key('key', 'enter')
        run, done = app.jobs.get()
        with self.assertRaises(T3Error) as why:
            run()
        self.process(app)  # what the reading said is in the queue first
        done(why.exception)
        self.assertEqual(len(app.client.data[app.thread.id]['turnItems']), before)
        self.assertEqual((app.editor.text, app.sending), ('look ', []))
        self.assertIn('not sent: no image on the clipboard', app.footer(120))

    def test_paths_become_images_and_other_text_does_not(self):
        app = self.app()
        self.paste(app, 'a b.png', 'c.png')
        self.assertEqual(self.box(app), '[Image 1] [Image 2]')
        app.editor.set('')
        words = f'see "{self.home}/c.png"'
        app.key('paste', words)
        self.assertEqual(app.editor.text, words)
        self.assertFalse((self.home/'asked').exists())

    def test_a_file_that_is_none_stays_the_path_it_was(self):
        app = self.app()
        for data, why in ((b'text', 'not a png'), (PNG + b'0' * LARGEST, 'T3 takes 10.0 MB')):
            app.editor.set('x ')
            self.paste(app, 'a b.png', data=data)
            self.assertEqual(app.editor.text, f'x "{self.home}/a b.png"')
            self.assertIn(why, app.footer(120))

    def test_not_in_an_answer_nor_to_an_agent(self):
        app = self.app('codex')
        app.recipient = dict(name='x', target='x', on='pane', mid='1', host=None)
        app.key('key', 'c-v')
        self.assertIn('cannot have an image', app.footer(120))
        app.recipient = None
        for lead in ('/mail beta look ', ''):
            app.editor.set(lead)
            self.paste(app, 'a.png')
            if not lead:
                app.recipient = dict(name='x', target='x', on='pane', mid='1', host=None)
            text = app.editor.text
            app.key('key', 'enter')
            self.assertEqual((app.editor.text, app.posting), (text, False))
            self.assertIn('cannot have an image', app.footer(120))
        app.recipient = None
        app.editor.set('')
        app.focus = dict(id='q', index=0, sent=False, typing=None)
        app.key('key', 'c-v')
        self.assertEqual(app.editor.text, '')
        self.assertIn('tab to the message box', app.notice)
        app.focus = None
        self.assertFalse((self.home/'asked').exists())

    def test_only_this_key_reads_the_clipboard(self):
        app = self.app()
        for kind, value in (('paste', ''), ('text', 'v'), ('key', 'c-y'), ('paste', 'x')):
            app.key(kind, value)
        app.key('key', 'c-p')
        app.key('key', 'c-v')
        self.assertFalse((self.home/'asked').exists())

    # kept

    def reopened(self, app, killed=False):
        """The window closed and opened again"""
        tid, root = app.thread.id, app.cache_root
        data = app.client.data
        if killed:
            app.drafts.close()
        else:
            app.save()
            app.leave()
        new = super().app()
        new.leave()
        new.cache_root, new.client.data = root, data
        new.client.images = app.client.images
        new.open(tid)
        self.process(new)
        return new

    def test_a_closed_window(self):
        app = self.app()
        self.paste(app, 'a.png')
        app.key('text', ' first')
        app.key('key', 'c-c')
        self.paste(app, 'b.png')
        app.key('text', ' aside')
        app.key('key', 'c-s')
        self.paste(app, 'c.png')
        app = self.reopened(app)
        self.assertEqual(self.box(app), '[Image 1]')
        self.assertEqual([a['name'] for a in self.send(app)['attachments']], ['c.png'])
        app.client.active.clear()
        app.thread.runs.clear()
        app.key('key', 'c-s')
        self.assertEqual(self.box(app), '[Image 1] aside')
        app.key('key', 'c-c')
        for want in ('[Image 1] aside', '[Image 1]', '[Image 1] first'):
            app.key('key', 'up')
            self.assertEqual(self.box(app), want)

    def away(self, app):
        app.open(demo_id('codex'))
        self.process(app)

    def back(self, app, restarted=False):
        if restarted:
            self.assertTrue(not app.image_reads)
            self.away(app)
            # What a new process has is what is on the disk
            app.image_failed, app.image_known = {}, {}
        app.open(demo_id('claude'))
        self.process(app)

    def test_what_is_read_while_another_thread_is_open(self):
        for restarted in False, True:
            app = self.app()
            for name in 'abc':
                (self.home/f'{name}.png').write_bytes(PNG)
            self.windows(*[('file', f'{self.home}/{name}.png'.encode()) for name in 'abc'],
                         wait='go')
            app.key('text', 'aside ')
            app.key('key', 'c-v')
            app.key('key', 'c-s')
            app.key('text', 'look here')
            for _ in 'here':
                app.key('key', 'left')
            app.key('key', 'c-v')
            app.key('text', ' ')
            self.away(app)
            (self.home/'go').touch()
            self.read(app)
            for n in range(2):  # as it was read once, it stays
                self.back(app, restarted)
                self.assertEqual(self.box(app), 'look [Image 1] [Image 2] [Image 3] here')
                self.assertEqual(app.editor.text[app.editor.at:], 'here')
                self.assertEqual(self.names(app), ['a.png', 'b.png', 'c.png'])
                self.assertEqual(spelled(app.stash), 'aside [Image 1] [Image 2] [Image 3]')
                self.away(app)

    def test_several_files_in_a_draft_not_opened_for_weeks(self):
        app = self.app()
        for name in 'abc':
            (self.home/f'{name}.png').write_bytes(PNG)
        self.windows(*[('file', f'{self.home}/{name}.png'.encode()) for name in 'abc'], wait='go')
        app.key('key', 'c-v')
        self.away(app)
        (self.home/'go').touch()
        self.read(app)
        for path in app.images_folder().iterdir():
            os.utime(path, (0, 0))
        t3_images.tidy(app.images_folder())
        self.back(app)
        self.assertEqual(self.names(app), ['a.png', 'b.png', 'c.png'])

    def test_a_pasted_path_is_never_lost(self):
        for ends in 'read', 'killed':
            app = self.app()
            path, go = self.home/'gone.png', t3_ui.threading.Event()
            path.write_bytes(b'not a picture')
            real = t3_images.from_file
            with patch.object(t3_images, 'from_file',
                              side_effect=lambda p, go=go: (go.wait(9), real(p))[1]):
                app.key('text', 'see ')
                app.key('paste', str(path))
                self.assertEqual(self.box(app), 'see [Image 1]')
                self.away(app)
                if ends == 'killed':
                    # The folder as it was then, for a window that knows of no reading
                    app.image_reads, reads = {}, app.image_reads
                    self.back(app)
                    self.assertEqual(app.editor.text, f'see {path}')
                    app.image_reads = reads
                go.set()
                self.read(app)
            if ends == 'read':
                self.back(app, restarted=True)
                self.assertEqual(app.editor.text, f'see {path}')

    def test_a_path_in_the_box_of_a_new_thread_killed_while_it_is_read(self):
        app = self.app()
        path, go = self.home/'a.png', t3_ui.threading.Event()
        path.write_bytes(PNG)
        real = t3_images.from_file
        with patch.object(t3_images, 'from_file', side_effect=lambda p: (go.wait(9), real(p))[1]):
            app.open_panel('new')
            app.key('text', 'see ')
            app.key('paste', str(path))
            app.save_words()
            app.words.close()
            after = self.reopened(app, killed=True)
            after.open_panel('new')
            self.assertEqual(after.panel['text'].text.strip(), f'see {path}')
            go.set()
            self.read(app)

    def test_a_path_of_a_second_window_killed_while_it_is_read(self):
        app = self.app()
        path, go = self.home/'a.png', t3_ui.threading.Event()
        path.write_bytes(PNG)
        real = t3_images.from_file
        with patch.object(t3_images, 'from_file', side_effect=lambda p: (go.wait(9), real(p))[1]):
            app.key('text', 'see ')
            app.key('paste', str(path))
            app.save()
            app.thread, thread = None, app.thread
            other = self.reopened_beside(app, thread.id)
            self.assertFalse(other.drafts.mine)
            app.drafts.close()
            other.last_key = other.drafts.free_since = time.monotonic() - 60
            other.take_drafts()
            self.assertEqual(other.editor.text, f'see {path}')
            go.set()
            self.read(app)

    def reopened_beside(self, app, tid):
        new = super().app()
        new.leave()
        new.cache_root, new.client.data = app.cache_root, app.client.data
        new.open(tid)
        self.process(new)
        return new

    def test_back_before_its_image_is_read(self):
        app = self.app()
        path, go = self.home/'a.png', t3_ui.threading.Event()
        path.write_bytes(PNG)
        real = t3_images.from_file
        with patch.object(t3_images, 'from_file', side_effect=lambda p: (go.wait(9), real(p))[1]):
            app.key('paste', str(path))
            self.away(app)
            self.back(app)
            self.assertEqual(self.box(app), '[Image 1]')
            go.set()
            self.read(app)
        self.assertEqual((self.box(app), self.names(app)), ('[Image 1]', ['a.png']))

    def test_the_thread_left_and_opened_while_enter_waits(self):
        for kind in 'image', 'text':
            app = self.app()
            app.client.link_up = t3_ui.threading.Event()
            app.client.link_up.set()
            self.windows((kind, PNG), wait='go')
            app.key('text', 'precious ')
            app.key('key', 'c-v')
            app.key('key', 'enter')
            message, = app.sending
            message['now'] = True
            self.away(app)
            self.assertEqual(app.sending, [])
            app.image_reads, reads = {}, app.image_reads
            self.assertFalse(app.safe(), 'a new version now would leave it unsent')
            app.image_reads = reads
            self.back(app)
            app.settle()
            self.assertEqual((self.box(app), app.lost), ('', []))
            self.assertIs(app.sending[0], message)
            self.assertIn(message['mid'], app.given)
            self.assertIn(message['mid'], app.eager)
            (self.home/'go').touch()
            self.read(app)
            with patch.object(app.client, 'command') as asked:
                self.run_jobs(app)
            self.assertEqual((app.sending, app.on_worker), ([], {}))
            sent = [c[1]['text'] for c in asked.call_args_list if 'text' in c[1]]
            self.assertEqual((sent, self.box(app)), (['precious [Image 1]'], '')
                             if kind == 'image' else ([], 'precious '))

    def test_files_read_while_another_thread_is_open_and_not_sent(self):
        app = self.app()
        for name in 'abc':
            (self.home/f'{name}.png').write_bytes(PNG)
        self.windows(*[('file', f'{self.home}/{name}.png'.encode()) for name in 'abc'], wait='go')
        app.key('key', 'c-v')
        app.key('key', 'enter')
        self.away(app)
        (self.home/'go').touch()
        self.read(app)
        self.back(app)
        with patch.object(app.client, 'command', side_effect=T3Error('no')):
            self.run_jobs(app)
        self.assertEqual(self.names(app), ['a.png', 'b.png', 'c.png'])

    def test_a_draft_left_is_free_while_a_process_starts(self):
        """As the one for ctrl-v: between its fork and its exec it has all that is open"""
        app = self.app()
        copy = os.dup(app.drafts.lock.fileno())
        self.addCleanup(os.close, copy)
        app.key('text', 'mine')
        self.away(app)
        self.back(app)
        self.assertEqual((app.drafts.mine, self.box(app)), (True, 'mine'))

    def test_sent_while_another_thread_is_open(self):
        app = self.app()
        self.paste(app, 'a.png')
        app.key('key', 'enter')
        self.away(app)
        with patch.object(app.client, 'command', side_effect=T3Error('no')):
            self.run_jobs(app)
        self.assertEqual((app.on_worker, app.editor.text), ({}, ''))
        self.back(app)
        app.settle()
        self.assertEqual((self.box(app), app.sending), ('[Image 1]', []))

    def test_a_failed_send(self):
        app = self.app()
        self.paste(app, 'a.png')
        app.key('text', ' look')
        text = app.editor.text
        for broken in ('persist', 'command'):
            with patch.object(app.client, broken, side_effect=T3Error('no')):
                app.key('key', 'enter')
                self.run_jobs(app)
            self.assertEqual((app.editor.text, app.sending), (text, []), broken)
        self.assertEqual(len(self.send(app)['attachments']), 1)

    def test_a_lost_upload_does_not_send_to_a_thread_gone_cold(self):
        """T3 never had the message, so the check is not yet behind it"""
        app = self.app()
        self.paste(app, 'a.png')
        app.key('text', ' look')
        text, app.client.link_up = app.editor.text, t3_ui.threading.Event()
        check = Mock(side_effect=[None, t3_safety.Refused('cold', 'cold')])
        app.guard = lambda *a: check
        with patch.object(app.client, 'persist', side_effect=[Uncertain('lost'), []]) as uploads, \
                patch.object(app.client, 'command') as asked:
            app.key('key', 'enter')
            self.run_jobs(app)
            self.assertEqual([m['state'] for m in app.sending], ['unconfirmed'])
            app.on_t3('link', True)
            self.run_jobs(app)
        self.assertEqual((check.call_count, uploads.call_count, asked.call_count), (2, 1, 0))
        self.assertEqual((app.sending, app.editor.text, app.cold), ([], text, text))
        self.assertEqual(self.names(app), ['a.png'])

    def test_a_lost_reply_asks_for_the_same_attachments(self):
        app = self.app()
        self.paste(app, 'a.png')
        app.client.link_up = t3_ui.threading.Event()
        with patch.object(app.client, 'command', side_effect=Uncertain('lost')) as asked:
            app.key('key', 'enter')
            self.run_jobs(app)
            first = asked.call_args
            for path in (app.images_folder()).glob('*/*'):
                path.unlink()
            app.dispatch(app.sending[0])
            self.run_jobs(app)
        self.assertEqual(asked.call_args, first)
        self.assertEqual(asked.call_count, 2)

    def test_one_that_is_gone_is_said(self):
        app = self.app()
        self.paste(app, 'a.png')
        for path in app.images_folder().glob('*/*'):
            path.unlink()
        text = app.editor.text
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertEqual(app.editor.text, text)
        self.assertIn('[Image 1] is gone', app.footer(120))

    def queue(self, app, *messages):
        """Behind a turn that runs. Each a text and the names of its attachments"""
        p, tid = app.client.data[app.thread.id], app.thread.id
        p['runs'][-1]['status'] = 'running'
        for n, (text, *names) in enumerate(messages):
            kept = app.client.persist(tid, f'm{n}', [(name, 'image/png', PNG) for name in names])
            for a in kept:
                a['type'] = 'file' if a['name'].endswith('.pdf') else 'image'
            p['runs'].append(dict(id=f'q{n}', ordinal=90 + n, status='queued', queuePosition=n,
                                  userMessageId=f'm{n}', requestedAt=stamp()))
            p['messages'].append(dict(id=f'm{n}', text=text, createdBy='user', attachments=kept))
        app.client.publish(tid)
        self.process(app)
        self.run_jobs(app)

    def up(self, app, **attachment):
        """The turns T3 was asked to let go of"""
        with patch.object(app.client, 'command') as asked, \
                patch.object(app.client, 'attachment', **(attachment or dict(
                    side_effect=app.client.attachment))):
            app.key('key', 'up')
            self.assertTrue(app.taking or app.image_fetching)
            self.run_jobs(app)
        self.assertFalse(app.taking or app.image_fetching)
        return [call[1]['runId'] for call in asked.call_args_list]

    def names(self, app):
        return [t3_images.stored(app.images_folder(), m)[0] for m in MARK.findall(app.editor.text)]

    def test_all_that_is_queued_comes_back_with_its_images(self):
        app = self.app()
        self.queue(app, ('[Image 1] one', 'a.png'), ('two',),
                   ('see [Image 1] and [Image 2]', 'b.png', 'c.png'), ('from the web', 'd.png'))
        app.key('text', 'mine')
        self.assertEqual(self.up(app), ['q3', 'q2', 'q1', 'q0'])
        self.assertEqual(self.box(app), '[Image 1] one\ntwo\nsee [Image 2] and [Image 3]\n'
                         'from the web [Image 4]\nmine')
        self.assertEqual(self.names(app), ['a.png', 'b.png', 'c.png', 'd.png'])
        with patch.object(app.client, 'command') as asked:
            app.key('key', 'enter')
            self.run_jobs(app)
        self.assertIn('see [Image 2] and [Image 3]', asked.call_args[1]['text'])
        self.assertEqual([a['name'] for a in asked.call_args[1]['attachments']],
                         ['a.png', 'b.png', 'c.png', 'd.png'])

    def test_one_whose_image_does_not_come_stays_queued(self):
        app = self.app()
        self.queue(app, ('[Image 1] one', 'a.png'), ('[Image 1] two', 'b.png'), ('three',))
        real = app.client.attachment

        def fetch(aid, seconds):
            if aid == 'm0/0':
                raise T3Error('it is gone')
            return real(aid)
        self.assertEqual(self.up(app, side_effect=fetch), ['q2', 'q1'])
        self.assertEqual(self.box(app), '[Image 1] two\nthree')
        self.assertIn('not taken back: it is gone', app.footer(120))

    def test_one_stopped_before_it_was_read_is_one_up_away(self):
        app = self.app()
        self.queue(app, ('[Image 1] look', 'a.png'))
        p = app.client.data[app.thread.id]
        p['runs'][-2]['status'] = 'completed'
        p['turnItems'].append(dict(
            p['messages'][-1], ordinal=len(p['turnItems']), type='user_message', runId='q0',
            messageId='m0', status='completed', inputIntent='turn_start'))
        app.stopping = 'q0'
        p['runs'][-1].update(status='interrupted', startedAt=None)
        app.client.publish(app.thread.id)
        self.process(app)
        self.assertEqual((app.stopping, app.editor.text), (None, ''))
        self.assertTrue(app.list_jobs.empty(), 'the transcript is asked for it')
        self.assertTrue(any('Not read: the turn was' in row for row in self.plain(app)))
        app.key('key', 'up')
        self.read(app)
        self.assertEqual((self.box(app), self.names(app)), ('[Image 1] look', ['a.png']))

    def test_what_is_held_goes_only_with_a_message_that_can_be_sent(self):
        """T3 lets them go for a new message too, but then starts that one first"""
        app, told = self.app(), []
        self.queue(app, ('one',))
        p = app.client.data[app.thread.id]
        p['runs'][-2]['status'] = 'completed'
        p['runs'][-1]['queueHeld'] = True
        app.client.publish(app.thread.id)
        self.process(app)
        app.client.link_up = t3_ui.threading.Event()
        self.paste(app, 'a.png')
        for lost, want in ((T3Error('no'), []), (Uncertain('lost'), []),
                           (None, ['queue.resume', 'message.dispatch'])):
            with patch.object(app.client, 'command', lambda kind, *a, **kw: told.append(kind)), \
                    patch.object(app.client, 'persist',
                                 **(dict(side_effect=lost) if lost else dict(return_value=[]))):
                if app.sending:
                    app.dispatch(app.sending[0])
                else:
                    app.key('key', 'enter')
                self.run_jobs(app)
            self.assertEqual(told, want, lost)

    def test_a_file_stays_queued_and_the_rest_comes(self):
        app = self.app()
        self.queue(app, ('one', 'n.pdf'), ('two', 'a.png', 'n.pdf'), ('three [Image 1]', 'b.png'))
        self.assertEqual(self.up(app), ['q2'])
        self.assertEqual(self.box(app), 'three [Image 1]')

    def test_it_ends_when_t3_does_not_answer(self):
        app = self.app()
        self.queue(app, *[(f'[Image 1] {n}', f'{n}.png') for n in range(5)], ('words',))
        clock, asked = [1000.0], []

        def silent(aid, seconds):
            asked.append(seconds)
            clock[0] += seconds
            raise Uncertain(f'T3 has not answered in {seconds:.0f}s')
        with patch.object(t3_images, 'time', wraps=time) as fake_time:
            fake_time.monotonic = lambda: clock[0]
            self.assertEqual(self.up(app, side_effect=silent), ['q5'])
        self.assertEqual((asked, clock[0]), ([20], 1020), 'one wait for all of them')
        self.assertEqual(app.editor.text, 'words')

    def step(self, app):
        run, done = app.jobs.get()
        done(run())

    def test_the_window_ends_while_they_come_back(self):
        for here in False, True:
            app = self.app()
            self.queue(app, ('[Image 1] one', 'a.png'), ('two [Image 1]', 'b.png'))
            app.save()
            app.key('key', 'up')
            if here:
                self.step(app)
            record, folder = json.loads(app.drafts.path.read_text()), app.images_folder()
            self.assertEqual([spelled(q['text']) for q in record.get('taking') or []],
                             ['[Image 1] one', 'two [Image 1]'] * here)
            # Another window adds an image, long after
            for path in folder.glob('*'):
                os.utime(path, (time.time() - 8 * 24 * 3600,) * 2)
            if here:
                t3_images.tidy(folder)
                # What T3 did of it
                app.client.data[app.thread.id]['runs'][-1]['status'] = 'cancelled'
            else:
                self.assertEqual(app.jobs.qsize(), 1, 'T3 was asked for the images only')
            app = self.reopened(app, killed=True)
            self.assertEqual(self.box(app), 'two [Image 1]' * here)
            self.assertEqual(self.names(app), ['b.png'] * here)
            self.assertEqual([r['userMessageId'] for r in app.thread.queued()],
                             ['m0'] if here else ['m0', 'm1'])

    def test_what_happens_before_the_images_are_here(self):
        app = self.app()
        app.client.link_up = t3_ui.threading.Event()
        app.client.link_up.set()
        self.assertTrue(app.safe())
        self.queue(app, ('[Image 1] one', 'a.png'))
        for _ in range(3):
            app.key('key', 'up')
        self.assertEqual((app.jobs.qsize(), app.safe()), (1, False))
        app.key('text', 'mine')
        # Elsewhere by then, it stays queued
        t, app.thread = app.thread, t3_ui.Thread('another')
        self.step(app)
        app.thread = t
        self.assertEqual((app.jobs.qsize(), app.taking, app.editor.text), (0, None, 'mine'))
        self.assertTrue(app.safe())
        app.key('key', 'up')
        self.run_jobs(app)
        self.assertEqual(self.box(app), '[Image 1] one\nmine')

    def test_no_new_version_while_one_is_read(self):
        app = self.app()
        app.client.link_up = t3_ui.threading.Event()
        app.client.link_up.set()
        self.windows(('image', PNG), wait='go')
        app.key('key', 'c-v')
        self.assertFalse(app.safe())
        (self.home/'go').touch()
        self.read(app)
        self.assertTrue(app.safe())

    def test_an_earlier_message_has_its_image_again(self):
        app = self.app()
        self.paste(app, 'a.png')
        app.key('text', ' look')
        first, app.notice = self.send(app), ''
        app.client.active.clear()
        app.thread.runs.clear()
        for keys in (['up'], ['c-r', 'enter']):
            app.editor.set('')
            for key in keys:
                app.key('key', key)
            self.assertEqual(self.box(app), first['text'])
            self.assertTrue(MARK.search(app.editor.text), keys)
            self.read(app)
            if keys == ['up']:
                self.assertIn('earlier message', app.footer(120))
        app.key('text', ' again')
        with patch.object(app.client, 'command') as asked:
            app.key('key', 'enter')
            self.run_jobs(app)
        self.assertEqual(asked.call_args[1]['text'], '[Image 1] look again')
        self.assertEqual([a['name'] for a in asked.call_args[1]['attachments']], ['a.png'])

    def test_when_t3_has_an_earlier_one_no_more_its_words_stay(self):
        app = self.app()
        self.paste(app, 'a.png')
        self.send(app)
        app.client.images.clear()
        app.thread.runs.clear()
        app.key('key', 'up')
        self.read(app)
        self.assertEqual(app.editor.text, '[Image 1]')
        app.key('key', 'down')
        self.assertEqual(app.editor.text, '')

    def test_the_box_of_a_new_thread(self):
        app = self.app()
        self.slash(app, '/new')
        app.key('key', 'c-v')
        self.read(app)
        self.paste(app, 'b.png')
        app.key('text', ' Look at the belts')
        self.assertIn('[Image 1][Image 2] Look at the belts', self.text(app))
        app.key('key', 'esc')
        self.slash(app, '/new')
        self.assertIn('[Image 1][Image 2] Look at the belts', self.text(app))
        app.key('key', 'enter')
        self.run_jobs(app)
        self.assertEqual(app.thread.thread['title'], 'Look at the belts')
        self.assertEqual(len(self.last(app)['attachments']), 2)

    def test_search_shows_words(self):
        app = self.app()
        self.paste(app, 'a.png')
        app.key('key', 'c-c')
        app.key('key', 'c-r')
        self.assertIn('❯ [Image 1]', self.text(app))

    # the files

    def test_two_windows_never_share_a_character(self):
        app = self.app()
        folder = app.images_folder()
        got = [t3_images.reserve(folder) for _ in range(3)]
        os.rmdir(folder/'0001')
        got.append(t3_images.reserve(folder))
        self.assertEqual(len(set(got)), 4)
        with patch.object(t3_images, 'LAST', FIRST + 3):
            self.assertEqual(t3_images.reserve(folder), chr(FIRST + 1))
            self.assertRaises(T3Error, t3_images.reserve, folder)

    def test_only_what_no_text_has_goes_after_a_week(self):
        app = self.app()
        folder = app.images_folder()
        self.paste(app, 'a.png')
        kept = app.editor.text
        app.save()
        marks = [t3_images.reserve(folder) for _ in range(2)]
        for mark in marks:
            t3_images.store(folder, mark, 'x.png', PNG)
        old = time.time() - 8 * 24 * 3600
        for mark in (kept, marks[0]):
            os.utime(folder/f'{ord(mark) - FIRST:04x}', (old, old))
        t3_images.tidy(folder)
        self.assertEqual([bool(t3_images.stored(folder, m)) for m in (kept, *marks)],
                         [True, False, True])

    def test_two_folders_of_drafts(self):
        """Windows opened from the Mac have their own, with the same characters in it"""
        top, used = Path(self.enterContext(tempfile.TemporaryDirectory())), {}
        for n, root in enumerate((top, top/'cc-far')):
            with patch.dict(os.environ, XDG_CACHE_HOME=str(root)):
                folder = t3_ui.cache_folder()/'images'
            marks = [t3_images.reserve(folder) for _ in range(2)]
            for mark in marks:
                t3_images.store(folder, mark, 'x.png', PNG)
                os.utime(folder/f'{ord(mark) - FIRST:04x}', (0, 0))
            (folder.parent/'draft.json').write_text(json.dumps(dict(draft=f'look {marks[n]}')))
            used[folder] = marks, marks[n]
        self.assertEqual(*(marks for marks, _ in used.values()))
        for folder in used:
            t3_images.tidy(folder)
        for folder, (marks, kept) in used.items():
            self.assertEqual([m for m in marks if t3_images.stored(folder, m)], [kept])

    def test_an_earlier_one_whose_file_went_is_fetched_again(self):
        app = self.app()
        self.paste(app, 'a.png')
        self.send(app)
        for n in range(2):
            app.client.active.clear()
            app.thread.runs.clear()
            app.editor.set('')
            app.key('key', 'up')
            self.read(app)
            self.assertEqual((self.box(app), self.names(app)), ('[Image 1]', ['a.png']))
            app.editor.set('')
            app.save()
            for path in app.images_folder().iterdir():
                os.utime(path, (0, 0))
            t3_images.tidy(app.images_folder())
            self.assertEqual(list(app.images_folder().iterdir()), [])

    def test_nobody_else_can_read_them(self):
        app = self.app()
        self.paste(app, 'a.png')
        for path in (app.images_folder(), *app.images_folder().rglob('*')):
            self.assertEqual(path.stat().st_mode & 0o077, 0, path)

    def test_a_full_disk_loses_no_text(self):
        app = self.app()
        app.key('text', 'mine ')
        (self.home/'a.png').write_bytes(PNG)
        with patch.object(t3_images, 'reserve', side_effect=OSError(28, 'No space left')):
            app.key('paste', f'{self.home}/a.png')
            self.assertEqual(app.editor.text, f'mine {self.home}/a.png')
            app.key('key', 'c-v')
        self.assertEqual(app.editor.text, f'mine {self.home}/a.png')
        self.assertIn('No space left', app.footer(120))


class Beside(Pointer):
    """A click on or next to an image: before it or after it, as its cells are one character"""
    TEXTS = f'see {A} now', f'{A}{B}.', 'word ' * 6 + f'{A} end', f'{A} ' * 12 + 'end'
    boxes, fill = unit.Clicking.boxes, unit.Clicking.fill
    test_the_cursor_goes_to_every_cell = unit.Clicking.test_the_cursor_goes_to_every_cell

    def test_past_the_end_of_a_row_that_goes_on(self):
        app = self.app()
        e = self.fill(app, None, False, A * 12)
        self.paint(app, 40, 44)
        self.click(app, 43, app.box_y)
        self.assertEqual(e.at, 3, 'before the last one of that row')
        for vim, at in (None, 2), ('INSERT', 2), ('NORMAL', 1):
            e = self.fill(app, vim, False, A + B)
            self.paint(app, 40, 44)
            self.click(app, 30, app.box_y)
            self.assertEqual(e.at, at, vim)

    def test_what_is_typed_there(self):
        for vim in (None, 'INSERT', 'NORMAL'):
            for x in range(4, 16):
                app = self.app()
                e = self.fill(app, vim, False, f'see {A} now')
                self.paint(app)
                self.click(app, 2 + x, app.box_y)
                self.assertEqual(e.at, 4 if x < 13 else x - 8, (vim, x))
                app.key('text', 'x')
                if vim == 'NORMAL':
                    self.assertEqual(e.text, 'see  now' if x < 13 else f'see {A} now'[:x - 8] +
                                     f'see {A} now'[x - 7:])
                else:
                    self.assertEqual(spelled(e.text), 'see [Image 1] now'[:max(x, 13) * (x > 12) or 4]
                                     + 'x' + 'see [Image 1] now'[max(x, 13) * (x > 12) or 4:])


class FromT3(unittest.TestCase):
    """T3's own part is a server here that answers as it is told"""

    def ask(self, seconds, answer, length=None):
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                self.send_response(200)
                if length:
                    self.send_header('Content-Length', length)
                self.end_headers()
                try:
                    answer(self.wfile)
                except OSError:
                    pass
        server = HTTPServer(('127.0.0.1', 0), Handler)
        serving = t3_ui.threading.Thread(target=server.handle_request, daemon=True)
        serving.start()
        self.addCleanup(server.server_close)
        self.addCleanup(serving.join, 5)
        client = t3_client.Client('/none')
        with patch.object(client, 'call', return_value={'relativeUrl': '/x'}), \
                patch.object(t3_client, 'runtime', return_value={
                    'origin': f'http://127.0.0.1:{server.server_port}'}):
            return client.attachment('a', seconds)

    def test_a_picture_comes_whole(self):
        data = os.urandom(3_000_000)
        self.assertTrue(self.ask(20, lambda out: out.write(data), len(data)) == data)

    def test_half_a_picture_is_none(self):
        with self.assertRaisesRegex(T3Error, 'broke off'):
            self.ask(20, lambda out: out.write(PNG[:40]), len(PNG))

    def test_neither_silence_nor_drops_hold_it_up(self):
        def drops(out):
            for _ in range(60):
                out.write(b'x')
                time.sleep(.05)
        for answer in (lambda out: time.sleep(1.5), drops):
            begun = time.monotonic()
            with self.assertRaises(T3Error):
                self.ask(.5, answer)
            self.assertLess(time.monotonic() - begun, 1.4)


class Shown(unittest.TestCase):
    def test_names_under_the_message(self):
        item = dict(type='user_message', id='1', text='see [Image 1]', createdBy='user',
                    attachments=[dict(type='image', name='a\x1b[2J.png'),
                                 dict(type='file', name='n.pdf'),
                                 dict(type='image', name='b' * 90)])
        for limit in (20, 60):
            rows = [ANSI.sub('', row) for row in draw(item, limit, False)]
            self.assertTrue(all(len(row) == limit - 2 or width(row) <= limit for row in rows))
            self.assertIn('Image 1: a', rows[1])
            self.assertIn('File, see T3', rows[2])
            self.assertIn('Image 2: b', rows[3])
            self.assertNotIn('\x1b[2J', ''.join(draw(item, limit, False)))
            missed = [ANSI.sub('', row) for row in draw(dict(item, missed='Not read'), limit, False)]
            self.assertEqual(missed[:-1], rows)
            self.assertIn('⎿  Not read', missed[-1])


if __name__ == '__main__':
    unittest.main()
