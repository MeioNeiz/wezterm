-- Real writer bytes and the Windows reader, with no connection to a GUI.
local engine = require("wezterm")
local home, open = os.getenv("HOME"), io.open
local now, sample, reads, scans, timers = 1000, "empty", 0, 0, 0
local os = { time = function() return now end, rename = function() return false end }
local io = { open = function(path)
	reads = reads + 1
	if path:match("/cache/share%-snap$") then
		return assert(open(home .. "/" .. sample))
	end
end }
local is_windows, FANCY, fast_owner, FAST_TICK = true, true, "owner", 1
local ACTION_FILE, ACTION_DIR = "/.claude/fleet/actions", "/.claude/fleet/actions.d"
local title, draws, tab_geometry = nil, 0, {}
local late = { format_tab = function() draws = draws + 1; return draws end }
local function is_working(s) return s:match("^spin") end
local function strip_glyph(s) return s:sub(6) end
local pane = { pane_id = function() return 1 end }
local win = { window_id = function() return 1 end, active_pane = function() return pane end,
	is_focused = function() coroutine.yield(); return true end }
local function unread_tick(focused, p) assert(focused and p == pane) end
local wezterm = {
	GLOBAL = { fast_owner = fast_owner },
	gui = { gui_windows = function() return {win} end },
	time = { now = engine.time.now, call_after = function() timers = timers + 1 end },
	background_child_process = function() end,
	read_dir = function() scans = scans + 1; return {} end,
	on = function(_, fn) title = fn end,
}
-- INSERT

-- First sight doesn't establish liveness. A moving writer supplies both
-- per-account files, the colour pins and the fallback queue check.
assert(not windows_snap.current())
now, sample = now + 1, "action"
drain_actions(win, pane, true)
assert(scans == 1)
now, sample = now + 1, "empty"
local before = reads
local rates = rate.list()
assert(#rates == 2 and rates[2].name == "work")
assert(rate.DIR .. "rate-limits" == rates[1].path)
assert(io.open(rates[2].path):read("*line") == "limits")
assert(io.open(wezterm.home_dir .. "/.claude/session-colours"):read("*line") == "test\tblue")
local tick = coroutine.create(fast_tick)
assert(coroutine.resume(tick))
assert(timers == 0 and coroutine.status(tick) == "suspended")
assert(coroutine.resume(tick))
assert(timers == 1 and scans == 1 and reads == before + 1)
-- Only a direct poke can force a scan while the writer is stale or too old
-- to report pending actions. Timer probes must stay off the WSL share.
drain_actions(win, pane)
assert(scans == 2)
now = now + 4
drain_actions(win, pane, true)
assert(scans == 2)
drain_actions(win, pane)
assert(scans == 3)
now, sample = now + 1, "legacy"
assert(windows_snap.current())
windows_snap.texts["@poll"] = nil
drain_actions(win, pane, true)
assert(scans == 3)
drain_actions(win, pane)
assert(scans == 4 and not io.open(rates[2].path))

local p = { pane_id = 1, title = "spin1hello" }
local tab = { tab_id = 1, tab_index = 0, is_active = true, active_pane = p }
local tabs = {tab, setmetatable({}, {__index = function() error("visited another tab") end})}
assert(title(tab, tabs) == 1)
p.title = "spin2hello"
assert(title(tab, tabs) == 1)
p.title = "changed"
assert(title(tab, tabs) == 2)
p.is_zoomed = true
assert(title(tab, tabs) == 3)
now = now + 1
assert(title(tab, tabs) == 4)
engine.log_info("speed fixtures passed")
return {}
