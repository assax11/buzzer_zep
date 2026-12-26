# Projektkontext buzzer_zep (Übergabe für neue Chats)

Stand: 10.12.2026 (Restbudget + automatischer Projektabgleich ergänzt).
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
  begrenzt auf Datenbereich, Zeilen bearbeiten/hinzufügen/löschen). Zeitstrahl (`day_timeline`):
  Tooltip (`Tooltip`, von–bis, Dauer, Projekt·Vorgang, Bemerkung) und Klick → `Overview.select_booking`
  markiert die Tabellenzeile hellgrün (`day_rows[id(bk)]`) und scrollt sie ins Bild; Block mit Rahmen.
- **„⇪ An ZEP (n offen)“** → Abgleich mit ZEP über die Weboberfläche (Playwright + Edge/Chrome), da kein API-Token.
- Nach jedem ZEP-Abgleich (auch ohne offene Buchungen: „⟳ Projekte & Budgets aktualisieren“) werden
  `projects.json` und `budget.json` aus ZEP aktualisiert; **Restbudget** in Vorgangsauswahl,
  Tagesübersicht und Beenden-Popup.
- Läuft auf **Windows** (Hauptrechner) und **macOS**.
- Alternativ zum timeBuzzer: **Drehknopf mit Display** (`knopf.py`, Firmware `buzzer_knopf/`), automatisch erkannt.

## 2. Anforderungen (von André, chronologisch verdichtet)

- Erfassung per Knopf; Projekt/Vorgang-Popup; nur unterste Vorgänge, Pfad in `[ ]`; Projekte per Auge
  aus-/einblendbar (ausgeblendete unter Trennstrich, grau); zuletzt gewählter Eintrag vorselektiert,
  Liste möglichst oben.
- Keine Mindestdauer; immer auf **volle 15 Min.** runden (Beginn abrunden, Dauer aufrunden, keine
  Überlappung mit der letzten Buchung).
- Ring: **grün blinken** im Beenden-Popup, **gelb pulsieren** im Leerlauf (nicht bis ganz aus abdunkeln),
  rot/blau-Blinken 1,5× so lang bei gleicher Geschwindigkeit (kein neuer Config-Parameter).
- ~~Popup beim Start der Erfassung~~ entfernt; stattdessen Einblendung unten links (auch mit timeBuzzer,
  dann nur während einer Erfassung).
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
  **„Überschneidungen vermeiden“** (früher „lückenlos anordnen“; nur die Dauer zählt): neue Buchung behält
  ihre Uhrzeit, solange sie nichts in ZEP überschneidet; sonst nächstgelegene passende Lücke direkt vor/hinter
  dem kollidierenden Block (nicht vor 06:00; Start vor 06:00 → 08:00). Seit 10.12. – vorher wurde alles
  hinter die letzte ZEP-Buchung des Tages gehängt (nachgetragene 09:15-Buchung landete bei 16:45).
  Geänderte und gelöschte Zeilen ebenfalls synchronisieren; gelöschte bleiben bis zum Sync
  durchgestrichen/grau mit rotem ⇪ sichtbar (↺ wiederherstellen).
- Restbudget (10.12.): auf dem Vorgang in h – bei der Vorgangsauswahl und in der Tagesübersicht.
  Aktualisierung über Checkbox „Projekte und Budgets aktualisieren“ im ZEP-Dialog: beim ersten Übertrag
  des Tages angehakt (budget.json `fetched` ≠ heute), danach aus; gibt es nichts zu übertragen,
  holt der Hauptknopf nur Projekte/Budgets.
  Dabei gleich `projects.json` automatisch aktualisieren. André sieht die Vorgangstabelle aller Projekte.
- Faktura-Ring in Tages- und Monatsansicht: Soll 8 h/Tag, 160 h/Monat (`faktura_day_h`/`faktura_month_h`);
  erst fakturierbar (grün), dann nicht fakturierbar (gelb); außen bis Soll, Überstunden im inneren Ring;
  nur fakturierbare Vorgänge zählen (Fakturierbarkeit wie in ZEP).
