@echo off
rem Installiert bzw. aktualisiert die Zeiterfassung (Doppelklick genuegt, keine Adminrechte noetig).
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
