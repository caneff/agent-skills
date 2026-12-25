' Windows-side handler for herdrfocus:<pane_id> toast clicks, run under wscript //B so no
' console window appears. HERDR_MARKER (from ~/.config/herdr/host-window) is passed to
' herdr-focus-pick.ps1 as a tiebreak when the host process owns several windows.
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
wslHome = "\\wsl.localhost\Ubuntu-24.04\home\caneff"
binDir = fso.GetParentFolderName(WScript.ScriptFullName)

url = ""
If WScript.Arguments.Count > 0 Then url = WScript.Arguments(0)
pane = Replace(url, "herdrfocus:", "")
pane = Replace(pane, "/", "")

marker = ""
markerFile = wslHome & "\.config\herdr\host-window"
If fso.FileExists(markerFile) Then
  Set f = fso.OpenTextFile(markerFile, 1)
  If Not f.AtEndOfStream Then marker = Trim(f.ReadLine())
  f.Close
End If

Set env = sh.Environment("PROCESS")
env("HERDR_MARKER") = marker
sh.Run "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & binDir & "\herdr-focus-pick.ps1""", 0, True

sh.Run "wsl.exe -d Ubuntu-24.04 -- /home/caneff/.local/bin/herdr-focus-latest " & pane, 0, False