- Taste statt Knopf: `hotkey` (Standard F10) global = Knopfdruck; Windows `RegisterHotKey` (ctypes,
  eigener Thread mit GetMessage-Schleife, Queue → `App.poll`), macOS Carbon `RegisterEventHotKey` per ctypes im Haupt-Thread,
  Linux `pynput`. Einblendung ohne Hardware: Klasse `Overlay` (overrideredirect, topmost, Position
  über SPI_GETWORKAREA), ein-/ausgeblendet in `App.update_hotkey()`, Klick → `key_q` ("click").
  Fakturierbarkeit je Buchung: `fakt_code()`, `fakt_choice()` (Vorbelegung, fest?),
  `row_billable()` (fest → ZEP, sonst CSV `billable`); `billable` ist in `ZEP_FIELDS`; Auswahl reist
  im Beenden-Popup als `sel["billable"]` mit; `ZEP_FILL_JS` setzt die Checkbox `fakturierbar`, wenn
  nicht gesperrt. Picker: mehrere Auswahlfelder nebeneinander, 6. Tupel-Element = Hinweis. Faktura-Bubble: `fakt_pill()`/`set_fakt_pill()`, `App.billable_of(tid, act)`,
  Picker-Parameter `bubble` (Spalte „f“), `info_box` akzeptiert (Text, fakturierbar). Nur ohne angeschlossenen timeBuzzer belegt (`App.update_hotkey()` bei connect/
  disconnect, `HotKey.set_active()`; Windows per PostThreadMessage 0x8001/0x8002 an den Hotkey-Thread,
  Mac Register/UnregisterEventHotKey). Das HotKey-Objekt muss in `App.hotkey` gehalten werden (Carbon-Rückruf, sonst
  Absturz beim Tastendruck). **Nicht pynput auf dem Mac**: Absturz (TSMGetInputSourceProperty aus Nebenthread →
  dispatch_assert_queue_fail, SIGTRAP) auf macOS 27.
- Backup: täglich, vor dem ersten Schreibzugriff des Tages, Ordner `backup/` (wird angelegt),
  `backup_keep` (Default 10) = die letzten n **Tage mit Änderungen** (nicht Kalendertage).

## 3. Technik / Lösungswege

### Hardware (MIDI, Kanal 12 = mido-Kanal 11)
- Drehrad CC 80 (absolut 0–127, Differenz auswerten), Berührung CC 81, LEDs CC 70–78, Knopf CC 82
  (per `--learn` ermittelt, steht in `config.json`).

### Drehknopf mit Display (VIEWE UEDX24240013-MD50E, seit 23.12.)
- ESP32-C3 + GC9A01 (240×240, sichtbar Ø 32,4 mm, Rest ist Gehäuserand); USB-seriell `303A:1001`,
  Protokoll im Kopf von `buzzer_knopf/src/main.cpp`. PC-Seite: `knopf.py` (eigener Thread), in `App`:
  `connect()` (Drehknopf vor MIDI), `update_view()`, `show_booked()`, `turn(accel=False)`.
- **USB-C auf USB-C am Mac: Gerät wird nicht erkannt** (kein Strom) → USB-A-Adapter/Hub dazwischen.
- Drehgeber: 2 Signalwechsel je Raste; er ruht an der Kante von A, darum zählt die Firmware bei
  B-Wechseln. Vorher: Klicks mit 0 oder 2 Zeilen. Vereinzelt noch Hakler gemeldet; nächster Schritt:
  Rohsignale mit Befehl `E` Klick für Klick aufzeichnen (Datenblatt EC11 nennt 4 Wechsel je Raste).
- Rasten meldet eine eigene Aufgabe (`report`) mit Vorrang vor dem Zeichnen; Befehl `T` = Messwerte.
- Ring: Pulsieren (gelb, nur Ansicht `idle`) und Lauflicht (grün) rechnet der Knopf selbst (`ui_ring_effect`);
  im Beenden-Popup ersetzt das Lauflicht dort das grüne Blinken.
- Bild drehen: gezeichnet wird immer gerade, erst `blit()`/`tiltRow()` in `ui.cpp` drehen beim Übertragen;
  der Ring wird unverändert kopiert. 180° macht das Display (`setRotation`). Lauflicht auch schräg ~62 Bilder/s,
  Blättern 71 statt 52 ms je Eintrag. Gespeichert per `Preferences` (`knopf`: `gedreht`, `winkel`).
- Menü ohne Verbindung (`menu()` in `main.cpp`): kein Touch, darum Drehen/Drücken. Start in der Mitte;
  Rasten innerhalb 150 ms zählen als eine (gemessen: Doppelrasten 60–145 ms, kein Prellen).
  Test ohne Drehen über die serielle Schnittstelle: `M 1`, `M -1`, `M P`, `M`.
