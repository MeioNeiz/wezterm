-- Wrapped around the real picker and digest functions by tests/fleet.py.
local engine = require("wezterm")
local home = os.getenv("HOME")
local digest_path = home .. "/.claude/cache/fleet-digest"
local pane_state_dir = home .. "/.claude/wezterm-state"
local context_dir = home .. "/.claude/cache/context"
local CACHE_TTL, DIGEST_MAX_AGE = 3600, 5
local digest = { read_at = 0 }
local function memo_per_second(f) return f end
local function identity_of(id) return "tint-" .. id:sub(1,8) end
local TAB_COLOURS = setmetatable({}, { __index = function(_, name) return name end })
local act = {
	InputSelector = function(t) return t end,
	SwitchToWorkspace = function(t) return { switch = t.name } end,
}
local closed_ws = { list = function() return {} end }
local ws_touch
local function workspace_dirs() return {} end
local function read_git_snapshot() return {} end
local function ws_git_refresh() end
local windows, panes, focus, events = {}, {}, {}, {}
local function fleet_jump(_, _, id)
	focus.id, focus.tab, focus.ws = id, true, "detached"
end
local wezterm = {
	home_dir = home,
	mux = { all_windows = function() return windows end, get_pane = function(id) return panes[id] end },
	action_callback = function(f) return f end,
	format = function(items)
		local s = ""
		for _, part in ipairs(items) do
			s = s .. (part.Text or "[" .. part.Foreground.Color .. "]")
		end
		return s:gsub("⠀", " ")
	end,
}
-- Keep the planted digest rows for the whole test, even on a slow WSL share.
-- Crossing a second would reload the original rows over the simulated events.
local now = os.time()
local os = setmetatable({ time = function() return now end }, { __index = os })
-- INSERT
local function add(ws, ...)
	local tabs = {}
	local gui = { focus = function() focus.ws = ws end }
	local window = { get_workspace = function() return ws end, gui_window = function() assert(ws ~= "detached") return gui end }
	window.tabs = function() return tabs end
	table.insert(windows, window)
	for _, rows in ipairs({...}) do
		local members = {}
		local tab = { window = function() return window end, panes = function() return members end,
			activate = function() focus.tab = true end }
		table.insert(tabs, tab)
		for id, title in pairs(rows) do
			local p = { pane_id = function() return id end, get_title = function() return title end,
				tab = function() return tab end, activate = function() focus.id = id end }
			panes[id] = p
			table.insert(members, p)
		end
	end
end
-- The client workspace can lag the window that has focus on Windows.
local function gui_window(name)
	local mux = { get_workspace = function() return name end }
	return {
		active_workspace = function() return "default" end,
		mux_window = function() return mux end,
	}
end
local window = gui_window("home")
window.perform_action = function(_, sel)
	if sel.switch then focus.ws, focus.switched = sel.switch, true else events = sel end
end
local function pick(name, count, text, colour)
	focus = { switched = false }
	workspace_picker(window, {})
	for _, choice in ipairs(events.choices) do
		assert(choice.id ~= "__cc_spawn_aB12cD34e5", "temporary agent workspace in picker")
		if choice.id == name then
			local s = choice.label
			assert(s:find(count, 1, true) and s:find(text, 1, true) and s:find(colour, 1, true), s)
			events.action(window, {}, name)
			assert(not focus.id and not focus.tab, "picker forced tab or pane focus " .. s)
			if name == window:mux_window():get_workspace() then
				assert(not focus.ws, "left current window " .. s)
			else
				assert(focus.ws == name and focus.switched == (name == "detached"), "navigation " .. s)
			end
			return
		end
	end
	error(name)
end
-- Returning to a shell must leave the Codex topic in its background tab.
add("old", {[26]="zsh"}, {[21]="Analysis", [25]="codex"})
add("__cc_spawn_aB12cD34e5", {[27]="sh"})
add("batch", {[22]="bash"})
add("managed", {[11]="✳ stale Claude title"})
add("claude", {[12]="✳ Green"})
-- Switch twice before a status tick can record either arrival.
add("home")
add("default")
ws_touch("batch")
workspace_picker(window, {})
events.action(window, {}, "old")
local other = gui_window("old")
other.perform_action = window.perform_action
workspace_picker(other, {})
assert(events.choices[1].id == "home", "expected home first, got " .. events.choices[1].id)
-- A delayed focus update from another window lands with the selector open.
ws_touch("batch")
events.action(other, {}, "home")
workspace_picker(window, {})
assert(events.choices[1].id == "old",
	"expected old first on return, got " .. events.choices[1].id)
