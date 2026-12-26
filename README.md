# timeBuzzer Zeiterfassung

Eigenes Python-Programm für den **timeBuzzer** (Dreh-/Drückknopf), unabhängig von der Hersteller-App.
Alternativ mit einem **Drehknopf mit Display** (VIEWE UEDX24240013-MD50E, Firmware in `buzzer_knopf/`);
welches Gerät angeschlossen ist, erkennt das Programm selbst.
Projekt und Vorgang werden am Drehrad gewählt, die Zeiten landen in einer CSV-Datei
(z. B. zum späteren Übertrag nach ZEP).

## Funktionen

- **Drücken:** Projekt wählen → Vorgang wählen → Erfassung startet (LED grün, kurzes Info-Popup)
- **Erneut drücken:** fortsetzen / beenden und behalten / beenden und löschen –
  Datum, Von, Bis, Dauer (rechnen sich gegenseitig nach), Einsatzort (Remote / DE – außer Haus) und
  Bemerkung editierbar
- **Doppelklick:** Übersicht *Tag* (Zeitstrahl, Buchungen je Projekt) bzw. *Monat* mit Kreisgrafik;
  mit ◀ ▶ (Maus) durch die erfassten Tage/Monate blättern. Zeitstrahl: Maus über einem Block zeigt
  von–bis, Dauer und Bemerkung; Klick markiert die zugehörige Zeile in der Tabelle
- **Drehknopf mit Display (optional):** zeigt Projekt, Vorgang, Laufzeit und Restbudget, in den Listen
  den aktuellen Eintrag; der Ring am Displayrand übernimmt die LED-Farben. Braucht `pyserial`. Umstecken
  im Betrieb geht; sind beide Geräte angeschlossen, hat der Drehknopf Vorrang. Das Bild lässt sich am Knopf
  drehen, solange das Programm nicht läuft (siehe `buzzer_knopf/README.md`).
- **Ohne Hardware – Taste statt Knopf:** `"hotkey": "F10"` (Standard) wirkt überall wie ein Druck auf
  den Drehknopf, auch wenn ein anderes Programm vorne ist: einmal = Erfassung starten/beenden,
  zweimal schnell = Übersicht. In den Popups dann Pfeiltasten, Enter und Esc. Andere Tasten z. B.
  `"ctrl+alt+z"` oder `"F9"`; `""` schaltet die Taste ab. Windows und macOS brauchen kein
  Zusatzpaket und kein besonderes Recht (am Mac F-Tasten ggf. mit fn drücken; Buchstaben gelten nach
  ihrer Lage auf der US-Tastatur, z. B. ist „z“ dort die Taste mit dem Y). Nur Linux braucht `pynput`. Ohne angelernten Knopf startet
  das Programm trotzdem, solange eine Taste gesetzt ist. Ist der timeBuzzer angeschlossen, gibt das
  Programm die Taste frei (Option `hotkey_with_hardware`).
- **Einblendung unten links:** Ohne timeBuzzer immer, mit timeBuzzer während einer Erfassung zeigt
  eine kleine Einblendung unten links über der Taskleiste Projekt, Vorgang und Laufzeit der laufenden Erfassung (sonst
  „Keine Erfassung“). Klick = wie Knopfdruck. Bei laufender Erfassung schiebt sie sich nach 5 s
  auf den grünen Balken mit „»“ zusammen (gleiche Höhe); Maus darüber klappt sie wieder auf. Abschaltbar mit
  `"overlay": false`.
- **Fakturierbarkeit wählen:** Im Beenden-Popup und im Bearbeiten-Dialog steht rechts neben dem
  Einsatzort die Auswahl „fakturierbar / nicht fakturierbar“, vorbelegt wie in ZEP. Gibt ZEP sie
  für den Vorgang fest vor, ist nur dieser Wert zu sehen („fest in ZEP“). Die Wahl wird in der
  Spalte `billable` gespeichert und beim Übertragen in ZEP gesetzt.
- **Faktura je Tag (Monatsansicht):** Balkengrafik unter der Projekttabelle – je Tag ein gestapelter
  Balken (fakturierbar grün, nicht fakturierbar gelb) mit roter Soll-Linie (`faktura_day_h`, 8 h).
  Wochenenden ohne Buchungen grau in Soll-Höhe. Maus über einem Tag zeigt die Zahlen, Klick öffnet
  die Tagesansicht.
- **Stunden aufgeteilt:** Tages- und Monatsübersicht zeigen je Buchung, Projekt und in der Summe
  die Spalten „Fakt.“, „Nicht fakt.“ und „Gesamt“.
