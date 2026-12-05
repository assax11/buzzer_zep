# Projektkontext buzzer_zep (Übergabe für neue Chats)

Stand: 06.12.2026, letzter Commit vor dieser Datei: `fd10a4a`.
Ergänzt `CLAUDE.md` (Arbeitsregeln) und `README.md` (Bedienung/Installation).

## 1. Worum es geht

André (SAP-IS-U/S4U-Berater bei Natuvion) nutzt den **timeBuzzer** (USB-Dreh-/Drückknopf mit LED-Ring)
ohne die Hersteller-Software. `buzzer_zep.py` ist eine eigene Python/Tk-App:

- **Knopfdruck** → Projekt, dann Vorgang per Drehrad wählen → Zeiterfassung läuft.
- **Erneuter Druck** → Beenden-Popup: *Aktuelle Erfassung fortsetzen* (Default) / *Beenden und buchen* /
  *Beenden und löschen*. Editierbar: Datum, Von, Bis, Einsatzort (Remote / DE – außer Haus), Bemerkung.
  Grüner Block „Gebuchte Zeit“ zeigt die auf 15 Min. gerundete Buchung live; gelber Hinweis, solange
  die Bemerkung leer ist. Buchung geht direkt nach `buchungen.csv` (Dialog „Buchung prüfen“ wurde entfernt).
- **Doppelklick** → Übersicht (Tag/Monat, Kreisdiagramm, Zeitstrahl unter der Tagestabelle, Blättern ◀ ▶
  begrenzt auf Datenbereich, Zeilen bearbeiten/hinzufügen/löschen).
- **„⇪ An ZEP (n offen)“** → Abgleich mit ZEP über die Weboberfläche (Playwright + Edge/Chrome), da kein API-Token.
- Läuft auf **Windows** (Hauptrechner) und **macOS**.

## 2. Anforderungen (von André, chronologisch verdichtet)

- Erfassung per Knopf; Projekt/Vorgang-Popup; nur unterste Vorgänge, Pfad in `[ ]`; Projekte per Auge
  aus-/einblendbar (ausgeblendete unter Trennstrich, grau); zuletzt gewählter Eintrag vorselektiert,
  Liste möglichst oben.
- Keine Mindestdauer; immer auf **volle 15 Min.** runden (Beginn abrunden, Dauer aufrunden, keine
  Überlappung mit der letzten Buchung).
- Ring: **grün blinken** im Beenden-Popup, **gelb pulsieren** im Leerlauf (nicht bis ganz aus abdunkeln),
  rot/blau-Blinken 1,5× so lang bei gleicher Geschwindigkeit (kein neuer Config-Parameter).
- Popup beim Start der Erfassung (wie bei Berührung), schließt nach `start_popup_s` (1,5 s).
  Berührungssensor (CC 81) funktioniert an Andrés Windows-PC nicht → `touch_popup` dort aus.
- Bei ungültiger Zeiteingabe nur noch „Änderung verwerfen und fortsetzen“ anbieten.
- Timeout im Dialog darf **nie** eine Buchung verlieren → zurück in „Erfassung läuft“.
- Bemerkung schon während der Erfassung eintragbar, wird beim Beenden vorbelegt.
- Alle Popups scrollbar (Mausrad/Touchpad), größenveränderbar, Position/Größe pro Popup merken
  (auch maximiert, auch Projektauswahl).
- Übersicht: Default Tag; Projektnamen als Überschriften; gelber Hinweis bei fehlender Bemerkung;
  Löschen per kleinem ✕ mit Zeilenmarkierung und Frage „Wollen Sie den markierten Eintrag wirklich löschen?“;
  Bearbeiten: Von/Bis ↔ Dauer synchron.
- ZEP-Sync: Zeitraum wählbar (Default erster bis letzter offener Tag, nur Datum); Option
  **„Lückenlos anordnen“** (nur die Dauer zählt; pro Tag hintereinander ab erster Buchung, vor 06:00 → 08:00).
  Geänderte und gelöschte Zeilen ebenfalls synchronisieren; gelöschte bleiben bis zum Sync
  durchgestrichen/grau mit rotem ⇪ sichtbar (↺ wiederherstellen).
