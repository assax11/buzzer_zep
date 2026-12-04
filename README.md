# timeBuzzer Zeiterfassung

Eigenes Python-Programm für den **timeBuzzer** (Dreh-/Drückknopf), unabhängig von der Hersteller-App.
Projekt und Vorgang werden am Drehrad gewählt, die Zeiten landen in einer CSV-Datei
(z. B. zum späteren Übertrag nach ZEP).

## Funktionen

- **Drücken:** Projekt wählen → Vorgang wählen → Erfassung startet (LED grün, kurzes Info-Popup)
- **Erneut drücken:** fortsetzen / beenden und behalten / beenden und löschen –
  Datum, Von, Bis, Einsatzort (Remote / DE – außer Haus) und Bemerkung editierbar
- **Doppelklick:** Übersicht *Tag* (Zeitstrahl, Buchungen je Projekt) bzw. *Monat* mit Kreisgrafik;
  mit ◀ ▶ (Maus) durch die erfassten Tage/Monate blättern
- **Tagesansicht bearbeiten (Maus):** Zeile anklicken = Buchung bearbeiten (Projekt, Vorgang,
  Datum, Von/Bis/Dauer – rechnen sich gegenseitig nach –, Einsatzort, Bemerkung);
  „＋ Buchung hinzufügen“ für Nachträge; ✕ = löschen
- **An ZEP übertragen (Übersicht, „⇪ An ZEP“):** Zeitraum wählen (vorbelegt mit erstem bis letztem
  offenen Tag), Vorschau, optional pro Tag lückenlos anordnen (Dauer bleibt). Das Programm bucht
  über die ZEP-Weboberfläche in einem eigenen Browserfenster (Edge unter Windows, Chrome auf dem Mac),
  markiert übertragene Buchungen in `buchungen.csv` (Spalte `zep`) und zeigt sie mit ✓.
  „Nur als übertragen markieren“ für Buchungen, die schon in ZEP stehen. Kein API-Token nötig;
  beim ersten Mal im Browserfenster bei ZEP anmelden (bleibt gespeichert).
  Auch Änderungen und Löschungen bereits übertragener Buchungen werden abgeglichen:
  geänderte Zeilen sind mit ✎ markiert, gelöschte bleiben unsichtbar vorgemerkt; beim Übertrag
  sucht das Programm den Eintrag im ZEP-Wochenkalender (Datum + Uhrzeit), ändert bzw. löscht ihn
  und bucht danach neue Einträge. Reihenfolge je Tag: löschen, ändern, neu.
- **Ruhezustand:** LED pulsiert gelb – so sieht man, dass das Programm läuft
- Projekte/Vorgänge per Auge-Symbol aus- und einblenden
- Buchungen auf volle 15 Minuten aufgerundet; laufende Erfassung übersteht Neustart/Absturz
- Optional: Info-Popup bei Annäherung der Hand (Annäherungssensor, CC 81)

Der timeBuzzer meldet sich als USB-MIDI-Gerät: Drehrad = CC 80, Annäherung = CC 81,
LEDs = CC 70–78, Knopf wird mit `--learn` angelernt.

## Installation

Voraussetzung: Python mit tkinter. **Windows: Python 3.12** (für `python-rtmidi` gibt es neuere fertige Pakete nicht).

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip ...
cp config.example.json config.json
cp projects.example.json projects.json            # eigene Projekte eintragen
.venv/bin/python buzzer_zep.py --learn            # Knopf anlernen (Hersteller-App vorher beenden)
.venv/bin/python buzzer_zep.py
```

Für den ZEP-Übertrag zusätzlich `pip install playwright` (nutzt den installierten Edge/Chrome,
kein Browser-Download nötig).

Weitere Aufrufe: `--listen` zeigt die rohen MIDI-Events mit Zeitstempel.

### Autostart

- **Windows:** `windows/buzzer_start.vbs` neben `buzzer_zep.py` legen, Verknüpfung in `shell:startup`.
  Beenden mit `windows/buzzer_stop.vbs`. Ausgaben in `buzzer.log`.
  Die venv darf auch unter `%LOCALAPPDATA%\buzzer_zep\venv` liegen (empfohlen bei OneDrive-Ordnern).
- **macOS:** `mac/timeBuzzer Start.app` und `mac/timeBuzzer Stop.app` neben `buzzer_zep.py` legen
  (oder Skript in `~/buzzer_zep`). Erster Start: Rechtsklick → „Öffnen“ (App ist nicht signiert).
  Autostart: Systemeinstellungen → Allgemein → Anmeldeobjekte → „timeBuzzer Start“ hinzufügen.
  Alternativ per LaunchAgent: Pfade in `mac/de.buzzer.zep.plist` anpassen, nach
  `~/Library/LaunchAgents/` kopieren, `launchctl load ~/Library/LaunchAgents/de.buzzer.zep.plist`.

## Dateien

| Datei | Inhalt | im Repo |
|---|---|---|
| `buzzer_zep.py` | das Programm | ja |
| `config.example.json` / `config.json` | Einstellungen | nur Beispiel |
| `projects.example.json` / `projects.json` | Projekte und Vorgänge | nur Beispiel |
| `buchungen.csv` | Buchungen (`;`-getrennt, Excel-tauglich) | nein |
| `state.json`, `last.json`, `buzzer.log` | Laufzeitdaten | nein |
| `backup/buchungen_JJJJ-MM-TT.csv` | tägliche Sicherung der Buchungen | nein |

Persönliche Dateien sind per `.gitignore` ausgeschlossen.

**Sicherung:** Einmal pro Tag, vor der ersten Änderung an `buchungen.csv` (Buchung, Bearbeiten,
Löschen, ZEP-Abgleich), wird der bisherige Stand nach `backup/` kopiert. Der Ordner wird bei Bedarf
angelegt. Es bleiben die letzten `backup_keep` Sicherungen erhalten (Standard 10, `0` = aus), also
die letzten 10 Tage mit Änderungen. Zurückholen: gewünschte Datei als `buchungen.csv` zurückkopieren
(Programm vorher beenden).