- **Faktura-Bubble:** Überall, wo ein Vorgang steht, zeigt eine kleine Marke, ob er laut ZEP
  fakturierbar ist – grünes **€** = fakturierbar, graues **kein €** = nicht fakturierbar: in der
  Vorgangsauswahl (und in der Projektauswahl, wenn alle Vorgänge des Projekts gleich sind), im
  Beenden-/Info-Popup, in der Tagesübersicht und im Bearbeiten-Dialog. Erscheint erst nach dem
  ersten Projektabgleich mit ZEP.
- **Faktura (Tag und Monat):** zweiter Ring unter der Kreisgrafik – fakturierbare Stunden gegen das
  Soll (`faktura_day_h` 8 h, `faktura_month_h` 160 h in `config.json`). Jeder Ring fasst das Soll:
  zuerst füllen die fakturierbaren Stunden (grün), danach die nicht fakturierbaren (gelb) – erst den
  äußeren Ring, Überstunden dann den inneren. Beispiel 7,5 h fakturierbar + 1,5 h nicht: außen 7,5 h
  grün + 0,5 h gelb, innen 1 h gelb. Ob eine Buchung fakturierbar ist, entscheidet
  wie in ZEP der Vorgang mit der Tätigkeit (Voreinstellung aus dem Dialog „Projektzeit erfassen“,
  beim Projektabgleich als `fakt` in `projects.json` gespeichert). Ohne diese Daten zählt die
  Spalte `billable` der CSV.
- **Tagesansicht bearbeiten (Maus):** Zeile anklicken = Buchung bearbeiten (Projekt, Vorgang,
  Datum, Von/Bis/Dauer – rechnen sich gegenseitig nach –, Einsatzort, Bemerkung);
  „＋ Buchung hinzufügen“ für Nachträge; ✕ = löschen
- **An ZEP übertragen (Übersicht, „⇪ An ZEP“):** Zeitraum wählen (vorbelegt mit erstem bis letztem
  offenen Tag), Vorschau, optional Überschneidungen vermeiden (Uhrzeit bleibt, solange frei; sonst nächste passende Lücke; Dauer bleibt). Das Programm bucht
  über die ZEP-Weboberfläche in einem eigenen Browserfenster (Edge unter Windows, Chrome auf dem Mac),
  markiert übertragene Buchungen in `buchungen.csv` (Spalte `zep`) und zeigt sie mit ✓.
  „Nur als übertragen markieren“ für Buchungen, die schon in ZEP stehen. Kein API-Token nötig;
  beim ersten Mal im Browserfenster bei ZEP anmelden (bleibt gespeichert).
  Auch Änderungen und Löschungen bereits übertragener Buchungen werden abgeglichen:
  geänderte Zeilen sind mit ✎ markiert, gelöschte bleiben unsichtbar vorgemerkt; beim Übertrag
  sucht das Programm den Eintrag im ZEP-Wochenkalender (Datum + Uhrzeit), ändert bzw. löscht ihn
  und bucht danach neue Einträge. Reihenfolge je Tag: löschen, ändern, neu.
- **Projekte und Restbudgets aus ZEP:** Checkbox „Projekte und Budgets aktualisieren“ im Dialog
  „An ZEP“ – beim ersten Übertrag des Tages angehakt, danach nicht mehr (Merker: Abrufzeit in
  `budget.json`). Steht nichts an, holt der Knopf „⟳ Projekte & Budgets aktualisieren“ nur diese.
  Angehakt liest das Programm nach dem Übertrag nur lesend
  - die buchbaren Projekte und untersten Vorgänge aus dem Dialog „Projektzeit erfassen“ und gleicht
    `projects.json` ab (neue kommen eingeblendet dazu, nicht mehr buchbare fallen weg, Namen/Pfade
    werden aktualisiert, ebenso die Fakturierbarkeit je Vorgang; ausgeblendete Einträge, eigene Labels und Tätigkeiten bleiben;
    Sicherung `backup/projects_JJJJ-MM-TT.json`),
  - Plan- und Ist-Stunden je Vorgang und Gesamtprojekt von den Projektseiten (Abschnitt „Vorgänge“,
    Ist = alle Mitarbeiter) nach `budget.json` (nur eingeblendete Projekte).
  **Restbudget** = Plan − Ist − eigene, noch nicht übertragene Buchungen. Hat ein Vorgang kein
  eigenes Budget oder ist das Gesamtprojekt knapper, gilt der Projektrest („(Projekt)“).
  In Projekt- und Vorgangsauswahl als kleines farbiges Kästchen „xx von yy h“ (grün = ok, gelb = knapp,
  rot = aufgebraucht). Projektauswahl: bei mehreren Vorgängen Summe der
  eingeblendeten Vorgänge mit eigenem Budget, höchstens der Rest des Gesamtprojekts),
  in der Tages- und Monatsübersicht unter jedem Projekt (je gebuchtem Vorgang) und im Beenden-Popup
  (rot, wenn die Buchung das Restbudget übersteigt). Anzeige „Rest x h von y h“; gelb = knapp
  (unter 10 % des Plans, mindestens 8 h, höchstens 40 h), rot = aufgebraucht. In der Vorgangsauswahl
  erscheint dann oben ein Warnhinweis.
