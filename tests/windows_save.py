"""Run the workspace save with instrumented mux windows and no real panes."""
import unittest

import windows_render as render


class Save(unittest.TestCase):
    run_lua = render.Render.run_lua

    def test_windows(self):
        block = render.block
        self.run_lua("""
local windows, names, saved, rows = {}, {}, {}, {}
local scans, lookups, probes = 0, 0, 0
local function add(id, name, codex)
    local pane = {
        pane_id=function() return id end,
        get_title=function() return name end,
        get_foreground_process_info=function()
            probes = probes + 1
            return {cwd='/tmp', start_time=id, argv={'wsl.exe'}}
        end,
    }
    local tab = {
        panes=function() return {pane} end,
        panes_with_info=function() return {{left=0, top=0, pane=pane}} end,
    }
    windows[id] = {
        get_workspace=function() lookups=lookups+1; return name end,
        tabs=function() return {tab} end,
        tabs_with_info=function() return {{tab=tab}} end,
    }
    rows[tostring(id)] = {codex=codex, cwd='/tmp'}
end
for i=1,8 do
    names[i] = 'ws' .. i
    add(i, names[i], i > 1)
end
add(9, names[1], false)
local wezterm = {GLOBAL={}, mux={
    all_windows=function() scans=scans+1; return windows end,
    get_workspace_names=function() return names end,
}}
local function digest_rows() return rows end
local function read_session_id(id) return 'session' .. id end
local function is_claude() return false end
local digest = {homes=function() return {} end, claude_cwd=function() return '/tmp' end}
local closed_ws = {
    wsl_lost=function() return false end, staging=function() return false end,
    read_lines=function() return {} end, write_lines=function() end,
    roster=function(args) assert(#args == 10) end,
}
local resurrect = {
    window_state={get_window_state=function()
        return {tabs={{pane_tree={left=0, top=0}}}}
    end},
    state_manager={save_state_dir='', save_state=function(s) saved[s.workspace]=s end},
}
local io = {open=function() return nil end}
local AUTO_TITLE_MARK = ''
""", block('local function process_key('), block('local function live_claude_panes('),
            block('local function tag_claude_panes('), block('local function save_all_workspaces('),
            """
assert(save_all_workspaces() == 8)
local function root(ws, i) return saved[ws].window_states[i].tabs[1].pane_tree end
assert(root('ws1', 1).process.argv[3] == 'session1')
assert(root('ws1', 2).process.argv[3] == 'session9')
for i=2,8 do assert(root(names[i], 1).process == nil) end
engine.log_info('scans', scans, 'lookups', lookups, 'probes', probes)
assert(scans == 1 and lookups == 9 and probes == 2)
""")


if __name__ == '__main__':
    unittest.main()

