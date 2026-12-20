"""Replay the checkout's wheel handlers without a GUI, mux or user config."""

from pathlib import Path
import subprocess
import tempfile


SOURCE = (Path(__file__).resolve().parents[1] / 'wezterm.lua').read_text()
MOUSE = SOURCE[SOURCE.index('local LINK_MODS ='):SOURCE.index('-- OSC 9 / toasts')]
HEADER = '''
local engine = require("wezterm")
local is_macos = false
local config = {}
'''
STUB = '''
local handlers, timer = {}, nil
local wezterm = {
    GLOBAL = {},
    on = function(name, f) handlers[name] = f end,
    time = { call_after = function(delay, f)
        assert(delay == 1 / 30)
        timer = f
    end },
}
local act = setmetatable({}, { __index = function(_, name)
    return function(value) return { [name] = value } end
end })
'''
REPLAY = r'''
local function run(alt, reporting, level, first, total)
    local count, overrides, active = 0, {}, 1
    local current_alt = alt
    local pane = {
        pane_id = function() return 1 end,
        is_alt_screen_active = function() return current_alt end,
        get_dimensions = function() return { cols = 100, viewport_rows = 40 } end,
        send_text = function(_, bytes)
            assert(current_alt and reporting)
            local rest, n = bytes:gsub("\27%[<64;50;20M", "")
            assert(rest == "" and n > 0)
            count = count + n
        end,
    }
    local win = {
        window_id = function() return 11 end,
        active_pane = function() return { pane_id = function() return active end } end,
        get_config_overrides = function() return overrides end,
        set_config_overrides = function(_, o) overrides = o end,
        perform_action = function(_, action, target)
            assert(target == pane)
            if current_alt then
                assert(not reporting and action.SendKey.key == "UpArrow")
                count = count + 1
            else
                assert(action.ScrollByLine < 0)
                count = count - action.ScrollByLine
            end
        end,
    }
    handlers[reporting and "autoscroll-app" or "autoscroll"](win, pane)
    assert(overrides.mouse_bindings)
    for i = 1, 60 do timer() end
    assert(count == 0)
    for i = 1, level do handlers["autoscroll-up"]() end
    local start
    for i = 1, 300 do
        timer()
        if count > 0 and not start then start = i end
    end
    engine.log_info("scroll result", alt, reporting, level, start, count)
    assert(start == first and count == total)
    -- Same pane, different screen: input latched for one screen must not reach the other
    if level == 12 then
        current_alt = not alt
        local timer_before = timer
        timer = nil
        timer_before()
        assert(timer == nil and not overrides.mouse_bindings and count == total)
        return
    end
    active = 2
    local timer_before = timer
    timer = nil
    timer_before()
    assert(timer == nil and not overrides.mouse_bindings and count == total)
end
for _, reporting in ipairs({false, true}) do
    run(false, reporting, 1, 1, 20)
    run(false, reporting, 12, 1, 1729)
end
run(true, false, 1, 1, 20)
run(true, false, 12, 1, 1729)
run(true, true, 1, 1, 7)
run(true, true, 12, 1, 576)
engine.log_info("scroll replay passed")
return {}
'''


def main():
    with tempfile.TemporaryDirectory() as home:
        path = Path(home) / 'scroll.lua'

        def show(lua):
            path.write_text(HEADER + lua)
            result = subprocess.run(
                ['/usr/bin/wezterm', '--config-file', str(path), 'show-keys'],
                cwd=home, env={'HOME': home, 'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'},
                capture_output=True, text=True, timeout=10)
            assert not result.returncode and 'ERROR' not in result.stderr, result.stderr
            return result

        keys = show('local wezterm, act = engine, engine.action\n' + MOUSE +
                    '\nreturn config').stdout
        sections = keys.split('\nMouse')[1:]
        assert len(sections) == 4
        for section in sections:
            mode = section.splitlines()[0]
            wheels = [s.strip() for s in section.splitlines() if 'button: Wheel' in s]
            plain = [s for s in wheels if not s.startswith('ALT')]
            assert len(plain) == (0 if mode else 2), wheels
            assert all('ScrollByCurrentEventWheelDelta' in s for s in plain)
            for button, page, amount in [('WheelUp', 'PageUp', '-0.5'),
                                         ('WheelDown', 'PageDown', '0.5')]:
                expected = page if mode else f'ScrollByPage({amount})'
                assert any(s.startswith('ALT') and button in s and expected in s
                           for s in wheels), wheels
        result = show(STUB + MOUSE + REPLAY)
        assert 'scroll replay passed' in result.stderr, result.stderr
        print(result.stderr.strip())


if __name__ == '__main__':
    main()
