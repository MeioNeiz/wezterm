local wezterm = require("wezterm")
local act = wezterm.action
local config = wezterm.config_builder()

-- Opt in at GUI startup. Formatting two timestamps and packing every result on
-- every title event is expensive with spinners in several workspaces.
local RT = os.getenv("WEZTERM_TIMING") == "1" and { on = wezterm.on }
if RT then
	function RT.clock()
		return tonumber(wezterm.time.now():format("%s%.6f"))
	end
	function RT.log(what, since)
		wezterm.log_info(string.format("RT %s %.0fms", what, (RT.clock() - since) * 1000))
	end
	RT.t0 = RT.clock()
	wezterm.on = function(name, fn)
		if type(fn) ~= "function" then
			return RT.on(name, fn)
		end
		return RT.on(name, function(...)
			local tick = name == "update-right-status"
			if tick then
				RT.acc, RT.share, RT.share_n, RT.hit = {}, 0, 0, 0
			end
			local start = RT.clock()
			local r = table.pack(fn(...))
			local now = RT.clock()
			RT.tot = RT.tot or {}
			local t = RT.tot[name] or { 0, 0 }
			t[1], t[2] = t[1] + now - start, t[2] + 1
			RT.tot[name] = t
			RT.dumped = RT.dumped or now
			if now - RT.dumped >= 10 then
				local parts = {}
				for k, v in pairs(RT.tot) do
					table.insert(parts, string.format("%s %.0fms/%d", k, v[1] * 1000, v[2]))
				end
				wezterm.log_info("RT 10s " .. table.concat(parts, ", "))
				RT.tot, RT.dumped = {}, now
			end
			if now - start > 0.05 then
				RT.log("event " .. name, start)
				if tick then
					local parts = { string.format("share %.0fms/%d hit %d", RT.share * 1000,
						RT.share_n, RT.hit) }
					for k, a in pairs(RT.acc) do
						table.insert(parts, string.format("%s %.0fms/%d", k, a[1] * 1000, a[2]))
					end
					wezterm.log_info("RT parts " .. table.concat(parts, ", "))
				end
			end
			return table.unpack(r, 1, r.n)
		end)
	end
end

-- config_builder() raises on unknown field and a raise discards the whole config. Field
-- names vary by version, so optional ones go through here.
-- Check: `wezterm --config-file wezterm.lua ls-fonts 2>&1 | grep ERROR`
local function try_set(key, value)
	if not pcall(function()
		config[key] = value
	end) then
		wezterm.log_warn("wezterm.lua: skipping unknown config field " .. key)
	end
end

local is_windows = wezterm.target_triple:find("windows") ~= nil
local is_macos = wezterm.target_triple:find("darwin") ~= nil
-- Every shell-out here (the cc-* scripts, /bin/sh, the login shell) is POSIX. On Windows
-- they run in WSL, below. False would leave the fleet out and run the rest of the config
local POSIX = true
-- the board needs a login shell for PATH; Linux has no /bin/zsh to count on. WSL's is zsh
-- (claude-config/wsl/zshrc)
local LOGIN_SHELL = (is_macos or is_windows) and "/bin/zsh" or os.getenv("SHELL") or "/bin/sh"

