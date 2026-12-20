# Sample the GUI message loop without sending keystrokes or changing focus.
# Run from Windows PowerShell. Specify -ProcessId if several GUIs are open.
param(
    [int]$ProcessId,
    [ValidateRange(1, 300)][int]$Seconds = 30
)
$ErrorActionPreference = 'Stop'
$gui = @(Get-Process wezterm-gui | Where-Object {
    $_.MainWindowHandle -ne 0 -and (!$ProcessId -or $_.Id -eq $ProcessId)
})
if ($gui.Count -ne 1) { throw 'Expected one WezTerm GUI. Check -ProcessId.' }
$target = $gui[0]
$handle = $target.MainWindowHandle
if (-not ('WezMessageProbe' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class WezMessageProbe {
    [DllImport("user32.dll", SetLastError=true)]
    public static extern IntPtr SendMessageTimeout(
        IntPtr window, uint message, UIntPtr w, IntPtr l,
        uint flags, uint timeout, out UIntPtr result);
}
'@
}

$clock = [Diagnostics.Stopwatch]::StartNew()
$result = [UIntPtr]::Zero
"utc,pid,elapsed_ms,answered"
while ($clock.Elapsed.TotalSeconds -lt $Seconds) {
    $target.Refresh()
    if ($target.HasExited -or $target.MainWindowHandle -ne $handle) {
        throw 'GUI changed. End this sample.'
    }
    # WM_NULL, SMTO_BLOCK, 250 ms maximum. A missed reply is a lower bound
    # only if the window is still valid and the call waited for the deadline.
    $stamp = [DateTime]::UtcNow.ToString('o')
    $start = $clock.Elapsed.TotalMilliseconds
    $reply = [WezMessageProbe]::SendMessageTimeout(
        $handle, 0, [UIntPtr]::Zero, [IntPtr]::Zero, 1, 250, [ref]$result)
    $ms = $clock.Elapsed.TotalMilliseconds - $start
    $value = $ms.ToString('F3', [Globalization.CultureInfo]::InvariantCulture)
    "$stamp,$($target.Id),$value,$($reply -ne [IntPtr]::Zero)"
    Start-Sleep -Milliseconds 65
}