- Backup: täglich, vor dem ersten Schreibzugriff des Tages, Ordner `backup/` (wird angelegt),
  `backup_keep` (Default 10) = die letzten n **Tage mit Änderungen** (nicht Kalendertage).

## 3. Technik / Lösungswege

### Hardware (MIDI, Kanal 12 = mido-Kanal 11)
- Drehrad CC 80 (absolut 0–127, Differenz auswerten), Berührung CC 81, LEDs CC 70–78, Knopf CC 82
  (per `--learn` ermittelt, steht in `config.json`).

### Code-Aufbau `buzzer_zep.py` (eine Datei, ~154 KB)
- Konstanten/Pfade: alles relativ zu `BASE` (Skriptordner): `config.json`, `projects.json`,
  `state.json` (laufende Erfassung), `last.json` (letzte Auswahl/last_end), `buchungen.csv`, `backup/`.
- CSV (`;`, utf-8-sig): `date;from;to;duration_h;project;task;note;project_id;project_task_id;
  activity_id;billable;work_location;zep;zep_ref;zep_del`. Ende 24:00 wird als `23:59:59` gespeichert
  (Mitternachtsbuchungen werden in zwei Zeilen geteilt).
- Alle Schreibzugriffe laufen über `write_csv()` → ruft vorher `backup_csv()`.
- Sync-Zustand je Zeile: `zep_op(r)` → `create` (kein zep_ref) / `update` (zep_ref, zep leer) /
  `delete` (zep_del=1) / `None` (synchron). `zep_ref` = „YYYY-MM-DD HH:MM-HH:MM“ (Stand in ZEP).
  `save_booking` markiert nur dann `update`, wenn sich ein `ZEP_FIELDS`-Wert ändert;
  `delete_booking` löscht weich, wenn schon in ZEP.
- Planung: `plan_zep()` pro Tag Reihenfolge delete → update → create; `zep_entry()` baut die Formularwerte.
- Klassen: `Picker` (Tk-Popup mit Treeview, Feldern, Bemerkung, `visual`-Block, `note_warn`),
  `TouchInfo`, `Overview`, `BookingEditor`, `ZepDialog`, `ZepWorker` (Thread, Queue zu Tk), `App`.
- Hilfen: `booking_slot()` (Rundung), `time_block()` (grüner Block), `day_timeline()`, `hm_to_min`/`min_to_hm`
  (1440 ↔ „24:00“), `attach_scroll`, `restore_geometry`.

### ZEP-Weboberfläche (echtes Verhalten, verifiziert)
- URL `https://www.zep-online.de/zepnatuvion/view/index.php`, Login per Microsoft-SSO **durch André selbst**.
- Playwright `launch_persistent_context`, Kanal `msedge` (Win) / `chrome` (Mac), Profil
  `%LOCALAPPDATA%\buzzer_zep\zep-browser`.
- Neu-Dialog: Formular `PopupProjektzeitFormMgr`, Felder von/bis/dauer/projektId/vorgangId/taetigkeit/ort/
  bemerkung, verstecktes `datum`, Buttons `#Speichern`/`#Abbrechen`.
- Bearbeiten: Klick auf `a.fc-event` in `td.fc-timegrid-col[data-date]`; Felder heißen
  `popupvon`/`popup_projektId` usw. (Resolver `el(n)` probiert `n`, `popup`+n, `popup_`+n); action enthält `objectId=`.
- Datum: `zepDatumAuswahl('[data-zep-instance="…"]').setDate(new Date(y,m-1,d))`;
  Projekt/Vorgang: Wert setzen + `zepFormElement(el).refreshForm()`.
- Löschen: Link „Projektzeit löschen“ → **eigenes Popup** `.zep-confirmpopup` (`#popup-message`,
  `input.confirm-button` kurz disabled) – **kein** Browser-`confirm()`.
