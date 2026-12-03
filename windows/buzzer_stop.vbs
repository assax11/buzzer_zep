' Beendet das im Hintergrund laufende buzzer_zep.py (Windows).
' Beendet nur python/pythonw-Prozesse, deren Befehlszeile buzzer_zep.py enthält.
' Hinweis: Python aus einer venv startet zwei Prozesse (Starter + eigentliches Python).
' Wird der Starter beendet, ist der zweite oft schon weg -> "nicht gefunden" wird ignoriert.
Option Explicit
Dim svc, p, n, rest
Set svc = GetObject("winmgmts:\\.\root\cimv2")

n = 0
For Each p In BuzzerProcesses()
  On Error Resume Next
  p.Terminate
  If Err.Number = 0 Then n = n + 1
  Err.Clear
  On Error GoTo 0
Next

' Kurz prüfen, ob wirklich nichts mehr läuft
WScript.Sleep 500
rest = 0
For Each p In BuzzerProcesses()
  rest = rest + 1
Next

If rest > 0 Then
  MsgBox "Die Zeiterfassung konnte nicht vollständig beendet werden." & vbCrLf & _
         "Bitte im Task-Manager pythonw.exe beenden.", 48, "timeBuzzer"
ElseIf n = 0 Then
  MsgBox "Die Zeiterfassung lief nicht.", 64, "timeBuzzer"
Else
  MsgBox "Zeiterfassung beendet." & vbCrLf & "Eine laufende Erfassung bleibt gespeichert.", 64, "timeBuzzer"
End If

Function BuzzerProcesses()
  Dim list, q, proc
  Set list = CreateObject("Scripting.Dictionary")
  Set q = svc.ExecQuery("Select * from Win32_Process Where Name='pythonw.exe' Or Name='python.exe'")
  For Each proc In q
    If Not IsNull(proc.CommandLine) Then
      If InStr(1, proc.CommandLine, "buzzer_zep.py", vbTextCompare) > 0 Then list.Add list.Count, proc
    End If
  Next
  BuzzerProcesses = list.Items
End Function
