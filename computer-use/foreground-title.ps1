# Prints "<process>`t<title>" of the foreground window. With -Raise <part>,
# first waits up to -Seconds for a Chrome window whose title holds <part> and
# brings it to the front. foreground-title.sh is the caller and does the judging.
param([string]$Raise = '', [int]$Seconds = 10)

[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type @"
using System; using System.Text; using System.Runtime.InteropServices; using System.Collections.Generic;
public class Fg {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc p, IntPtr l);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] static extern bool BringWindowToTop(IntPtr h);
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] static extern bool AttachThreadInput(uint a, uint b, bool attach);
  [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();

  public static string Title(IntPtr h) {
    var sb = new StringBuilder(1024);
    GetWindowText(h, sb, 1024);
    return sb.ToString();
  }

  public static List<IntPtr> Windows() {
    var r = new List<IntPtr>();
    EnumWindows((h, l) => { if (IsWindowVisible(h)) r.Add(h); return true; }, IntPtr.Zero);
    return r;
  }

  // Restore if minimized, then borrow the foreground thread's input queue so
  // SetForegroundWindow is allowed (as flow/bin/herdr-focus-pick.ps1 does).
  public static void Front(IntPtr h) {
    if (IsIconic(h)) ShowWindow(h, 9);
    uint pid;
    uint fg = GetWindowThreadProcessId(GetForegroundWindow(), out pid);
    uint me = GetCurrentThreadId();
    bool attached = fg != me && AttachThreadInput(fg, me, true);
    BringWindowToTop(h);
    SetForegroundWindow(h);
    if (attached) AttachThreadInput(fg, me, false);
  }
}
"@

function Owner($h) {
  $id = [uint32]0
  [Fg]::GetWindowThreadProcessId($h, [ref]$id) | Out-Null
  (Get-Process -Id $id -ErrorAction SilentlyContinue).ProcessName
}

if ($Raise) {
  $until = (Get-Date).AddSeconds($Seconds)
  do {
    $hit = [Fg]::Windows() | Where-Object {
      [Fg]::Title($_).IndexOf($Raise, [StringComparison]::OrdinalIgnoreCase) -ge 0 -and (Owner $_) -eq 'chrome'
    } | Select-Object -First 1
    if ($hit) {
      [Fg]::Front($hit)
      Start-Sleep -Milliseconds 300
      break
    }
    Start-Sleep -Milliseconds 300
  } while ((Get-Date) -lt $until)
}

$h = [Fg]::GetForegroundWindow()
"{0}`t{1}" -f (Owner $h), [Fg]::Title($h)