- **Ruhezustand:** LED pulsiert gelb – so sieht man, dass das Programm läuft
- Projekte/Vorgänge per Auge-Symbol aus- und einblenden
- Buchungen auf volle 15 Minuten aufgerundet; laufende Erfassung übersteht Neustart/Absturz
- Optional: Info-Popup bei Annäherung der Hand (Annäherungssensor, CC 81)

Der timeBuzzer meldet sich als USB-MIDI-Gerät: Drehrad = CC 80, Annäherung = CC 81,
LEDs = CC 70–78, Knopf wird mit `--learn` angelernt.

## Installation

### Windows mit Installer (empfohlen, z. B. für Kollegen)

1. Auf GitHub **Code → Download ZIP** (oder das fertige Setup-ZIP) herunterladen und entpacken.
2. Im Ordner `windows` doppelt auf **`Installieren.cmd`** klicken (Windows fragt evtl. nach, weil die
   Datei aus dem Internet kommt → „Ausführen“). Keine Administratorrechte nötig.

Der Installer
- sucht Python 3.12 und installiert es sonst für den Benutzer (winget, sonst python.org),
- legt die Python-Umgebung unter `%LOCALAPPDATA%\buzzer_zep\venv` an und installiert alle Pakete,
- kopiert das Programm nach `%USERPROFILE%\Zeiterfassung` (änderbar; OneDrive-Ordner meiden),
- legt `config.json` an (nur wenn keine da ist),
- richtet im Startmenü den Ordner „Zeiterfassung“ (starten / beenden / Ordner) und auf Wunsch den
  Autostart ein,
- lernt auf Wunsch einen angeschlossenen timeBuzzer an (ohne Hardware genügt F10).

Erneut ausführen = **Update**: Programmdateien werden ersetzt, eigene Daten (`config.json`,
`projects.json`, `buchungen.csv`, …) bleiben. Fehlen neben dem Installer die Programmdateien, lädt er
den aktuellen Stand von GitHub. Optionen: `install.ps1 -Ziel D:\Zeit -KeineVerknuepfungen -OhneFragen`.

Nach der Installation: zweimal schnell F10 = Übersicht → „⇪ An ZEP“ → „Projekte & Budgets
aktualisieren“. Im Browserfenster einmal selbst bei ZEP anmelden; danach holt das Programm die
eigenen Projekte und Vorgänge.

### Von Hand