assert(events.choices[#events.choices].id == "home", "current workspace must be last")
-- A stale client name must not make the real default window unreachable.
events.action(window, {}, "default")
assert(focus.ws == "default", "ignored switch to the client workspace")
pick("old", "1 chat ", "Codex · Analysis", "[unknown]?1")
pick("batch", "1 chat ", "Codex exec · nightly", "[working]◐1")
pick("managed", "1 chat ", "Codex · Check split focus  @blue", "[tint-")
assert(pane_label({pane_id=11, title="zsh"}) == "Check split focus")
digest.topics = {}
assert(pane_label({pane_id=11, title="zsh"}) == "blue")
pick("claude", "1 chat ", "Green", "[fresh]✓1")
-- The same Codex hook writes the live record and the pane state. The
-- background digest can lag a whole prompt, permission and completion.
local reg = digest.rows["11"]
local function edge(state, at, sid)
	local f = assert(io.open(pane_state_dir .. "/11", "w"))
	f:write(state .. "\t" .. at .. "\t\t" .. (sid or reg.sid) .. "\n")
	f:close()
end
assert(digest.workspace_chat(11, "") == "waiting", "startup is not a completed turn")
digest.rows["11"] = nil
assert(pane_status({pane_id=11}, false) == "waiting", "startup before registration")
digest.rows["11"] = reg
reg.seen = now - 3
edge("working", now)
pick("managed", "1 chat ", "Codex · blue", "[working]◐1")
reg.status = "busy"
edge("asking", now)
assert(digest.workspace_chat(11, "") == "asking")
reg.status = "waiting"
edge("working", now)
assert(digest.workspace_chat(11, "") == "working")
reg.status = "busy"
edge("errored", now)
assert(digest.workspace_chat(11, "") == "errored")
edge("done", now)
assert(digest.workspace_chat(11, "") == "fresh")
assert(pane_status({pane_id=11}, true) == "fresh")
reg.seen = now
assert(digest.workspace_chat(11, "") == "fresh", "same-second stop")
edge("ended", now)
assert(digest.workspace_chat(11, "") == nil)
reg.status, reg.seen = "idle", now - CACHE_TTL - 2
edge("done", reg.seen)
assert(digest.workspace_chat(11, "") == "stale")
edge("done", now - FRESH_SECONDS)
assert(digest.workspace_chat(11, "") == "waiting")
reg.status = "busy"
reg.seen = now - 3
edge("done", now - 4)
assert(digest.workspace_chat(11, "") == "working")
edge("done", now, "another-session")
assert(digest.workspace_chat(11, "") == "working")
edge("working", now - 4)
-- An unregistered CLI cannot steal the preview on each digest refresh.
windows = {}
add("pair", {[21]="Analysis", [11]="zsh"})
pick("pair", "2 chats", "Codex · blue", "[working]◐1")
windows = {}
add("untitled", {[21]="Analysis", [12]="✳ Claude Code"})
pick("untitled", "2 chats", "new", "[fresh]✓1")
-- Same provider reported by process, registry and hook, with an unrelated stale shell.
windows = {}
add("mixed", {[11]="zsh", [12]="✳ Green", [21]="Analysis", [22]="bash", [26]="zsh"})
digest.rows["11"].status = "waiting"
pick("mixed", "4 chats", "Codex · blue", "[asking]⚠1")
digest.rows["11"].status = "busy"
digest.picker["11"].kind = "exec"
assert(digest.workspace_chat(11, "") == "working")
local _, label = digest.workspace_chat(11, "")
assert(label == "Codex exec · blue")
windows = {}
add("detached", {[21]="Analysis"})
pick("detached", "1 chat ", "Codex · Analysis", "[unknown]?1")
windows = {}
add("home", {[21]="Analysis"})
add("home", {[26]="zsh"})
pick("home", "1 chat ", "Codex · Analysis", "[unknown]?1")
digest.epoch = os.time() - 60
assert(digest.workspace_chat(21, "Codex") == nil)
assert(digest.workspace_chat(11, "Codex") == nil)
engine.log_info("picker fixtures passed")
return {}
