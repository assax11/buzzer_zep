# Changelog

## Noch nicht veröffentlicht

### Geändert: Einblendung auch mit timeBuzzer, kein Start-Popup mehr
- Mit angeschlossenem timeBuzzer erscheint die Einblendung unten links, sobald eine Erfassung läuft,
  und verschwindet nach dem Buchen/Löschen wieder (ohne timeBuzzer weiterhin immer sichtbar).
- Das kurze Info-Popup nach dem Start einer Erfassung ist entfallen (Option `start_popup_s` entfernt).
  Das Popup bei Berührung des Knopfs (`touch_popup`) bleibt.

### Neu: Einblendung ohne Hardware
- Solange kein timeBuzzer angeschlossen ist: kleines, immer sichtbares Fenster unten links über der
  Taskleiste (Windows: Arbeitsbereich ohne Taskleiste, Mac: über dem Dock) mit Projekt, Vorgang und
  sekundengenauer Laufzeit; ohne Erfassung grau „Keine Erfassung · F10 oder Klick = starten“.
- Bei laufender Erfassung nach 5 s zusammengeschoben auf den grünen Balken mit „»“ (`overlay_collapse_s`,
  `0` = nie), in gleicher Höhe; Maus darüber klappt auf (startet nichts), 5 s nach dem Verlassen
  wieder zu.
- Klick = Knopfdruck (Doppelklick = Übersicht). Verschwindet, sobald der timeBuzzer steckt.
  `"overlay": false` schaltet es ab.

### Neu: Fakturierbarkeit wählen und Stunden aufteilen
- Beenden-Popup und Bearbeiten-Dialog: Auswahl „Fakturierbarkeit“ (fakturierbar / nicht fakturierbar)
  rechts neben dem Einsatzort, gleiche Darstellung. Vorbelegung aus ZEP; fest vorgegebene Werte
  (gesperrte Checkbox in ZEP) zeigen nur den einen Wert mit „fest in ZEP“.
- Die Wahl landet in der CSV-Spalte `billable`, zählt für Ring, Tabellen und Bubbles und wird beim
  ZEP-Abgleich als Checkbox „fakturierbar“ gesetzt (nur wenn ZEP sie nicht sperrt). Eine Änderung
  markiert die Buchung zum Abgleich.
- Regel: fest in ZEP → ZEP-Wert, sonst die gewählte Einstellung, ohne Eintrag die ZEP-Voreinstellung.
- Tages- und Monatsübersicht: Spalten „Fakt.“, „Nicht fakt.“, „Gesamt“ statt „Stunden“
  (Buchungen, Projekt-Zwischensummen, Summe).

### Neu: Faktura-Bubble
- Grünes „€“ bzw. graues „kein €“ neben dem Vorgang: Vorgangsauswahl, Projektauswahl (wenn alle
  Vorgänge gleich), Beenden-/Info-Popup („€ fakturierbar“ / „nicht fakturierbar“), Tagesübersicht
  und Bearbeiten-Dialog (aktualisiert sich bei Vorgangswechsel). Grundlage wie beim Faktura-Ring.

### Neu: Bedienung per Taste (ohne Hardware)
- `"hotkey": "F10"` in `config.json` (Standard F10, auch z. B. `"ctrl+alt+z"`, `""` = aus) wirkt global
  wie der Druck auf den Drehknopf (einfach/doppelt). Windows über RegisterHotKey, macOS über Carbon
  RegisterEventHotKey (beides ohne Zusatzpaket), Linux über das optionale Paket `pynput`. pynput wird
  auf dem Mac bewusst nicht genutzt: es stürzt auf aktuellem macOS ab (Layoutabfrage im Nebenthread). Danach bekommt das Popup den Fokus (Pfeile/Enter/Esc).
- Ist der timeBuzzer angeschlossen, wird die Taste freigegeben (wieder nutzbar für andere Programme),
  nach dem Abziehen wieder belegt. `"hotkey_with_hardware": true` = Taste immer belegen.
- Start auch ohne angelernten Knopf möglich; „Warte auf timeBuzzer“ steht nur noch einmal im Log.

### Neu: Faktura-Anzeige in der Übersicht
- Zweiter Ring unter der Kreisgrafik in Tages- und Monatsansicht: fakturierbare Stunden gegen das
  Soll (8 h pro Tag, 160 h pro Monat; `faktura_day_h` / `faktura_month_h` in `config.json`).
- Jeder Ring fasst das Soll: zuerst füllen die **fakturierbaren Stunden (grün)**, danach die
  **nicht fakturierbaren (gelb)** – erst den äußeren Ring, **Überstunden** dann den inneren Ring.
  Beispiel 7,5 h fakturierbar + 1,5 h nicht: außen 7,5 h grün + 0,5 h gelb, innen 1 h gelb.
