# Hinweise für Claude

- **Nach jeder fertigen Änderung automatisch committen und nach `main` pushen**
  (André möchte das nicht selbst anstoßen müssen). Kurze deutsche Commit-Nachricht.
- Vor dem Push mit `git pull --ff-only` auf den neuesten Stand bringen; Änderungen,
  die André selbst gemacht hat, nie überschreiben.
- Persönliche Dateien gehören nicht ins Repo (siehe `.gitignore`): `config.json`,
  `projects.json` (echte Kundenprojekte), `buchungen*.csv`, `state.json`, `last.json`,
  `buzzer.log`, venv.
- Das Programm läuft auf macOS und Windows (Python 3.12 unter Windows wegen
  `python-rtmidi`). Änderungen an Start/Stopp-Skripten in `mac/` und `windows/` mitpflegen,
  README aktuell halten.
