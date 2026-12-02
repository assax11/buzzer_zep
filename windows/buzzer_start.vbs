' Startet buzzer_zep.py ohne Konsolenfenster (Windows).
' Liegt im selben Ordner wie buzzer_zep.py; Ausgaben landen in buzzer.log.
' Python-Umgebung: zuerst %LOCALAPPDATA%\buzzer_zep\venv (empfohlen bei OneDrive-Ordnern),
' sonst .venv im Skriptordner.
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
py = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\buzzer_zep\venv\Scripts\pythonw.exe"
If Not fso.FileExists(py) Then py = dir & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(py) Then
  MsgBox "Python-Umgebung nicht gefunden:" & vbCrLf & py, 16, "timeBuzzer"
  WScript.Quit 1
End If
sh.CurrentDirectory = dir
sh.Run """" & py & """ """ & dir & "\buzzer_zep.py""", 0, False
