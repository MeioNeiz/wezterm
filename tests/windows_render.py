"""Exercise Windows rendering and restore with the real Lua and no desktop."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import fleet


ROOT = Path(__file__).resolve().parents[1]
LUA = (ROOT / 'wezterm.lua').read_text()
WINDOWS = os.getenv('WEZ_TEST_WINDOWS') == '1'


def engine_path(path):
    if WINDOWS:
        return subprocess.check_output(['wslpath', '-w', path], text=True).strip()
    return str(path)


def block(start, stop='\nend\n'):
    pos = LUA.index(start)
    return LUA[pos:LUA.index(stop, pos)] + ('\nend\n' if stop == '\nend\n' else '')


class Render(unittest.TestCase):
    def run_lua(self, *pieces):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / 'fixture.lua'
            cfg.write_text('\n'.join([
                'local engine = require("wezterm")',
                'local is_windows, FANCY = true, true',
                'local now = 12345',
                'local os = { time = function() return now end, date = os.date }',
                *pieces, 'engine.log_info("fixture passed")', 'return {}']))
            exe = ('/mnt/c/Program Files/WezTerm/wezterm.exe' if WINDOWS
                   else '/usr/bin/wezterm')
            # The Windows binary needs WSL interop. Only load the extracted
            # blocks above, with GUI methods stubbed and no plugin startup.
            env = None if WINDOWS else dict(HOME=tmp, PATH='/usr/bin:/bin')
            result = subprocess.run([exe, '--config-file', engine_path(cfg), 'ls-fonts'],
                                    cwd=tmp, env=env,
                                    text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('fixture passed', result.stderr, result.stderr)
            self.assertNotIn('ERROR', result.stderr, result.stderr)
            print(result.stderr.strip())

    def test_save(self):
        f = fleet.Fleet()
        self.addCleanup(f.doCleanups)
        f.setUp()
        registry, = (f.cc / 'sessions').glob('*.json')
        record = json.loads(registry.read_text())
        record['cwd'] = str(f.home / r'work tree\test')
        fleet.put(registry, record)
        f.cmd('cc-roster', '--digest')
        self.run_lua(f"""
local digest_path = [[{engine_path(f.cc / 'cache/fleet-digest')}]]
local digest = {{read_at=0}}
local sid = "{f.claude}"
local function read_session_id() return sid end
local pane = {{pane_id=function() return 12 end}}
local wezterm = {{home_dir="{f.home}", glob=function()
    error("Windows save scanned the registry")
end}}
""", block('local function digest_rows('), block('function digest.session_cwd('),
            block('function digest.claude_cwd('), f"""
assert(digest.claude_cwd(pane) == [[{record['cwd']}]])
assert(not digest.rows['12'].codex and digest.rows['11'].codex == 'blue')
sid = 'other-session'
assert(digest.claude_cwd(pane) == nil)
digest.rows['12'].cwd = nil
sid = "{f.claude}"
assert(digest.claude_cwd(pane) == nil)
""")

    def test_output(self):
        self.run_lua("""
local calls = 0
local wezterm = {mux={get_active_workspace=function() return 'demo' end}}
local function pane_label(p) calls = calls + 1; return p.title end
""", block('local shared_words = {}', '---Frame units one pane wants'), """
local tabs = {}
for i = 1, 24 do
    tabs[i] = {tab_id=i, active_pane={title='◐ Review project file ' .. i}}
end
local function clock() return tonumber(engine.time.now():format('%s%.6f')) end
local start = clock()
for frame = 1, 60 do
    now = now + 1
    for i = 1, #tabs do
        tabs[i].active_pane.title = '◓ Review project file ' .. frame
        assert(shared_words.of(tabs).project)
    end
end
engine.log_info('title reads', calls, 'ms', (clock()-start)*1000)
assert(calls == 60 * #tabs, 'one window-wide scan per second')
local second = {{tab_id=25,active_pane={title='other'}}}
assert(not shared_words.of(second).project)
assert(shared_words.of(tabs).project)
now = now + 1
for _, tab in ipairs(tabs) do tab.active_pane.title = 'changed' end
assert(not shared_words.of(tabs).project)
""")

    def test_overlap(self):
        self.run_lua("""
local late, status_memo, tab_geometry = {}, {}, {}
local runs, renders, handler = 0, 0
local wezterm = {on=function(_, f) handler=f end, format=function() return 'text' end}
local pane = {pane_id=function() return 11 end}
local window = {
    window_id=function() return 5 end, leader_is_active=function() return false end,
    active_key_table=function() end, active_workspace=function() return 'demo' end,
    is_focused=function() return true end, get_dimensions=function() return {} end,
    set_right_status=function() renders=renders+1 end,
}
local frame = {width=function(s) return #s end}
local function rate_parts() return {} end
local function digest_refresh() runs=runs+1; coroutine.yield() end
""",
            block('function late.update_right_status(', '-- Tab titles: every Claude pane'),
            """
local pending = {}
for i=1,80 do
    local co = coroutine.create(handler)
    assert(coroutine.resume(co, window, pane))
    if coroutine.status(co)=='suspended' then table.insert(pending, co) end
end
for _,co in ipairs(pending) do assert(coroutine.resume(co)) end
engine.log_info('status runs', runs, 'renders', renders)
assert(runs == 1 and renders == 1, 'overlapping title notifications')
now = now + 1
local co = coroutine.create(handler)
assert(coroutine.resume(co, window, pane))
assert(coroutine.resume(co))
assert(runs == 2)
-- One slow window must not block another or keep a failed refresh locked.
now = now + 1
local other = setmetatable({window_id=function() return 6 end}, {__index=window})
co = coroutine.create(handler)
local second = coroutine.create(handler)
assert(coroutine.resume(co, window, pane))
assert(coroutine.resume(second, other, pane))
assert(runs == 4)
assert(coroutine.resume(second))
assert(coroutine.resume(co))
now = now + 1
digest_refresh = function() error("fixture failure") end
assert(not pcall(handler, window, pane))
digest_refresh = function() runs=runs+1 end
handler(window, pane)
assert(runs == 5)
local queries, focused, leader = 0, false, false
window.leader_is_active = function() queries=queries+1; return leader end
window.is_focused = function() return focused end
renders = 0
for i=1,300 do handler(window, pane) end
engine.log_info('background queries', queries, 'writes', renders)
assert(queries == 1 and renders == 1, 'unfocused title burst')
now = now + 1
handler(window, pane)
assert(renders == 2, 'rearm the status timer')
focused = true
handler(window, pane)
for i=1,30 do handler(window, pane) end
assert(renders == 3, 'focus change followed by repeated titles')
leader = true
handler(window, pane)
assert(renders == 4, 'leader must be immediate')
""")


if __name__ == '__main__':
    unittest.main()