- Woche: `#calendar-btn-prev`/`#calendar-btn-next`.
- ZEP rechnet von/bis/Dauer gegenseitig nach; bis „24:00“ wird akzeptiert. Darum füllt `ZEP_FILL_JS`
  die Zeiten mit Pausen, setzt die Dauer mit und wiederholt bis zu 4× in wechselnder Reihenfolge.
  Fehlermeldung nennt Soll- und Ist-Wert.

### Windows-Betrieb
- Python **3.12** (für 3.15 gibt es kein `python-rtmidi`-Wheel); venv unter `%LOCALAPPDATA%\buzzer_zep\venv`.
- `windows/buzzer_start.vbs` (pythonw ohne Konsole), `windows/buzzer_stop.vbs` (WMI, beendet beide
  venv-Prozesse, ignoriert „nicht gefunden“). VBS-Dateien in cp1252 + CRLF halten.
- Arbeitsordner (OneDrive): `C:\Users\StrafehlAndré\OneDrive - Natuvion GmbH\Projekte\Zeiterfassung`.

### macOS
- Homebrew-Python + `python-tk`; `mac/timeBuzzer Start.app` / `Stop.app` (bash, nohup, pgrep/pkill).

## 4. Fehlgeschlagene / verworfene Wege (nicht wiederholen)

- ZEP-REST-API: kein Token vorhanden → komplett entfernt; nur noch CSV + Web-Automatisierung.
- Python 3.15 unter Windows (rtmidi baut nicht); Apple-Python 3.9 auf dem Mac (kein tk) .
- `py install 3.12`: Legacy-Launcher, kein Installer für 3.12.16 → 3.12.10-Installer genutzt.
- ZEP-Löschen über Browser-Dialog/`confirm()` abfangen → greift nicht (eigenes Popup).
- Zeiten im ZEP-Formular direkt hintereinander setzen → bei 24:00 / Vorbelegung verschiebt ZEP „von“.
- Stop-VBS ohne Fehlerbehandlung → Fehler 80041002, weil der zweite venv-Prozess schon weg ist.
- Legende in der Tagestabelle als Spalte → horizontaler Scrollbalken; jetzt eigene Zeile.
- Scrollbalken überdeckte letzte Spalte → `_refit` nach Erscheinen.
- Dialog „Buchung prüfen“ (erst immer, dann nur mit Bemerkung) → auf Wunsch ganz entfernt.
- **OneDrive setzt `buzzer_zep.py` im Arbeitsordner wiederholt auf ältere Stände zurück** (5×).
  Nach jedem Schreiben Größe prüfen (`device_list_dir`). Offener Vorschlag: Programm in lokalen Ordner
  (z. B. `C:\Users\StrafehlAndré\buzzer_zep`) verlegen, Daten in OneDrive lassen (`data_dir` in config).

## 5. Tests (in der Cloud-Sitzung)

- `/usr/bin/python3.12` mit tkinter, mido, PIL, pyflakes, playwright unter `xvfb-run`.
- ZEP-Mock (`index.html` + `server.py` auf 127.0.0.1:8765) bildet Neu/Bearbeiten/Löschen/Bestätigungs-Popup
  und die von/bis/Dauer-Nachrechnung nach. Liegt nur temporär (/tmp/zepmock) – bei Bedarf neu bauen.
- Im echten ZEP nur lesend testen, Dialoge mit `#Abbrechen` schließen, **nie** Testdaten speichern;
  Buchungen in ZEP nur nach Andrés Zustimmung.

## 6. Offene Punkte

- Programm aus OneDrive verlegen (wartet auf Andrés OK).
- Prüfen, ob das tägliche Backup auf Windows anläuft (Logzeile „⛁ Sicherung angelegt“).
- Optional: ZEP-Vorschau bekommt bei langen Vorgangsnamen einen horizontalen Scrollbalken.
- Optional: „Backup wiederherstellen“ in der Übersicht.