- Einzelne Schrift neu erzeugen: `tools/schrift.py <Ordner> font_sek`; Inter 3.19 (OTF).
- Gehäuse: `buzzer_knopf/gehaeuse/` (SolidCraft, gedruckt und fertig; soll so bleiben).
- Vor dem Flashen `buzzer_zep` beenden (belegt den Port) und André fragen.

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
- Budget/Projekte: `ZepWorker.refresh_data()` (nach den Aufträgen, auch bei Abbruch; nicht bei Stopp)
  → Queue `("data", struct, pages)` → `ZepDialog.apply_data()` (Tk-Thread): `merge_projects()`
  (hidden/label/default_activity bleiben, Auto-Label „Name  ·  Pfad“ bei doppelten Namen,
  `App.data` wird in place ersetzt) und `build_budget()` → `budget.json`
  (`tasks[tid]={plan,ist,pid,name}`, `projects[pid]={plan,ist}`; nicht gelesene Projekte behalten alten Stand).
  `task_budgets(extra)` = Plan − Ist − offene Buchungen (create +h, update +Δ, delete −ref-h);
  Minimum aus Vorgangs- und Projektrest (`scope`). `Picker.open(badge=…)` = rechte Spalte
  (Farbe nicht in markierter Zeile; Breite per Schriftmessung, Textspalte füllt den Rest per
  `<Configure>` – feste Breiten ließen die Spalte unter Windows-Skalierung aus dem Bild rutschen).
  Auswahllisten: farbige Kästchen „xx von yy h“ (kleinere Schrift, grün/gelb/rot, grau bei ausgeblendet) –
  `tk.Label` über Spalte c, positioniert per `tree.bbox` (`Picker.place_pills`, nach Scrollen/Größe),
  da Treeview Zellen nicht einzeln färben kann. Übersicht/Beenden-Popup: „Rest x h von y h“. Projektauswahl: `project_budget()` – ein Vorgang = dessen Budget,
  mehrere = „Σ“ Summe der eingeblendeten Vorgänge mit eigenem Budget (`own`), gedeckelt durch den
  Projektrest (`proj`); ein aufgebrauchter Einzelvorgang färbt die Zeile mind. gelb. `budget_level`: rot ≤ 0, gelb unter 10 % des Plans (mind. 8 h, max. 40 h).
  `Picker.open(warn=…)` = roter/gelber Hinweis oben in der Vorgangsauswahl (`App.budget_warning`).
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
- Fakturierbarkeit: Im Formular steht `var fakturierbarkeitNachVorgangUndTaetigkeit =
  {Vorgang: {Tätigkeit: Code}}` (Script im Formular, wird bei refreshForm je Projekt neu geliefert).
  Code % 2 = Checkbox `fakturierbar` voreingestellt, Code >= 2 = fest (gesperrt). Wird in
  `ZEP_STRUCT_JS` gelesen und als `fakt` je Vorgang in `projects.json` gespeichert; `fakt_index()` /
  `is_billable()` werten es aus. Die Spalte `col-fakturierbar` der Projekt-Vorgangstabelle ist nur ein
  Einstellungs-Knopf (immer gleiches Icon) und taugt nicht dafür. Hinweis: ZEP stellt auch interne
  Projekte wie Presales (DE4400), AOI (DE9987) und Weiterbildung als fakturierbar voreinstellbar (Code 1) ein.
- Löschen: Link „Projektzeit löschen“ → **eigenes Popup** `.zep-confirmpopup` (`#popup-message`,
  `input.confirm-button` kurz disabled) – **kein** Browser-`confirm()`.
- Woche: `#calendar-btn-prev`/`#calendar-btn-next`.
- **Projektstruktur:** im Neu-Dialog `projektId`-Optionen = buchbare Projekte (Wert = Projekt-ID).
  Nach `refreshForm()` wird das Formular **ersetzt** (neues Element, ~0,3 s). `vorgangId`-Optionen:
  `data-parent-ids` (Eltern-IDs, nächster zuerst, `_root`), `data-indent-images` enthält `treetable_leaf`
  bei untersten Vorgängen. Pfad = Elternnamen „A / B“. Tätigkeit neuer Vorgänge: Vorgang wählen,
  `taetigkeit.value` lesen. `ZEP_STRUCT_JS`, ~10 s für 20 Projekte.