Voraussetzung: Python mit tkinter. **Windows: Python 3.12** (für `python-rtmidi` gibt es neuere fertige Pakete nicht).

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip ...
cp config.example.json config.json
cp projects.example.json projects.json            # eigene Projekte eintragen
.venv/bin/python buzzer_zep.py --learn            # Knopf anlernen (Hersteller-App vorher beenden)
.venv/bin/python buzzer_zep.py
```

Für glatte Kreisgrafiken unter Windows `pip install pillow` (macOS glättet selbst; ohne Pillow
funktioniert alles, nur mit kantigeren Rändern).
Für den ZEP-Übertrag zusätzlich `pip install playwright` (nutzt den installierten Edge/Chrome,
kein Browser-Download nötig).

Für den Drehknopf mit Display zusätzlich `pip install pyserial` und einmalig die Firmware aufspielen
(siehe `buzzer_knopf/README.md`); `--learn` ist dafür nicht nötig. `knopf.py` muss neben `buzzer_zep.py`
liegen. Verbindungstest: Programm beenden, dann `python knopf.py`.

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

## Konfiguration (`config.json`)

`config.json` liegt neben `buzzer_zep.py` (Vorlage: `config.example.json`). Jede Option ist
optional: Fehlt sie, gilt der Standardwert aus der Tabelle. Nach einer Änderung das Programm neu
starten. Achtung JSON: Texte in `"…"`, `true`/`false` klein, kein Komma nach dem letzten Eintrag.

### Knopf und Taste

| Option | Standard | Bedeutung |
|---|---|---|
| `button` | – (per `--learn`) | Welches MIDI-Signal der Druck auf den Knopf ist, z. B. `{"type": "control_change", "number": 82, "press_min": 64}`. Wird mit `python buzzer_zep.py --learn` eingetragen. Ohne `button` startet das Programm nur, wenn `hotkey` gesetzt ist. |
| `midi_name` | `"timeBuzzer"` | Teil des MIDI-Gerätenamens, nach dem gesucht wird. |
| `knob` | `true` | Drehknopf mit Display verwenden, wenn er angeschlossen ist. `false` = nicht danach suchen. |
| `knob_port` | – (automatisch) | Fester Anschluss des Drehknopfs, z. B. `"COM5"` oder `"/dev/cu.usbmodem11401"`. Nur nötig, wenn die Suche ein anderes ESP32-Board stört. |
| `hotkey` | `"F10"` | Globale Taste, die wie ein Knopfdruck wirkt (einmal/doppelt). Auch mit Zusatztasten, z. B. `"ctrl+alt+z"`, `"F9"`; `""` = aus. Erlaubt: `ctrl`/`strg`, `alt`, `shift`, `win`/`cmd` + `F1`–`F24`, Buchstabe, Ziffer, `home`, `end`, `insert`, `pause` (nur Windows). |
| `hotkey_with_hardware` | `false` | `false` = Taste nur belegen, solange kein timeBuzzer angeschlossen ist (sobald er steckt, ist z. B. F10 wieder für andere Programme frei; nach dem Abziehen wieder aktiv). `true` = Taste immer belegen. |
| `overlay` | `true` | Ohne angeschlossenen timeBuzzer immer, mit timeBuzzer während einer Erfassung: kleine Einblendung unten links über der Taskleiste mit Projekt, Vorgang und Laufzeit (bzw. „Keine Erfassung“). Klick darauf = Knopfdruck, Doppelklick = Übersicht. Rechte Maustaste ziehen = verschieben (wird gemerkt; nahe am Bildschirmrand rastet sie ein und klappt vom Rand weg auf; auf die Taskleiste gezogen liegt sie darüber), Doppelklick rechts = Standardplatz. Mit dem Drehknopf mit Display aus. `false` = aus. |
| `overlay_collapse_s` | `5` | Bei laufender Erfassung schiebt sich die Einblendung nach so vielen Sekunden auf den grünen Balken mit „»“ zusammen (gleiche Höhe); Maus darüber klappt sie auf. `0` = nie zusammenschieben. |
| `overlay_hover_close_s` | `1` | Per Maus aufgeklappte Einblendung schiebt sich so viele Sekunden nach dem Verlassen wieder zusammen. |
| `bounce_s` | `0.08` | Entprellen: Drücke innerhalb dieser Sekunden zählen nur einmal. |
| `double_press_s` | `0.4` | Zeitfenster für den Doppeldruck (= Übersicht öffnen). Größer = Doppeldruck leichter, Einzeldruck reagiert aber später. |

### Drehrad

| Option | Standard | Bedeutung |
|---|---|---|
| `wheel_step` | `1` | Rasten pro Listenschritt (2 = langsamer). |
| `wheel_accel` | `true` | Schnelles Drehen springt 2–3 Einträge pro Raste (nur timeBuzzer; Drehknopf mit Display: immer 1 Raste = 1 Eintrag). |
| `wheel_invert` | `false` | Drehrichtung umkehren. |

### Popups und Zeitüberschreitungen

| Option | Standard | Bedeutung |
|---|---|---|
| `picker_timeout_s` | `30` | Auswahl-/Beenden-Popup schließt sich nach so vielen Sekunden ohne Bedienung (eine laufende Erfassung läuft weiter, es geht nichts verloren). |
| `overview_timeout_s` | `60` | Übersicht schließt sich nach so vielen Sekunden ohne Bedienung (nicht während Bearbeiten/ZEP-Abgleich). |
| `touch_popup` | `true` | Info-Popup bei Berührung des Knopfs (nur bei laufender Erfassung). Funktioniert nicht an jedem Rechner (Windows-PC: `false`). |
| `touch_active_low` | `true` | Richtung des Berührungssignals (CC 81): `true` = Werte < 64 bedeuten „Hand da“. |
| `touch_hide_delay_s` | `1.0` | So lange bleibt das Berührungs-Popup nach dem Loslassen stehen. |

### LED-Ring

| Option | Standard | Bedeutung |
|---|---|---|
| `blink_ms` | `400` | Takt des Blinkens (z. B. grün im Beenden-Popup). |
| `idle_pulse` | `true` | Ring pulsiert, solange keine Erfassung läuft. |
| `idle_pulse_s` | `2.5` | Dauer eines Puls-Zyklus in Sekunden. |
| `idle_min` | `0.35` | Dunkelster Punkt des Pulsierens (0 = aus, 1 = volle Helligkeit). |
| `idle_color` | `[127, 90, 0]` | Farbe des Pulsierens als Rot, Grün, Blau (je 0–127), Standard gelb. |

Beim Drehknopf mit Display bestimmt die Firmware Takt, Farbe und Helligkeit des gelben Pulsierens
(`PULSE_…` in `buzzer_knopf/include/config.h`).

### Buchungen (`"booking": { … }`)

| Option | Standard | Bedeutung |
|---|---|---|
| `round_minutes` | `15` | Raster für die Rundung: Beginn wird abgerundet, Dauer aufgerundet. |
| `activity_id` | `"10"` | ZEP-Tätigkeit für neue Buchungen, wenn der Vorgang keine eigene hat (siehe `activities` in `projects.json`). |
| `work_location` | `"remote"` | Vorbelegung Einsatzort (`"remote"` oder `"D"` = DE – außer Haus). |
| `default_note` | `""` | Vorbelegung der Bemerkung. |
| `billable` | `true` | Fakturierbarkeit, solange ZEP für einen Vorgang noch nichts geliefert hat (danach zählt die Einstellung aus ZEP). |

### ZEP-Abgleich

| Option | Standard | Bedeutung |
|---|---|---|
| `zep_url` | `"https://www.zep-online.de/zepnatuvion/view/index.php"` | Adresse der ZEP-Projektzeiten. |
| `zep_browser` | `"msedge"` (Windows) / `"chrome"` (Mac) | Browser, den Playwright steuert (`"msedge"`, `"chrome"`). |
| `zep_arrange` | `true` | Vorbelegung des Schalters „Lückenlos anordnen“ im Übertragen-Dialog. |

### Übersicht und Sicherung

| Option | Standard | Bedeutung |
|---|---|---|
| `faktura_day_h` | `8` | Faktura-Soll pro Tag (Ring in der Tagesansicht). |
| `faktura_month_h` | `160` | Faktura-Soll pro Monat (Ring in der Monatsansicht). |
| `backup_keep` | `10` | Anzahl der täglichen Sicherungen von `buchungen.csv` in `backup/` (= letzte 10 Tage mit Änderungen); `0` = aus. |

### Beispiel (nur was vom Standard abweicht)

```json
{
  "button": {"type": "control_change", "number": 82, "press_min": 64},
  "touch_popup": false,
  "hotkey": "ctrl+F10",
  "booking": {"default_note": "", "work_location": "remote"}
}
```

## Dateien

| Datei | Inhalt | im Repo |
|---|---|---|
| `buzzer_zep.py` | das Programm | ja |
| `knopf.py` | Anbindung des Drehknopfs mit Display | ja |
| `buzzer_knopf/` | Firmware für den Drehknopf (PlatformIO), Gehäuse zum Drucken in `gehaeuse/` (SolidCraft) | ja |
| `config.example.json` / `config.json` | Einstellungen | nur Beispiel |
| `projects.example.json` / `projects.json` | Projekte und Vorgänge | nur Beispiel |
| `buchungen.csv` | Buchungen (`;`-getrennt, Excel-tauglich) | nein |
| `state.json`, `last.json`, `buzzer.log` | Laufzeitdaten | nein |
| `budget.json` | Plan-/Ist-Stunden aus ZEP (Stand des letzten Abgleichs) | nein |
| `backup/buchungen_JJJJ-MM-TT.csv` | tägliche Sicherung der Buchungen | nein |
| `backup/projects_JJJJ-MM-TT.json` | Sicherung vor automatischem Projektabgleich | nein |

Persönliche Dateien sind per `.gitignore` ausgeschlossen.

**Sicherung:** Einmal pro Tag, vor der ersten Änderung an `buchungen.csv` (Buchung, Bearbeiten,
Löschen, ZEP-Abgleich), wird der bisherige Stand nach `backup/` kopiert. Der Ordner wird bei Bedarf
angelegt. Es bleiben die letzten `backup_keep` Sicherungen erhalten (Standard 10, `0` = aus), also
die letzten 10 Tage mit Änderungen. Zurückholen: gewünschte Datei als `buchungen.csv` zurückkopieren
(Programm vorher beenden).

Änderungen je Release: siehe [CHANGELOG.md](CHANGELOG.md).
