param([int]$procId, [string]$action = "max")
# window helper for screenshots: max | min | front
Add-Type @"
using System; using System.Runtime.InteropServices;
public class W { [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
 [DllImport("user32.dll")] public static extern void keybd_event(byte k, byte s, uint f, UIntPtr e); }
"@
$h = (Get-Process -Id $procId).MainWindowHandle
switch ($action) {
  "min" { [W]::ShowWindow($h, 6) | Out-Null }
  default {
    if ($action -eq "max") { [W]::ShowWindow($h, 3) | Out-Null } else { [W]::ShowWindow($h, 9) | Out-Null }
    [W]::keybd_event(0x12, 0, 0, [UIntPtr]::Zero); [W]::keybd_event(0x12, 0, 2, [UIntPtr]::Zero)
    [W]::SetForegroundWindow($h) | Out-Null
  }
}
