' Beendet das im Hintergrund laufende buzzer_zep.py (Windows).
' Beendet nur pythonw/python-Prozesse, deren Befehlszeile buzzer_zep.py enthält.
Set svc = GetObject("winmgmts:\\.\root\cimv2")
Set procs = svc.ExecQuery("Select * from Win32_Process Where Name='pythonw.exe' Or Name='python.exe'")
n = 0
For Each p In procs
  If Not IsNull(p.CommandLine) Then
    If InStr(1, p.CommandLine, "buzzer_zep.py", vbTextCompare) > 0 Then
      p.Terminate
      n = n + 1
    End If
  End If
Next
If n = 0 Then
  MsgBox "timeBuzzer-Zeiterfassung lief nicht.", 64, "timeBuzzer"
Else
  MsgBox "timeBuzzer-Zeiterfassung beendet (" & n & " Prozess" & IIf(n) & ").", 64, "timeBuzzer"
End If

Function IIf(c)
  If c = 1 Then IIf = "" Else IIf = "e"
End Function
