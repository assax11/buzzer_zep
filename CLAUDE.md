# Hinweise für Claude

- **Zuerst `KONTEXT.md` lesen**: Anforderungen, Code-Aufbau, ZEP-Details, verworfene Wege, offene Punkte.
  Nach größeren Änderungen dort mitpflegen.

- **Nach jeder fertigen Änderung automatisch committen und nach `main` pushen**
  (André möchte das nicht selbst anstoßen müssen). Kurze deutsche Commit-Nachricht.
- Ist Andrés Windows-Rechner mit der Sitzung verbunden: geänderte Programmdateien zusätzlich
  in seinen Arbeitsordner `C:\Users\StrafehlAndré\OneDrive - Natuvion GmbH\Projekte\Zeiterfassung`
  schreiben (nur `buzzer_zep.py`, `knopf.py` und die Start-/Stopp-Skripte, nie seine Daten-Dateien).
  Danach Hinweis: Skript mit `buzzer_stop.vbs` beenden und mit `buzzer_start.vbs` neu starten.
- Vor dem Push mit `git pull --ff-only` auf den neuesten Stand bringen; Änderungen,
  die André selbst gemacht hat, nie überschreiben.
- Persönliche Dateien gehören nicht ins Repo (siehe `.gitignore`): `config.json`,
  `projects.json` (echte Kundenprojekte), `buchungen*.csv`, `state.json`, `last.json`,
  `buzzer.log`, venv.
- Das Programm läuft auf macOS und Windows (Python 3.12 unter Windows wegen
  `python-rtmidi`). Änderungen an Start/Stopp-Skripten in `mac/` und `windows/` mitpflegen,
  README aktuell halten.
- OneDrive setzt `buzzer_zep.py` im Arbeitsordner immer wieder zurück: nach dem Schreiben die
  Dateigröße prüfen und André ggf. darauf hinweisen.