-- Windows: the fleet lives in WSL (~/.claude, the scripts, the hooks), one home as on the
-- Mac, and only the GUI is Windows. So every path in this config is a Linux one: files are
-- read through the distro's share, and a command whose program is a Linux path runs through
-- wsl.exe (no console window, ~170ms a call). Windows paths pass through untouched
local windows_snap
if is_windows then
	local SHARE = "//wsl.localhost/Ubuntu"
	wezterm.home_dir = "/home/jmu"
	local function on_share(path)
		if type(path) == "string" and path:match("^/[^/]") then
			return SHARE .. path
		end
		return path
	end
	local function off_share(paths)
		for i, path in ipairs(paths) do
			if path:sub(1, #SHARE) == SHARE then
				paths[i] = path:sub(#SHARE + 1)
			end
		end
		return paths
	end
	local function via_wsl(argv)
		if not (type(argv[1]) == "string" and argv[1]:match("^/[^/]")) then
			return argv
		end
		local out = { "wsl.exe", "-d", "Ubuntu", "--cd", "~", "--exec" }
		for _, arg in ipairs(argv) do
			table.insert(out, arg)
		end
		return out
	end
	local open, glob, read_dir = io.open, wezterm.glob, wezterm.read_dir
	local run, background = wezterm.run_child_process, wezterm.background_child_process

	-- Every share read blocks the GUI thread, and the status tick and format-tab-title make
	-- dozens a second: ~0.4s a tick idle, and 49s once WSL was loaded (18 sessions, 1 GB
	-- free), which hung the GUI until it died (30 Nov). So share reads get a wall-clock
	-- budget per second; past it, and for a while after any one slow read, a path read
	-- before is served from its last copy. A path never read still reads for real.
	-- At 200ms a second typing and scrolling stuttered: ~4ms a file even idle, 370ms for one
	-- listing with 11 busy sessions (1 Dec). Stale tab dots are the cheaper failure
	local SHARE_BUDGET, SHARE_SLOW, SHARE_BACKOFF = 0.05, 0.25, 30
	local share_cache, share_second, share_spent, share_calm_at = {}, 0, 0, 0
	local share_logged_at, share_entries = 0, 0
	local function clock()
		return tonumber(wezterm.time.now():format("%s%.3f"))
	end
	local function share_throttled()
		local now = os.time()
		if now ~= share_second then
			share_second, share_spent = now, 0
		end
		return share_spent >= SHARE_BUDGET or now < share_calm_at
	end
	local function share_charge(start, what)
		local took = clock() - start
		share_spent = share_spent + took
		if RT then RT.share, RT.share_n = (RT.share or 0) + took, (RT.share_n or 0) + 1 end
		if took >= SHARE_SLOW then
			share_calm_at = os.time() + SHARE_BACKOFF
		end
		if (took >= SHARE_SLOW or share_spent >= SHARE_BUDGET) and os.time() - share_logged_at >= 60 then
			share_logged_at = os.time()
			wezterm.log_warn(string.format("wsl share slow: %s %.0fms, %.0fms this second; serving cached reads",
				what, took * 1000, share_spent * 1000))
		end
	end
	---In-memory stand-in for a read handle: what the callers here use of one
	local function cached_file(text)
		local pos = 1
		local file = {}
		function file:read(fmt)
			if fmt == 0 then
				return pos <= #text and "" or nil
			end
			if pos > #text then
				return (fmt == "*a" or fmt == "a") and "" or nil
			end
			if fmt == "*a" or fmt == "a" then
				local rest = text:sub(pos)
				pos = #text + 1
				return rest
			end
			local stop = text:find("\n", pos, true)
			local line = text:sub(pos, (stop or #text + 1) - 1)
			pos = stop and stop + 1 or #text + 1
			return line
		end
		function file:lines()
			return function()
				return self:read("*line")
			end
		end
		function file:close()
			return true
		end
		return file
	end

	-- The hot state (hook records, session map, context, digest, notes) comes from one file
	-- bin/cc-share-snap rewrites every 0.5s: one share read a second, not one per pane per
	-- file. Even within budget those reads stalled scrolling (50ms bursts, 9 Dec). Trusted
	-- while its counter moves; a dead writer goes back to the reads below, as does a path
	-- this GUI wrote or removed until a snapshot taken after that has arrived
	local snap = {
		root = "/home/jmu/.claude/",
		dirs = { ["wezterm-state"] = true, ["wezterm-sessions"] = true,
			["cache/context"] = true },
		files = { ["cache/fleet-digest"] = true, ["fleet/notes.tsv"] = true,
			["fleet/succession"] = true },
		writer = "/home/jmu/.claude/bin/cc-share-snap",
		read_at = 0, mark = nil, moved_at = 0, spawned_at = 0, own = {}, texts = nil,
	}
	snap.path = on_share(snap.root .. "cache/share-snap")
	windows_snap = snap
	function snap.rel(path)
		if path:sub(1, #snap.root) ~= snap.root then
			return nil
		end
		local own = snap.own[path]
		if own and os.time() - own < 4 then
			return nil
		end
		snap.own[path] = nil
		local rel = path:sub(#snap.root + 1)
		local dir = rel:match("^(.+)/[^/]+$")
		if snap.files[rel] or (dir and snap.dirs[dir]) then
			return rel
		end
		if rel == "session-colours" or rel == "session-colours-auto"
			or rel == "cache/rate-limits" or rel:match("^cache/rate%-limits%-[%w_]+$") then
			return rel, true -- requires a writer with @poll
		end
	end
	function snap.refresh()
		local now = os.time()
		if now == snap.read_at or share_throttled() then
			return
		end
		snap.read_at = now
		local start = clock()
		local file = open(snap.path, "r")
		local text = file and file:read("a")
		if file then
			file:close()
		end
		share_charge(start, snap.path)
		local mark, tick, ticks = (text or ""):match("^#(%d+ (%d+)) (%d+)\n")
		-- a first sight proves nothing: a dead writer leaves its last snapshot behind
		if mark and mark ~= snap.mark and snap.mark ~= nil then
			local texts = {}
			for rel, body in text:gmatch("\1([^\2]*)\2([^\1]*)") do
				texts[rel] = body
			end
			snap.moved_at, snap.texts = now, texts
		end
		snap.mark = mark or snap.mark
		local live = now - snap.moved_at <= 2
		-- the writer exits after half an hour: its successor queues behind it
		local ending = live and ticks ~= nil and tonumber(ticks) - tonumber(tick) < 40
		if (not live or ending) and now - snap.spawned_at >= 30 then
			snap.spawned_at = now
			background(via_wsl({ snap.writer, ending and "--next" or nil }))
		end
	end
	-- Older writers can run for another half hour after a reload. Only a
	-- moving snapshot with @poll covers the queue, rate files and colours.
	function snap.current()
		snap.refresh()
		if os.time() - snap.moved_at <= 2 and snap.texts and snap.texts["@poll"] then
			return snap.texts
		end
	end
	---The file's text, false when it does not exist, nil when the snapshot cannot say
	function snap.lookup(path)
		local rel, extended = snap.rel(path)
		if not rel then
			return nil
		end
		snap.refresh()
		-- During share backoff, falling through for every previously snapped
		-- path would turn one slow read into dozens of uncached reads.
		if not snap.texts or (os.time() - snap.moved_at > 2 and not share_throttled()) then
			return nil
		end
		if extended and not snap.texts["@poll"] then
			return nil
		end
		return snap.texts[rel] or false
	end

	io.open = function(path, mode, ...)
		local real = on_share(path)
		if real == path then
			return open(path, mode, ...)
		end
		if mode ~= nil and mode ~= "r" then
			share_cache[path] = nil
			snap.own[path] = os.time()
			return open(real, mode, ...)
		end
		local snapped = snap.lookup(path)
		if snapped then
			return cached_file(snapped)
		elseif snapped == false then
			return nil, path .. ": No such file or directory"
		end
		local hit = share_cache[path]
		if hit ~= nil and share_throttled() then
			if RT then RT.hit = (RT.hit or 0) + 1 end
			return hit and cached_file(hit) or nil
		end
		local start = clock()
		local file, err = open(real, "r")
		local text = file and file:read("a")
		if file then
			file:close()
		end
		share_charge(start, path)
		if file and text == nil then
			-- a directory or unreadable: callers probe for that, so hand them the real handle
			return open(real, "r")
		end
		share_entries = share_entries + 1
		if share_entries > 2000 then
			share_cache, share_entries = {}, 0
		end
		share_cache[path] = text or false
		if text then
			return cached_file(text)
		end
		return nil, err
	end
	-- a stale copy of a claimed action file would run its actions again
	local remove, rename = os.remove, os.rename
	os.remove = function(path)
		share_cache[path] = nil
		snap.own[path] = os.time()
		return remove(on_share(path))
	end
	os.rename = function(from, to)
		share_cache[from], share_cache[to] = nil, nil
		snap.own[from], snap.own[to] = os.time(), os.time()
		return rename(on_share(from), on_share(to))
	end
	local function cached_listing(key, list)
		local hit = share_cache[key]
		if hit ~= nil and share_throttled() then
			return table.move(hit, 1, #hit, 1, {})
		end
		local start = clock()
		local ok, got = pcall(list)
		share_charge(start, key)
		if not ok then
			error(got)
		end
		share_cache[key] = table.move(got, 1, #got, 1, {})
		return got
	end
	wezterm.glob = function(pattern, ...)
		local extra = table.pack(...)
		return cached_listing("glob\0" .. tostring(pattern), function()
			return off_share(glob(on_share(pattern), table.unpack(extra, 1, extra.n)))
		end)
	end
	wezterm.read_dir = function(path)
		return cached_listing("dir\0" .. tostring(path), function()
			return off_share(read_dir(on_share(path)))
		end)
	end
	wezterm.run_child_process = function(argv)
		return run(via_wsl(argv))
	end
	wezterm.background_child_process = function(argv)
		return background(via_wsl(argv))
	end
end

local wz_script = wezterm.home_dir .. "/.claude/bin/wz"
---A message you will see. toast_notification shows nothing on macOS (wezterm is not
---registered with Notification Centre, CLAUDE.md), so it goes through `wz notify`, which
---knows the route that does. Quiet unless `loud`: most of these answer a key you pressed.
local function notify(window, title, body, loud)
	if not POSIX then
		window:toast_notification(title, body or "", nil, 4000)
		return
	end
	-- wz calls jq and wezterm by name; the GUI's PATH has neither
	wezterm.background_child_process({
		"/bin/sh", "-c",
		'PATH="$HOME/.claude/bin:$HOME/.local/bin:/opt/homebrew/bin:$PATH" exec "$0" notify '
			.. (loud and "" or "--quiet ") .. '-- "$1" "$2"',
		wz_script, title, body or "",
	})
end

-- ============================================================
-- Appearance
-- ============================================================
-- CC Agents: the agent logos the tab bar draws (fonts/build.py). Windows reads the repo
-- through the share, the others through setup.sh's link
config.font_dirs = { is_windows and wezterm.config_dir .. "/fonts" or wezterm.home_dir .. "/.claude/fonts" }
config.font = wezterm.font_with_fallback({
	{ family = "JetBrains Mono", weight = "Regular" },
	"CC Agents",
})
-- Points are pixels at macOS's 72 dpi but 96 dpi on Windows: the same 14 drew a third
-- larger on the PC's 1080p monitors. Scaled so both get the Mac's pixel size
local FONT_SCALE = is_windows and 72 / 96 or 1
config.font_size = 14.0 * FONT_SCALE
config.line_height = 1.0
config.harfbuzz_features = { "calt=1", "liga=1", "clig=1" } -- programming ligatures

config.color_scheme = "Catppuccin Mocha"
-- Lighter than the 0.8 default: FAINT text in an unfocused pane stays at 3.5:1 on base.
-- Saturation left at the default so the cc-tint identity survives.
config.inactive_pane_hsb = { saturation = 0.9, brightness = 0.85 }
config.window_background_opacity = 1.0
config.window_padding = { left = 4, right = 4, top = 2, bottom = 0 }
config.adjust_window_size_when_changing_font_size = false
config.audible_bell = "Disabled"
config.scrollback_lines = 50000
-- OpenGL (the default) goes through glium, which panics on a drawable over
-- GL_MAX_VIEWPORT_DIMS; inside macOS draw_rect that cannot unwind and aborts the GUI with
-- every pane in it (2026-09-28, wezterm#2760). WebGpu is Metal here and never calls glium.
-- Windows: WebGpu presents FIFO with 2 frames queued (~32ms of input lag, no setting for it)
config.front_end = is_windows and "OpenGL" or "WebGpu"
-- the PC's monitor is 143Hz and wezterm draws at most 60 frames a second by default: every
-- scroll judders
if is_windows then
	config.max_fps = 144
end

-- Tab bar. fancy_tab_bar.rs caps every tab at `pixel_width / num_tabs - 1.5 cells`,
-- unconditionally. Cap is in PIXELS, so more characters means a narrower frame font
-- (FRAME_FONT_SIZE). Retro bar: no per-tab cap but draws in the 14pt terminal font, so
-- fewer cells overall. Flip to false and label_width switches models, see FANCY.
config.use_fancy_tab_bar = true
-- no macOS title bar; RESIZE keeps window draggable/resizable
config.window_decorations = "INTEGRATED_BUTTONS|RESIZE"
config.tab_bar_at_bottom = false
config.hide_tab_bar_if_only_one_tab = false
-- Deliberately loose: format-tab-title only sees this config value, not the room left.
-- Real sharing is in label_width; this must just never bind first.
config.tab_max_width = 320
-- Fancy bar draws in window_frame.font, NOT terminal cells; `frame` measures in it. Pinned
-- so an upgrade cannot move the advances below. Smaller = more chars per tab (per-tab cap
-- is pixels) but below 12 is unreadable here.
local FRAME_FONT_SIZE = 12.0 * FONT_SCALE
config.window_frame = {
	font = wezterm.font_with_fallback({ { family = "Roboto", weight = "Bold" }, "CC Agents" }),
	font_size = FRAME_FONT_SIZE,
	-- no native title bar, so this IS the window top; crust matches the tab bar bg
	active_titlebar_bg = "#11111b",
	inactive_titlebar_bg = "#11111b",
}
-- retro bar draws in terminal font: a cell is a cell
local FANCY = config.use_fancy_tab_bar == true

-- Tab bar widths in the unit it draws in: Roboto Bold font units (1/2048 em) on the fancy
-- bar, terminal cells on the retro one. Exact, so a label can fill its tab to the letter;
-- checked against a screenshot to 2px (docs/cc-board.md).
local frame = {}
do
	-- hmtx advances of wezterm's bundled Roboto-Bold.ttf, ASCII 32..126
	local ROBOTO = {
		510, 557, 657, 1220, 1175, 1512, 1344, 331, 719, 722, 928, 1118, 500, 794, 595, 765,
		1175, 1175, 1175, 1175, 1175, 1175, 1175, 1175, 1175, 1175, 578, 537, 1042, 1172,
		1058, 1019, 1833, 1378, 1307, 1340, 1331, 1152, 1122, 1395, 1447, 597, 1144, 1300,
		1109, 1794, 1446, 1414, 1321, 1414, 1307, 1259, 1267, 1348, 1339, 1791, 1301, 1266,
		1241, 569, 864, 569, 895, 914, 677, 1098, 1153, 1068, 1154, 1107, 734, 1169, 1146,
		543, 532, 1094, 543, 1773, 1147, 1158, 1153, 1157, 747, 1053, 692, 1146, 1035, 1505,
		1042, 1028, 1042, 676, 518, 676, 1328,
	}
	-- ●◆✓│ and friends are not in Roboto and fall back to JetBrains Mono's 0.6 em
	local OTHER = 1229
	-- CC Agents' logos, Supplementary PUA-B. ADVANCE in fonts/build.py is 1856, but hinting
	-- moves each by up to a pixel (Fable 13px, Astra 10.8 at a 13px em on Windows): price
	-- the widest, so a label clips a pixel early rather than overflow its tab
	local LOGO = 2048
	local ELLIPSIS = FANCY and 1515 or 1

	local function advance(code)
		if not FANCY then
			return 1
		end
		-- the status heartbeat swaps a space for NBSP: same width, or every label reflows
		if code == 0xA0 then
			code = 32
		end
		return ROBOTO[code - 31] or (code == 0x2026 and ELLIPSIS) or (code >= 0x100000 and LOGO)
			or OTHER
	end

	-- wezterm's cell for a proportional font is its widest ASCII advance, "@"
	frame.cell = FANCY and 1833 or 1
	-- a typical lowercase letter: for thresholds counted in letters
	frame.char = FANCY and 1100 or 1

	function frame.width(text)
		if not utf8.len(text) then
			return #text * (FANCY and OTHER or 1)
		end
		local units = 0
		for _, code in utf8.codes(text) do
			units = units + advance(code)
		end
		return units
	end

	---Longest prefix of text that fits budget with "…", on a word boundary if that costs
	---under a tenth: at a dozen letters a tab, letters beat tidy cuts
	function frame.fit(text, budget)
		if frame.width(text) <= budget then
			return text
		end
		if not utf8.len(text) then
			return "…"
		end
		local used, cut, last_space = ELLIPSIS, 0, nil
		for at, code in utf8.codes(text) do
			used = used + advance(code)
			if used > budget then
				break
			end
			if code == 32 then
				last_space = { at = at, used = used }
			end
			cut = at + #utf8.char(code) - 1
		end
		if last_space and last_space.used > budget * 0.9 then
			cut = last_space.at - 1
		end
		return text:sub(1, cut) .. "…"
	end

	-- status dot, and the divider between panes: both fall back to the same 0.6 em
	frame.glyph = frame.width("●")
	frame.space = frame.width(" ")

	---Bar pixels in frame units
	function frame.units(pixels, dpi)
		return FANCY and pixels * 2048 * 72 / (FRAME_FONT_SIZE * dpi) or pixels
	end
end
-- try_set: field name differs across versions and a wrong one discards the whole config
try_set("show_close_tab_button_in_tabs", false)

-- tab, divider and picker colours: frame_colours, after the identity palette
-- also the tab bar's pane-state re-read rate, see update-right-status. Slower on Windows:
-- each tick's reads cross the WSL share on the GUI thread
config.status_update_interval = is_windows and 2000 or 1000

-- Invisible mark on a title pinned by the save layer (vs typed via LEADER+,), so live
-- pane topics can win over a stale pin.
local AUTO_TITLE_MARK = "\u{2063}"

-- "dtmf \": text before first backslash is a typed name, the live pane row fills the
-- rest. No backslash = typed title shown as is.
local TAB_GROUP_SEP = "\\"

-- Windows: panes open in WSL. PowerShell 7 if installed, else the Windows PowerShell every
-- install has, for the local domain: CTRL+ALT+P or the launcher. WSL:Ubuntu (ConPTY) stays
-- as the fallback when sshd is not up at startup
local WSL_DOMAIN = "WSL-SSH"
if is_windows then
	-- a reload in a GUI started without WSL-SSH (domains register at start only). No mux
	-- yet means this is the start, which registers it
	local ok, domains = pcall(wezterm.mux.all_domains)
	if ok then
		local live = false
		for _, domain in ipairs(domains) do
			live = live or domain:name() == WSL_DOMAIN
		end
		if not live then
			WSL_DOMAIN = "WSL:Ubuntu"
		end
	end
	-- the MSI install, or the Store one's alias
	local aliases = (os.getenv("LOCALAPPDATA") or ""):gsub("\\", "/") .. "/Microsoft/WindowsApps"
	local pwsh = #wezterm.glob("C:/Program Files/PowerShell/*/pwsh.exe") > 0
		or #wezterm.glob(aliases .. "/pwsh.exe") > 0
	local shell = { pwsh and "pwsh.exe" or "powershell.exe", "-NoLogo" }
	config.default_prog = shell
	config.default_domain = WSL_DOMAIN
	-- WSL takes from Windows only the variables WSLENV names, and wezterm appends its TERM
	-- ones. WEZTERM_PANE is how the cc-* scripts find their pane (cc-spawn --replace, the
	-- move to the other account at a usage cap)
	config.set_environment_variables = { WSLENV = "WEZTERM_PANE" }
	config.launch_menu = {
		{ label = "PowerShell", args = shell, domain = { DomainName = "local" } },
		{
			label = "Codex (Ubuntu)",
			args = { "/usr/bin/zsh", "-lic", "exec cc-codex run" },
			domain = { DomainName = WSL_DOMAIN },
		},
		{
			label = "Codex Fleet (Ubuntu)",
			args = { "/usr/bin/zsh", "-lic", "exec cc-codex ui --pick-name" },
			domain = { DomainName = WSL_DOMAIN },
		},
	}
	-- 0 also overrides the blinking style TUIs like Claude Code request
	config.cursor_blink_rate = 0
	-- WSL over wezterm's own ssh client: no ConPTY, which mangles scrollback and is ~8x
	-- slower on output (wezterm#740). No mux server, so pane ids stay the GUI's, which every
	-- hook and cc-* script keys on. sshd in WSL on 2222; the key is from 127.0.0.1 only.
	-- sshd refuses passed-in variables: WEZTERM_PANE comes from WEZTERM_REMOTE_PANE, in
	-- ~/.zshenv and, for a command wezterm cli spawns, in wsl/wezterm. Domains register at
	-- GUI start only, not on a reload
	config.ssh_domains = {
		{
			name = "WSL-SSH",
			remote_address = "127.0.0.1:2222",
			username = "jmu",
			multiplexing = "None",
			assume_shell = "Posix",
			ssh_option = {
				identityfile = (os.getenv("USERPROFILE") or ""):gsub("\\", "/") .. "/.ssh/id_ed25519",
			},
		},
	}
end

-- ============================================================
-- Session persistence: resurrect.wezterm, every workspace plus each pane's Claude session.
-- Not the plugin's periodic_save: it only snapshots the active workspace.
-- ============================================================
if RT then RT.log("before plugin", RT.t0) end
local resurrect = wezterm.plugin.require("https://github.com/MLFlexer/resurrect.wezterm")
if RT then RT.log("after plugin", RT.t0) end
-- Saved panes name their domain, so states from before WSL-SSH would come back on ConPTY.
-- Mapped to whichever WSL domain gui-startup found ready (GLOBAL.restore_domain)
if is_windows then
	local load_state = resurrect.state_manager.load_state
	local function remap(node, to)
		if type(node) ~= "table" then
			return
		end
		if node.domain == "WSL:Ubuntu" or node.domain == "WSL-SSH" then
			node.domain = to
		end
		for _, child in pairs(node) do
			remap(child, to)
		end
	end
	resurrect.state_manager.load_state = function(...)
		local state = load_state(...)
		remap(state, wezterm.GLOBAL.restore_domain or WSL_DOMAIN)
		return state
	end
end
-- The plugin rewrote a save in place: a GUI killed mid-save (12 Dec) left four workspaces
-- at 0 bytes and none of them restored. Now the save goes to .tmp, the last good one stays
-- as .bak (no fsync from Lua: after a power cut only that one is surely on disk) and a load
-- takes the first of the three that parses. Windows' rename refuses an existing target
do
	local file_io = require("resurrect.file_io")
	local write_file, load_json = file_io.write_file, file_io.load_json
	local function size(path)
		local file = io.open(path, "r")
		if not file then
			return 0
		end
		local n = file:seek("end")
		file:close()
		return n or 0
	end
	file_io.write_file = function(path, text)
		local tmp = path .. ".tmp"
		local ok, err = write_file(tmp, text)
		if not ok or size(tmp) == 0 then
			os.remove(tmp)
			return false, err or ("empty write: " .. tmp)
		end
		if size(path) > 0 then
			os.remove(path .. ".bak")
			local moved, why = os.rename(path, path .. ".bak")
			if not moved then
				return false, why
			end
		else
			os.remove(path)
		end
		local moved, why = os.rename(tmp, path)
		return moved ~= nil, why
	end
	file_io.load_json = function(path)
		local why = "no save"
		for _, candidate in ipairs({ path, path .. ".tmp", path .. ".bak" }) do
			if size(candidate) > 0 then
				local ok, state = pcall(load_json, candidate)
				if ok and type(state) == "table" then
					return state
				end
				why = tostring(state)
			end
		end
		error("no usable save of " .. path .. ": " .. why)
	end
end

-- A pane a few columns wide hangs wezterm-gui for good: Tab::resize spins in
-- mux::tab::adjust_x_size once both sides of a split are at 1 column and still must shrink.
-- Showing its workspace resizes it; restoring one asks for a 1% split ("No space for
-- split!"), so a saved sliver hung every start. Every load drops them, whatever loads it
do
	local MIN_COLS, MIN_ROWS = 10, 3

	local function too_small(node)
		return (node.width or MIN_COLS) < MIN_COLS or (node.height or MIN_ROWS) < MIN_ROWS
	end

	-- children first, so a sliver whose only child was a sliver is a leaf by then. One with
	-- two real children stays: its space has nowhere sane to go
	local function prune(node, parent, where)
		if node.right then
			prune(node.right, node, "right")
		end
		if node.bottom then
			prune(node.bottom, node, "bottom")
		end
		if not parent or not too_small(node) or (node.right and node.bottom) then
			return
		end
		wezterm.log_warn(string.format("resurrect: dropped a %dx%d pane in %s",
			node.width or 0, node.height or 0, node.cwd or "?"))
		local child = node.right or node.bottom
		if child then
			child.is_active = child.is_active or node.is_active
		else
			-- restore_tab activates the active pane unchecked: it has to land somewhere
			parent.is_active = parent.is_active or node.is_active
		end
		parent[where] = child
	end

	local function prune_tabs(tabs)
		for _, tab in ipairs(tabs or {}) do
			if tab.pane_tree then
				prune(tab.pane_tree)
			end
		end
	end

	local load_state = resurrect.state_manager.load_state
	resurrect.state_manager.load_state = function(name, kind)
		local state = load_state(name, kind)
		if kind == "workspace" then
			for _, win in ipairs(state.window_states or {}) do
				prune_tabs(win.tabs)
			end
		elseif kind == "window" then
			prune_tabs(state.tabs)
		elseif kind == "tab" and state.pane_tree then
			prune(state.pane_tree)
		end
		return state
	end
end

local session_map_dir = wezterm.home_dir .. "/.claude/wezterm-sessions"
-- cc-tint's paint record; only here to be wiped with the other pane-keyed state
local painted_dir = wezterm.home_dir .. "/.claude/cache/cc-tint-painted"
-- written by hooks/wezterm-pane-state.sh
local pane_state_dir = wezterm.home_dir .. "/.claude/wezterm-state"
local brief_script = wezterm.home_dir .. "/.claude/hooks/claude-session-brief.py"
local context_dir = wezterm.home_dir .. "/.claude/cache/context"
-- the prompt cache's life: past it a stopped pane has gone cold, and picking it up pays
-- for its whole context again. The fallback only: the statusLine's own expiry wins (see
-- cache_expiry_of), since ttl drops to 5m in overage. Must match cc-board and cc-fleet
local CACHE_TTL = 3600

-- ============================================================
-- Registry half of pane state, via `cc-roster --digest` (hooks are the other half; see
-- pane_status and CLAUDE.md). jq over the registry is too slow for a 1s tick, so a
-- background process writes one file and this reads it.
local digest_path = wezterm.home_dir .. "/.claude/cache/fleet-digest"
local digest_writer = wezterm.home_dir .. "/.claude/bin/cc-roster"
local DIGEST_MAX_AGE = 5
local digest = { read_at = 0, epoch = 0, claimed_at = 0, rows = {} }

---Rows keyed by pane id, reparsed at most once a second
local function digest_rows()
	local now = os.time()
	if now == digest.read_at then
		return digest.rows
	end
	digest.read_at = now
	digest.picker, digest.inactive, digest.topics = {}, {}, {}
	local file = io.open(digest_path, "r")
	if not file then
		digest.rows = {}
		return digest.rows
	end
	local rows = {}
	for line in file:lines() do
		local stamp = line:match("^#(%d+)$")
		if stamp then
			digest.epoch = tonumber(stamp)
		elseif line:sub(1, 7) == "#topic\t" then
			local sid, topic = line:match("^#topic\t([^\t]+)\t([^\t]+)$")
			if sid then digest.topics[sid] = topic end
		elseif line:sub(1, 1) == "#" then
			-- Foreground CLI hints are deliberately outside the session registry.
			local id, kind, name, dir, pid, birth =
				line:match("^#picker\t(%d+)\t(%a+)\t([^\t]*)\t([^\t]*)\t(%d+)\t(%d+)$")
			if id then
				digest.picker[id] = { kind = kind, name = name, dir = dir,
					hue = string.format("%08x", (tonumber(pid) + tonumber(birth)) % 0x100000000) }
			else
				local gone, sid = line:match("^#inactive\t(%d+)\t(.+)$")
				if gone then
					digest.inactive[gone] = sid
				end
			end
		else
			local pane, sid, status, detail, seen, extra =
				line:match("^(%d+)\t([^\t]*)\t([^\t]*)\t([^\t]*)\t(%d+)(.*)$")
			local name, cwd = (extra or ""):match("^\tcodex\t([^\t]+)\t(.+)$")
			-- a pane showing a T3 thread, which T3 alone writes to: never a Claude to resume
			local _, t3_cwd, thread = (extra or ""):match("^\tt3\t([^\t]*)\t([^\t]*)\t([%w:_%-]+)$")
			if is_windows and not name then
				cwd = (extra or ""):match("^\tclaude\t(/[^\t]*)$")
				if cwd and cwd:find("\\", 1, true) then
					-- cc-roster uses jq @tsv, including for literal backslashes.
					cwd = cwd:gsub("\\(.)", { t = "\t", r = "\r", n = "\n", ["\\"] = "\\" })
				end
			end
			if pane then
				-- registry is ms, everything else here is s
				rows[pane] = {
					sid = sid,
					status = status,
					detail = detail,
					seen = math.floor(tonumber(seen) / 1000),
					codex = name,
					cwd = cwd or (t3_cwd ~= "" and t3_cwd or nil),
					t3 = thread,
				}
			end
		end
	end
	file:close()
	digest.rows = rows
	return rows
end

---Every window calls this, so duplicate writes in one second are possible; accepted, the
---write is atomic and cheaper than electing an owner window.
local function digest_refresh()
	digest_rows()
	if not POSIX then
		return
	end
	local now = os.time()
	-- the claim is its own field: digest_rows rewrites epoch from the file every second, so a
	-- broken cc-roster would otherwise be respawned every second rather than per max age
	if now - math.max(digest.epoch, digest.claimed_at) < DIGEST_MAX_AGE then
		return
	end
	digest.claimed_at = now
	wezterm.background_child_process({ digest_writer, "--digest" })
end

local function is_claude(argv)
	return argv ~= nil and argv[1] ~= nil and argv[1]:match("claude$") ~= nil
end

-- tab bar, attention counts and pickers read the same panes in the same tick
local function memo_per_second(read)
	local at, hits = 0, {}
	return function(key)
		local now = os.time()
		if now ~= at then
			at, hits = now, {}
		end
		local hit = hits[key]
		if hit == nil then
			hit = read(key)
			if hit == nil then
				hit = false
			end
			hits[key] = hit
		end
		return hit or nil
	end
end

local read_session_id = memo_per_second(function(pane_id)
	local reg = digest_rows()[tostring(pane_id)]
	if reg and reg.t3 then
		return reg.sid:match("^%x[%x%-]+$")
	end
	local file = io.open(session_map_dir .. "/" .. pane_id, "r")
	if not file then
		return nil
	end
	local id = file:read("*line")
	file:close()
	if id and id:match("^[%x%-]+$") then
		return id
	end
end)

-- The saved tree drops pane ids but keeps each pane's left and top, unique in a tab, so
-- that is the key. cwd + start_time was, until two claudes resumed in one cwd in the same
-- second (Enter pressed on several after a crash) and both panes saved one session id
---Per mux tab id: Claude session id and title per position of every live Claude pane
local function live_claude_panes(windows)
	local live, processes = {}, {}
	for _, mux_win in ipairs(windows) do
		for _, mux_tab in ipairs(mux_win:tabs()) do
			local found = {}
			live[mux_tab:tab_id()] = found
			for _, p in ipairs(mux_tab:panes_with_info()) do
				local pid = p.pane:pane_id()
				local reg = digest_rows()[tostring(pid)]
				if not (reg and (reg.codex or reg.t3)) then
					local ok, info = pcall(p.pane.get_foreground_process_info, p.pane)
					if ok and info and (is_claude(info.argv) or (is_windows and reg)) then
						local id = read_session_id(pid)
						if id then
							processes[pid] = info
							found[p.left .. "," .. p.top] = {
								session_id = id,
								title = p.pane:get_title(),
								start_time = tostring(info.start_time),
							}
						end
					end
				end
			end
		end
	end
	return live, processes
end

-- a resumed pane's --resume id may be superseded; drop old flags before adding current
-- (cc-spawn's --session-id and --fork-session with them: either beside --resume forks).
-- Everything from `--` goes too: cc-spawn puts the prompt there, and kept it would be
-- replayed as the next turn on a resume, or shadow the fresh brief on a cold restore
local function strip_resume_flags(argv)
	local out, skip = {}, false
	for _, arg in ipairs(argv) do
		if arg == "--" then
			break
		elseif skip then
			skip = false
		elseif arg == "--resume" or arg == "-r" or arg == "--session-id" then
			skip = true
		elseif arg ~= "--continue" and arg ~= "-c" and arg ~= "--fork-session" then
			table.insert(out, arg)
		end
	end
	return out
end

---Rewrite Claude panes in a saved tree to resume their conversation
---@return string|nil title of the first Claude pane found, for the tab bar
local function tag_claude_panes(node, live)
	if node == nil then
		return nil
	end
	local title = nil
	local proc = node.process
	-- live holds Claude panes only; on Windows proc is the pane's wsl.exe, so the argv is new
	local found = proc and live[tostring(node.left) .. "," .. tostring(node.top)]
	-- the tree and the lookup are two reads of the tab: a pane that moved between them is a
	-- different process at that spot
	if found and found.start_time == tostring(proc.start_time) then
		local argv = is_claude(proc.argv) and strip_resume_flags(proc.argv) or { "claude" }
		table.insert(argv, 2, "--resume")
		table.insert(argv, 3, found.session_id)
		proc.argv = argv
		node.claude_session = found.session_id
		title = found.title
	end
	-- walk both subtrees, no short-circuit
	local right = tag_claude_panes(node.right, live)
	local bottom = tag_claude_panes(node.bottom, live)
	return title or right or bottom
end

-- Closing a workspace's last window is not deleting it (wzcli guards the CLI side the same
-- way): a save that finds a manifest name gone files it here, newest first, and LEADER+w
-- lists it and reopens its last save. `wz rmws` and a rename take the name out (forget)
local closed_ws = {
	path = resurrect.state_manager.save_state_dir .. "closed_workspaces",
	manifest = resurrect.state_manager.save_state_dir .. "live_workspaces",
	MAX = 20,
}

-- WSL cc-spawn moves a waiting shell out of this short-lived workspace.
-- It must never be saved, restored or offered in the picker.
function closed_ws.staging(name)
	local suffix = name and name:match("^__cc_spawn_(%w+)$")
	return suffix and #suffix == 10
end

function closed_ws.read_lines(path)
	local lines = {}
	local file = io.open(path, "r")
	if file then
		for line in file:lines() do
			line = line:match("^%s*(.-)%s*$")
			if line ~= "" then
				table.insert(lines, line)
			end
		end
		file:close()
	end
	return lines
end

function closed_ws.write_lines(path, lines)
	local tmp = path .. ".tmp"
	local file, err = io.open(tmp, "w")
	if file then
		local wrote = file:write(table.concat(lines, "\n"), "\n")
		if file:close() and wrote then
			local moved
			moved, err = os.rename(tmp, path)
			if moved then return end
			-- Windows refuses to replace an existing file.
			os.remove(path .. ".bak")
			if os.rename(path, path .. ".bak") then
				moved, err = os.rename(tmp, path)
				if moved then return end
			end
		end
	end
	wezterm.log_error("manifest write failed " .. path .. " " .. tostring(err))
end

-- Windows: WSL is a VM of its own. Its crash (9 Dec 13:30) killed every WSL pane while the
-- GUI stayed up, and the saves after it filed the emptied workspaces as closed and wrote
-- the one survivor over meiosim's team: the next start restored a single shell. A WSL boot
-- id unlike the one this GUI first saw means every pane lost since went with the crash, so
-- saves stop until wezterm restarts, whose gui-startup brings back the layout from before.
-- "//" skips the share cache, which could hand back the old id
function closed_ws.wsl_lost()
	if not is_windows then
		return false
	end
	if wezterm.GLOBAL.wsl_lost then
		return true
	end
	local file = io.open("//wsl.localhost/Ubuntu/proc/sys/kernel/random/boot_id", "r")
	local boot = file and file:read("*line")
	if file then
		file:close()
	end
	local known = wezterm.GLOBAL.wsl_boot
	if not boot or boot == "" then
		-- down: skip this save; the boot after it trips the check below
		return known ~= nil
	end
	if known == nil then
		wezterm.GLOBAL.wsl_boot = boot
		return false
	end
	if boot == known then
		return false
	end
	wezterm.GLOBAL.wsl_lost = os.date("%H:%M")
	wezterm.log_error("resurrect: WSL restarted under the GUI: saves stop until wezterm restarts")
	pcall(notify, nil, "WSL restarted",
		"Workspace saves paused. Restart wezterm to bring back every pane from before", true)
	return true
end

function closed_ws.has_state(name)
	local path = resurrect.state_manager.save_state_dir .. "workspace/" .. name .. ".json"
	for _, suffix in ipairs({ "", ".tmp", ".bak" }) do
		local file = io.open(path .. suffix, "r")
		if file then
			file:close()
			return true
		end
	end
	return false
end

---@param gone string[] prepended, deduped, capped at MAX
function closed_ws.add(gone)
	local list, seen = {}, {}
	for _, list_part in ipairs({ gone, closed_ws.read_lines(closed_ws.path) }) do
		for _, name in ipairs(list_part) do
			if not seen[name] and #list < closed_ws.MAX then
				seen[name] = true
				table.insert(list, name)
			end
		end
	end
	closed_ws.write_lines(closed_ws.path, list)
end

---Off the manifest too, or the next save would file it as closed again
function closed_ws.forget(name)
	for _, path in ipairs({ closed_ws.path, closed_ws.manifest }) do
		local kept = {}
		for _, line in ipairs(closed_ws.read_lines(path)) do
			if line ~= name then
				table.insert(kept, line)
			end
		end
		closed_ws.write_lines(path, kept)
	end
end

---Closed and reopenable, newest first. The manifest counts too: a window closed since the
---last save is not filed yet
---@param live table name -> true
function closed_ws.list(live)
	local names, seen = {}, {}
	for _, path in ipairs({ closed_ws.path, closed_ws.manifest }) do
		for _, name in ipairs(closed_ws.read_lines(path)) do
			if not live[name] and not seen[name] and not closed_ws.staging(name) and closed_ws.has_state(name) then
				seen[name] = true
				table.insert(names, name)
			end
		end
	end
	return names
end

-- Native registry fallback. On Windows, cc-roster already has the folder.
-- A single sessions/*.json glob over WSL held a workspace save for 13s.
function digest.session_cwd(sid)
	local now = os.time()
	local age = now - (digest.cwd_at or 0)
	if age >= 30 or (age >= 5 and sid and not (digest.cwds or {})[sid]) then
		digest.cwd_at, digest.cwds = now, {}
		for _, path in ipairs(wezterm.glob(wezterm.home_dir .. "/.claude/sessions/*.json")) do
			local file = io.open(path, "r")
			if file then
				local text = file:read("*a") or ""
				file:close()
				local id = text:match('"sessionId"%s*:%s*"([%x%-]+)"')
				if id then
					digest.cwds[id] = text:match('"cwd"%s*:%s*"([^"]+)"')
				end
			end
		end
	end
	return sid and digest.cwds[sid]
end

---@return string|nil the folder of the Claude session in a pane
function digest.claude_cwd(pane)
	local id = pane:pane_id()
	local reg = digest_rows()[tostring(id)]
	if not reg then
		return nil
	end
	if reg.codex or reg.t3 then
		return reg.cwd
	end
	local sid = read_session_id(id)
	if is_windows then
		-- A reused pane or a legacy digest has no confirmed Claude folder.
		-- Fall back to the normal shell/workspace path until the next digest.
		if sid == reg.sid then
			return reg.cwd
		end
		return nil
	end
	return digest.session_cwd(sid)
end

---@return string|nil the pane's folder: its Claude session's, else its shell's (OSC 7)
function digest.pane_dir(pane)
	local dir = digest.claude_cwd(pane)
	if dir then
		return dir
	end
	local ok, url = pcall(function()
		return pane:get_current_working_dir()
	end)
	if ok and url then
		return url.file_path or (tostring(url):gsub("^file://[^/]*", ""))
	end
end

-- Folder a workspace's new tabs open in, "name<TAB>dir" a line; LEADER+h sets it to the
-- pane's. A workspace without one opens tabs where the pane is. Splits always do
digest.home_path = resurrect.state_manager.save_state_dir .. "workspace_homes"

function digest.homes()
	local homes = {}
	for _, line in ipairs(closed_ws.read_lines(digest.home_path)) do
		local name, dir = line:match("^([^\t]+)\t(.+)$")
		if name then
			homes[name] = dir
		end
	end
	return homes
end

---dir nil drops the workspace's home
function digest.set_home(name, dir)
	local homes = digest.homes()
	homes[name] = dir
	local lines = {}
	for n, d in pairs(homes) do
		table.insert(lines, n .. "\t" .. d)
	end
	table.sort(lines)
	closed_ws.write_lines(digest.home_path, lines)
end

-- A tab ("tab") opening in the workspace's home, else where the pane is; a split ("right",
-- "down") where the pane is. Windows: in WSL even from PowerShell, and a Claude pane's
-- folder given, as wezterm cannot find it
function digest.spawn_here(kind)
	return wezterm.action_callback(function(window, pane)
		local home = kind == "tab" and digest.homes()[window:active_workspace()]
		local spawn = { domain = "CurrentPaneDomain", cwd = home or nil }
		if is_windows then
			spawn = { domain = "DefaultDomain", cwd = home or digest.claude_cwd(pane) }
		end
		local action = kind == "tab" and act.SpawnCommandInNewTab(spawn)
			or kind == "right" and act.SplitHorizontal(spawn) or act.SplitVertical(spawn)
		window:perform_action(action, pane)
	end)
end

-- bin/cc-restore: the sessions each save saw, per GUI run (GLOBAL.run_id, one per process,
-- kept over reloads), so what a shutdown closed can be listed and resumed after it
closed_ws.restore_bin = wezterm.home_dir .. "/.claude/bin/cc-restore"

---@param args string[] after `--run <id>`
function closed_ws.roster(args)
	if not POSIX then
		return
	end
	wezterm.GLOBAL.run_id = wezterm.GLOBAL.run_id or tostring(os.time())
	local argv = { "/bin/sh", "-c",
		'PATH="$HOME/.claude/bin:$HOME/.local/bin:/opt/homebrew/bin:$PATH" exec "$0" "$@"',
		closed_ws.restore_bin, "--run", wezterm.GLOBAL.run_id }
	for _, arg in ipairs(args) do
		table.insert(argv, arg)
	end
	wezterm.background_child_process(argv)
end

local function save_all_workspaces()
	if wezterm.GLOBAL.secondary then
		return 0
	end
	if closed_ws.wsl_lost() then
		return 0
	end
	local windows = wezterm.mux.all_windows()
	local live, processes = live_claude_panes(windows)
	local by_workspace = {}
	for _, window in ipairs(windows) do
		local name = window:get_workspace()
		by_workspace[name] = by_workspace[name] or {}
		table.insert(by_workspace[name], window)
	end
	local homes = digest.homes()
	-- nodes whose pane holds a live Claude session (digest row), and "pane=workspace" for
	-- every pane, for cc-restore
	local claude_nodes, pane_ws = {}, {}
	-- tab_state -> its mux tab's entry in live, for tag_claude_panes
	local tab_live = {}
	-- resurrect saves the process of a pane in domain "local" only, and a WSL pane is in
	-- WSL:<distro>: without one tag_claude_panes has no Claude to resume. Nodes keep their
	-- left/top, which find the live pane. The cwd is the session's: --resume looks only in
	-- its project. On WSL-SSH there is no process to read at all, so nothing is filled
	local function mark_claude(window_state, mux_win, name)
		local tabs = mux_win:tabs_with_info()
		-- window_state.tabs is built from tabs_with_info() in this order
		for i, tab_state in ipairs(window_state.tabs) do
			tab_live[tab_state] = tabs[i] and live[tabs[i].tab:tab_id()]
			local at = {}
			for _, p in ipairs(tabs[i] and tabs[i].tab:panes_with_info() or {}) do
				at[p.left .. "," .. p.top] = p.pane
				table.insert(pane_ws, p.pane:pane_id() .. "=" .. name)
			end
			local function walk(node)
				if node == nil then
					return
				end
				local pane = at[node.left .. "," .. node.top]
				local reg = pane and digest_rows()[tostring(pane:pane_id())]
				if reg and reg.codex then
					-- cc-restore owns native recovery. Never replay a saved CLI prompt.
					claude_nodes[node] = true
					node.process, node.alt_screen_active, node.cwd = nil, false, reg.cwd
				elseif reg and reg.t3 then
					node.t3_thread, node.alt_screen_active = reg.t3, true
					node.process = { name = "cc-t3-ui", argv = { "cc-t3-ui", reg.t3 },
						cwd = reg.cwd or "", executable = "", start_time = 0 }
					node.cwd = reg.cwd or node.cwd
				elseif not reg and node.process and table.concat(node.process.argv or {}, " ")
					:find("fleet/t3_ui.py", 1, true)
				then
					-- not linked, so on its list of threads or just started
					local argv, thread = { "cc-t3-ui" }, node.process.argv[#node.process.argv]
					if thread:match("^thread:[%w:_%-]+$") or thread:match("^mcp:[%w:_%-]+$") then
						table.insert(argv, thread)
						node.t3_thread = thread
					end
					node.process.argv = argv
				elseif reg then
					claude_nodes[node] = true
					local info = processes[pane:pane_id()]
					if is_windows and not node.process and info then
						node.alt_screen_active = true
						node.process = { name = info.name, argv = info.argv, cwd = info.cwd,
							executable = info.executable, start_time = info.start_time }
						node.cwd = digest.claude_cwd(pane) or node.cwd
					end
				end
				-- a pane with no OSC 7 (Claude started with no shell) saves cwd "", and
				-- restores in WSL's ~
				if is_windows and (node.cwd == nil or node.cwd == "") then
					node.cwd = homes[name] or (pane and digest.claude_cwd(pane)) or node.cwd
				end
				walk(node.right)
				walk(node.bottom)
			end
			walk(tab_state.pane_tree)
		end
	end
	-- A live Claude pane that could not be tagged to resume (every WSL-SSH pane: no
	-- process to read) would restore as an empty zsh, one per closed agent. It is left out
	-- and cc-restore offers the session instead. Leaves only, bottom-up: a pane split from
	-- it needs it. True when node itself goes
	local function prune(node)
		if node.right and prune(node.right) then
			node.right = nil
		end
		if node.bottom and prune(node.bottom) then
			node.bottom = nil
		end
		return claude_nodes[node] and not node.claude_session and not node.right and not node.bottom
	end
	local saved = 0
	local live_names = {}
	local is_live, workspaces = {}, {}
	for _, name in ipairs(wezterm.mux.get_workspace_names()) do
		if not closed_ws.staging(name) then
			is_live[name] = true
			table.insert(workspaces, name)
		end
	end
	local gone = {}
	for _, name in ipairs(closed_ws.read_lines(closed_ws.manifest)) do
		if not is_live[name] then
			table.insert(gone, name)
		end
	end
	if #gone > 0 then
		closed_ws.add(gone)
	end

	for _, name in ipairs(workspaces) do
		local state = { workspace = name, window_states = {} }
		for _, mux_win in ipairs(by_workspace[name] or {}) do
			local window_state = resurrect.window_state.get_window_state(mux_win)
			mark_claude(window_state, mux_win, name)
			table.insert(state.window_states, window_state)
		end

		if #state.window_states > 0 then
			-- a workspace whose every tab went keeps one bare shell, so it still comes back
			local bare
			local kept_windows = {}
			for _, window_state in ipairs(state.window_states) do
				local kept_tabs = {}
				for _, tab_state in ipairs(window_state.tabs) do
					local title =
						tag_claude_panes(tab_state.pane_tree, tab_live[tab_state] or {})
					-- restored pane title is just "zsh"; pin Claude topic until it resumes
					if title and (tab_state.title == nil or tab_state.title == "") then
						tab_state.title = AUTO_TITLE_MARK .. title
					end
					if prune(tab_state.pane_tree) then
						bare = bare or { window = window_state, tab = tab_state }
					else
						table.insert(kept_tabs, tab_state)
					end
				end
				window_state.tabs = kept_tabs
				if #kept_tabs > 0 then
					table.insert(kept_windows, window_state)
				end
			end
			if #kept_windows == 0 and bare then
				local root = bare.tab.pane_tree
				root.process, root.alt_screen_active, root.claude_session, root.text =
					nil, nil, nil, nil
				root.cwd = homes[name] or root.cwd
				bare.tab.title, bare.tab.is_active = "", true
				bare.window.tabs = { bare.tab }
				kept_windows = { bare.window }
			end
			state.window_states = kept_windows
			resurrect.state_manager.save_state(state)
			saved = saved + 1
			table.insert(live_names, name)
		end
	end
	closed_ws.roster({ "--save", table.unpack(pane_ws) })

	local file = io.open(resurrect.state_manager.save_state_dir .. "last_workspace", "w")
	if file then
		file:write(wezterm.mux.get_active_workspace())
		file:close()
	end

	-- manifest decides what comes back: saved states are never deleted, so globbing the
	-- dir would resurrect every workspace ever
	closed_ws.write_lines(closed_ws.manifest, live_names)

	return saved
end

---statusUpdatedAt (s) per session id from every registry file, read once per startup
local registry_seen
local function registry_seen_of(sid)
	if registry_seen == nil then
		registry_seen = {}
		for _, path in ipairs(wezterm.glob(wezterm.home_dir .. "/.claude/sessions/*.json")) do
			local file = io.open(path, "r")
			if file then
				local text = file:read("*a") or ""
				file:close()
				local id = text:match('"sessionId"%s*:%s*"([%x%-]+)"')
				local at = text:match('"statusUpdatedAt"%s*:%s*(%d+)')
				if id and at then
					registry_seen[id] = math.floor(tonumber(at) / 1000)
				end
			end
		end
	end
	return registry_seen[sid]
end

---When a session's prompt cache goes cold: the statusLine's expires_at, else its last reply
---plus CACHE_TTL, else the statusLine's last render plus CACHE_TTL. nil: nothing to go on
local function cache_cold_at(sid)
	local file = io.open(context_dir .. "/" .. sid, "r")
	local line = ""
	if file then
		line = file:read("*line") or ""
		file:close()
	end
	local rendered, expires = line:match("^[^\t]*\t[^\t]*\t(%d+)\t?(%d*)")
	if expires and expires ~= "" then
		return tonumber(expires)
	end
	local seen = registry_seen_of(sid) or tonumber(rendered)
	return seen and seen + CACHE_TTL or nil
end

-- Claude panes restore armed: typed but not run, under a brief header, so not every
-- session reconnects at once. A warm session arms its --resume. A cold one is never
-- resumed (Jacob's rule): that pays for its whole context again, so it arms a fresh
-- session seeded with cc-handover's brief, which reads the old one from disk. Unknown
-- warmth counts as cold.
-- Typed the moment the pane exists, the line beat zsh: the tty echoed it raw, ZLE drew
-- it again, and resurrect's resizes redrew it as prompt fragments. So it waits for a
-- prompt and a size that held three polls (3s at most), then zsh clears the screen,
-- prints the brief and pre-fills the line itself (`print -z`), in that order.
local function on_pane_restore(pane_tree)
	local pane = pane_tree.pane

	local function when_settled(fn)
		local last, steady, tries = nil, 0, 0
		local function poll()
			tries = tries + 1
			local ok, size, text = pcall(function()
				local d = pane:get_dimensions()
				return d.cols .. "x" .. d.viewport_rows, pane:get_lines_as_text(d.viewport_rows)
			end)
			if not ok then
				return
			end
			steady = (size == last and text:match("%S")) and steady + 1 or 0
			last = size
			if steady >= 2 or tries >= 30 then
				pcall(fn)
			else
				wezterm.time.call_after(0.1, poll)
			end
		end
		wezterm.time.call_after(0.1, poll)
	end

	-- T3 has the conversation, so opening it costs nothing and there is no warm or cold. By
	-- name: the path it ran from may be gone. With T3 down it waits there
	if pane_tree.t3_thread then
		when_settled(function()
			pane:send_text(" cc-t3-ui " .. wezterm.shell_quote_arg(pane_tree.t3_thread) .. "\r")
		end)
		return
	end

	if pane_tree.alt_screen_active and pane_tree.process then
		local cmd = wezterm.shell_join_args(pane_tree.process.argv)
		local sid = pane_tree.claude_session
		if sid then
			local cold_at = cache_cold_at(sid)
			local warm = cold_at ~= nil and os.time() < cold_at
			if not warm then
				cmd = wezterm.shell_join_args(strip_resume_flags(pane_tree.process.argv))
				-- built when Enter is pressed, so the brief is current; the substitution
				-- is quoted, so its length and content never meet the shell's parser.
				-- No transcript, no brief: then it is just a fresh session
				local glob = "/.claude/projects/*/" .. sid .. ".jsonl"
				if #wezterm.glob(wezterm.home_dir .. glob) > 0 then
					cmd = cmd .. ' -- "$(PATH="$HOME/.claude/bin:$HOME/.local/bin:$PATH" cc-handover '
						.. sid .. ')"'
				end
			end
			local brief = { "/usr/bin/python3", brief_script, sid,
				warm and "warm" or "cold", tostring(cold_at or 0) }
			when_settled(function()
				-- Windows: a just-restored WSL pane is its default program, zsh, seen as wsl.exe
				local fg = pane:get_foreground_process_name() or ""
				if fg:match("zsh$") or (is_windows and fg:match("wsl%w*%.exe$")) then
					-- leading space: hist_ignore_space keeps it out of history
					pane:send_text(" clear; " .. wezterm.shell_join_args(brief)
						.. "; print -rz -- " .. wezterm.shell_quote_arg(cmd) .. "\r")
					return
				end
				local ok, ran, stdout = pcall(wezterm.run_child_process, brief)
				if ok and ran and stdout ~= "" then
					pane:inject_output(stdout)
				end
				pane:send_text(cmd)
			end)
		else
			pane:send_text(cmd .. "\r\n")
		end
	elseif pane_tree.text then
		pane:inject_output(pane_tree.text:gsub("%s+$", ""))
	end
end

function closed_ws.is_live(name)
	for _, live in ipairs(wezterm.mux.get_workspace_names()) do
		if live == name then
			return true
		end
	end
	return false
end

---A window of one shell in the workspace's home, else ~. Windows: on the domain restored
---panes get, as sshd may not be up yet
function closed_ws.bare_spawn(name, homes)
	local spawn = { workspace = name, cwd = (name and homes[name]) or wezterm.home_dir }
	if is_windows then
		spawn.domain = { DomainName = wezterm.GLOBAL.restore_domain or WSL_DOMAIN }
	end
	return spawn
end

---A closed workspace back from its last save, as gui-startup restores one; not switched to
---@return string|nil cwd of its first pane, for a bare shell when the restore fails
function closed_ws.restore(name)
	closed_ws.forget(name)
	if closed_ws.is_live(name) then
		return nil
	end
	local loaded, state = pcall(resurrect.state_manager.load_state, name, "workspace")
	if not loaded then
		wezterm.log_error("resurrect: could not reopen workspace " .. name .. ": " .. tostring(state))
		return digest.homes()[name] or wezterm.home_dir
	end
	local first = state and state.window_states and state.window_states[1]
	local cwd = first and first.tabs and first.tabs[1] and first.tabs[1].pane_tree.cwd
	local ok, err = pcall(resurrect.workspace_state.restore_workspace, state, {
		relative = true,
		restore_text = true,
		spawn_in_workspace = true,
		on_pane_restore = on_pane_restore,
	})
	if not ok then
		wezterm.log_error("resurrect: could not reopen workspace " .. name .. ": " .. tostring(err))
	end
	return cwd
end

local function saved_workspace_names()
	local on_disk = {}
	local pattern = resurrect.state_manager.save_state_dir .. "workspace/*.json"
	for _, suffix in ipairs({ "", ".tmp", ".bak" }) do
		for _, path in ipairs(wezterm.glob(pattern .. suffix)) do
			local name = path:sub(1, #path - #suffix):match("([^/\\]+)%.json$")
			if name and not closed_ws.staging(name) then on_disk[name] = true end
		end
	end

	local names = {}
	local path = resurrect.state_manager.save_state_dir .. "live_workspaces"
	local manifest = io.open(path, "r") or io.open(path .. ".tmp", "r") or io.open(path .. ".bak", "r")
	if manifest then
		for line in manifest:lines() do
			local name = line:match("^%s*(.-)%s*$")
			if name ~= "" and on_disk[name] then
				table.insert(names, name)
			end
		end
		manifest:close()
		return names
	end

	for name in pairs(on_disk) do
		table.insert(names, name)
	end
	table.sort(names)
	return names
end

-- Windows: a second wezterm-gui.exe started while the first is still in its gui-startup
-- (10 Dec 22:12, launched twice at login) cannot hand its window to the first, so it
-- became an instance of its own: a second copy of every workspace, and two save loops on
-- one state dir. The older live GUI is primary, by its gui-sock's mtime; this one quits
-- before it restores, saves or wipes the pane maps the primary's sessions use
closed_ws.older_gui = [[
me=$1
socks=$(ls -d /mnt/c/Users/*/.local/share/wezterm/gui-sock-* 2>/dev/null)
if [ -n "$me" ] && [ "$(printf '%s\n' "$socks" | grep -c .)" -gt 1 ]; then
	live=$(cd / && timeout 5 /mnt/c/Windows/System32/tasklist.exe /fo csv /nh \
		/fi "imagename eq wezterm-gui.exe" 2>/dev/null)
	mine=9999999999
	for s in $socks; do
		[ "${s##*-}" = "$me" ] && mine=$(stat -c %.9Y "$s")
	done
	for s in $socks; do
		p=${s##*-}
		[ "$p" = "$me" ] && continue
		case $live in *"\"$p\""*) ;; *) continue ;; esac
		awk -v a="$(stat -c %.9Y "$s")" -v b="$mine" 'BEGIN { exit !(a < b) }' &&
			echo "older $p" && exit 0
	done
fi
for i in $(seq 100); do ss -ltn | grep -q ':2222 ' && exit 0; sleep 0.1; done; exit 1
]]

wezterm.on("gui-startup", function()
	-- An ssh connect does not boot WSL as wsl.exe does, so after a Windows restart wezterm
	-- can be up before sshd. Waits up to 10s, else restores on WSL:Ubuntu this once
	if is_windows then
		local pid_ok, me = pcall(wezterm.procinfo.pid)
		local ok, ready, out = pcall(wezterm.run_child_process, { "wsl.exe", "-d", "Ubuntu",
			"--exec", "/bin/sh", "-c", closed_ws.older_gui, "gui-startup",
			pid_ok and tostring(me) or "" })
		local older = ok and out and out:match("older (%d+)")
		if older then
			wezterm.GLOBAL.secondary = older
			wezterm.log_error("gui-startup: wezterm-gui " .. older .. " is already running; quitting")
			pcall(notify, nil, "wezterm already running",
				"This second start quit; the first (pid " .. older .. ") has every workspace. "
					.. "If it never shows a window: taskkill /F /PID " .. older, true)
			os.exit(0)
			-- should exit not end the process: one plain window, no restore, no saves
			return
		end
		wezterm.GLOBAL.restore_domain = (ok and ready) and WSL_DOMAIN or "WSL:Ubuntu"
		-- the boot the restored panes run under, before any save could see a later one
		if ok and ready then
			closed_ws.wsl_lost()
		end
	end
	-- pane ids restart from 0 with a new mux, so every pane-keyed file would mis-attribute
	-- (a stale paint record makes a new session avoid the old pane's colour). Needed ids
	-- are in the saved states.
	if POSIX then
		wezterm.background_child_process({
			"/bin/sh", "-c",
			string.format(
				"rm -rf %q %q %q && mkdir -p %q %q",
				session_map_dir,
				pane_state_dir,
				painted_dir,
				session_map_dir,
				pane_state_dir
			),
		})
	end

	-- this run is current at once, so `cc-restore` offers the run before it even before the
	-- first save; and it toasts what that run left behind
	closed_ws.roster({ "--mark" })

	local restored = 0
	local homes = digest.homes()
	for _, name in ipairs(saved_workspace_names()) do
		-- fresh opts per workspace: restore_workspace writes window/tab/pane back into it
		local opts = {
			relative = true,
			restore_text = true,
			spawn_in_workspace = true,
			on_pane_restore = on_pane_restore,
		}
		local ok, err = pcall(function()
			resurrect.workspace_state.restore_workspace(
				resurrect.state_manager.load_state(name, "workspace"), opts)
		end)
		if not ok then
			wezterm.log_error("resurrect: could not restore workspace " .. name .. ": " .. tostring(err))
		end
		-- an unreadable save still brings its workspace back: one shell in its home
		if not ok and not closed_ws.is_live(name) then
			ok = pcall(wezterm.mux.spawn_window, closed_ws.bare_spawn(name, homes))
		end
		if ok then
			restored = restored + 1
		end
	end

	if restored == 0 then
		wezterm.mux.spawn_window(closed_ws.bare_spawn(nil, homes))
		return
	end

	-- a last workspace that did not come back would leave wezterm in an empty "default",
	-- whose window it makes itself, in "/" on Windows
	local file = io.open(resurrect.state_manager.save_state_dir .. "last_workspace", "r")
	local last = file and file:read("*line")
	if file then
		file:close()
	end
	if not (last and closed_ws.is_live(last)) then
		last = wezterm.mux.get_workspace_names()[1]
	end
	if last then
		pcall(wezterm.mux.set_active_workspace, last)
	end
end)

-- AeroSpace floats WezTerm (aerospace.toml says why), so nothing sizes the window: fill
-- the screen once the GUI windows exist, which they do not yet at gui-startup
wezterm.on("gui-attached", function()
	for _, mux_win in ipairs(wezterm.mux.all_windows()) do
		local gui = mux_win:gui_window()
		if gui then
			gui:maximize()
		end
	end
end)

-- Started by fast_tick_start, never at load: a reload evaluates the config twice and a
-- chain started at load could belong to the copy that gets no timers, so saving stopped
-- at the first reload and a crash restored a week-old layout. A new chain bumps GLOBAL
-- generation, which ends the old one
local function periodic_save_all(generation)
	wezterm.time.call_after(120, function()
		if wezterm.GLOBAL.save_generation ~= generation then
			return
		end
		local ok, err = pcall(save_all_workspaces)
		if not ok then
			wezterm.log_error("resurrect: periodic save failed: " .. tostring(err))
		end
		periodic_save_all(generation)
	end)
end

-- ============================================================
-- Multiplexing keybindings (leader = CTRL-Space, tmux-style)
-- ============================================================
config.leader = { key = "Space", mods = "CTRL", timeout_milliseconds = 1000 }

-- assigned in the fleet section; declared here since config.keys closes over it
local workspace_picker


config.keys = {
	-- Press leader then Ctrl-Space to send a literal Ctrl-Space to the shell
	{ key = "Space", mods = "LEADER|CTRL", action = act.SendKey({ key = "Space", mods = "CTRL" }) },

	-- ---- Panes: split the current pane ----
	-- Windows: always WSL; PowerShell is CTRL+ALT+P
	{ key = "\\", mods = "LEADER", action = digest.spawn_here("right") },
	{ key = "-", mods = "LEADER", action = digest.spawn_here("down") },

	-- ---- Panes: move focus (vim hjkl): LEADER+hjkl, defined with the nvim helpers ----

	-- ---- Panes: manage ----
	{ key = "z", mods = "LEADER", action = act.TogglePaneZoomState },
	{ key = "x", mods = "LEADER", action = act.CloseCurrentPane({ confirm = true }) },
	{ key = "Space", mods = "LEADER", action = act.PaneSelect },
	{ key = "o", mods = "LEADER", action = act.RotatePanes("Clockwise") },
	{ key = "s", mods = "LEADER", action = act.PaneSelect({ mode = "SwapWithActive" }) },
	{ key = "m", mods = "LEADER", action = wezterm.action_callback(function(_, pane)
		pane:move_to_new_window()
	end) },
	{ key = "r", mods = "LEADER", action = act.ActivateKeyTable({ name = "resize_pane", one_shot = false }) },

	-- ---- Tabs (a tab = a full screen of panes) ----
	{ key = "c", mods = "LEADER", action = digest.spawn_here("tab") },
	{ key = "h", mods = "LEADER", action = wezterm.action_callback(function(window, pane)
		local name, dir = window:active_workspace(), digest.pane_dir(pane)
		if dir then
			digest.set_home(name, dir)
			notify(window, "wezterm", "New tabs in " .. name .. " open in " .. dir)
		end
	end) }, -- this pane's folder is the workspace's home
	{
		key = ",",
		mods = "LEADER",
		action = act.PromptInputLine({
			description = "Rename tab:",
			action = wezterm.action_callback(function(window, _, line)
				if line and line ~= "" then
					window:active_tab():set_title(line)
				end
			end),
		}),
	},

	-- ---- Workspaces (a workspace = a whole project: its own set of tabs) ----
	{ key = "w", mods = "LEADER", action = wezterm.action_callback(function(window, pane)
		workspace_picker(window, pane)
	end) }, -- switch workspace, with what is in each one
	{
		key = "W",
		mods = "LEADER",
		action = act.PromptInputLine({
			description = "New workspace name:",
			action = wezterm.action_callback(function(window, pane, line)
				if line and line ~= "" then
					window:perform_action(act.SwitchToWorkspace({ name = line }), pane)
				end
			end),
		}),
	},
	{
		key = "<",
		mods = "LEADER",
		action = act.PromptInputLine({
			description = "Rename workspace:",
			action = wezterm.action_callback(function(window, _, line)
				if line and line ~= "" then
					local old = window:active_workspace()
					wezterm.mux.rename_workspace(old, line)
					closed_ws.forget(old)
					local home = digest.homes()[old]
					if home then
						digest.set_home(old, nil)
						digest.set_home(line, home)
					end
				end
			end),
		}),
	},
	{ key = "n", mods = "LEADER", action = act.SwitchWorkspaceRelative(1) },
	{ key = "p", mods = "LEADER", action = act.SwitchWorkspaceRelative(-1) },

	-- ---- Session persistence (resurrect): Save / Restore ----
	{ key = "S", mods = "LEADER", action = wezterm.action_callback(function(win, _)
		local saved = save_all_workspaces()
		if wezterm.GLOBAL.wsl_lost then
			notify(win, "wezterm", "Not saved: WSL restarted (seen " .. wezterm.GLOBAL.wsl_lost
				.. "). Restart wezterm to bring back the layout from before")
			return
		end
		notify(win, "wezterm", "Saved " .. saved .. " workspaces")
	end) },
	{ key = "R", mods = "LEADER", action = wezterm.action_callback(function(win, pane)
		resurrect.fuzzy_loader.fuzzy_load(win, pane, function(id)
			local kind = string.match(id, "^([^/]+)") -- workspace | window | tab
			id = string.match(id, "([^/]+)$")
			id = string.match(id, "(.+)%..+$")
			local opts = {
				relative = true,
				restore_text = true,
				on_pane_restore = on_pane_restore,
			}
			if kind == "workspace" then
				resurrect.workspace_state.restore_workspace(
					resurrect.state_manager.load_state(id, "workspace"), opts)
			elseif kind == "window" then
				resurrect.window_state.restore_window(
					pane:window(), resurrect.state_manager.load_state(id, "window"), opts)
			elseif kind == "tab" then
				resurrect.tab_state.restore_tab(
					pane:tab(), resurrect.state_manager.load_state(id, "tab"), opts)
			end
		end)
	end) },

	-- ---- Scrollback: copy mode & search ----
	{ key = "[", mods = "LEADER", action = act.ActivateCopyMode },
	{ key = "/", mods = "LEADER", action = act.Search("CurrentSelectionOrEmptyString") },
	-- prompt to prompt: needs the shell integration sourced in .zshrc
	{ key = "UpArrow", mods = "LEADER", action = act.ScrollToPrompt(-1) },
	{ key = "DownArrow", mods = "LEADER", action = act.ScrollToPrompt(1) },
}

-- Direct tab access: LEADER + 1..9
for i = 1, 9 do
	table.insert(config.keys, {
		key = tostring(i),
		mods = "LEADER",
		action = act.ActivateTab(i - 1),
	})
end

-- LEADER+Tab flips to the tab you were last on; closing a tab lands on its right neighbour
config.switch_to_last_active_tab_when_closing_tab = false
table.insert(config.keys, { key = "Tab", mods = "LEADER", action = act.ActivateLastTab })

-- Open a URL on screen from the keyboard: labels every link, the letter opens it
table.insert(config.keys, {
	key = "u",
	mods = "LEADER",
	action = act.QuickSelectArgs({
		label = "open url",
		patterns = { "https?://[^\\s\"'<>()]+" },
		action = wezterm.action_callback(function(window, pane)
			wezterm.open_with(window:get_selection_text_for_pane(pane))
		end),
	}),
})

-- links open on CMD+click only (CTRL off macOS): plain click is how a pane gets focus back
local LINK_MODS = is_macos and "CMD" or "CTRL"
config.hide_mouse_cursor_when_typing = false
config.mouse_bindings = {
	{
		event = { Up = { streak = 1, button = "Left" } },
		mods = "NONE",
		action = act.CompleteSelection("ClipboardAndPrimarySelection"),
	},
}
-- mouse_reporting = true too: else Claude Code (mouse captured) gets the click and opens the
-- link itself, which works on macOS (`open`) but not in WSL
for _, reporting in ipairs({ false, true }) do
	table.insert(config.mouse_bindings, {
		event = { Up = { streak = 1, button = "Left" } },
		mods = LINK_MODS,
		mouse_reporting = reporting,
		action = act.OpenLinkAtMouseCursor,
	})
	-- else CMD-down starts a selection and the Up never sees a link
	table.insert(config.mouse_bindings, {
		event = { Down = { streak = 1, button = "Left" } },
		mods = LINK_MODS,
		mouse_reporting = reporting,
		action = act.Nop,
	})
end

-- Fast scrolling that reaches Claude Code too: fullscreen Claude Code is on the alternate
-- screen with the mouse reported to it, so ScrollBy* moves nothing there and the wheel is
-- its own. A binding with mouse_reporting = true matches only while an app has the mouse,
-- and takes the event from it.
-- ALT+wheel: half a screen a notch (PageUp/PageDown into an alt-screen app).
-- Middle-click: autoscroll. Lua never sees where the mouse is, so Chrome's speed by
-- distance is impossible; the wheel is the throttle: each notch adds speed its way, past
-- zero reverses, any click stops. While it runs, the wheel is overridden on that window.
-- Middle-click paste from the primary selection moves to ALT+middle.
-- AUTOSCROLL is off: the throttle swaps the wheel in with set_config_overrides, which
-- evaluates the whole config again, twice, on the GUI thread (~0.45s each on Windows), so
-- every start and stop froze the GUI for seconds. A binding cannot hand the wheel on to an
-- app that has the mouse, so the throttle needs another input (a key table) to come back.
-- Off, middle-click is wezterm's paste again.
do
	local AUTOSCROLL = false
	-- after set_config_overrides an event can run in a fresh Lua state: state lives here
	local G = wezterm.GLOBAL
	local TICK = 1 / 30
	local MAX_LEVEL = 12
	-- one wheel event moves Claude Code about this many lines (CLAUDE_CODE_SCROLL_SPEED)
	local APP_LINES = 3
	local PAGE = { WheelUp = { "PageUp", -0.5 }, WheelDown = { "PageDown", 0.5 } }
	local function down(button)
		return { Down = { streak = 1, button = button } }
	end
	local function bind(list, event, mods, reporting, action, alt_screen)
		table.insert(list, { event = event, mods = mods, mouse_reporting = reporting,
			alt_screen = alt_screen, action = action })
	end

	for _, reporting in ipairs({ false, true }) do
		local mb = config.mouse_bindings
		if AUTOSCROLL then
			bind(mb, down("Middle"), "NONE", reporting,
				act.EmitEvent(reporting and "autoscroll-app" or "autoscroll"))
			bind(mb, down("Middle"), "ALT", reporting, act.PasteFrom("PrimarySelection"))
		end
		for dir, page in pairs(PAGE) do
			local key = act.SendKey({ key = page[1] })
			if reporting then
				bind(mb, down({ [dir] = 1 }), "ALT", true, key)
			else
				bind(mb, down({ [dir] = 1 }), "ALT", false, act.ScrollByPage(page[2]), false)
				bind(mb, down({ [dir] = 1 }), "ALT", false, key, true)
			end
		end
	end
	-- else the app gets the release of a press it never saw
	if AUTOSCROLL then
		bind(config.mouse_bindings, { Up = { streak = 1, button = "Middle" } }, "NONE", true,
			act.Nop)
	end

	local function throttle_bindings()
		local list = {}
		for _, b in ipairs(config.mouse_bindings) do
			table.insert(list, b)
		end
		for _, reporting in ipairs({ false, true }) do
			bind(list, down({ WheelUp = 1 }), "NONE", reporting, act.EmitEvent("autoscroll-up"))
			bind(list, down({ WheelDown = 1 }), "NONE", reporting,
				act.EmitEvent("autoscroll-down"))
			bind(list, down("Left"), "NONE", reporting, act.EmitEvent("autoscroll-stop"))
			bind(list, down("Right"), "NONE", reporting, act.EmitEvent("autoscroll-stop"))
		end
		return list
	end

	local function set_throttle(window, on)
		pcall(function()
			local o = window:get_config_overrides() or {}
			if (o.mouse_bindings ~= nil) ~= on then
				o.mouse_bindings = on and throttle_bindings() or nil
				window:set_config_overrides(o)
			end
		end)
	end

	local function stop(window)
		G.autoscroll_gen = (G.autoscroll_gen or 0) + 1
		G.autoscroll_pane = -1
		G.autoscroll_window = -1
		set_throttle(window, false)
	end

	-- n lines (wheel events in an app); negative is up
	local function scroll(window, pane, n, app)
		if not pane:is_alt_screen_active() then
			window:perform_action(act.ScrollByLine(n), pane)
		elseif app then
			-- what the wheel itself sends there: SGR (Claude Code sets ?1006h), mid-pane
			local d = pane:get_dimensions()
			local ev = string.format("\27[<%d;%d;%dM", n < 0 and 64 or 65,
				math.max(1, d.cols // 2), math.max(1, d.viewport_rows // 2))
			pane:send_text(ev:rep(math.abs(n)))
		else
			local key = act.SendKey({ key = n < 0 and "UpArrow" or "DownArrow" })
			for _ = 1, math.abs(n) do
				window:perform_action(key, pane)
			end
		end
	end

	local function tick(window, pane, gen, acc)
		if G.autoscroll_gen ~= gen then
			-- restarted in another window: this one gets its wheel back
			local ok, id = pcall(window.window_id, window)
			if ok and G.autoscroll_window ~= id then
				set_throttle(window, false)
			end
			return
		end
		local ok = pcall(function()
			if window:active_pane():pane_id() ~= pane:pane_id() then
				error("left the pane")
			end
			-- else arrows or reports latched for one screen go to whatever opened in its place
			if pane:is_alt_screen_active() ~= G.autoscroll_alt then
				error("screen changed")
			end
			local level = G.autoscroll_level or 0
			local app = G.autoscroll_app and G.autoscroll_alt
			if level ~= 0 then
				-- 2 lines/s, x1.5 a notch: 173 lines/s at the top
				local rate = 2 * 1.5 ^ (math.abs(level) - 1) * (level < 0 and -1 or 1)
				acc = acc + rate * TICK / (app and APP_LINES or 1)
			end
			local n = acc < 0 and math.ceil(acc) or math.floor(acc)
			acc = acc - n
			-- a notch moves at once: at level 1 the rate alone takes 0.5s, 1.5s in an app
			if G.autoscroll_kick and n == 0 and level ~= 0 then
				n, acc = level < 0 and -1 or 1, 0
			end
			G.autoscroll_kick = false
			if n ~= 0 then
				scroll(window, pane, n, app)
			end
		end)
		if not ok then
			return stop(window)
		end
		wezterm.time.call_after(TICK, function()
			tick(window, pane, gen, acc)
		end)
	end

	local function toggle(window, pane, app)
		if G.autoscroll_pane == pane:pane_id() then
			return stop(window)
		end
		G.autoscroll_gen = (G.autoscroll_gen or 0) + 1
		G.autoscroll_pane = pane:pane_id()
		G.autoscroll_window = window:window_id()
		G.autoscroll_level = 0
		G.autoscroll_app = app
		G.autoscroll_alt = pane:is_alt_screen_active()
		G.autoscroll_kick = false
		set_throttle(window, true)
		tick(window, pane, G.autoscroll_gen, 0)
	end

	wezterm.on("autoscroll", function(window, pane)
		toggle(window, pane, false)
	end)
	wezterm.on("autoscroll-app", function(window, pane)
		toggle(window, pane, true)
	end)
	wezterm.on("autoscroll-up", function()
		G.autoscroll_level = math.max(-MAX_LEVEL, (G.autoscroll_level or 0) - 1)
		G.autoscroll_kick = true
	end)
	wezterm.on("autoscroll-down", function()
		G.autoscroll_level = math.min(MAX_LEVEL, (G.autoscroll_level or 0) + 1)
		G.autoscroll_kick = true
	end)
	wezterm.on("autoscroll-stop", function(window)
		stop(window)
	end)
end

-- OSC 9 / toasts from the pane you are looking at are noise; from any other pane, not
config.notification_handling = "SuppressFromFocusedPane"

-- Close: CTRL+SHIFT+W pane, CTRL+SHIFT+Q tab, same on every OS
table.insert(config.keys, { key = "w", mods = "CTRL|SHIFT", action = act.CloseCurrentPane({ confirm = true }) })
table.insert(config.keys, { key = "q", mods = "CTRL|SHIFT", action = act.CloseCurrentTab({ confirm = true }) })

-- binding CMD+W overrides wezterm's built-in (close tab)
if is_macos then
	table.insert(config.keys, { key = "w", mods = "CMD", action = act.CloseCurrentPane({ confirm = true }) })
	table.insert(config.keys, { key = "w", mods = "CMD|SHIFT", action = act.CloseCurrentTab({ confirm = true }) })
	-- menu Quit bypasses this; periodic save is the backstop
	table.insert(config.keys, { key = "q", mods = "CMD", action = wezterm.action_callback(function(win, pane)
		pcall(save_all_workspaces)
		win:perform_action(act.QuitApplication, pane)
	end) })
end

-- Windows: CTRL+ALT+P a PowerShell tab outside WSL, CTRL+SHIFT+L the launch menu alone
-- (the full launcher also lists every domain and default keys)
if is_windows then
	local shell = config.launch_menu[1].args
	table.insert(config.keys, { key = "p", mods = "CTRL|ALT", action = act.SpawnCommandInNewTab({
		args = shell,
		domain = { DomainName = "local" },
	}) })
	table.insert(config.keys, { key = "l", mods = "CTRL|SHIFT",
		action = act.ShowLauncherArgs({ flags = "FUZZY|LAUNCH_MENU_ITEMS" }) })
	local tab_here = digest.spawn_here("tab")
	table.insert(config.keys, { key = "t", mods = "CTRL|SHIFT", action = tab_here })
	wezterm.on("new-tab-button-click", function(window, pane, button)
		if button == "Left" then
			window:perform_action(tab_here, pane)
			return false
		end
	end)
	-- Kitty keyboard is off, so Shift+Enter would send a bare CR and submit. ESC CR is what
	-- Claude Code and most TUIs read as a newline
	table.insert(config.keys, { key = "Enter", mods = "SHIFT", action = act.SendString("\x1b\r") })
	-- ConPTY turns Ctrl+Enter into LF, which Claude Code reads as a newline. Send its other
	-- chat:sendNow key, Ctrl+X Ctrl+S: plain control bytes survive ConPTY, a CSI u may not
	table.insert(config.keys, { key = "Enter", mods = "CTRL", action = act.SendString("\x18\x13") })
end

-- Resize mode: LEADER r, then hjkl to resize, Esc/Enter to exit
config.key_tables = {
	resize_pane = {
		{ key = "h", action = act.AdjustPaneSize({ "Left", 2 }) },
		{ key = "j", action = act.AdjustPaneSize({ "Down", 2 }) },
		{ key = "k", action = act.AdjustPaneSize({ "Up", 2 }) },
		{ key = "l", action = act.AdjustPaneSize({ "Right", 2 }) },
		{ key = "Escape", action = "PopKeyTable" },
		{ key = "Enter", action = "PopKeyTable" },
	},
}

-- nvim and the panes around it
do
	local function is_nvim(p)
		local ok, name = pcall(function()
			return p:get_foreground_process_name()
		end)
		return ok and name and name:match("[/\\]n?vim%.?e?x?e?$") ~= nil
	end

	-- LEADER+hjkl: in nvim it becomes CTRL+hjkl, which smart-splits.nvim moves across nvim
	-- windows and hands back to wezterm at the edge (IS_NVIM, its own test, is dead here)
	for key, dir in pairs({ h = "Left", j = "Down", k = "Up", l = "Right" }) do
		table.insert(config.keys, {
			key = key,
			mods = "LEADER",
			action = wezterm.action_callback(function(window, pane)
				if is_nvim(pane) then
					window:perform_action(act.SendKey({ key = key, mods = "CTRL" }), pane)
				else
					window:perform_action(act.ActivatePaneDirection(dir), pane)
				end
			end),
		})
	end

	if POSIX then
		-- Runs under `zsh -ic` so nvim gets the shell's PATH (LSPs, rg), not launchd's;
		-- arguments ride in as $0 and $1, so nothing is quoted
		local function nvim_split(window, pane, script, ...)
			local cwd = pane:get_current_working_dir()
			window:perform_action(act.SplitPane({
				direction = "Right",
				command = {
					args = { "zsh", "-ic", script, ... },
					cwd = cwd and cwd.file_path or nil,
				},
			}), pane)
		end

		-- Into the tab's nvim if it serves /tmp/nvim-wez-<pane>.sock (nvim's options.lua),
		-- else a new split. False when it is not a file, so the caller can pass it on
		local function open_file(window, pane, file, line)
			file = file:gsub("^~", wezterm.home_dir)
			local cwd = pane:get_current_working_dir()
			if file:sub(1, 1) ~= "/" and cwd then
				file = cwd.file_path:gsub("/$", "") .. "/" .. file
			end
			local probe = io.open(file, "r")
			if not probe then
				return false
			end
			-- a directory opens for reading too, then fails to read
			local _, dir_err = probe:read(0)
			probe:close()
			if dir_err then
				return false
			end
			line = line or "1"
			for _, p in ipairs(pane:tab():panes()) do
				local sock = "/tmp/nvim-wez-" .. p:pane_id() .. ".sock"
				if is_nvim(p) and wezterm.glob(sock)[1] then
					-- nvim config's lazygit-smart: a free window, else a new nvim tab
					local expr = string.format("v:lua.LazygitSmartEdit('%s', %s)",
						file:gsub("'", "''"), line)
					local nvim = is_macos and "/opt/homebrew/bin/nvim"
						or wezterm.home_dir .. "/.local/bin/nvim"
					wezterm.background_child_process({ nvim, "--server",
						sock, "--remote-expr", expr })
					p:activate()
					return true
				end
			end
			nvim_split(window, pane, 'exec nvim "+$1" "$0"', file, line)
			return true
		end

		local FILE_LINE = "[\\w./~-]+\\.\\w{1,6}:\\d+"
		-- file:// links open in their app as before
		local NOT_TEXT = { png = 1, jpg = 1, jpeg = 1, gif = 1, webp = 1, pdf = 1, mov = 1,
			mp4 = 1, zip = 1, dmg = 1, app = 1 }

		-- CMD+click: a rule turns bare path:line into nvim://; Claude's links are file://
		config.hyperlink_rules = wezterm.default_hyperlink_rules()
		table.insert(config.hyperlink_rules,
			{ regex = FILE_LINE .. "\\b", format = "nvim://$0" })
		wezterm.on("open-uri", function(window, pane, uri)
			local ref = uri:match("^nvim://(.+)$")
			if ref then
				local file, line = ref:match("^(.-):(%d+)")
				if file then
					open_file(window, pane, file, line)
				end
				return false
			end
			local path = uri:match("^file://[^/]*(/[^#?]*)")
			if path then
				path = path:gsub("%%(%x%x)", function(hex)
					return string.char(tonumber(hex, 16))
				end)
				local file, line = path:match("^(.-):(%d+)$")
				file = file or path
				line = line or uri:match("#L?(%d+)")
				local ext = (file:match("%.(%w+)$") or ""):lower()
				if not NOT_TEXT[ext] and open_file(window, pane, file, line) then
					return false
				end
			end
		end)

		-- LEADER+e: label every path:line on screen, the letter opens it
		table.insert(config.keys, {
			key = "e",
			mods = "LEADER",
			action = act.QuickSelectArgs({
				label = "open in nvim",
				patterns = { FILE_LINE },
				action = wezterm.action_callback(function(window, pane)
					local ref = window:get_selection_text_for_pane(pane)
					local file, line = ref:match("^(.-):(%d+)")
					if file then
						open_file(window, pane, file, line)
					end
				end),
			}),
		})

		-- LEADER+v: the whole scrollback in nvim, cursor at the bottom; Claude panes too
		table.insert(config.keys, {
			key = "v",
			mods = "LEADER",
			action = wezterm.action_callback(function(window, pane)
				local path = os.tmpname()
				local file = io.open(path, "w")
				if not file then
					return
				end
				file:write(pane:get_lines_as_text(pane:get_dimensions().scrollback_rows))
				file:close()
				nvim_split(window, pane, 'nvim + "$0"; rm -f "$0"', path)
			end),
		})
	end
end

-- ============================================================
-- Status bar: LEADER, resize mode, workspace.
-- Also the tab bar's heartbeat: format-tab-title only reruns on invalidation, and hook
-- writes or ageing past FRESH_SECONDS have no wezterm event. Status only invalidates when
-- the string changes, so the trailing blank toggles space/NBSP: same cell, new bytes.
-- Toggled on a memo miss: every title alert from any pane in any workspace
-- also runs this handler (~30/s with a dozen busy sessions), and a per-call toggle made
-- each one rebuild the whole tab bar a second time. For the same reason the work runs
-- once a second in the focused window, every 5s in the rest. A repeat send
-- rearms the timer. On Windows one send per second is enough for the 2s timer.
-- ============================================================
local tab_geometry = {} -- tab id -> the bar's size; see label_width
local status_memo = {} -- window id -> { key, text }

-- Forward decls, assigned in the fleet section (they need things defined later)
local attention_elsewhere

local ws_git_refresh

-- stamps the focused workspace for LEADER+w's alt-tab order; only the status tick sees
-- every route of arrival
local ws_touch

-- workspace name takes the focused pane's identity colour
local focused_identity

-- see "the chime" at the foot
local chime_overdue

-- see "unread", after pane_status
local unread_tick

-- see "the two jobs a person waits on", after unread
local fast_tick_start

-- LEADER+t's say on what it picked and why, shown in the right status for a few seconds
local pick_note

---Shell -> Lua action queue: the CLI cannot switch workspace (activate-pane leaves the GUI
---where it was), and SetUserVar's event fires only for the pane on screen, so it cannot
---carry the action itself (dead-ends.md); `wz` pokes with it to drain at once. One file
---per action in ACTION_DIR, each one tab-separated line, written whole and renamed in by
---`wz`; claimed by atomic rename so exactly one window runs it. ACTION_FILE is the older
---single-file queue, still drained: a line appended to it after the claim could be lost,
---which is why it went.
local ACTION_FILE = "/.claude/fleet/actions"
local ACTION_DIR = "/.claude/fleet/actions.d"

-- Functions the action queue calls that are defined further down, filled in there. A
-- table rather than one local each: the main chunk is at Lua's 200-local limit.
-- jump: fleet_jump, for a toast click (in-process, not wz go's CLI round trips).
-- pick: LEADER+t's ranking written to PICK_FILE without moving: cc-toast's order, and a
-- way to see what LEADER+t would do. publish_pick: the same, kept fresh while toasts are up
local late = {}

-- cc-spawn's new tab (the one holding pane new_id) moved to just right of anchor_id's.
-- Only a workspace on screen has a GUI window to run MoveTab in, so false means "not
-- yet": drain_actions retries it until that workspace is shown, or a pane has gone
late.tab_beside = function(new_id, anchor_id)
	for _, w in ipairs(wezterm.mux.all_windows()) do
		local new_tab, new_idx, anchor_idx
		for idx, t in ipairs(w:tabs()) do
			for _, p in ipairs(t:panes()) do
				if p:pane_id() == new_id then
					new_tab, new_idx = t, idx
				elseif p:pane_id() == anchor_id then
					anchor_idx = idx
				end
			end
		end
		if new_tab and anchor_idx then
			if new_idx == anchor_idx + 1 then
				return true
			end
			-- w:gui_window() raises for a window off screen
			for _, g in ipairs(wezterm.gui.gui_windows()) do
				if g:window_id() == w:window_id() then
					-- MoveTab moves the active tab, to a 0-based index; what was active
					-- before is put back, as spawn already focused the new tab if it was to
					local was = g:active_tab()
					new_tab:activate()
					local to = new_idx > anchor_idx and anchor_idx or anchor_idx - 1
					g:perform_action(act.MoveTab(to), new_tab:active_pane())
					if was then
						was:activate()
					end
					return true
				end
			end
			return false
		end
	end
	return true
end

local function perform_action_line(window, pane, verb, a, b)
	if verb == "workspace" and a and a ~= "" then
		window:perform_action(act.SwitchToWorkspace({ name = a }), pane)
	elseif verb == "goto" and a and a ~= "" then
		-- workspace first: activating before the switch lands loses focus to it
		if b and b ~= "" then
			window:perform_action(act.SwitchToWorkspace({ name = b }), pane)
		end
		local id = tonumber(a)
		if id then
			pcall(function()
				for _, w in ipairs(wezterm.mux.all_windows()) do
					for _, t in ipairs(w:tabs()) do
						for _, p in ipairs(t:panes()) do
							if p:pane_id() == id then
								t:activate()
								p:activate()
								return
							end
						end
					end
				end
			end)
		end
	elseif verb == "jump" and tonumber(a) then
		if late.jump then
			late.jump(window, pane, tonumber(a))
		end
	elseif verb == "tabbeside" and tonumber(a) and tonumber(b) then
		if not late.tab_beside(tonumber(a), tonumber(b)) then
			wezterm.GLOBAL.tab_beside = (wezterm.GLOBAL.tab_beside or "") .. a .. ":" .. b .. ";"
		end
	elseif verb == "pick" then
		if late.pick then
			late.pick(pane)
		end
	elseif verb == "save" then
		pcall(save_all_workspaces)
	elseif verb == "forget" and a and a ~= "" then
		closed_ws.forget(a)
	elseif verb == "reopen" and a and a ~= "" then
		closed_ws.restore(a)
	elseif verb == "toast" then
		-- wz queues this only off macOS, where wezterm's own toast is seen
		window:toast_notification(a or "wezterm", b or "", nil, 8000)
	end
end

---Runs every line of a file this window has claimed, then removes it
local function run_claimed(window, pane, claimed)
	local file = io.open(claimed, "r")
	if not file then
		return
	end
	for line in file:lines() do
		local verb, a, b = line:match("^([^\t]*)\t?([^\t]*)\t?(.*)$")
		if verb and verb ~= "" then
			pcall(perform_action_line, window, pane, verb, a, b)
		end
	end
	file:close()
	os.remove(claimed)
end

local function drain_actions(window, pane, timer)
	local pending = wezterm.GLOBAL.tab_beside
	if pending and pending ~= "" then
		local left = ""
		for n, anchor in pending:gmatch("(%d+):(%d+);") do
			local ok, done = pcall(late.tab_beside, tonumber(n), tonumber(anchor))
			if ok and not done then
				left = left .. n .. ":" .. anchor .. ";"
			end
		end
		wezterm.GLOBAL.tab_beside = left
	end
	-- A poke is newer than the snapshot. Always check the real queue for it.
	local snapshot = timer and windows_snap and windows_snap.current()
	if snapshot and snapshot["@poll"] == "0" then
		return
	end
	-- A stalled snapshot writer means a stalled WSL: one listing here took 134s and Windows
	-- killed the hung GUI (19 Dec). The poke still drains; the writer is respawned in 30s
	if timer and windows_snap and not snapshot then
		return
	end
	local taken = ".taken." .. tostring(window:window_id())
	local ok, entries = pcall(wezterm.read_dir, wezterm.home_dir .. ACTION_DIR)
	if ok and type(entries) == "table" and #entries > 0 then
		-- names lead with the epoch, so this is arrival order
		table.sort(entries)
		for _, path in ipairs(entries) do
			local name = path:match("([^/]+)$") or ""
			if name:sub(1, 1) ~= "." and not name:find(".tmp", 1, true)
				and not name:find(".taken.", 1, true) and os.rename(path, path .. taken)
			then
				run_claimed(window, pane, path .. taken)
			end
		end
	end
	local path = wezterm.home_dir .. ACTION_FILE
	local probe = io.open(path, "r")
	if not probe then
		return
	end
	probe:close()
	if os.rename(path, path .. taken) then
		run_claimed(window, pane, path .. taken)
	end
end

-- wz's poke (poke_lua): drain now instead of on the next fast tick
wezterm.on("user-var-changed", function(window, pane, name)
	if name == "wz_poke" then
		drain_actions(window, pane)
	end
end)

-- Rate limits, from the statusLine: per account, a file each (cc-account): rate-limits for
-- ~/.claude's login, rate-limits-<name> for another. Written by statusline.sh as
-- `epoch\t5h_pct\t5h_resets\t7d_pct\t7d_resets\tspend`, `-` when absent
-- Members, not locals: the main chunk is at Lua's 200-local limit
local rate = {
	read_at = 0,
	globbed_at = 0,
	DIR = wezterm.home_dir .. "/.claude/cache/",
	GLOB_EVERY = 30,
}

---{ { path, name } }, name nil for the default account. A dot is a write in progress
function rate.list()
	local now = os.time()
	if rate.files and now - rate.globbed_at < rate.GLOB_EVERY then
		return rate.files
	end
	rate.globbed_at, rate.files = now, {}
	local snapshot = windows_snap and windows_snap.current()
	local ok, paths = true, {}
	if snapshot then
		for rel in pairs(snapshot) do
			if rel:match("^cache/rate%-limits") then
				table.insert(paths, windows_snap.root .. rel)
			end
		end
		table.sort(paths)
	else
		ok, paths = pcall(wezterm.glob, rate.DIR .. "rate-limits*")
	end
	for _, path in ipairs(ok and paths or {}) do
		local base = path:match("[^/]+$")
		local name = base:match("^rate%-limits%-([%w_]+)$")
		if base == "rate-limits" or name then
			table.insert(rate.files, { path = path, name = name })
		end
	end
	return rate.files
end

---The first line of a rate file, or ""
function rate.line(path)
	local file = io.open(path, "r")
	if not file then
		return ""
	end
	local line = file:read("*line") or ""
	file:close()
	return line
end

local RATE_MAX_AGE = 600 -- older than this, no pane has rendered and the figure may be wrong
local RATE_WEEK_SHOWN = 75 -- the 7d window joins only once it is the one closing in

local function rate_colour(pct)
	if pct >= 90 then
		return "#f38ba8"
	elseif pct >= 75 then
		return "#fab387"
	elseif pct >= 50 then
		return "#f9e2af"
	end
	return "#9399b2"
end

-- Pace: share used against share of the window gone. Too early in a window, one burst
-- reads as a runaway, so nothing is said before PACE_FROM of it has passed
local PACE_FROM = 0.1
local PACE_AHEAD = 10 -- points over an even burn before it is worth a mark
-- Late in a window a few points ahead already runs out before the reset (93% with 88% gone
-- is out 15 minutes early), so from here any burn that runs out gets a mark
rate.PACE_CLOSE = 75

---"▲ out <when>" once PACE_AHEAD over an even burn, or from rate.PACE_CLOSE once the burn
---runs out before the reset: yellow, red when that is under a quarter of the window away
local function pace(pct, resets, span, now, fmt)
	local gone = span - (resets - now)
	local ahead = pct - 100 * gone / span
	local early = gone < span * PACE_FROM or ahead < PACE_AHEAD
	if pct <= 0 or pct >= 100 or ahead <= 0 or (early and pct < rate.PACE_CLOSE) then
		return nil
	end
	local out_at = now + (100 - pct) * gone // pct
	local colour = out_at - now < span / 4 and "#f38ba8" or "#f9e2af"
	return { text = "▲ out " .. os.date(fmt, out_at), colour = colour, joins = true }
end

---{ text, colour, joins } per window worth showing, or {}; a pace mark joins its window
local function rate_parts()
	local now = os.time()
	if rate.read_at == now then
		return rate.parts
	end
	rate.read_at, rate.parts = now, {}
	-- a window past its reset has rolled over, and its percentage belongs to the last one.
	-- The first part of another account's figures carries its name
	local prefix
	local function add(label, pct, resets, span, fmt, always)
		pct, resets = tonumber(pct), tonumber(resets)
		if not (pct and resets and resets > now) then
			return
		end
		local mark = pace(pct, resets, span, now, fmt)
		if not (always or mark or pct >= RATE_WEEK_SHOWN) then
			return
		end
		table.insert(rate.parts, {
			text = string.format("%s%s %d%% %s", prefix, label, pct, os.date(fmt, resets)),
			colour = rate_colour(pct),
		})
		prefix = ""
		if mark then
			table.insert(rate.parts, mark)
		end
	end
	for _, f in ipairs(rate.list()) do
		local line = rate.line(f.path)
		local at, p5, r5, p7, r7 =
			line:match("^(%d+)\t([^\t]*)\t([^\t]*)\t([^\t]*)\t([^\t]*)")
		if at and now - tonumber(at) <= RATE_MAX_AGE then
			prefix = f.name and (f.name .. " ") or ""
			add("5h", p5, r5, 5 * 3600, "%H:%M", true)
			add("7d", p7, r7, 7 * 86400, "%a %H:%M", false)
		end
	end
	return rate.parts
end

-- A turn killed by the usage limit resumes itself at the reset (autoContinueAtUsageLimit,
-- on by default), so it is parked, not dead. RESUME_GRACE past the reset with no new turn
-- and it is errored after all. Must match cc-roster and cc-board
rate.RESUME_GRACE = 300

---The reset a `rate_limit` errored record at `died_at` waits for, or nil: the 7d window's
---when that is the full one, else the 5h's, and only the first reset after the death.
---A later window's reset would make a pane that never resumed read as resuming forever.
---The record does not say which account died, so the earliest reset of any that fits
function rate.resume_at(died_at)
	local now = os.time()
	if rate.resume_read ~= now then
		rate.resume_read, rate.resume = now, {}
		for _, f in ipairs(rate.list()) do
			local p5, r5, p7, r7 =
				rate.line(f.path):match("^%d+\t([^\t]*)\t([^\t]*)\t([^\t]*)\t([^\t]*)")
			if tonumber(p7) and tonumber(p7) >= 100 and tonumber(r7) then
				table.insert(rate.resume, { at = tonumber(r7), span = 7 * 86400 })
			elseif tonumber(r5) then
				table.insert(rate.resume, { at = tonumber(r5), span = 5 * 3600 })
			end
		end
	end
	local best
	for _, r in ipairs(rate.resume) do
		if r.at > died_at and r.at <= died_at + r.span
			and now <= r.at + rate.RESUME_GRACE and (not best or r.at < best)
		then
			best = r.at
		end
	end
	return best
end

function late.update_right_status(window, pane)
	if fast_tick_start then
		fast_tick_start()
	end
	local known, focused = pcall(window.is_focused, window)
	local now, id, pid = os.time(), window:window_id(), pane:pane_id()
	local memo = status_memo[id]
	-- Check focus before skipping any mode queries. A new pane, focus or
	-- LEADER in the foreground must still update within this second.
	if is_windows and known and not focused and memo and memo.background == now
		and memo.pane == pid then
		return
	end
	local leader, keys = window:leader_is_active(), window:active_key_table()
	-- The client workspace can lag focus. Track the window that owns this bar.
	local ws = window:mux_window():get_workspace()
	-- Unfocused windows every 5s: each miss rebuilds that window's whole tab bar, and a
	-- dozen busy Codex spinners made 9 windows miss every second until Windows killed the
	-- hung GUI (19 Dec, 02:48 to 03:23)
	local bucket = focused and now or now // 5
	local memo_key = table.concat({ bucket, tostring(focused), tostring(leader),
		tostring(keys), ws, pid }, "|")
	local background = known and not focused and now or nil
	if memo and memo.key == memo_key then
		if not is_windows or memo.sent ~= now then
			memo.sent, memo.background = now, background
			window:set_right_status(memo.text)
		end
		return
	end
	-- Windows: a read_dir over the WSL share per window per tick; fast_tick drains for the
	-- focused window and wz's poke drains at once
	if not is_windows then
		drain_actions(window, pane)
	end
	digest_refresh()
	if known and unread_tick then
		pcall(unread_tick, focused, pane)
	end
	if chime_overdue then
		pcall(chime_overdue, window)
	end

	-- groups sit apart behind a rule; items inside one stay a space apart
	local groups = {}
	local function group()
		local g = {}
		table.insert(groups, g)
		return g
	end

	local mode = group()
	if keys == "resize_pane" then
		table.insert(mode, { "#fab387", "RESIZE (hjkl, Esc)" })
	end
	if leader then
		table.insert(mode, { "#f38ba8", "⌨ LEADER" })
	end

	-- what wants you in other workspaces
	if attention_elsewhere then
		local away = attention_elsewhere(window)
		local g = group()
		-- first: the one channel no notification permission can drop
		if (away.needs or 0) > 0 then
			table.insert(g, { "#f38ba8", string.format("●%d needs you", away.needs) })
		end
		if away.errored > 0 then
			table.insert(g, { "#f38ba8", string.format("!%d", away.errored) })
		end
		if away.asking > 0 then
			table.insert(g, { "#cba6f7", string.format("⚠%d", away.asking) })
		end
		if away.fresh > 0 then
			table.insert(g, { "#f9e2af", string.format("✓%d", away.fresh) })
		end
	end

	if pick_note and os.time() <= pick_note.until_at then
		table.insert(group(), { "#cba6f7", (pick_note.text:gsub("^%s+", ""):gsub("%s+$", "")) })
	end

	local window_group
	for _, r in ipairs(rate_parts()) do
		if not (r.joins and window_group) then
			window_group = group()
		end
		table.insert(window_group, { r.colour, r.text })
	end

	-- LEADER+w must not wait on git, so its branch snapshot is kept warm here (throttled)
	if ws_git_refresh then
		ws_git_refresh()
	end

	if ws_touch and known and focused then
		ws_touch(ws)
	end

	local ws_colour = "#89b4fa"
	if focused_identity then
		local ok_pane, tint = pcall(focused_identity, pane:pane_id())
		if ok_pane and tint then
			ws_colour = tint
		end
	end
	table.insert(group(), { ws_colour, ws })
	table.insert(group(), { "#bac2de", os.date("%H:%M") })

	local parts = {}
	local width = 0
	local function put(colour, text)
		table.insert(parts, { Foreground = { Color = colour } })
		table.insert(parts, { Text = text })
		width = width + frame.width(text)
	end
	for _, g in ipairs(groups) do
		if #g > 0 then
			put("#585b70", width == 0 and "  " or "  │  ")
			for i, item in ipairs(g) do
				put(item[1], (i > 1 and " " or "") .. item[2])
			end
		end
	end
	-- An idle Windows window ticks every two seconds, often on the same parity.
	local beat = not (memo and memo.beat)
	put("#585b70", beat and "  " or " \u{00a0}")

	-- format-tab-title cannot see the real bar width, so measure it here
	local ok, size = pcall(function()
		return window:active_tab():get_size()
	end)
	local dims = window:get_dimensions()
	if ok and size and size.cols then
		local tabs = window:mux_window():tabs()
		-- in frame units, as is reserve
		local bar = FANCY and frame.units(dims.pixel_width, dims.dpi) or size.cols
		local geom = { bar = bar, tabs = #tabs, reserve = width }
		for _, mux_tab in ipairs(tabs) do
			tab_geometry[mux_tab:tab_id()] = geom
		end
	end

	local text = wezterm.format(parts)
	status_memo[id] = { key = memo_key, text = text, beat = beat, pane = pid,
		sent = now, background = background }
	window:set_right_status(text)
end

-- Window methods can yield. While one refresh is waiting, title notifications
-- must not start more scans of the same window before its memo is published.
do
	local pending = {}
	wezterm.on("update-right-status", function(window, pane)
		if not is_windows then
			return late.update_right_status(window, pane)
		end
		local id = window:window_id()
		if pending[id] then
			return
		end
		pending[id] = true
		local ok, err = pcall(late.update_right_status, window, pane)
		pending[id] = nil
		if not ok then
			error(err)
		end
	end)
end

-- ============================================================
-- Tab titles: every Claude pane's topic, not just the focused one.
-- Precedence: typed (LEADER+,), live pane topics, save-layer pin, active pane title.
-- ============================================================
-- a whole topic; the only ceiling left
local SOLO_BUDGET = 96
local MIN_LABEL = 10 -- a label with room for a subject, not just a verb
local TERSE_LABEL = 5 -- squeezed, but still names something
-- a split below this, dot included, is dots plus one whole-ish topic: "●● CPU, GPU and…"
-- says more than "● CP… │ ● we…"
local SPLIT_LABEL = 8
local GROUP_LABEL = 14 -- a tab's own name, the part before TAB_GROUP_SEP
-- Frame units from here on (`frame`). Fancy tab: 0.5 cell padding each side and a 1px
-- border; measured 30px a tab at 2x, so wezterm's cell runs wider than "@"
local TAB_CHROME = 1.4 * frame.cell
-- the + button: fancy is 0.5 cell margin, 1 cell padding and a half-height glyph
local NEW_TAB_CELLS = FANCY and 2.5 * frame.cell or 3
-- integrated buttons share the row but wezterm omits them from the per-tab divisor.
-- Fancy macOS reserves 4 cells (fancy_tab_bar.rs); the retro figure is estimated
local WINDOW_BUTTON_CELLS = FANCY and 4 * frame.cell or 10

-- program names, not tasks
local UNINFORMATIVE = {
	zsh = true,
	bash = true,
	fish = true,
	sh = true,
	["-zsh"] = true,
	nvim = true,
	vim = true,
	node = true,
	tmux = true,
	pwsh = true,
	powershell = true,
	cmd = true,
	-- Windows: a WSL pane's process, whatever runs in it
	wsl = true,
	wslhost = true,
	-- cc-board overlay, before and after strip_glyph
	["▤ board"] = true,
	["board"] = true,
}

-- dropped to keep the subject visible when panes share the budget
local FILLER_VERBS = {
	"Set up",
	"Review", "Investigate", "Implement", "Configure", "Refactor", "Simplify",
	"Complete", "Evaluate", "Automate", "Identify", "Prepare", "Resolve",
	"Migrate", "Compare", "Execute", "Explore", "Rename", "Verify", "Update",
	"Create", "Enable", "Remove", "Finish", "Debug", "Audit", "Build", "Check",
	"Share", "Start", "Write", "Plan", "Move", "Sync", "Show", "Fix", "Add", "Set",
}

local function strip_filler(label)
	for _, verb in ipairs(FILLER_VERBS) do
		local rest = label:match("^" .. verb .. "%s+(.+)$")
		if rest then
			return rest
		end
	end
	return label
end

local function shorten(text, budget)
	if #text <= budget then
		return text
	end
	local cut = text:sub(1, budget - 1)
	-- word boundary only if it still fills most of the budget
	local last_space = cut:match("^.*()%s")
	if last_space and last_space > budget * 0.75 then
		cut = cut:sub(1, last_space - 1)
	end
	-- half a multibyte glyph makes wezterm reject the whole title
	while #cut > 0 and not utf8.len(cut) do
		cut = cut:sub(1, -2)
	end
	return cut .. "…"
end

---Working titles lead with ◐◓◑◒ (E2 97 90..93), idle with ✳ (U+2733); braille on old
---builds. Keep in step with Claude Code: pane_status trusts this over the state file.
local function is_working(title)
	local b1, b2, b3 = title:byte(1), title:byte(2) or 0, title:byte(3) or 0
	if b1 ~= 0xE2 then
		return false
	end
	return (b2 == 0x97 and b3 >= 0x90 and b3 <= 0x93) -- ◐◓◑◒
		or (b2 >= 0xA0 and b2 <= 0xA3) -- braille, pre-2.1 builds
end

---Title written by Claude (spinner or dingbat E2 9C/9D xx), not typed; catches pins that
---predate AUTO_TITLE_MARK.
local function has_claude_glyph(title)
	if is_working(title) then
		return true
	end
	local b2 = title:byte(2) or 0
	return title:byte(1) == 0xE2 and (b2 == 0x9C or b2 == 0x9D)
end

local function is_ascii_alnum(byte)
	return byte ~= nil
		and ((byte >= 48 and byte <= 57) or (byte >= 65 and byte <= 90) or (byte >= 97 and byte <= 122))
end

---Drop leading glyph + space. Byte-wise: wezterm's Lua counts bytes > 0x7F as %w.
local function strip_glyph(title)
	local at = 1
	while at <= #title and not is_ascii_alnum(title:byte(at)) do
		at = at + 1
	end
	if at == 1 then
		return title
	end
	return title:sub(at)
end

---@return string|nil label, boolean working, boolean silent: pane has no title yet
local function pane_label(pane)
	local reg = digest_rows()[tostring(pane.pane_id)]
	if reg and reg.codex then
		return digest.topics[reg.sid] or reg.codex, reg.status == "busy"
	end
	local raw = (pane.title or ""):gsub("^%s+", ""):gsub("%s+$", "")
	if raw == "" then
		return nil, false, true
	end
	-- Windows titles a shell by its full path: C:\WINDOWS\system32\cmd.exe
	local program = is_windows and (raw:match("([^\\/]+)$") or raw):gsub("%.[Ee][Xx][Ee]$", "")
	if UNINFORMATIVE[raw] or (program and UNINFORMATIVE[program:lower()]) then
		return nil, false, false
	end
	local working = is_working(raw)
	local label = strip_glyph(raw)
	if label == "" or UNINFORMATIVE[label] then
		return nil, false
	end
	if label == "Claude Code" then
		return "new", working -- a session Claude has not titled yet
	end
	return label, working
end

---Last resort title: the cwd's basename. pcall: Url object only on recent wezterm.
local function pane_dir(pane)
	local ok, path = pcall(function()
		local cwd = pane.current_working_dir
		return cwd and (cwd.file_path or tostring(cwd)) or nil
	end)
	if not ok or path == nil or path == "" then
		return nil
	end
	local dir = path:gsub("/+$", ""):match("([^/]+)$")
	return dir
end

local FRESH_SECONDS = 90 -- how long a finished turn still reads as just-finished
-- How long parked can stand with no writer, by the task type in its detail. Must match
-- cc-roster and cc-board. The Monitor tool reaches Stop as `shell`, so `monitor` is an
-- MCP or WebSocket one, capped at 30 min (2.1.271); a terminal session's background shell
-- (2.1.288), a subagent or a workflow has no cap, so 4h is a guess
local PARKED_MONITOR_MAX = 1800
local PARKED_MAX = 4 * 3600

---Last hook record for a pane: state, epoch, detail, writing sid
local read_pane_state = memo_per_second(function(pane_id)
	local file = io.open(pane_state_dir .. "/" .. pane_id, "r")
	if not file then
		return nil
	end
	local line = file:read("*line") or ""
	file:close()
	local state, at, detail, sid = line:match("^(%a+)\t(%d+)\t([^\t]*)\t?(.*)$")
	if state == nil then
		return nil
	end
	-- panes outlive sessions: drop a record another session wrote. No sid = old, trusted.
	if sid ~= "" then
		local reg = digest_rows()[tostring(pane_id)]
		if reg ~= nil and reg.sid ~= "" and reg.sid ~= sid then
			return nil
		end
	end
	return { state = state, at = tonumber(at), detail = detail, sid = sid }
end)

---The statusLine's context file: `expires` is field 4, the payload's
---prompt_cache.expires_at; `model` is field 13, the model ID. Either nil when no render
---has reported it
local read_context = memo_per_second(function(sid)
	local file = io.open(context_dir .. "/" .. sid, "r")
	if not file then
		return {}
	end
	local line = file:read("*line") or ""
	file:close()
	local fields = {}
	for field in (line .. "\t"):gmatch("([^\t]*)\t") do
		fields[#fields + 1] = field
	end
	return { expires = tonumber(fields[4]), model = fields[13] ~= "-" and fields[13] or nil }
end)

---Registry + hook record, most decisive first:
--- 1. registry `waiting`: clears when answered, which no hook can do
--- 2. hook `errored`: registry reads idle after an API death. Cleared only by registry
---    busy (a new turn), not idle and not the spinner, which keeps its turn-start glyph.
---    A usage limit one reads parked "resumes HH:MM" until its reset (rate.resume_at)
--- 3. hook `asking`: beats the registry by seconds; dropped once the title spins again, or
---    once the registry has stopped since the ask (Esc on a dialog fires no Stop)
--- 4. spinner or registry busy: each catches what the other misses
--- 5. registry `shell`: turn over, its background shell still running. Level-triggered,
---    so unlike the hook's parked it needs no expiry
--- 6. hook `parked`: registry also calls it idle. Not for a `shell` one the registry has
---    called idle since: it tracks shells (5), so they ended
--- 7. age since the later of the two clocks; cold by the cache's own expiry when known
---@return string status working|asking|errored|parked|fresh|waiting|stale, string detail
local function pane_status(pane, spinning)
	local reg = digest_rows()[tostring(pane.pane_id)]
	local rec = read_pane_state(pane.pane_id)
	-- not a Claude pane, or one that has said nothing yet
	if reg == nil and rec == nil then
		return spinning and "working" or "waiting", ""
	end
	-- Codex publishes both records under the same lock. Its pane file reaches
	-- us before the next digest, including for turns within a single second.
	-- Its tab's "spinner" is just the busy bit from that same digest.
	if reg and reg.codex then
		if rec and rec.sid == reg.sid and rec.at >= reg.seen then
			if rec.state == "working" or rec.state == "asking" or rec.state == "errored" then
				return rec.state, rec.detail
			elseif rec.state == "done" then
				-- Use the normal expiry rules below, ignoring an old busy or approval bit.
				reg, spinning = nil, false
			end
		elseif reg.status == "errored" then
			return "errored", reg.detail
		end
	end
	if reg and reg.t3 then
		rec = nil -- its hooks have no pane: a record here is an earlier session's
		if reg.status == "unknown" or reg.status == "errored" then
			return reg.status, reg.detail
		end
	end
	local busy = reg ~= nil and reg.status == "busy"
	if reg ~= nil and reg.status == "waiting" then
		return "asking", reg.detail
	end
	if rec ~= nil and rec.state == "errored" and not busy then
		local resumes = rec.detail == "rate_limit" and rate.resume_at(rec.at)
		if resumes then
			return "parked", "resumes " .. os.date("%H:%M", resumes)
		end
		return "errored", rec.detail
	end
	if rec ~= nil and rec.state == "asking" and not busy and not spinning
		and (reg == nil or reg.seen <= rec.at or (reg.status ~= "idle" and reg.status ~= "shell"))
	then
		return "asking", rec.detail
	end
	if spinning or busy then
		return "working", ""
	end
	if reg ~= nil and reg.status == "shell" then
		return "parked", "shell"
	end
	-- parked has no writer when the background work ends, so it expires (CLAUDE.md)
	local parked_max = PARKED_MAX
	if rec ~= nil and rec.detail == "monitor" then
		parked_max = PARKED_MONITOR_MAX
	end
	local shell_gone = rec ~= nil and rec.detail == "shell"
		and reg ~= nil and reg.status == "idle" and reg.seen > rec.at
	if rec ~= nil and rec.state == "parked" and not shell_gone
		and os.time() - rec.at <= parked_max
	then
		return "parked", rec.detail
	end
	if rec ~= nil and rec.state == "ended" then
		return "stale", ""
	end
	-- later clock: a registry file that stopped moving must not overrule a newer hook
	local at = math.max(reg ~= nil and reg.seen or 0, rec ~= nil and rec.at or 0)
	local now = os.time()
	if now - at < FRESH_SECONDS then
		if rec and rec.state == "done" and rec.detail == "start" and rec.at == at then
			return "waiting", ""
		end
		return "fresh", ""
	end
	local sid = (reg ~= nil and reg.sid ~= "" and reg.sid)
		or (rec ~= nil and rec.sid ~= "" and rec.sid)
	local expires = sid and read_context(sid).expires or nil
	-- an expiry older than the last activity was written before it, by a render since gone
	if expires ~= nil and expires >= at then
		return now >= expires and "stale" or "waiting", ""
	end
	if now - at > CACHE_TTL then
		return "stale", ""
	end
	return "waiting", ""
end

-- ============================================================
-- Unread: a pane whose turn ended (Stop: done or parked) after you last left it. Focus
-- reads it; LEADER+U marks the focused pane unread until you leave and come back.
-- Strings in GLOBAL, so a config reload keeps what you have read. Mirrored to READ_FILE
-- for cc-board: `focus\t<pane|->\t<looking 0|1>`, then `<pane>\t<left at>\t<marked 0|1>`
-- ============================================================
local READ_FILE = wezterm.home_dir .. "/.claude/cache/pane-read"
local left_at = {} -- pane id -> epoch you last left it, or first saw it
local marked = {} -- pane id -> true
local focus_pane = wezterm.GLOBAL.read_focus -- your pane, kept while wezterm is in back
local looking = wezterm.GLOBAL.read_looking == true
-- seconds on a pane before leaving it counts as having read it: flicking past on the way
-- somewhere else is not reading, and it used to clear both ✓ and LEADER+t's unseen
local READ_DWELL = 2
local arrived_at = os.time()

local function left(id)
	if os.time() - arrived_at >= READ_DWELL then
		left_at[id] = os.time()
	end
end

for id, at in (wezterm.GLOBAL.read_left or ""):gmatch("(%d+):(%d+)") do
	left_at[id] = tonumber(at)
end
for id in (wezterm.GLOBAL.read_marked or ""):gmatch("%d+") do
	marked[id] = true
end

---Pane ids alive now, or nil if the mux would not say
local function live_pane_ids()
	local ids = {}
	local ok = pcall(function()
		for _, w in ipairs(wezterm.mux.all_windows()) do
			for _, t in ipairs(w:tabs()) do
				for _, p in ipairs(t:panes()) do
					ids[tostring(p:pane_id())] = true
				end
			end
		end
	end)
	return ok and next(ids) ~= nil and ids or nil
end

local function unread_save()
	-- closed panes are forgotten here, or left_at grows with every pane ever opened
	local live = live_pane_ids()
	if live then
		for id in pairs(left_at) do
			if not live[id] then
				left_at[id] = nil
			end
		end
		for id in pairs(marked) do
			if not live[id] then
				marked[id] = nil
			end
		end
	end
	local left, marks = {}, {}
	local lines = { string.format("focus\t%s\t%d", focus_pane or "-", looking and 1 or 0) }
	for id, at in pairs(left_at) do
		table.insert(left, id .. ":" .. at)
		table.insert(lines, string.format("%s\t%d\t%d", id, at, marked[id] and 1 or 0))
	end
	for id in pairs(marked) do
		table.insert(marks, id)
		if left_at[id] == nil then
			table.insert(lines, string.format("%s\t0\t1", id))
		end
	end
	wezterm.GLOBAL.read_left = table.concat(left, ",")
	wezterm.GLOBAL.read_marked = table.concat(marks, ",")
	wezterm.GLOBAL.read_focus = focus_pane
	wezterm.GLOBAL.read_looking = looking
	if not POSIX then
		return
	end
	local tmp = READ_FILE .. ".tmp"
	local file = io.open(tmp, "w")
	if file then
		file:write(table.concat(lines, "\n"), "\n")
		file:close()
		if not os.rename(tmp, READ_FILE) then
			if not os.remove(READ_FILE) or not os.rename(tmp, READ_FILE) then
				wezterm.log_error("pane-read rename failed")
			end
		end
	end
end

-- every window ticks; only the focused one moves focus, and the one holding your pane
-- notices wezterm going to the back
unread_tick = function(focused, pane)
	local id = tostring(pane:pane_id())
	if focused then
		if id ~= focus_pane then
			if focus_pane ~= nil and looking then
				left(focus_pane)
			end
			marked[id] = nil
			focus_pane = id
			looking = true
			arrived_at = os.time()
			unread_save()
		elseif not looking then
			looking = true
			arrived_at = os.time()
			unread_save()
		end
	elseif looking and id == focus_pane then
		left(id)
		looking = false
		unread_save()
	end
end

-- The two jobs a person waits on, off the 1s status tick: a queued `wz go` (a toast click)
-- and pane-read (a toast closes once you are on its pane). Both are a read_dir or a pane id
-- compare. Started from the status handler, not at load: a reload evaluates the config
-- twice and only the state that gets events is live, so a loop started at load can be the
-- dead one. GLOBAL names the live loop's owner and any older loop stops on seeing another.
-- Windows: a read_dir over the WSL share every 0.1s stalled input; wz's poke drains a queued
-- action at once, so this is only the fallback for a lost poke
local FAST_TICK = is_windows and 1 or 0.1
local fast_owner = tostring({})
local fast_started = false

local function fast_tick()
	if wezterm.GLOBAL.fast_owner ~= fast_owner then
		return
	end
	pcall(function()
		local windows = wezterm.gui.gui_windows()
		local drainer, pane
		for _, w in ipairs(windows) do
			local focused, active = w:is_focused(), w:active_pane()
			if focused or not drainer then
				drainer, pane = w, active
			end
			pcall(unread_tick, focused, active)
			if late.tab_ground then
				pcall(late.tab_ground, w)
			end
		end
		if drainer then
			drain_actions(drainer, pane, true)
			-- Only macOS cc-toast publishes stack slots. Windows uses native banners.
			if not is_windows and late.publish_pick then
				late.publish_pick(pane)
			end
		end
	end)
	-- Window queries can yield for longer than the timer period. Rearm on
	-- completion so an overloaded GUI never accumulates concurrent scans.
	wezterm.time.call_after(FAST_TICK, fast_tick)
end

fast_tick_start = function()
	if fast_started or not wezterm.gui then
		return
	end
	fast_started = true
	if is_windows then
		wezterm.log_info("Windows status coalescing active")
	end
	wezterm.GLOBAL.fast_owner = fast_owner
	wezterm.time.call_after(FAST_TICK, fast_tick)
	wezterm.GLOBAL.save_generation = (wezterm.GLOBAL.save_generation or 0) + 1
	periodic_save_all(wezterm.GLOBAL.save_generation)
end

---@return boolean true when the pane has a finished turn you have not looked at
local function pane_unread(pane_id, status)
	if status == "working" or status == "asking" or status == "errored" then
		return false
	end
	local id = tostring(pane_id)
	if marked[id] then
		return true
	end
	if looking and id == focus_pane then
		return false
	end
	local rec = read_pane_state(pane_id)
	if rec == nil or (rec.state ~= "done" and rec.state ~= "parked")
		or (rec.state == "done" and rec.detail == "start") then
		return false
	end
	-- first sight is the baseline, so a reload or a new config does not light every pane
	if left_at[id] == nil then
		left_at[id] = os.time()
		unread_save()
		return false
	end
	return rec.at > left_at[id]
end

table.insert(config.keys, {
	key = "U",
	mods = "LEADER",
	action = wezterm.action_callback(function(_, pane)
		marked[tostring(pane:pane_id())] = true
		unread_save()
	end),
})

-- status by hue, not brightness; see docs/colour.md
local TAB_COLOURS = {
	index = "#6c7086",
	divider = "#45475a",
	active = "#87d7ff", -- focused, nothing else to say
	asking = "#cba6f7", -- blocked on a permission or plan prompt
	errored = "#f38ba8", -- the turn died on an API error and will not resume itself (a usage
	-- limit one that will is parked until its reset, pane_status)
	fresh = "#f9e2af", -- finished in the last FRESH_SECONDS
	waiting = "#ffd7af", -- stopped, waiting on you
	working = "#a6e3a1", -- busy
	unknown = "#9399b2", -- interactive process without turn telemetry
	parked = "#89dceb", -- turn over, its own background work still running
	stale = "#6c7086", -- prompt cache gone cold, or the session has exited
}

-- which pane to name when only one fits; errored first, a dead turn resumes for nobody
local NEED = { errored = 6, asking = 5, fresh = 4, waiting = 3, parked = 2.5, working = 2, stale = 1 }

-- Identity ("which pane is this"), a separate channel from status; see docs/colour.md.
-- Keep in step with cc-colour: same ladder, same hash.
local TAB_IDENTITY = {
	"#f5c2e7", "#cba6f7", "#89b4fa", "#74c7ec", "#94e2d5",
	"#a6e3a1", "#f9e2af", "#fab387", "#eba0ac",
}

local identity_pins = {}
local identity_pins_at = 0
local identity_pins_generation = 0
local IDENTITY_PIN_NAMES = {
	pink = 1, mauve = 2, blue = 3, sapphire = 4, teal = 5,
	green = 6, yellow = 7, peach = 8, maroon = 9,
}

---Auto pins, then hand pins over them (cc-colour's precedence). Re-read every 3s: that is
---how long a new session's label can disagree with the tint cc-tint just painted.
local IDENTITY_PIN_FILES = { "/.claude/session-colours-auto", "/.claude/session-colours" }

local function load_identity_pins()
	local now = os.time()
	if now - identity_pins_at < 3 then
		return
	end
	identity_pins_at = now
	local fresh = {}
	for _, name in ipairs(IDENTITY_PIN_FILES) do
		local file = io.open(wezterm.home_dir .. name, "r")
		if file then
			for line in file:lines() do
				local id, hue = line:match("^(%S+)\t(%S+)$")
				if id and IDENTITY_PIN_NAMES[hue] then
					fresh[id] = IDENTITY_PIN_NAMES[hue]
				end
			end
			file:close()
		end
	end
	-- a changed pin must invalidate pane_identity's cache
	local changed = false
	for id, slot in pairs(fresh) do
		if identity_pins[id] ~= slot then
			changed = true
			break
		end
	end
	if not changed then
		for id in pairs(identity_pins) do
			if fresh[id] == nil then
				changed = true
				break
			end
		end
	end
	identity_pins = fresh
	if changed then
		identity_pins_generation = identity_pins_generation + 1
	end
end

---First 8 hex of the session id mod the palette: stateless, so agrees with cc-colour and
---survives /rename and --resume.
local function identity_of(session_id)
	if session_id == nil then
		return nil
	end
	load_identity_pins()
	local slot = identity_pins[session_id]
	if slot == nil then
		local head = session_id:sub(1, 8)
		slot = 1
		if head:match("^%x%x%x%x%x%x%x%x$") then
			slot = tonumber(head, 16) % #TAB_IDENTITY + 1
		end
	end
	return TAB_IDENTITY[slot]
end

-- pane id -> colour; changes only when a session starts in the pane
local identity_cache = {}
local identity_cache_at = 0
local identity_cache_generation = 0

local function pane_identity(pane_id)
	local now = os.time()
	load_identity_pins()
	if now - identity_cache_at > 10 or identity_cache_generation ~= identity_pins_generation then
		identity_cache = {}
		identity_cache_at = now
		identity_cache_generation = identity_pins_generation
	end
	local hit = identity_cache[pane_id]
	if hit ~= nil then
		return hit ~= false and hit or nil
	end
	local colour = identity_of(read_session_id(pane_id))
	identity_cache[pane_id] = colour or false
	return colour
end

focused_identity = pane_identity

do
	-- Inactive tabs sit on the bar itself; the active one is lifted in its pane's hue
	-- (tab_ground sets it per window). RULE for every line that is not text, as in
	-- screen.md
	local MOCHA = {
		crust = "#11111b", mantle = "#181825", base = "#1e1e2e", surface0 = "#313244",
		rule = "#585b70",
		faint = "#7f849c", text = "#cdd6f4", mauve = "#cba6f7",
	}
	local function frame_colours(ground)
		return {
			split = MOCHA.rule,
			tab_bar = {
				active_tab = { bg_color = ground, fg_color = MOCHA.text },
				inactive_tab = { bg_color = MOCHA.crust, fg_color = MOCHA.faint },
				inactive_tab_hover = { bg_color = MOCHA.mantle, fg_color = MOCHA.text },
				inactive_tab_edge = MOCHA.rule,
				new_tab = { bg_color = MOCHA.crust, fg_color = MOCHA.faint },
				new_tab_hover = { bg_color = MOCHA.mantle, fg_color = MOCHA.text },
			},
		}
	end
	config.colors = frame_colours(MOCHA.surface0)
	-- the pickers in the same surfaces as the bar, not wezterm's own greys
	try_set("command_palette_bg_color", MOCHA.mantle)
	try_set("command_palette_fg_color", MOCHA.text)
	try_set("char_select_bg_color", MOCHA.mantle)
	try_set("char_select_fg_color", MOCHA.text)
	try_set("pane_select_bg_color", MOCHA.crust)
	try_set("pane_select_fg_color", MOCHA.mauve)
	try_set("pane_select_font", wezterm.font({ family = "JetBrains Mono", weight = "Bold" }))

	-- The pane's identity hue, LIFT of it over base: clear of the bar, and the label (the
	-- same hue) keeps 5.4:1 at worst. No identity, a plain shell: surface0
	local LIFT = 0.18
	local function pane_ground(pane_id)
		local hue = pane_identity(pane_id)
		if not hue then
			return MOCHA.surface0
		end
		local mixed = "#"
		for i = 2, 6, 2 do
			local over = tonumber(hue:sub(i, i + 1), 16)
			local under = tonumber(MOCHA.base:sub(i, i + 1), 16)
			mixed = mixed .. string.format("%02x", math.floor(under + (over - under) * LIFT + 0.5))
		end
		return mixed
	end

	-- format-tab-title paints the ground as the title's Background. Never a window
	-- override: set_config_overrides re-evaluates this whole file on the GUI thread
	-- (100-170ms), a visible freeze on every switch to a pane of another hue
	late.pane_ground = pane_ground

	-- clears the override older versions left on a window; once, then a table read
	local cleared = {}
	late.tab_ground = function(window)
		local id = window:window_id()
		if cleared[id] then return end
		local overrides = window:get_config_overrides()
		if overrides and overrides.colors then
			overrides.colors = nil
			window:set_config_overrides(overrides)
		end
		cleared[id] = true
	end
end

-- Status is a ●; only the states you act on (asking, errored, unread) get their own shape.
-- Label text belongs to identity.

---@return string colour, string marker, integer marker width in cells
local function status_style(status, detail, active, budget, unread)
	if status == "asking" then
		-- with room, name the tool: "?bash ..."
		if detail ~= "" and budget >= 20 then
			local tool = "?" .. detail:lower() .. " "
			return TAB_COLOURS.asking, tool, #tool
		end
		return TAB_COLOURS.asking, "?", 1
	end
	if status == "errored" then
		if detail ~= "" and budget >= 20 then
			local why = "!" .. detail:gsub("_", " ") .. " "
			return TAB_COLOURS.errored, why, #why
		end
		return TAB_COLOURS.errored, "!", 1
	end
	-- a usage limit turn waiting for its reset: say when it carries on
	if status == "parked" and budget >= 20 and detail:find("^resumes ") then
		local when = "◌" .. detail:sub(9) .. " "
		return TAB_COLOURS.parked, when, utf8.len(when)
	end
	-- ✓ is a reply you have not read: yellow while fresh, then warm amber or cold grey
	if status == "fresh" then
		if unread then
			return TAB_COLOURS.fresh, "✓", 1
		end
		status = "waiting"
	end
	if unread then
		return TAB_COLOURS[status] or TAB_COLOURS.waiting, "✓", 1
	end
	-- calm blue only for the pane on screen; see on_screen
	if status == "waiting" and active then
		return TAB_COLOURS.active, "", 0
	end
	return TAB_COLOURS[status] or TAB_COLOURS.waiting, "", 0
end

-- " 10: " not " 1: ", so a tenth tab cannot push every label one cell over
-- Fancy padding already spaces a tab from its neighbours, so no blanks around the label
-- and no colon: "5 ●✓" not " 5: ●✓ ". Retro has no padding and keeps them.
local function tab_prefix(index)
	return FANCY and (index .. " ") or (" " .. index .. ": ")
end
local TAB_TRAILER = FANCY and "" or " "

-- Words most of a window's topics share (the project name, "handover") tell no tab from
-- another, so the bar drops them; the pane's statusLine keeps the whole topic
local shared_words = {}
do
	local STOP = {}
	for word in ("the and for with from into onto your our you are was not but how why what"
		.. " when who via per its out off new all any can has had have this that than then"
		.. " them they over under about after before"):gmatch("%S+") do
		STOP[word] = true
	end

	local function core(word)
		return (word:lower():gsub("^%p+", ""):gsub("%p+$", ""))
	end

	-- session names are hyphenated (meiosim-coord), so a hyphen splits words too
	local WORD = "[^%s%-]+"

	-- Every tab asks for the same words on a heartbeat. Tab ids are unique
	-- across windows. Forget the batch on the next second or a tab count change.
	local batches, second = {}, nil

	---@return table<string, true> words in at least 3 labels and a quarter of them, plus
	---the workspace's name, which also drops words it begins (meiosimengine-8d)
	function shared_words.of(tabs)
		local first = is_windows and FANCY and tabs and tabs[1] and tabs[1].tab_id
		if first then
			local now = os.time()
			if now ~= second then
				batches, second = {}, now
			end
			local hit = batches[first]
			if hit and hit.count == #tabs then
				shared_words.workspace = hit.workspace
				return hit.words
			end
		end
		local seen, labels = {}, 0
		for _, tab in ipairs(tabs or {}) do
			for _, pane in ipairs(tab.panes or { tab.active_pane }) do
				local label = pane_label(pane)
				if label then
					labels = labels + 1
					local mine = {}
					for word in label:gmatch(WORD) do
						local c = core(word)
						if #c >= 3 and not STOP[c] and not mine[c] then
							mine[c] = true
							seen[c] = (seen[c] or 0) + 1
						end
					end
				end
			end
		end
		local shared = {}
		for word, n in pairs(seen) do
			if n >= 3 and n * 4 >= labels then
				shared[word] = true
			end
		end
		local ok, ws = pcall(wezterm.mux.get_active_workspace)
		shared_words.workspace = nil
		if ok and ws and #ws >= 3 and ws ~= "default" then
			shared_words.workspace = ws:lower()
			shared[shared_words.workspace] = true
		end
		if first then
			batches[first] = { count = #tabs, words = shared, workspace = shared_words.workspace }
		end
		return shared
	end

	---label without the shared words, each keeping the separator after it; whole if
	---nothing else would be left
	function shared_words.drop(label, shared)
		if shared == nil or next(shared) == nil then
			return label
		end
		local ws = shared_words.workspace
		local kept = {}
		for word, gap in label:gmatch("(" .. WORD .. ")([%s%-]*)") do
			local c = core(word)
			if not (shared[c] or (ws and shared[ws] and c:sub(1, #ws) == ws)) then
				table.insert(kept, word .. gap)
			end
		end
		local text = table.concat(kept):gsub("[%s%-]+$", "")
		return text ~= "" and text or label
	end
end

---Frame units one pane wants: dot + agent icon + space + label. Nil = no topic (costs a
---`+N`).
local function pane_demand(pane, terse, shared)
	local label = pane_label(pane)
	if label == nil then
		return nil
	end
	label = shared_words.drop(label, shared)
	return frame.width((terse and strip_filler(label) or label) .. late.agent_icon(pane))
		+ frame.glyph + frame.space
end

---Largest cap W with sum(min(demand, W)) <= budget (water-fill). One cap per tab so
---clipped labels clip at the same width.
---@param demands integer[] mutated: sorted in place
local function fill_cap(demands, budget)
	table.sort(demands)
	local left = #demands
	for _, want in ipairs(demands) do
		if budget < want * left then
			return math.floor(budget / left)
		end
		budget = budget - want
		left = left - 1
	end
	return SOLO_BUDGET * frame.char -- every topic in the tab fits whole
end

---Room for one tab's title, prefix included. Two limits: wezterm's cap, fancy_tab_bar.rs
---`pixel_width / num_tabs - 1.5 cells` (num_tabs counts the + button, binds whether or not
---the bar is full, ignores tab_max_width), and an even share of what the row has left
---after buttons and the right status; past that wezterm clips the last tabs.
---@return integer frame units
local function tab_ceiling(geom, ntabs)
	-- box_model.rs takes padding and border out of that cap too: 3 cells in all, measured
	-- against where wezterm cut the text (192px of a 257px share at 2x)
	local cap = geom.bar / (ntabs + 1) - 3 * frame.cell
	local row = geom.bar - WINDOW_BUTTON_CELLS - NEW_TAB_CELLS - geom.reserve
	-- slack for wezterm rounding the cell to whole pixels
	return math.floor(math.min(cap, row / ntabs - TAB_CHROME) - 0.3 * frame.cell)
end

---Tab's own name: text before TAB_GROUP_SEP, or a hand-typed title. "" for a save-layer
---pin. Separate because label_width prices every tab's name.
local function tab_group(pinned)
	pinned = pinned or ""
	local sep = pinned:find(TAB_GROUP_SEP, 1, true)
	if sep ~= nil then
		return (pinned:sub(1, sep - 1):gsub("^%s+", ""):gsub("%s+$", ""))
	end
	if pinned == "" then
		return ""
	end
	if pinned:find(AUTO_TITLE_MARK, 1, true) ~= nil or has_claude_glyph(pinned) then
		return "" -- a pin, not a name: the pane topics are fresher
	end
	return (pinned:gsub("^%s+", ""):gsub("%s+$", ""))
end

---What a tab spends before any label: its name, and the divider after it.
local function group_cost(pinned)
	local group = tab_group(pinned)
	return group ~= "" and frame.width(shorten(group, GROUP_LABEL) .. " │") or 0
end

---Every label a tab will draw, in cells it would like to have.
---@return integer[] demands
local function tab_demands(tab, shared)
	local panes = tab.panes or { tab.active_pane }
	if tab.active_pane ~= nil and tab.active_pane.is_zoomed then
		panes = { tab.active_pane } -- a zoomed tab draws one label whatever it contains
	end
	local demands = {}
	local terse = #panes > 1 -- format-tab-title drops filler verbs in a split
	for _, pane in ipairs(panes) do
		local want = pane_demand(pane, terse, shared)
		if want ~= nil then
			table.insert(demands, want)
		end
	end
	return demands
end

---One label width for this tab's panes. fancy: share within the tab, capped by
---tab_ceiling. retro: share across the window; overshoot by one cell and wezterm clamps
---every tab to `available / ntabs` at once. Both water-fill. See docs/cc-board.md.
---@param overhead integer frame units this row spends before any label: name, +N, zoom
---@return integer frame units per label, dot included; 0 when not even a terse row fits
---@param shared table<string, true>|nil shared_words.of(tabs)
local function label_width(tab, tabs, overhead, shared)
	local geom = tab_geometry[tab.tab_id]
	if geom == nil then
		-- first paint after reload precedes any status tick; claim room, not a bar of dots
		return SOLO_BUDGET * frame.char
	end
	local ntabs = (tabs ~= nil and #tabs > 0) and #tabs or math.max(1, geom.tabs or 1)
	local demands, room

	if FANCY then
		demands = tab_demands(tab, shared)
		local mine = math.max(1, #demands)
		local frame_text = frame.width(tab_prefix(tab.tab_index + 1) .. TAB_TRAILER)
		room = tab_ceiling(geom, ntabs) - frame_text - (mine - 1) * frame.glyph - (overhead or 0)
		if room < mine * frame.glyph then
			return 0
		end
	else
		-- every pane on the bar; this tab's overhead is already inside the sum
		demands = {}
		local npanes = 0
		room = geom.bar - geom.reserve - NEW_TAB_CELLS - WINDOW_BUTTON_CELLS - (ntabs - 1)
		for _, other in ipairs(tabs or {}) do
			local want = tab_demands(other, shared)
			npanes = npanes + math.max(1, #want)
			room = room - frame.width(tab_prefix(other.tab_index + 1) .. TAB_TRAILER)
				- group_cost(other.tab_title) - math.max(0, #want - 1) * frame.glyph
			for _, cells in ipairs(want) do
				table.insert(demands, cells)
			end
		end
		if room < npanes then
			return 0
		end
	end

	if #demands == 0 then
		return math.max(1, math.min(SOLO_BUDGET * frame.char, room))
	end
	return math.max(1, math.min(SOLO_BUDGET * frame.char, fill_cap(demands, room)))
end

-- Which model a pane runs, beside its status dot, from CC Agents (fonts/build.py): a shape
-- and a colour per model, the maker's logo for one without its own
do
	local CLAUDE, OPENAI, BOOK, STARS = "\u{100000}", "\u{100001}", "\u{100002}", "\u{100003}"
	local ICONS = {
		{ "fable", BOOK, "#f5c2e7" },
		{ "opus", CLAUDE, "#d97757" },
		{ "sonnet", CLAUDE, "#89b4fa" },
		{ "haiku", CLAUDE, "#94e2d5" },
		{ "astra", STARS, "#cdd6f4" },
		{ "^gpt", OPENAI, "#9399b2" },
	}

	---@return string glyph, "" for a pane that is not an agent or a model not yet reported
	---@return string|nil colour
	late.agent_icon = function(pane)
		local reg = digest_rows()[tostring(pane.pane_id)]
		local sid = reg and reg.sid ~= "" and reg.sid
		if not sid then
			local rec = read_pane_state(pane.pane_id)
			sid = rec and rec.sid ~= "" and rec.sid
		end
		local model = sid and read_context(sid).model
		if model then
			for _, icon in ipairs(ICONS) do
				if model:find(icon[1]) then
					return icon[2], icon[3]
				end
			end
		end
		if reg and reg.codex then
			return OPENAI, "#9399b2"
		end
		return ""
	end
end

late.format_tab = function(tab, tabs)
	local prefix = tab_prefix(tab.tab_index + 1)
	local pinned = tab.tab_title or ""
	local sep = pinned:find(TAB_GROUP_SEP, 1, true)
	-- a typed name without the separator still becomes the group
	local group = tab_group(pinned)

	local ok, formatted = pcall(function()
		-- is_active is only within its tab; calm colour and bold are for the pane on screen
		local on_screen = tab.is_active == true
		local shared = shared_words.of(tabs)
		local labels = {}
		local silent = 0
		for _, pane in ipairs(tab.panes or { tab.active_pane }) do
			local label, working, quiet = pane_label(pane)
			if label then
				local status, detail = pane_status(pane, working)
				local fg = pane_identity(pane.pane_id)
				local icon, icon_colour = late.agent_icon(pane)
				table.insert(labels, {
					text = shared_words.drop(label, shared),
					icon = icon,
					icon_colour = icon_colour,
					active = on_screen and pane.is_active,
					status = status,
					detail = detail,
					identity = fg,
					unread = pane_unread(pane.pane_id, status),
				})
			elseif quiet then
				silent = silent + 1 -- a pane that exists but has not said what it is
			end
		end
		if #labels == 0 then
			return nil
		end

		local zoomed = tab.active_pane.is_zoomed
		if zoomed then
			local label, working = pane_label(tab.active_pane)
			local status, detail = pane_status(tab.active_pane, working)
			local zfg = pane_identity(tab.active_pane.pane_id)
			local icon, icon_colour = late.agent_icon(tab.active_pane)
			labels = {
				{
					text = label and shared_words.drop(label, shared) or tab.active_pane.title or "",
					icon = icon,
					icon_colour = icon_colour,
					active = on_screen,
					status = status,
					detail = detail,
					identity = zfg,
					unread = pane_unread(tab.active_pane.pane_id, status),
				},
			}
		end

		local count = #labels
		local marks = (silent > 0 and not zoomed) and frame.width(" +" .. silent) or 0
		-- +N, name and zoom arrow come off the ceiling before water-filling, not per label
		local named = shorten(group, GROUP_LABEL)
		local overhead = marks + (zoomed and frame.width("⤢ ") or 0) + group_cost(pinned)
		local per = label_width(tab, tabs, overhead, shared)
		-- a name must not turn a zero budget into a one-cell label
		local name = (group ~= "" and per > 0) and named or ""
		-- terse row's leftover after one dot per pane and the space before a topic; it draws
		-- no dividers, so it gets back what label_width set aside for them
		local spare = per * count - count * frame.glyph - frame.space + (count - 1) * frame.glyph

		local items = {
			{ Attribute = { Intensity = "Normal" } },
			-- the lifted tab drops the index grey to 2:1, so DIM there
			{ Foreground = { Color = on_screen and "#9399b2" or TAB_COLOURS.index } },
			{ Text = zoomed and (prefix .. "⤢ ") or prefix },
		}
		if on_screen and late.pane_ground then
			table.insert(items, 1, { Background = {
				Color = late.pane_ground(tab.active_pane.pane_id) } })
		end

		if name ~= "" then
			-- index grey, bold: chrome, not one more pane
			table.insert(items, { Attribute = { Intensity = "Bold" } })
			table.insert(items, { Text = name })
			table.insert(items, { Attribute = { Intensity = "Normal" } })
			table.insert(items, { Foreground = { Color = TAB_COLOURS.divider } })
			table.insert(items, { Text = " │" })
		end

		if per == 0 or (count > 1 and per < SPLIT_LABEL * frame.char) then
			-- too tight: one glyph per pane
			for _, label in ipairs(labels) do
				local colour, marker =
					status_style(label.status, label.detail, label.active, 0, label.unread)
				table.insert(items, { Attribute = { Intensity = label.active and "Bold" or "Normal" } })
				table.insert(items, { Foreground = { Color = colour } })
				table.insert(items, { Text = marker ~= "" and marker or (label.active and "◆" or "●") })
			end
			if spare >= TERSE_LABEL * frame.char then
				-- one topic fits: name the pane that wants you most
				local pick = labels[1]
				for _, label in ipairs(labels) do
					if (NEED[label.status] or 0) > (NEED[pick.status] or 0) then
						pick = label
					end
				end
				table.insert(items, { Attribute = { Intensity = pick.active and "Bold" or "Normal" } })
				table.insert(items, { Foreground = { Color = pick.identity or TAB_COLOURS.waiting } })
				table.insert(items, { Text = " " .. frame.fit(strip_filler(pick.text), spare) })
			end
		else
			for i, label in ipairs(labels) do
				if i > 1 then
					table.insert(items, { Attribute = { Intensity = "Normal" } })
					table.insert(items, { Foreground = { Color = TAB_COLOURS.divider } })
					table.insert(items, { Text = "│" })
				end
				local text = (count > 1 or per < MIN_LABEL * frame.char) and strip_filler(label.text)
					or label.text
				local colour, marker =
					status_style(label.status, label.detail, label.active, per / frame.char, label.unread)
				if marker == "" then
					marker = label.active and "◆" or "●"
				end
				-- dot = status colour, logo = model colour, name = identity colour
				table.insert(items, { Attribute = { Intensity = label.active and "Bold" or "Normal" } })
				table.insert(items, { Foreground = { Color = colour } })
				table.insert(items, { Text = marker })
				if label.icon ~= "" then
					table.insert(items, { Foreground = { Color = label.icon_colour } })
					table.insert(items, { Text = label.icon })
				end
				table.insert(items, { Foreground = { Color = label.identity or TAB_COLOURS.waiting } })
				local lead = marker .. label.icon .. " "
				table.insert(items, { Text = " " .. frame.fit(text, per - frame.width(lead)) })
			end
		end

		table.insert(items, { Attribute = { Intensity = "Normal" } })
		if marks > 0 then
			-- untitled panes, so the count is never understated
			table.insert(items, { Foreground = { Color = TAB_COLOURS.divider } })
			table.insert(items, { Text = " +" .. silent })
		end
		table.insert(items, { Text = TAB_TRAILER })
		return wezterm.format(items)
	end)

	if ok and formatted then
		return formatted
	end
	local title = sep and group or (pinned:gsub(AUTO_TITLE_MARK, ""))
	if title == "" then
		title = tab.active_pane.title or ""
	end
	if title == "" then
		title = pane_dir(tab.active_pane) or "…"
	end
	local room = math.max(TERSE_LABEL * frame.char, label_width(tab, tabs, 0))
	return prefix .. frame.fit(title, room) .. TAB_TRAILER
end

-- wezterm reruns this for every tab on any title change from any pane in any workspace,
-- ~30 bar rebuilds a second with a dozen busy sessions, nearly all with nothing to redraw:
-- a spinner frame flipped (the bar only asks whether it spins) or a hidden pane retitled.
-- So the result is kept per tab against everything it reads. The second is in the key:
-- hook state, unread marks and ageing come from files memoised per second anyway, and the
-- status heartbeat forces a rebuild every second.
do
	local memo = {}

	local function title_of(title)
		return is_working(title) and "~" .. strip_glyph(title) or title
	end

	local function key_of(tab, tabs)
		local parts = { os.time(), tab.tab_index, tostring(tab.is_active), #tabs }
		local geom = tab_geometry[tab.tab_id]
		if geom then
			parts[#parts + 1] = geom.bar .. "/" .. geom.reserve .. "/" .. geom.tabs
		end
		-- A fancy tab's width depends on the tab count and its own panes.
		-- Let shared-word elision catch up on the next heartbeat on Windows,
		-- so a spinner doesn't walk every pane once for every tab.
		for _, t in ipairs(is_windows and FANCY and { tab } or tabs) do
			parts[#parts + 1] = t.tab_id .. "," .. (t.tab_title or "") .. ","
				.. tostring(t.is_active) .. "," .. tostring(t.active_pane.is_zoomed)
			for _, p in ipairs(t.panes or { t.active_pane }) do
				parts[#parts + 1] = p.pane_id .. "," .. tostring(p.is_active) .. ","
					.. title_of(p.title or "")
			end
		end
		return table.concat(parts, "\31")
	end

	wezterm.on("format-tab-title", function(tab, tabs)
		local key = key_of(tab, tabs)
		local hit = memo[tab.tab_id]
		if hit and hit.key == key then
			return hit.title
		end
		local title = late.format_tab(tab, tabs)
		memo[tab.tab_id] = { key = key, title = title }
		return title
	end)
end

-- ============================================================
-- Claude: address another session
-- LEADER+@ picks a live session by topic and types its SendMessage name at the cursor
-- (and clipboard). Bare name: a literal @ in the Claude prompt opens file mentions.
-- ============================================================
local peers_script = wezterm.home_dir .. "/.claude/bin/cc-peers"

-- a key that runs a cc-* script: unbound where they cannot run
local function fleet_key(binding)
	if POSIX then
		table.insert(config.keys, binding)
	end
end

-- quick-select: statusLine @name, session ids, file:line (defaults cover URLs, SHAs)
config.quick_select_patterns = {
	"@[a-z0-9][a-z0-9_.-]{1,48}",
	"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
	"[\\w./~-]+\\.\\w{1,6}:\\d+(?::\\d+)?",
}

local PEER_STATE_COLOURS = {
	busy = TAB_COLOURS.working,
	asking = TAB_COLOURS.asking,
	shell = TAB_COLOURS.fresh,
	idle = TAB_COLOURS.stale,
}

---@return table InputSelector choices, this pane's own session left out
local function claude_peer_choices(own_session)
	local ok, ran, stdout = pcall(wezterm.run_child_process, { peers_script, "--tsv" })
	if not ok or not ran then
		return {}
	end
	local choices = {}
	for line in stdout:gmatch("[^\n]+") do
		local name, session, state, _, dir, title =
			line:match("^([^\t]*)\t([^\t]*)\t([^\t]*)\t([^\t]*)\t([^\t]*)\t(.*)$")
		if name and name ~= "" and session ~= own_session then
			table.insert(choices, {
				id = name,
				label = wezterm.format({
					{ Foreground = { Color = TAB_COLOURS.asking } },
					{ Text = name },
					{ Foreground = { Color = PEER_STATE_COLOURS[state:match("^%a+") or ""] or TAB_COLOURS.stale } },
					{ Text = "  " .. state },
					{ Foreground = { Color = TAB_COLOURS.divider } },
					{ Text = "  " .. dir .. "  " },
					{ Foreground = { Color = TAB_COLOURS.active } },
					{ Text = title },
				}),
			})
		end
	end
	return choices
end

fleet_key({
	key = "@",
	mods = "LEADER",
	action = wezterm.action_callback(function(window, pane)
		local choices = claude_peer_choices(read_session_id(pane:pane_id()))
		if #choices == 0 then
			notify(window, "wezterm", "No other live fleet sessions")
			return
		end
		window:perform_action(
			act.InputSelector({
				title = "Fleet sessions",
				description = "Pick a session: its name is typed in at the cursor.",
				fuzzy = true,
				fuzzy_description = "session: ",
				choices = choices,
				action = wezterm.action_callback(function(win, target, id)
					if not id then
						return
					end
					-- not on every build
					pcall(function()
						win:copy_to_clipboard(id)
					end)
					target:send_text(id)
				end),
			}),
			pane
		)
	end),
})

-- ============================================================
-- Claude: the fleet
-- LEADER+; fuzzy-lists every live session in every workspace and jumps across the
-- workspace boundary. The right status counts what wants you elsewhere.
-- ============================================================
local board_script = wezterm.home_dir .. "/.claude/bin/cc-board"

local FLEET_GLYPH = {
	asking = { "⚠", TAB_COLOURS.asking },
	busy = { "◐", TAB_COLOURS.working },
	idle = { "✳", TAB_COLOURS.fresh },
	shell = { "›", TAB_COLOURS.stale },
}

-- unfiltered list opens on whatever wants you
local FLEET_WEIGHT = { asking = 4, busy = 3, idle = 2, shell = 1 }

-- dimmed past this when cc-board has no cache clock for the session; cc-fleet's default
local FLEET_STALE = 8 * 3600

---Time since your last prompt, in the width the picker can spare.
local function fleet_age(seconds)
	if seconds < 0 then
		return "never"
	elseif seconds < 90 then
		return "now"
	elseif seconds < 5400 then
		return string.format("%dm", seconds // 60)
	elseif seconds < 172800 then
		return string.format("%dh", seconds // 3600)
	end
	return string.format("%dd", seconds // 86400)
end

local function fleet_pad(text, width)
	if #text >= width then
		return text
	end
	return text .. string.rep(" ", width - #text)
end

---@return table rows, sorted: what wants you first, then most recently prompted
---cc-board, not cc-fleet: only the pane's screen tells finished from asking (~0.5s)
local function fleet_rows()
	local ok, ran, stdout = pcall(wezterm.run_child_process, { board_script, "--tsv", "--all" })
	if not ok or not ran then
		return {}
	end
	local rows = {}
	for line in stdout:gmatch("[^\n]+") do
		local f = {}
		for field in (line .. "\t"):gmatch("([^\t]*)\t") do
			table.insert(f, field)
		end
		-- ws, pane, name, kind, asks, idle, pct, title, last, identity colour, cache left
		local pane = tonumber(f[2])
		if pane and f[3] ~= "" then
			local asks = f[5] == "yes"
			table.insert(rows, {
				pane = pane,
				ws = f[1],
				name = f[3],
				kind = f[4],
				asks = asks,
				idle = tonumber(f[6]) or -1,
				pct = f[7],
				title = f[8],
				last = f[9],
				identity = (f[10] or ""):match("^#%x%x%x%x%x%x$"),
				cache_left = tonumber(f[11]) or -1,
				weight = asks and 5 or (FLEET_WEIGHT[f[4]] or 0),
			})
		end
	end

	table.sort(rows, function(a, b)
		if a.weight ~= b.weight then
			return a.weight > b.weight
		end
		-- never-prompted last within its state
		local ai = a.idle < 0 and math.huge or a.idle
		local bi = b.idle < 0 and math.huge or b.idle
		return ai < bi
	end)
	return rows
end

---@return table InputSelector choices, id = the pane to jump to
local function fleet_choices()
	local choices = {}
	for _, r in ipairs(fleet_rows()) do
		local marker, colour
		if r.asks then
			marker, colour = "⚠", TAB_COLOURS.asking
		else
			local glyph = FLEET_GLYPH[r.kind] or { "·", TAB_COLOURS.stale }
			marker, colour = glyph[1], glyph[2]
			local cold = r.cache_left == 0
				or (r.cache_left < 0 and (r.idle < 0 or r.idle >= FLEET_STALE))
			if r.kind == "idle" and cold then
				marker, colour = "·", TAB_COLOURS.stale
			end
		end
		local topic_colour = (marker == "·") and TAB_COLOURS.stale or TAB_COLOURS.active
		local label = {
			{ Foreground = { Color = colour } },
			{ Text = marker .. " " },
			{ Foreground = { Color = TAB_COLOURS.index } },
			{ Text = fleet_pad(r.ws, 13) },
			-- name in identity colour, glyph in status colour
			{ Foreground = { Color = r.identity or colour } },
			{ Text = fleet_pad(r.name, 19) },
			{ Foreground = { Color = TAB_COLOURS.index } },
			{ Text = fleet_pad(fleet_age(r.idle), 6) },
			{ Foreground = { Color = topic_colour } },
			{ Text = fleet_pad(r.title, 44) },
		}
		-- last line last, so fuzzy matching reaches it
		if r.last ~= "" then
			table.insert(label, { Foreground = { Color = r.asks and TAB_COLOURS.asking or TAB_COLOURS.divider } })
			table.insert(label, { Text = "▸ " .. r.last })
		end
		table.insert(choices, { id = tostring(r.pane), label = wezterm.format(label) })
	end
	return choices
end

---Focus a pane anywhere: mux activate, then raise its gui_window(). Not SwitchToWorkspace,
---which would repoint *this* window at a workspace that already has one. Switch only when
---the workspace has no window of its own.
local function fleet_jump(window, pane, pane_id)
	local target = wezterm.mux.get_pane(pane_id)
	if not target then
		notify(window, "wezterm", "That pane has gone")
		return
	end
	local ok, tab, mux_window = pcall(function()
		local t = target:tab()
		return t, t:window()
	end)
	if not ok or not mux_window then
		target:activate()
		return
	end

	local function land()
		pcall(function()
			tab:activate()
			target:activate()
			local gui = mux_window:gui_window()
			if gui then
				gui:focus()
			end
		end)
	end

	-- workspace first: the switch restores that workspace's own front tab, so a pane
	-- activated before it lands is overruled (toast clicks to another workspace did this)
	local workspace = mux_window:get_workspace()
	if workspace and workspace ~= window:active_workspace() then
		window:perform_action(act.SwitchToWorkspace({ name = workspace }), pane)
		wezterm.time.call_after(0.05, land)
	else
		land()
	end
end
late.jump = fleet_jump

-- Hand this pane's work over, choosing where it lands: beside this pane, a new tab, a new
-- pane in any other tab (the work often moves to the tab where that topic lives), or pasted
-- into an idle session. cc-handover builds the brief from the transcript and cc-note; a
-- new session replaces the old pane, which closes once it has stopped (a paste leaves it).
-- Handovers were typed prompts, ~5 a day, and donors went at a median 332k after 80 calls
-- above 300k (jevlab round 7). Tabs are ordered by title
-- words shared with this session, this workspace first. Kev ranking (cc-sort --rank) was
-- taken out on 2026-10-01: every LEADER+H paid its 1 s wait, and in handover-dest.jsonl no
-- pick ever went to a Kev-ranked tab. Every pick is logged there with the ranking it saw.
local handover_script = wezterm.home_dir .. "/.claude/bin/cc-handover"
local handover_log = wezterm.home_dir .. "/.cache/kev/handover-dest.jsonl"

local function title_words(text)
	local set = {}
	for w in (text or ""):lower():gmatch("[%w]+") do
		if #w > 3 then
			set[w] = true
		end
	end
	return set
end

local function shared_words(a, b)
	local n = 0
	for w in pairs(a) do
		if b[w] then
			n = n + 1
		end
	end
	return n
end

-- a tab title led by a status glyph was pinned by the save layer, not typed by you
local function typed_title(t)
	if not t or t == "" then
		return ""
	end
	local ok, cp = pcall(utf8.codepoint, t, 1)
	if ok and cp and cp >= 0x2000 then
		return ""
	end
	return t
end

-- Why cc-handover failed: its last stderr line, the die. The first is its cache note,
-- which was all a failed LEADER+H showed and read as advice (2026-11-23)
local function handover_why(stderr)
	local why
	for line in tostring(stderr or ""):gmatch("[^\n]+") do
		why = line
	end
	return why or "cc-handover exited non-zero"
end

local function run_handover(window, pane_id, args)
	-- cc-handover calls cc-roster, cc-spawn and jq by name; the GUI's PATH has none of them
	local cmd = string.format(
		'PATH="$HOME/.claude/bin:$HOME/.local/bin:/opt/homebrew/bin:$PATH" \'%s\' %d %s',
		handover_script, pane_id, args)
	local ok, ran, stdout, stderr = pcall(wezterm.run_child_process, { LOGIN_SHELL, "-lc", cmd })
	if ok and ran then
		notify(window, "Handed over", stdout:match("[^\n]+") or "")
		return
	end
	local why = handover_why(stderr)
	-- handed over already (a --keep source): to its successor rather than a second one
	local successor = tonumber(why:match("already handed over to .- %(pane (%d+)%)"))
	if successor then
		fleet_jump(window, window:active_pane(), successor)
		notify(window, "Already handed over", why:gsub("^cc%-handover: ", ""), true)
	else
		notify(window, "Handover failed", why, true)
	end
end

fleet_key({
	key = "H",
	mods = "LEADER",
	action = wezterm.action_callback(function(window, pane)
		local here = pane:pane_id()
		local rows, by_pane, me = fleet_rows(), {}, nil
		for _, r in ipairs(rows) do
			by_pane[r.pane] = r
			if r.pane == here then
				me = r
			end
		end
		local mine = title_words(me and (me.title .. " " .. me.last) or "")
		local ok_tab, here_tab = pcall(function()
			return pane:tab():tab_id()
		end)
		local active_ws = window:active_workspace()
		local tabs = {}
		for _, mw in ipairs(wezterm.mux.all_windows()) do
			local ws = mw:get_workspace()
			for idx, tab in ipairs(mw:tabs()) do
				if not (ok_tab and tab:tab_id() == here_tab) then
					local names, text, first = {}, typed_title(tab:get_title()), nil
					for _, p in ipairs(tab:panes()) do
						first = first or p:pane_id()
						local r = by_pane[p:pane_id()]
						if r then
							table.insert(names, r.name)
							text = text .. " " .. r.title
						end
					end
					if first then
						table.insert(tabs, {
							id = tab:tab_id(), ws = ws, idx = idx, first = first, names = names,
							title = typed_title(tab:get_title()),
							score = shared_words(mine, title_words(text)) + (ws == active_ws and 0.5 or 0),
						})
					end
				end
			end
		end
		local by = "words"
		table.sort(tabs, function(a, b)
			return a.score > b.score
		end)

		local choices = {
			{ id = "here", label = "Beside this pane (new session)" },
			{ id = "tab", label = "New tab (new session)" },
		}
		for _, t in ipairs(tabs) do
			local label = string.format("%s · tab %d%s · %s", t.ws, t.idx,
				t.title ~= "" and (" · " .. t.title) or "",
				#t.names > 0 and table.concat(t.names, ", ") or "no sessions")
			table.insert(choices, { id = "in:" .. t.first, label = "New pane in " .. label })
		end
		for _, r in ipairs(rows) do
			-- warm only: pasting wakes the session, and a cold one pays for its context again
			if r.pane ~= here and r.kind == "idle" and not r.asks and r.cache_left > 0 then
				table.insert(choices, { id = "to:" .. r.pane,
					label = string.format("Paste into %s · %s", r.name, r.title) })
			end
		end

		window:perform_action(
			act.InputSelector({
				title = "Hand over " .. (me and me.name or "this pane") .. " to",
				fuzzy = true,
				fuzzy_description = "hand over to: ",
				choices = choices,
				action = wezterm.action_callback(function(win, _, id)
					if not id then
						return
					end
					local rank = 0
					for k, c in ipairs(choices) do
						if c.id == id then
							rank = k
						end
					end
					local f = io.open(handover_log, "a")
					if f then
						f:write(string.format(
							'{"ts":%d,"from":"%s","dest":"%s","rank":%d,"n":%d,"by":"%s"}\n',
							os.time(), me and me.name or "", id, rank, #choices, by))
						f:close()
					end
					local kind, target = id:match("^(%a+):?(%d*)$")
					if kind == "here" then
						run_handover(win, here, "--new --right")
					elseif kind == "tab" then
						run_handover(win, here, "--new --new-tab")
					elseif kind == "in" then
						run_handover(win, here, "--new --in " .. target)
					elseif kind == "to" then
						run_handover(win, here, "--to " .. target)
					end
				end),
			}),
			pane
		)
	end),
})

-- LEADER+G: gather this tab. Every session on the tab, this one included, handed into a
-- fresh session beside this pane: no picker. cc-handover then types `!ccx` there unsent,
-- and Enter on it closes the sources once the brief has landed
do
	local function run_gather(window, here, args)
		local cmd = string.format(
			'WEZTERM_PANE=%d PATH="$HOME/.claude/bin:$HOME/.local/bin:/opt/homebrew/bin:$PATH" '
				.. "'%s' %s",
			here, handover_script, args)
		local ok, ran, stdout, stderr =
			pcall(wezterm.run_child_process, { LOGIN_SHELL, "-lc", cmd })
		if ok and ran then
			notify(window, "Gathered", stdout:match("[^\n]+") or "")
		else
			notify(window, "Gather failed", handover_why(stderr), true)
		end
	end

	fleet_key({
		key = "G",
		mods = "LEADER",
		action = wezterm.action_callback(function(window, pane)
			local here = pane:pane_id()
			local by_pane = {}
			for _, r in ipairs(fleet_rows()) do
				by_pane[r.pane] = r
			end
			local me, others = by_pane[here], {}
			local ok = pcall(function()
				for _, p in ipairs(pane:tab():panes()) do
					local r = by_pane[p:pane_id()]
					if r and p:pane_id() ~= here then
						table.insert(others, r.name)
					end
				end
			end)
			if not ok or #others == 0 or (#others == 1 and not me) then
				notify(window, "wezterm", "Nothing to gather: one session on this tab")
				return
			end
			run_gather(window, here, (me and (here .. " .tab") or ".tab") .. " --new --right")
		end),
	})
end

-- Straight to the next pane waiting on you, no picker. Waiting is cc-board's asks: a dialog,
-- or Kev's verdict that the final reply needs you (jevlab stop-asks; the "?" rule when Kev
-- is down). Blocked stops used to wait as long as finished ones (median 2.7 vs 3.0 min),
-- 42% of them while you prompted other sessions. Order is the picker's, most recently
-- prompted first, so a warm prompt cache gets answered first. Pressing again skips panes
-- this cycle already visited; the cycle restarts once none is left.
local focus_seen = {}
fleet_key({
	key = "f",
	mods = "LEADER",
	action = wezterm.action_callback(function(window, pane)
		local here = pane:pane_id()
		local waiting = {}
		for _, r in ipairs(fleet_rows()) do
			if r.asks and r.pane ~= here then
				table.insert(waiting, r)
			end
		end
		if #waiting == 0 then
			focus_seen = {}
			notify(window, "wezterm", "Nothing is waiting on you")
			return
		end
		local pick
		for _, r in ipairs(waiting) do
			if not focus_seen[r.pane] then
				pick = r
				break
			end
		end
		if not pick then
			focus_seen = {}
			pick = waiting[1]
		end
		focus_seen[pick.pane] = true
		fleet_jump(window, pane, pick.pane)
	end),
})

-- The toasts, after the fact: `wz notify` logs `epoch\tpane\trank\ttitle\tsid\tbody` per
-- toast (older lines stop at title), rank being Kev's 0-1 of how much it matters.
-- One you have not been on the pane since counts toward LEADER+t's score, which also orders
-- the toast stack; LEADER+T goes to the newest, and again within a few seconds to the one
-- before it. Either way the toast closes once you are on its pane
local NOTIFY_LOG = wezterm.home_dir .. "/.claude/cache/notify-log"
local NOTIFY_RECENT = 3 * 3600 -- older toasts are history, not news
local NOTIFY_RANK_DEFAULT = 0.5 -- a toast raised without Kev's say
local NOTIFY_STEP_SECONDS = 8 -- LEADER+T pressed again within this walks further back

---@return table toasts with a live pane, newest first: { at, pane, rank, title, seen_at }.
--- A toast whose session handed over is on its furthest live successor's pane, seen_at
--- being when you were last on the source before the handover
local function recent_toasts()
	local out, now = {}, os.time()
	local succession
	-- get_pane raises for a pane that has closed, rather than returning nil
	local function alive(id)
		local ok, p = pcall(wezterm.mux.get_pane, id)
		return ok and p ~= nil
	end
	-- cc-handover's `epoch, src_sid, src_pane, dst_sid, dst_pane, src_seen`, as src sid ->
	-- the last handover from it
	local function read_succession()
		local map = {}
		local file = io.open(wezterm.home_dir .. "/.claude/fleet/succession", "r")
		if not file then
			return map
		end
		for line in file:lines() do
			local src, dst, pane, seen =
				line:match("^%d+\t([^\t]+)\t[^\t]*\t([^\t]+)\t(%d+)\t?(%d*)")
			if src then
				map[src] = { sid = dst, pane = tonumber(pane), seen = tonumber(seen) or 0 }
			end
		end
		file:close()
		return map
	end
	local function heir(sid)
		succession = succession or read_succession()
		local found, seen
		local hop = succession[sid]
		seen = hop and hop.seen or 0
		for _ = 1, 8 do
			if not hop then
				break
			end
			if alive(hop.pane) and read_session_id(hop.pane) == hop.sid then
				found = hop.pane
			end
			hop = succession[hop.sid]
		end
		return found, seen
	end
	local file = io.open(NOTIFY_LOG, "r")
	if not file then
		return out
	end
	for line in file:lines() do
		local at, pane, rank, title, sid =
			line:match("^(%d+)\t(%d+)\t([^\t]*)\t([^\t]*)\t?([^\t]*)")
		at = tonumber(at)
		pane = tonumber(pane)
		local seen_at = 0
		if at and now - at <= NOTIFY_RECENT then
			local known = sid ~= "" and sid ~= "-"
			-- a pane id outlives its session: one now holding another is not that toast's
			if not alive(pane) or (known and read_session_id(pane) ~= sid) then
				if known then
					pane, seen_at = heir(sid)
				else
					pane = nil
				end
			end
			if pane then
				table.insert(out, 1, {
					at = at,
					pane = pane,
					rank = tonumber(rank) or NOTIFY_RANK_DEFAULT,
					title = title,
					seen_at = seen_at,
				})
			end
		end
	end
	file:close()
	return out
end

-- LEADER+t, Kev's pick, and the order of the toast stack: one score per pane, from what is
-- already on disk. The merged pane state, Kev's verdict and rank on its last reply
-- (stop-asks, `verdict\tp\tepoch\tuuid\trank`), unread, an unseen toast's rank, age,
-- cache. Nothing is asked of Kev, so it is instant and the same state always gives the same
-- order. Pressing again within PICK_STEP_SECONDS walks down that list. While toasts are up
-- it is written to PICK_FILE every PICK_PUBLISH_SECONDS, and a new toast asks for it at once
-- with a `pick` action, so cc-toast stacks in this order
do
	local KEV_ASKS = wezterm.home_dir .. "/.cache/kev/asks/"
	local PICK_STEP_SECONDS = 8
	local PICK_NOTE_SECONDS = 4
	local PICK_RANK_DEFAULT = 0.3 -- a reply Kev never ranked: Kev down, or before ranks existed
	local pick = { at = 0, list = {}, step = 0 }

	local function verdict_of(sid)
		local file = io.open(KEV_ASKS .. sid, "r")
		if not file then
			return nil
		end
		local line = file:read("*line") or ""
		file:close()
		local v, p, at, rank = line:match("^(%a+)\t([%d.]+)\t(%d+)\t[^\t]*\t?([%d.]*)")
		if not v then
			return nil
		end
		return { verdict = v, p = tonumber(p) or 0, at = tonumber(at) or 0, rank = tonumber(rank) }
	end

	---@return table every pane worth a look, best first: { pane, score, why, at }
	local function kev_ranking(here)
		local out, now = {}, os.time()
		-- the unseen toast that matters most per pane: a push or a usage limit can say more
		-- than the state does, and one from a pane with no session still counts
		local toast = {}
		for _, t in ipairs(recent_toasts()) do
			local seen = (left_at[tostring(t.pane)] or 0) > t.at or t.seen_at >= t.at
			if not seen and (toast[t.pane] == nil or t.rank > toast[t.pane].rank) then
				toast[t.pane] = t
			end
		end
		-- a copy: digest_rows is memoised for every other reader this second
		local rows = {}
		for id, reg in pairs(digest_rows()) do
			rows[id] = reg
		end
		-- a pane can need you without being in the registry; so can one with only a toast
		local needs_panes = late.needs_panes or {}
		for pane_id in pairs(toast) do
			rows[tostring(pane_id)] = rows[tostring(pane_id)] or { sid = "", seen = 0 }
		end
		for pane_id in pairs(needs_panes) do
			rows[tostring(pane_id)] = rows[tostring(pane_id)] or { sid = "", seen = 0 }
		end
		for id, reg in pairs(rows) do
			local pane_id = tonumber(id)
			local ok, live = pcall(wezterm.mux.get_pane, pane_id)
			if pane_id ~= here and ok and live then
				local status, detail = pane_status({ pane_id = pane_id }, false)
				local k = reg.sid ~= "" and verdict_of(reg.sid) or nil
				local score, why
				local needs = needs_panes[pane_id]
				if needs then
					score, why = 1.1, needs ~= "" and ("needs you: " .. needs) or "needs you"
				elseif status == "asking" then
					score, why = 1.0, detail ~= "" and ("asking: " .. detail) or "asking"
				elseif status == "errored" then
					score, why = 0.8, "errored" .. (detail ~= "" and (": " .. detail) or "")
				elseif status ~= "working" and status ~= "parked" then
					if k and k.verdict == "blocked" then
						score, why = 0.55 + 0.4 * k.p, "waiting on you"
					else
						local unread = pane_unread(pane_id, status)
						score = (unread and 0.3 or 0.05) + 0.4 * ((k and k.rank) or PICK_RANK_DEFAULT)
						why = unread and "finished, unread" or "finished"
					end
				end
				local t = toast[pane_id]
				if t and t.rank > (score or 0) then
					score, why = t.rank, t.title ~= "" and t.title or "unseen toast"
				end
				if score then
					local at = math.max(reg.seen or 0, k and k.at or 0, t and t.at or 0)
					-- a day halves it: yesterday's finish should not outrank this hour's. Not a
					-- need: it stands until cleared
					if not needs then
						score = score / (1 + math.max(0, now - at) / 86400)
					end
					if status == "stale" and not needs then
						score = score * 0.85 -- cold: as worth reading, dearer to answer
					end
					table.insert(out, { pane = pane_id, score = score, why = why, at = at })
				end
			end
		end
		table.sort(out, function(a, b)
			if a.score ~= b.score then
				return a.score > b.score
			end
			if a.at ~= b.at then
				return a.at > b.at
			end
			return a.pane < b.pane
		end)
		return out
	end

	local function pick_name(pane_id)
		local p = wezterm.mux.get_pane(pane_id)
		local title = p and p:get_title() or ""
		title = strip_glyph(title)
		if utf8.len(title) and utf8.len(title) > 28 then
			title = title:sub(1, utf8.offset(title, 28) - 1) .. "…"
		end
		return title ~= "" and title or ("pane " .. pane_id)
	end

	-- Every pane, the one you are on included: its toast is in the stack until you look.
	-- `#epoch\tfrom <pane>`, then `i\tpane\tscore\twhy\tname` best first
	local PICK_FILE = wezterm.home_dir .. "/.claude/cache/kev-pick"
	local PICK_PUBLISH_SECONDS = 2
	local TOAST_SLOTS = wezterm.home_dir .. "/.claude/cache/cc-toast"
	local published = 0
	late.pick = function(pane)
		local file = io.open(PICK_FILE .. ".tmp", "w")
		if not file then
			return
		end
		published = os.time()
		file:write(string.format("#%d\tfrom %d\n", published, pane:pane_id()))
		for i, r in ipairs(kev_ranking(nil)) do
			local why = r.why:gsub("[\t\n]", " ")
			file:write(string.format("%d\t%d\t%.3f\t%s\t%s\n", i, r.pane, r.score or 0, why,
				pick_name(r.pane)))
		end
		file:close()
		if not os.rename(PICK_FILE .. ".tmp", PICK_FILE) then
			if not os.remove(PICK_FILE) or not os.rename(PICK_FILE .. ".tmp", PICK_FILE) then
				wezterm.log_error("pick rename failed")
			end
		end
	end
	-- from the fast tick: a read_dir, and the ranking only while a toast is up
	late.publish_pick = function(pane)
		if os.time() - published < PICK_PUBLISH_SECONDS then
			return
		end
		local ok, slots = pcall(wezterm.read_dir, TOAST_SLOTS)
		if ok and type(slots) == "table" and #slots > 0 then
			late.pick(pane)
		else
			published = os.time()
		end
	end

	fleet_key({
		key = "t",
		mods = "LEADER",
		action = wezterm.action_callback(function(window, pane)
			local here, now = pane:pane_id(), os.time()
			if now - pick.at > PICK_STEP_SECONDS or #pick.list == 0 then
				pick.list, pick.step = kev_ranking(here), 0
			end
			pick.at = now
			-- step to the next pane still there that is not the one you are on
			for _ = 1, #pick.list do
				pick.step = pick.step % #pick.list + 1
				local r = pick.list[pick.step]
				if r.pane ~= here and wezterm.mux.get_pane(r.pane) then
					pick_note = {
						text = string.format(" t %d/%d %s: %s ", pick.step, #pick.list,
							pick_name(r.pane), r.why),
						until_at = now + PICK_NOTE_SECONDS,
					}
					fleet_jump(window, pane, r.pane)
					return
				end
			end
			notify(window, "wezterm", "Nothing to look at: every session is working or gone")
		end),
	})
end

local toast_back = { at = 0, step = 0 }
fleet_key({
	key = "T",
	mods = "LEADER",
	action = wezterm.action_callback(function(window, pane)
		local here, now = pane:pane_id(), os.time()
		-- one per pane, so stepping back is pane to pane; not filtered by here, which moves
		local toasts, have = {}, {}
		for _, t in ipairs(recent_toasts()) do
			if not have[t.pane] then
				have[t.pane] = true
				table.insert(toasts, t)
			end
		end
		local step = 1
		if #toasts == 0 then
			step = 0
		elseif now - toast_back.at <= NOTIFY_STEP_SECONDS then
			step = toast_back.step % #toasts + 1
		elseif toasts[1] and toasts[1].pane == here then
			step = 2
		end
		if not toasts[step] or toasts[step].pane == here then
			notify(window, "wezterm", "No recent toasts")
			return
		end
		toast_back.at, toast_back.step = now, step
		fleet_jump(window, pane, toasts[step].pane)
	end),
})

fleet_key({
	key = ";",
	mods = "LEADER",
	action = wezterm.action_callback(function(window, pane)
		local choices = fleet_choices()
		if #choices == 0 then
			notify(window, "wezterm", "No live Claude sessions")
			return
		end
		window:perform_action(
			act.InputSelector({
				title = "Claude fleet",
				description = "Every live session, anywhere. ⚠ is waiting on you; dimmed: cache cold, an hour since its reply.",
				fuzzy = true,
				fuzzy_description = "jump to: ",
				choices = choices,
				action = wezterm.action_callback(function(win, target, id)
					if id then
						fleet_jump(win, target, tonumber(id))
					end
				end),
			}),
			pane
		)
	end),
})

-- Status computed once per 3s for all windows; each window counts the panes it cannot see
-- (counts per window, since "here" differs).
local fleet_panes = { at = 0, rows = {} }
local fleet_counts = {} -- window id -> counts, recomputed when fleet_panes moves

---cc-note flags per sid; `mute` keeps a session out of the elsewhere counts and the chime,
---`needs` feeds "needs you". Re-read every 3s.
local notes_flags = {}
local notes_at = 0

local function load_notes()
	local now = os.time()
	if now - notes_at < 3 then
		return
	end
	notes_at = now
	local fresh, needs = {}, {}
	local file = io.open(wezterm.home_dir .. "/.claude/fleet/notes.tsv", "r")
	if file then
		for line in file:lines() do
			-- sid, updated_at, flags, progress, status
			local sid, flags, says = line:match("^([^\t]+)\t[^\t]*\t([^\t]*)\t[^\t]*\t?([^\t]*)")
			if sid and flags then
				fresh[sid] = flags
				if flags:find("needs", 1, true) then
					needs[sid] = says ~= "-" and says or ""
				end
			end
		end
		file:close()
	end
	notes_flags = fresh
	late.needs = needs -- sid -> what it needs
end

---@return boolean true when this pane's session carries `flag`
local function pane_flagged(pane_id, flag)
	local sid = read_session_id(pane_id)
	if not sid then
		return false
	end
	local flags = notes_flags[sid]
	if not flags then
		return false
	end
	return flags:find(flag, 1, true) ~= nil
end

local function pane_muted(pane_id)
	return pane_flagged(pane_id, "mute")
end

local function fleet_scan()
	local now = os.time()
	if now - fleet_panes.at < 3 then
		return fleet_panes
	end
	load_notes()
	local rows, needs_panes = {}, {}
	pcall(function()
		for _, mux_window in ipairs(wezterm.mux.all_windows()) do
			for _, tab in ipairs(mux_window:tabs()) do
				for _, p in ipairs(tab:panes()) do
					local id = p:pane_id()
					-- via pane_status so counts cannot disagree with the tab bar. Windows titles
					-- an untitled pane by snapshotting every process (~7ms a pane, 370ms a
					-- scan at 53 panes), and only a Claude pane has a spinner to read
					local claude = not is_windows or digest_rows()[tostring(id)] ~= nil
						or read_pane_state(id) ~= nil
					local title = claude and p:get_title() or ""
					local status = pane_status({ pane_id = id }, is_working(title))
					-- an error on a cold session can never clear (it is never resumed), so it
					-- stops alarming from elsewhere; its own tab still shows it. Unknown = cold
					local stuck = false
					if status == "errored" then
						local sid = read_session_id(id)
						local cold_at = sid and cache_cold_at(sid)
						stuck = cold_at == nil or now >= cold_at
					end
					local needs = pane_flagged(id, "needs")
					if needs then
						needs_panes[id] = late.needs[read_session_id(id)] or ""
					end
					table.insert(rows, {
						id = id,
						needs = needs,
						muted = pane_muted(id) or stuck,
						status = status,
					})
				end
			end
		end
	end)
	fleet_panes = { at = now, rows = rows }
	-- for LEADER+t, defined above this and so blind to these locals; pane id -> what it needs
	late.needs_panes = needs_panes
	return fleet_panes
end

attention_elsewhere = function(window)
	local scan = fleet_scan()
	local wid = window:window_id()
	local counts = fleet_counts[wid]
	if counts and counts.at == scan.at then
		return counts
	end
	counts = { at = scan.at, errored = 0, asking = 0, fresh = 0, needs = 0 }
	fleet_counts[wid] = counts

	local here = {}
	local ok = pcall(function()
		for _, tab in ipairs(window:mux_window():tabs()) do
			for _, p in ipairs(tab:panes()) do
				here[p:pane_id()] = true
			end
		end
	end)
	if not ok then
		return counts
	end

	for _, row in ipairs(scan.rows) do
		-- `needs` counts here too: being on screen does not discharge it
		if row.needs then
			counts.needs = counts.needs + 1
		end
		if not here[row.id] and not row.muted then
			if counts[row.status] ~= nil then
				counts[row.status] = counts[row.status] + 1
			end
		end
	end
	return counts
end

-- ============================================================
-- The chime: the only push in this config. OFF (CHIME_ENABLED) because a third
-- notification channel teaches you to ignore all of them.
local CHIME_ENABLED = false
local CHIME_AFTER = 15 * 60
local chime_dir = wezterm.home_dir .. "/.claude/cache/cc-chimed"
local chime_at = 0
local chime_dir_made = false

-- not waiting: too common, it would be noise
local CHIME_STATES = { asking = true, errored = true }

---One chime per episode, keyed by the state record's epoch so reblocking re-arms it and a
---reload does not. True when already chimed.
local function chime_marked(pane_id, epoch)
	local path = chime_dir .. "/" .. pane_id
	local file = io.open(path, "r")
	if file then
		local was = file:read("*line")
		file:close()
		if was == tostring(epoch) then
			return true
		end
	end
	local out = io.open(path, "w")
	if not out then
		return true -- cannot record it, so do not risk chiming every thirty seconds
	end
	out:write(tostring(epoch))
	out:close()
	return false
end

chime_overdue = function(window)
	if not (CHIME_ENABLED and POSIX) then
		return
	end
	local now = os.time()
	if now - chime_at < 30 then
		return
	end
	chime_at = now

	-- One window per pass, claimed by mkdir (atomic, fails if present). Not os.rename:
	-- POSIX rename overwrites, so every caller wins. Not lowest window id: it may not be
	-- ticking. Time-bucketed so claims expire; cleanup is the bucket before last.
	if not chime_dir_made then
		-- the claim below is a plain mkdir, which fails for ever without its parent
		chime_dir_made = wezterm.run_child_process({ "/bin/mkdir", "-p", chime_dir })
	end
	local bucket = math.floor(now / 30)
	local claimed = wezterm.run_child_process({ "/bin/mkdir", chime_dir .. "/.pass-" .. bucket })
	if not claimed then
		return
	end
	wezterm.background_child_process({ "/bin/rm", "-rf", chime_dir .. "/.pass-" .. (bucket - 2) })

	for _, mux_window in ipairs(wezterm.mux.all_windows()) do
		for _, tab in ipairs(mux_window:tabs()) do
			for _, p in ipairs(tab:panes()) do
				local id = p:pane_id()
				-- pane_status, not the raw record: it drops an ask Esc left behind and
				-- sees the registry's dialog, which no hook writes
				local spinning = is_working(p:get_title() or "")
				local status, detail = pane_status({ pane_id = id }, spinning)
				local since
				if CHIME_STATES[status] then
					local rec, reg = read_pane_state(id), digest_rows()[tostring(id)]
					since = (rec ~= nil and rec.state == status and rec.at)
						or (reg ~= nil and reg.seen)
				end
				if since and not pane_muted(id) and now - since >= CHIME_AFTER then
					if not chime_marked(id, since) then
						local mins = math.floor((now - since) / 60)
						local who = strip_glyph(p:get_title() or "")
						if who == "" then
							who = "pane " .. id
						end
						local why = (detail or ""):gsub("_", " ")
						local title, body
						if status == "errored" then
							title = who .. " died on " .. (why ~= "" and why or "an api error")
							body = string.format("%dm ago, and it is not coming back on its own", mins)
						else
							title = who .. " is still asking"
							body = string.format("%dm%s", mins, why ~= "" and (" · " .. why) or "")
						end
						notify(window, title, body, true)
					end
				end
			end
		end
	end
end

-- ============================================================
-- Claude: the workspace board (LEADER+b, cc-board; see docs/cc-board.md)
-- Left split of the leftmost pane, zoomed (settled, see CLAUDE.md); in place if the tab has
-- nothing live. Press again to close.
-- ============================================================
local BOARD_TITLE = "▤ board"

local function board_in_tab(tab)
	for _, p in ipairs(tab:panes()) do
		local ok, title = pcall(function()
			return p:get_title()
		end)
		if ok and title == BOARD_TITLE then
			return p
		end
	end
	return nil
end

-- ============================================================
-- Fleet: switch workspace (LEADER+w), with per-state counts, top topic, branch + dirty.
-- Alt-tab order (MRU, current last), deliberately not ranked by need: a list that
-- reorders between presses cannot be learned. No forks and no screen reads; git comes from
-- a background snapshot.
-- ============================================================

-- NEED order. "ended" split from stale: an exited session is a pane to close.
local WS_STATES = {
	{ key = "errored", glyph = "!", colour = TAB_COLOURS.errored },
	{ key = "asking", glyph = "⚠", colour = TAB_COLOURS.asking },
	{ key = "fresh", glyph = "✓", colour = TAB_COLOURS.fresh },
	{ key = "waiting", glyph = "✳", colour = TAB_COLOURS.waiting },
	{ key = "parked", glyph = "◌", colour = TAB_COLOURS.parked },
	{ key = "working", glyph = "◐", colour = TAB_COLOURS.working },
	{ key = "stale", glyph = "·", colour = TAB_COLOURS.stale },
	{ key = "unknown", glyph = "?", colour = TAB_COLOURS.unknown },
	{ key = "ended", glyph = "›", colour = TAB_COLOURS.stale },
}

local WS_NAME_W = 18
local WS_COUNT_W = 9
-- Keep the usual column width. ws_pad allows overflow if all states occur.
local WS_STATE_W = 24
local WS_GIT_W = 22

---fleet_pad counts bytes; glyph columns track their own cell width and pad with this,
---never to zero.
local function ws_pad(used, target)
	return string.rep(" ", math.max(1, target - used))
end

-- in a file, not memory: a config reload would reset it
local ws_mru_path = wezterm.home_dir .. "/.claude/cache/wezterm-mru"
local WS_MRU_MAX = 40
local ws_mru

local function ws_mru_read()
	if ws_mru ~= nil then
		return ws_mru
	end
	ws_mru = {}
	local file = io.open(ws_mru_path, "r")
	if file then
		for line in file:lines() do
			if line ~= "" then
				table.insert(ws_mru, line)
			end
		end
		file:close()
	end
	return ws_mru
end

---Writes only when the front changes: runs every status tick
ws_touch = function(ws)
	if ws == nil or ws == "" then
		return
	end
	local list = ws_mru_read()
	if list[1] == ws then
		return
	end
	for i, name in ipairs(list) do
		if name == ws then
			table.remove(list, i)
			break
		end
	end
	table.insert(list, 1, ws)
	while #list > WS_MRU_MAX do
		table.remove(list)
	end
	local file = io.open(ws_mru_path, "w")
	if file then
		file:write(table.concat(list, "\n") .. "\n")
		file:close()
	end
end

---One dir per workspace: its first pane's cwd
local function workspace_dirs()
	local dirs = {}
	pcall(function()
		for _, mux_window in ipairs(wezterm.mux.all_windows()) do
			local ws = mux_window:get_workspace()
			if ws and dirs[ws] == nil then
				for _, tab in ipairs(mux_window:tabs()) do
					for _, p in ipairs(tab:panes()) do
						local got, cwd = pcall(function()
							return p:get_current_working_dir()
						end)
						if got and cwd then
							dirs[ws] = cwd.file_path or (tostring(cwd):gsub("^file://[^/]*", ""))
							break
						end
					end
					if dirs[ws] then
						break
					end
				end
			end
		end
	end)
	return dirs
end

local ws_git_path = wezterm.home_dir .. "/.claude/cache/wezterm-git"

-- A block, as the main chunk is at Lua's 200-local limit
do
	-- $1 cache, rest dirs. Temp file + mv so a reader never sees half a snapshot.
	local WS_GIT_SNAPSHOT = [[
out=$1
shift
mkdir -p "${out%/*}" 2>/dev/null
tmp="$out.$$"
: >"$tmp"
for dir in "$@"; do
	branch=$(git -C "$dir" rev-parse --abbrev-ref HEAD 2>/dev/null) || continue
	[ -n "$branch" ] || continue
	# no index.lock: a session committing in this repo at the same moment would fail on it
	dirty=$(git --no-optional-locks -C "$dir" status --porcelain 2>/dev/null | wc -l | tr -d ' ')
	printf '%s\t%s\t%s\n' "$dir" "$branch" "$dirty" >>"$tmp"
done
mv "$tmp" "$out"
]]

	local WS_GIT_INTERVAL = 90 -- a branch changes when you check out, not while you read a list
	local ws_git_at = 0

	---Background snapshot, never waited on: git per workspace would stall the picker
	ws_git_refresh = function()
		local now = os.time()
		if not POSIX or now - ws_git_at < WS_GIT_INTERVAL then
			return
		end
		ws_git_at = now
		local args = { "/bin/sh", "-c", WS_GIT_SNAPSHOT, "wezterm-git", ws_git_path }
		local seen = {}
		for _, dir in pairs(workspace_dirs()) do
			if dir ~= "" and not seen[dir] then
				seen[dir] = true
				table.insert(args, dir)
			end
		end
		if #args > 5 then
			pcall(wezterm.background_child_process, args)
		end
	end
end

---@return table directory -> { branch, dirty }, empty until the first snapshot lands
local function read_git_snapshot()
	local map = {}
	local file = io.open(ws_git_path, "r")
	if not file then
		return map
	end
	for line in file:lines() do
		local dir, branch, dirty = line:match("^([^\t]*)\t([^\t]*)\t(%d*)$")
		if dir then
			map[dir] = { branch = branch, dirty = tonumber(dirty) or 0 }
		end
	end
	file:close()
	return map
end

-- Fold each pane once. A managed registration has the authoritative state and
-- name. An unmanaged CLI can supply a topic but never a fleet address.
function digest.workspace_chat(id, title)
	local key = tostring(id)
	local reg = digest_rows()[key]
	local rec = read_pane_state(id)
	local hint = digest.picker[key]
	local managed = reg and reg.codex
	if managed or hint then
		if os.time() - digest.epoch > 3 * DIGEST_MAX_AGE then
			return
		end
		local batch = hint and hint.kind == "exec"
		local topic = managed or hint.name
		if managed then
			local title = digest.topics[reg.sid]
			if title and title ~= managed then topic = title .. "  @" .. managed end
		end
		if topic == "" then
			local label = not has_claude_glyph(title) and pane_label({ title = title })
			topic = label and label:lower() ~= "codex" and label or hint.dir
		end
		local status = batch and "working" or "unknown"
		if managed then
			if rec and rec.sid == reg.sid and rec.state == "ended" and rec.at >= reg.seen then
				return
			end
			status = pane_status({ pane_id = id, title = title }, false)
			if batch and status == "waiting" and (not rec or rec.detail == "start") then
				status = "working"
			end
		end
		local prefix = batch and "Codex exec" or "Codex"
		return status, prefix .. (topic ~= "" and " · " .. topic or ""),
			managed and math.max(reg.seen, rec and rec.at or 0) or 0, identity_of(managed and reg.sid or hint.hue)
	end
	if rec and digest.inactive[key] == rec.sid and not reg then
		return
	end
	if reg or rec or has_claude_glyph(title) then
		local status = rec and rec.state == "ended" and "ended"
			or pane_status({ pane_id = id, title = title }, is_working(title))
		return status, pane_label({ pane_id = id, title = title }), (rec and rec.at) or (reg and reg.seen) or 0
	end
end

workspace_picker = function(window, pane)
	local rooms = {}
	local order = {}

	local function room(ws)
		if rooms[ws] == nil then
			local r = { chats = 0, named = -1, weight = -1, at = 0, topic = "" }
			for _, st in ipairs(WS_STATES) do
				r[st.key] = 0
			end
			rooms[ws] = r
			table.insert(order, ws)
		end
		return rooms[ws]
	end

	for _, mux_window in ipairs(wezterm.mux.all_windows()) do
		-- listed even if empty
		local ws = mux_window:get_workspace()
		local r = ws and not closed_ws.staging(ws) and room(ws)
		for _, tab in ipairs(r and mux_window:tabs() or {}) do
			for _, p in ipairs(tab:panes()) do
				local ok, title = pcall(function()
					return p:get_title()
				end)
				title = (ok and title) or ""
				local id = p:pane_id()
				local status, label, at, hue = digest.workspace_chat(id, title)
				if status then
					r[status] = r[status] + 1
					if status ~= "ended" then
						r.chats = r.chats + 1
					end
					-- topic: titled first, then loudest, then most recent
					local weight = NEED[status] or 0
					local named = (label ~= nil and label ~= "new" and status ~= "unknown") and 1 or 0
					if named > r.named
						or (named == r.named and weight > r.weight)
						or (named == r.named and weight == r.weight and at > r.at)
					then
						r.named = named
						r.weight = weight
						r.at = at
						r.topic = label or r.topic
						r.hue = hue
						r.cold = status == "stale" or status == "ended"
					end
				end
			end
		end
	end

	local live = {}
	for _, ws in ipairs(order) do
		live[ws] = true
	end
	for _, ws in ipairs(closed_ws.list(live)) do
		room(ws).closed = true
	end

	local current = window:mux_window():get_workspace()
	-- A quick switch can leave before the first focused status tick. Record the
	-- origin now so it sits immediately behind the chosen destination.
	ws_touch(current)

	-- MRU, then unvisited, then closed, then current. Closed after live: just closed is
	-- also just used, and the top entry is the alt-tab one
	local rank = {}
	for i, name in ipairs(ws_mru_read()) do
		if rank[name] == nil then
			rank[name] = i
		end
	end
	table.sort(order, function(a, b)
		if (a == current) ~= (b == current) then
			return b == current -- you are already there
		end
		if (rooms[a].closed == true) ~= (rooms[b].closed == true) then
			return not rooms[a].closed
		end
		local ra, rb = rank[a], rank[b]
		if (ra ~= nil) ~= (rb ~= nil) then
			return ra ~= nil -- somewhere you have been beats somewhere you have not
		end
		if ra and rb then
			return ra < rb
		end
		-- unvisited: chats first, then empties
		local ca, cb = rooms[a].chats > 0, rooms[b].chats > 0
		if ca ~= cb then
			return ca
		end
		return a < b
	end)

	-- The matcher (nucleo) scores nothing after a match, so "d5" ties d5, d5sn and d5-sites
	-- and the list order decides. What it does score is the char before: a space beats any
	-- other non-word char. So where a name starts with another workspace's name, that space
	-- becomes U+2800, a blank cell to the eye but non-word to nucleo: the full name wins.
	-- Branch and topic lose every space the same way, or "Smart Numbers d5-order" ties d5
	local function unspaced(text)
		return (text:gsub(" ", "⠀"))
	end

	local function shown_name(ws)
		local spaced = " " .. ws:lower()
		local swap = {}
		for _, other in ipairs(order) do
			if #other < #ws then
				local at = spaced:find(" " .. other:lower(), 1, true)
				while at do
					swap[at] = true
					at = spaced:find(" " .. other:lower(), at + 1, true)
				end
			end
		end
		return (string.gsub(" " .. ws, "() ", function(at)
			return swap[at] and "⠀" or nil
		end))
	end

	local dirs = workspace_dirs()
	local git = read_git_snapshot()
	local choices = {}
	for _, ws in ipairs(order) do
		local r = rooms[ws]

		local marker, colour = " ", TAB_COLOURS.stale
		for _, st in ipairs(WS_STATES) do
			if r[st.key] > 0 then
				marker = st.glyph
				colour = st.colour
				break
			end
		end

		local detail = r.chats .. (r.chats == 1 and " chat" or " chats")
		if r.closed then
			detail = "closed"
		elseif r.chats == 0 then
			detail = r.ended > 0 and "exited" or "empty"
		end

		local label = {
			{ Foreground = { Color = colour } },
			{ Text = marker .. " " },
			{ Foreground = { Color = r.chats > 0 and colour or TAB_COLOURS.stale } },
			{ Text = (ws == current and "▸" or " ") .. shown_name(ws) .. ws_pad(2 + #ws, WS_NAME_W) },
			{ Foreground = { Color = TAB_COLOURS.index } },
			{ Text = fleet_pad(detail, WS_COUNT_W) },
		}

		local used = 0
		for _, st in ipairs(WS_STATES) do
			local n = r[st.key]
			if n > 0 then
				table.insert(label, { Foreground = { Color = st.colour } })
				table.insert(label, { Text = st.glyph .. n .. " " })
				used = used + 2 + #tostring(n)
			end
		end

		-- branch shortened around the dirty count, never the reverse
		local repo = git[dirs[ws] or ""]
		local git_text, git_w = "", 0
		if repo then
			local dirty_w = repo.dirty > 0 and (2 + #tostring(repo.dirty)) or 0
			git_text = shorten(repo.branch, WS_GIT_W - 1 - dirty_w)
			git_w = #git_text - (git_text:sub(-3) == "…" and 2 or 0) + dirty_w
			if repo.dirty > 0 then
				git_text = git_text .. " ✎" .. repo.dirty
			end
		end
		table.insert(label, { Foreground = { Color = TAB_COLOURS.index } })
		table.insert(label, {
			Text = unspaced(ws_pad(used, WS_STATE_W) .. git_text .. ws_pad(git_w, WS_GIT_W)),
		})

		-- topic last, so fuzzy matching reaches it
		if r.topic ~= "" then
			table.insert(label, { Foreground = { Color = r.cold and TAB_COLOURS.stale or r.hue or TAB_COLOURS.active } })
			table.insert(label, { Text = unspaced(r.topic) })
		end

		table.insert(choices, { id = ws, label = wezterm.format(label) })
	end

	window:perform_action(
		act.InputSelector({
			title = "Workspaces",
			description = "Alt-tab order. ⚠ blocked · ✓ just finished · ✳ waiting on you · ◐ working · · cold · ? unknown · › exited · closed reopens its last save",
			fuzzy = true,
			fuzzy_description = "workspace: ",
			choices = choices,
			action = wezterm.action_callback(function(win, target, ws)
				if not ws then
					return
				end
				-- A delayed status tick can reorder history while the picker is open.
				-- Keep the two sides of this switch together.
				ws_touch(current)
				ws_touch(ws)
				if rooms[ws] and rooms[ws].closed then
					local cwd = closed_ws.restore(ws)
					-- spawn only acts if the restore made nothing: a shell where it was
					win:perform_action(act.SwitchToWorkspace({
						name = ws,
						spawn = cwd and { cwd = cwd } or nil,
					}), target)
					return
				end
				-- The topic is a preview. Keep the workspace's active tab and pane.
				if ws == win:mux_window():get_workspace() then
					return
				end
				-- raise its own GUI window; detached or typed names fall through to a switch
				for _, mux_window in ipairs(wezterm.mux.all_windows()) do
					if mux_window:get_workspace() == ws then
						-- gui_window() RAISES (not nil) with no GUI window attached
						local got, gui = pcall(function()
							return mux_window:gui_window()
						end)
						if got and gui and pcall(function()
							gui:focus()
						end) then
							return
						end
					end
				end
				win:perform_action(act.SwitchToWorkspace({ name = ws }), target)
			end),
		}),
		pane
	)

	-- on the way out, so the next press is current
	ws_git_refresh()
end

-- LEADER+X deletes this workspace, after a yes. `wz rmws` does it: the only kill wzcli
-- lets empty a workspace, and it moves the window elsewhere first
fleet_key({
	key = "X",
	mods = "LEADER",
	action = wezterm.action_callback(function(window, pane)
		local ws = window:active_workspace()
		local count = 0
		for _, w in ipairs(wezterm.mux.all_windows()) do
			if w:get_workspace() == ws then
				for _, t in ipairs(w:tabs()) do
					count = count + #t:panes()
				end
			end
		end
		window:perform_action(
			act.InputSelector({
				title = "Delete workspace",
				description = "Delete " .. ws .. " and close its " .. count
					.. (count == 1 and " pane?" or " panes?"),
				choices = { { id = "no", label = "Keep it" }, { id = "yes", label = "Delete " .. ws } },
				action = wezterm.action_callback(function(_, _, id)
					if id ~= "yes" then
						return
					end
					wezterm.background_child_process({
						"/bin/sh", "-c",
						'PATH="$HOME/.claude/bin:$HOME/.local/bin:/opt/homebrew/bin:$PATH" '
							.. 'exec "$0" rmws --toast -- "$1"',
						wz_script, ws,
					})
				end),
			}),
			pane
		)
	end),
})

-- a board in a zoomed tab is hidden; the next press would open a second
local function tab_is_zoomed(tab)
	for _, p in ipairs(tab:panes_with_info()) do
		if p.is_zoomed then
			return true
		end
	end
	return false
end

-- Only ever one board: LEADER+b elsewhere moves the running pane, keeping its state
local function board_in_window(window)
	local ok, tabs = pcall(function()
		return window:mux_window():tabs()
	end)
	if not ok or not tabs then
		return nil, nil
	end
	for _, t in ipairs(tabs) do
		local p = board_in_tab(t)
		if p then
			return p, t
		end
	end
	return nil, nil
end

local function leftmost_pane(tab)
	local best, found
	for _, p in ipairs(tab:panes_with_info()) do
		if not best or p.left < best.left or (p.left == best.left and p.top < best.top) then
			best = p
			found = p.pane
		end
	end
	return found
end

-- shells or exited sessions only: the board can run in place
local function tab_has_live_claude(tab)
	for _, p in ipairs(tab:panes()) do
		local ok, info = pcall(function()
			return p:get_foreground_process_info()
		end)
		if digest_rows()[tostring(p:pane_id())] then
			return true
		end
		-- Unknown ownership takes the split path. On SSH only the shell
		-- knows when it is at a prompt. It clears the marker at preexec.
		if is_windows then
			local got, vars = pcall(p.get_user_vars, p)
			if not got or not vars or vars.CC_SHELL ~= "idle" then
				return true
			end
		else
			local exe = ok and info and (info.executable or ""):match("([^/]+)$")
			if exe ~= "zsh" and exe ~= "bash" and exe ~= "fish" and exe ~= "sh" then
				return true
			end
		end
	end
	return false
end

fleet_key({
	key = "b",
	mods = "LEADER",
	action = wezterm.action_callback(function(window, pane)
		local tab = window:active_tab()
		local open = board_in_tab(tab)
		-- zoomed: the board may be hidden, unzoom and look again
		if not open and tab_is_zoomed(tab) then
			pcall(function()
				tab:set_zoomed(false)
			end)
			open = board_in_tab(tab)
		end

		-- quit, not kill: the board may be in a shell pane that is not ours to close
		if open then
			pcall(function()
				tab:set_zoomed(false)
			end)
			pcall(function()
				open:send_text("q")
			end)
			return
		end

		local env = {
			CC_BOARD_ORIGIN = tostring(pane:pane_id()),
			CC_BOARD_TITLE = BOARD_TITLE,
		}
		-- Windows: the board is a WSL command, and variables reach WSL only through WSLENV
		local domain = nil
		if is_windows then
			env.WSLENV = "WEZTERM_PANE:CC_BOARD_ORIGIN:CC_BOARD_TITLE"
			domain = { DomainName = WSL_DOMAIN }
		end

		if not tab_has_live_claude(tab) then
			-- typed at the prompt, not spawned: the shell is not ours to replace
			pcall(function()
				pane:send_text(
					"CC_BOARD_ORIGIN=" .. env.CC_BOARD_ORIGIN ..
					" CC_BOARD_TITLE='" .. BOARD_TITLE .. "' " .. board_script .. "\n"
				)
			end)
			return
		end

		-- no Lua API moves a pane between tabs, hence the CLI (as the board's M key does)
		local elsewhere, from_tab = board_in_window(window)
		if elsewhere then
			pcall(function()
				from_tab:set_zoomed(false)
			end)
			local host = leftmost_pane(tab) or pane
			local moved = false
			pcall(function()
				moved = wezterm.run_child_process({
					wezterm.executable_dir .. (is_windows and "/wezterm.exe" or "/wezterm"),
					"cli", "split-pane",
					"--pane-id", tostring(host:pane_id()),
					"--move-pane-id", tostring(elsewhere:pane_id()),
					"--left",
				})
			end)
			if moved then
				pcall(function()
					elsewhere:activate()
					tab:set_zoomed(true)
				end)
				return
			end
			-- no room to move it: go to it rather than open a second
			pcall(function()
				elsewhere:activate()
				from_tab:activate()
				from_tab:set_zoomed(true)
			end)
			return
		end

		-- Split off the leftmost pane so the board is the tab's left column.
		-- Never top_level: it wedges the tab ("No space for split!"), see CLAUDE.md.
		local host = leftmost_pane(tab) or pane
		local board
		local ok = pcall(function()
			board = host:split({
				direction = "Left",
				args = { LOGIN_SHELL, "-lc", board_script },
				set_environment_variables = env,
				domain = domain,
			})
		end)
		-- leftmost may be too narrow to halve
		if not ok and host ~= pane then
			ok = pcall(function()
				board = pane:split({
					direction = "Left",
					args = { LOGIN_SHELL, "-lc", board_script },
					set_environment_variables = env,
					domain = domain,
				})
			end)
		end
		if not ok then
			notify(window, "wezterm", "Could not open the board", true)
			return
		end
		pcall(function()
			if board then
				board:activate()
			end
			tab:set_zoomed(true)
		end)
	end),
})

-- leader actions in the command palette; last because it reads the finished config.keys
local PALETTE = {
	b = "Fleet: board",
	[";"] = "Fleet: jump to any session",
	["f"] = "Fleet: next pane waiting on you",
	H = "Fleet: hand this pane over to a fresh session",
	["@"] = "Fleet: type a peer session name",
	w = "Workspace: switch (alt-tab order)",
	W = "Workspace: new",
	["<"] = "Workspace: rename",
	S = "Save all workspaces",
	R = "Restore a saved workspace, window or tab",
	u = "Open a URL on screen",
}
wezterm.on("augment-command-palette", function()
	local out = {}
	for _, k in ipairs(config.keys) do
		local brief = k.mods == "LEADER" and PALETTE[k.key]
		if brief then
			table.insert(out, { brief = brief, action = k.action })
		end
	end
	return out
end)

-- Where the status tick's time goes, per helper (nested ones count twice)
if RT then
	local function wrap(name, fn)
		if type(fn) ~= "function" then
			return fn
		end
		return function(...)
			local start = RT.clock()
			local r = table.pack(fn(...))
			if RT.acc then
				local a = RT.acc[name] or { 0, 0 }
				a[1], a[2] = a[1] + RT.clock() - start, a[2] + 1
				RT.acc[name] = a
			end
			return table.unpack(r, 1, r.n)
		end
	end
	drain_actions = wrap("drain_actions", drain_actions)
	digest_refresh = wrap("digest_refresh", digest_refresh)
	unread_tick = wrap("unread_tick", unread_tick)
	chime_overdue = wrap("chime_overdue", chime_overdue)
	attention_elsewhere = wrap("attention_elsewhere", attention_elsewhere)
	rate_parts = wrap("rate_parts", rate_parts)
	ws_git_refresh = wrap("ws_git_refresh", ws_git_refresh)
	ws_touch = wrap("ws_touch", ws_touch)
	focused_identity = wrap("focused_identity", focused_identity)
	fast_tick_start = wrap("fast_tick_start", fast_tick_start)
	fleet_scan = wrap("fleet_scan", fleet_scan)
	pane_status = wrap("pane_status", pane_status)
	read_session_id = wrap("read_session_id", read_session_id)
	pane_flagged = wrap("pane_flagged", pane_flagged)
	load_notes = wrap("load_notes", load_notes)
	cache_cold_at = wrap("cache_cold_at", cache_cold_at)
	RT.log("eval", RT.t0)
end

return config