- Mitte: fakturierbare Stunden und Prozent; darunter Soll, ggf. „+x h Überstunden“ und Legende.
- Fakturierbarkeit wie in ZEP je Vorgang und Tätigkeit: der Projektabgleich liest die Voreinstellung
  aus dem Dialog „Projektzeit erfassen“ (`fakturierbarkeitNachVorgangUndTaetigkeit`) und speichert sie
  als `fakt` in `projects.json`. Neue Buchungen schreiben den passenden Wert in die Spalte `billable`.
- **Monatsübersicht:** Restbudget der im Monat gebuchten Vorgänge unter jedem Projekt (wie in der Tagesansicht).
- Kreisgrafiken unter Windows mit Kantenglättung (über Pillow, `pip install pillow`).
- Solange noch kein Abgleich gelaufen ist, zählt die Spalte `billable` (bisher immer „ja“), mit Hinweis.

## Release 0.7 – 10.12.2026

Änderungen seit Release 0.6.

### Neu: Restbudget aus ZEP
- Plan- und Ist-Stunden je Vorgang und Gesamtprojekt werden aus ZEP gelesen (Projektseite,
  Abschnitt „Vorgänge“; Ist = alle Mitarbeiter) und in `budget.json` gespeichert.
- **Restbudget** = Plan − Ist − eigene, noch nicht übertragene Buchungen. Hat ein Vorgang kein
  eigenes Budget oder ist das Gesamtprojekt knapper, zählt der Projektrest.
- Anzeige als farbiges Kästchen „xx von yy h“ in **Projekt- und Vorgangsauswahl**
  (grün = ok, gelb = knapp, rot = aufgebraucht, grau = ausgeblendet). In der Projektauswahl
  bei mehreren Vorgängen die Summe der eingeblendeten Vorgänge.
- „Knapp“ = weniger als 10 % des Plans übrig (mindestens 8 h, höchstens 40 h).
- **Warnhinweis** oben in der Vorgangsauswahl, wenn ein Budget knapp oder aufgebraucht ist.
- **Tagesübersicht:** Restbudget der Vorgänge des Tages unter jeder Projektüberschrift.
- **Beenden-Popup:** Restbudget vor und nach der Buchung; roter Hinweis, wenn die Buchung das
  Budget übersteigt (ZEP lehnt sie bei „Überbuchung verhindert“ ab).

### Neu: Automatischer Projektabgleich
- Buchbare Projekte und unterste Vorgänge werden aus dem ZEP-Dialog „Projektzeit erfassen“ gelesen
  und mit `projects.json` abgeglichen: neue kommen dazu, nicht mehr buchbare fallen weg,
  Namen/Pfade werden aktualisiert. Ausgeblendete Einträge, eigene Labels und Tätigkeiten bleiben.
- Für neue Vorgänge wird die in ZEP voreingestellte Tätigkeit übernommen.
- Sicherung vor dem Abgleich: `backup/projects_JJJJ-MM-TT.json`.

### ZEP-Übertrag
- Checkbox **„Projekte und Budgets aktualisieren“**: beim ersten Übertrag des Tages angehakt,
  danach nicht mehr. Steht nichts zum Übertragen an, holt der Knopf
  „⟳ Projekte & Budgets aktualisieren“ nur diese Daten.
- **„Überschneidungen vermeiden“** (ersetzt „pro Tag lückenlos anordnen“): Neue Buchungen behalten
  ihre Uhrzeit, solange sie nichts in ZEP überschneiden. Sonst rücken sie in die nächstgelegene
  passende Lücke direkt vor oder hinter dem kollidierenden Block (nicht vor 06:00).
  Behebt: Nachgetragene Buchungen landeten bisher am Tagesende.
- Unerwartete Fehler beim Ausfüllen in ZEP brechen nicht mehr den ganzen Browserlauf ab; die
  Budgets werden trotzdem aktualisiert.

### Tagesübersicht
- **Zeitleiste:** Tooltip über einem Block mit von–bis, Dauer, Projekt/Vorgang und Bemerkung.
- **Klick auf einen Block** markiert die zugehörige Zeile in der Tabelle und scrollt sie ins Bild.

### Sonstiges
- `KONTEXT.md` als Übergabe-Zusammenfassung (Anforderungen, Code-Aufbau, ZEP-Details).
- README aktualisiert; `budget.json` in `.gitignore`.

## Release 0.6 – 04.12.2026

- Backup, Editierfunktion und ZEP-Übertrag.