- **Budget:** Projektseite `index.php?menu=ProjektVerwaltungMgr&modelContentMenu=true&contentModelId=<Projekt-ID>`
  (per `fetch` im Seitenkontext, ohne CLIENTSESSID). Tabelle `table[id^=htmltable_ProjektVorgaengeTableMgr]`,
  Zellen `.col-rowid` (Vorgangs-ID, leer bei „Gesamtprojekt“), `.col-tree`, `.col-bezeichnung`,
  `.col-planStunden`, `.col-istStunden` (deutsche Zahlen „1.234,50“; Ist = alle Mitarbeiter).
  Elternknoten-Plan = Summe der Kinder (darum keine Elternknoten als Ersatz, nur Gesamtprojekt).
  Projekt-Einstellung „Überbuchung verhindert“ sperrt Buchungen über Plan (Auslöser der Anforderung:
  V01.04 Mako 424 Plan / 435,5 Ist).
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

- ZEP-Übertrag: Fehler einer Buchung -> `("fail", i, grund)`, Worker macht weiter; Abbruch nur nach
  3 technischen Fehlern in Folge (Timeout/Exception). Dialog sammelt `self.failed`.

## 5. Tests (in der Cloud-Sitzung)

- `/usr/bin/python3.12` mit tkinter, mido, PIL, pyflakes, playwright unter `xvfb-run`.
- ZEP-Mock (`index.html` + `server.py` auf 127.0.0.1:8765) bildet Neu/Bearbeiten/Löschen/Bestätigungs-Popup
  und die von/bis/Dauer-Nachrechnung nach. Für Budget/Projekte (10.12.) ein eigener kleiner Mock
  (Projekt-/Vorgangsoptionen mit Baum, Formular-Ersatz bei refreshForm, Projektseite mit Vorgangstabelle);
  Playwright dort mit `zep_browser: "chrome"` (/opt/google/chrome). Liegt nur temporär (/tmp/zepmock) – bei Bedarf neu bauen.
- Im echten ZEP nur lesend testen, Dialoge mit `#Abbrechen` schließen, **nie** Testdaten speichern;
  Buchungen in ZEP nur nach Andrés Zustimmung.

## 6. Offene Punkte

- Restbudget/Projektabgleich (10.12.) im echten Betrieb prüfen: erster „An ZEP“ bringt laut Test
  3 neue Vorgänge (DE100141 0003, GASAG V03 2027/Q2, DE99999_UTIL Dezember 2026) und 4 Namenskorrekturen.
- „Nur als übertragen markieren“ aktualisiert die Budgets nicht (Ist bleibt bis zum nächsten Abgleich alt).

- Programm aus OneDrive verlegen (wartet auf Andrés OK).
- Prüfen, ob das tägliche Backup auf Windows anläuft (Logzeile „⛁ Sicherung angelegt“).
- Optional: ZEP-Vorschau bekommt bei langen Vorgangsnamen einen horizontalen Scrollbalken.
- Optional: „Backup wiederherstellen“ in der Übersicht.

### Installer (Windows, 26.12.)
- `windows/Installieren.cmd` → `windows/install.ps1` (UTF-8 **mit BOM** speichern, sonst liest Windows
  PowerShell 5.1 die Umlaute falsch; nur PS-5.1-Syntax). Python 3.12 suchen (`py -3.12`,
  `%LOCALAPPDATA%\Programs\Python\Python312`), sonst winget `--scope user`, sonst python.org 3.12.10
  (`/quiet InstallAllUsers=0 Include_launcher=0`). venv fest unter `%LOCALAPPDATA%\buzzer_zep\venv`
  (erwartet buzzer_start.vbs), requirements ohne pynput. Kopiert nur Programmdateien, config.json nur wenn
  fehlend, beendet laufende Instanz vorher. Quelle: Skriptordner oder dessen Elternordner, sonst GitHub-ZIP
  von main. Verknüpfungen über WScript.Shell (Startmenü „Zeiterfassung“, Autostart optional).
  Syntaxprüfung hier: pwsh von GitHub-Releases nach /tmp/pwsh laden, Parser::ParseFile.
  Auf Windows selbst bisher nicht ausprobiert (Stand 26.12.).
