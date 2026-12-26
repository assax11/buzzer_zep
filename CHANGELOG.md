# Changelog

## Noch nicht veröffentlicht

### Installer für Windows
- `windows/Installieren.cmd` (startet `windows/install.ps1`): installiert bei Bedarf Python 3.12
  (ohne Adminrechte), legt die Python-Umgebung mit allen Paketen an, kopiert das Programm, legt
  `config.json` an, richtet Startmenü und Autostart ein und lernt auf Wunsch den timeBuzzer an.
  Erneut ausführen = Update, eigene Daten bleiben.

### Drehknopf: Bild ausrichten (Firmware neu aufspielen)
- Ohne Verbindung zeigt der Knopf „Nicht verbunden“ (bisher „Kein Kontakt“). **Drücken** öffnet ein Menü
  mit drei Symbolen: Bild um 180° drehen, Bildschirminhalt in 10°-Schritten bis ±90° drehen (Linie mit
  fester Skala), Zurücksetzen mit Rückfrage. Nach 5 s ohne Eingabe schließt es sich wieder.
- Die Ausrichtung bleibt im Knopf gespeichert, auch ohne Strom und nach einem Upload.

### Drehknopf: Ring
- Das gelbe Pulsieren macht der Knopf jetzt selbst: flüssig und mit deutlich mehr Unterschied zwischen
  hell und dunkel. Einstellbar mit `PULSE_…` in `buzzer_knopf/include/config.h`.
- Das grüne Lauflicht läuft auch in der Rückfrage nach dem Knopfdruck und in der Übersicht weiter.

### Drehknopf: Gehäuse
- SolidCraft-Modell des Gehäuses mit Druck- und Montagehinweisen in `buzzer_knopf/gehaeuse/`.

### Auswahl
- Vorgangsauswahl: Ist der zuletzt gebuchte Vorgang nicht in diesem Projekt, steht die Auswahl auf dem
  ersten eingeblendeten Vorgang (bisher landete sie auf „zurück", wenn der erste Vorgang ausgeblendet
  war). Gleiches für die Projektauswahl.

### Einblendung unten links
- Ist der Drehknopf mit Display angeschlossen, bleibt die Einblendung aus (der Knopf zeigt dasselbe).
- **Verschieben mit der rechten Maustaste** (gedrückt halten und ziehen). Die Position wird gemerkt
  (`last.json`, linke untere Ecke) und beim nächsten Mal wieder verwendet; liegt sie nicht mehr auf
  einem Bildschirm, gilt wieder der Standardplatz. **Doppelklick rechts** = zurück nach unten links.
- **Einrasten am Bildschirmrand:** Nahe am Rand (oder darüber hinaus gezogen) legt sie sich direkt an
  den Rand (des Bildschirms, auf dem sie liegt; ohne Taskleiste) und klappt vom Rand weg auf:
  links → nach rechts, rechts → nach links, oben → nach unten, unten → nach oben. Der grüne Balken
  liegt immer am Rand (senkrecht bzw. waagerecht), der Doppelpfeil zeigt in die Aufklapp-Richtung.
  In einer Ecke rastet sie an beiden Rändern ein.
- **Über der Taskleiste:** Zieht man sie auf die Taskleiste, rastet sie am echten Bildschirmrand ein
  und liegt über der Taskleiste (bleibt im Vordergrund). Knapp darüber rastet sie wie bisher über
  der Taskleiste ein. Die Ecken unten links/rechts funktionieren in beiden Fällen; in einer rechten
  Ecke bleibt die Anzeige rechtsbündig, auch wenn der Text länger wird.

## Release 0.8 – 23.12.2026

Änderungen seit Release 0.71.

### Neu: Drehknopf mit Display (VIEWE UEDX24240013-MD50E)
- Neben dem timeBuzzer läuft jetzt auch ein Drehknopf mit rundem Display (ESP32-C3, USB-C).
  Die Firmware liegt in `buzzer_knopf/`, Aufspielen siehe `buzzer_knopf/README.md`.
- **Automatische Erkennung:** Das Programm nutzt, was angeschlossen ist, auch beim Umstecken im
  laufenden Betrieb. Sind beide da, hat der Drehknopf Vorrang. Am timeBuzzer ändert sich nichts.
- **Anzeige:** Projekt, Vorgang, Restbudget und Laufzeit mit Sekunden; in den Auswahllisten der
  aktuelle Eintrag mit den Symbolen des Programms (✕ ✔ ← ▶ ↩).
- **Ring:** Farben wie beim timeBuzzer, bei laufender Erfassung mit umlaufendem Licht.
- 1 Raste = 1 Zeile; die Beschleunigung (`wheel_accel`) gilt nur für den timeBuzzer.
- Neue Optionen `knob` und `knob_port`. Zusätzlich nötig: `pip install pyserial`.
- Bekannt: Beim Blättern in der Projektauswahl kann der Drehknopf vereinzelt noch haken.

### Neu: Dauer im Beenden-Popup
- Neben Von und Bis steht jetzt die Dauer in Stunden (`1,25` oder `1:15`). Die Felder rechnen sich
  gegenseitig nach, wie im Bearbeiten-Dialog.

### Neu: Faktura je Tag in der Monatsübersicht
- Balkengrafik unter der Projekttabelle: je Tag ein gestapelter Balken – fakturierbar (grün) unten,
  nicht fakturierbar (gelb) darüber – und eine rote Soll-Linie bei 8 h (`faktura_day_h`).
- Samstag/Sonntag ohne Buchungen grau in Soll-Höhe; mit Buchungen normal als Balken.
- Maus über einem Tag: fakturierbar / nicht fakturierbar / gesamt und ob das Soll erreicht ist.
  Klick auf einen Tag öffnet dessen Tagesansicht.

### Behoben: Übertrag bricht bei abgelehnter Buchung ab
- Lehnt ZEP eine Buchung ab (z. B. Budget überschritten / Überbuchung verhindert), bleibt nur diese
  offen; der Übertrag macht mit den nächsten Buchungen und Tagen weiter. Am Ende stehen die nicht
  gebuchten Einträge mit dem Grund von ZEP im Dialog (alle im `buzzer.log`).
- Nur wenn ZEP dreimal hintereinander gar nicht reagiert (technischer Fehler), wird abgebrochen.

### Behoben: ZEP-Übertrag blockiert durch eine einzelne Buchung
- Ließ sich eine Buchung nicht überschneidungsfrei unterbringen (z. B. weil sie hinter einer anderen
  über Mitternacht hinausginge), war der ganze Übertrag gesperrt. Jetzt bleibt nur diese Buchung
  offen (rot „⚠ bleibt offen“ in der Vorschau), alle anderen werden übertragen.
- „Überschneidungen vermeiden“: Ginge es hinter dem kollidierenden Block über Mitternacht, rückt die
  Buchung in die Lücke davor (nicht vor 06:00). Beispiel: 15:00–17:00 und 16:30–24:00 →
  „16:30–24:00“ wird 07:30–15:00.

## Release 0.71 – 16.12.2026

Änderungen seit Release 0.7.

### Neu: Faktura im Blick
- **Faktura-Ring** in Tages- und Monatsübersicht unter der Projekt-Kreisgrafik: fakturierbare
  Stunden gegen das Soll (8 h pro Tag, 160 h pro Monat; einstellbar mit `faktura_day_h` /
  `faktura_month_h`).
  - Zuerst füllen die fakturierbaren Stunden (grün) den Ring, danach die nicht fakturierbaren
    (gelb). Was über das Soll hinausgeht, erscheint als **Überstunden im inneren Ring**.
    Beispiel bei 8 h Soll: 7,5 h fakturierbar + 1,5 h nicht → außen 7,5 h grün + 0,5 h gelb,
    innen 1 h gelb.
  - In der Mitte Stunden und Prozent, darunter Soll, Überstunden und eine feste Legende.
- **Fakturierbarkeit aus ZEP:** Der Projektabgleich liest, wie ZEP jeden Vorgang voreinstellt
  (fakturierbar ja/nein, fest oder änderbar), und speichert das in `projects.json`.
  Einmal „Projekte & Budgets aktualisieren“ ausführen, damit die Daten da sind.
- **Fakturierbarkeit wählen:** Im Beenden-Popup und im Bearbeiten-Dialog steht rechts neben dem
  Einsatzort die Auswahl „fakturierbar / nicht fakturierbar“, vorbelegt wie in ZEP. Gibt ZEP den
  Wert fest vor, ist nur dieser zu sehen („fest in ZEP“). Die Wahl wird gespeichert und beim
  Übertragen in ZEP gesetzt; eine nachträgliche Änderung markiert die Buchung zum Abgleich.
- **Faktura-Bubble:** grünes „€“ bzw. graues „kein €“ neben dem Vorgang – in Projekt- und
  Vorgangsauswahl, Tagesübersicht und Info-Popup.
- **Stunden aufgeteilt:** Tages- und Monatsübersicht zeigen die Spalten „Fakt.“, „Nicht fakt.“ und
  „Gesamt“ – je Buchung, je Projekt und in der Summe.

### Neu: Bedienung ohne Hardware
- **Taste statt Knopf:** F10 (einstellbar mit `hotkey`, z. B. `"ctrl+alt+z"`) wirkt überall wie ein
  Druck auf den Drehknopf: einmal = Erfassung starten/beenden, zweimal schnell = Übersicht.
  Funktioniert unter Windows und macOS ohne Zusatzpaket. Das Programm startet auch ohne
  angelernten Knopf.
- Ist der timeBuzzer angeschlossen, gibt das Programm die Taste frei, damit andere Programme sie
  wieder nutzen können (`"hotkey_with_hardware": true` = Taste immer belegen).
- **Einblendung unten links** über der Taskleiste mit Projekt, Vorgang und sekundengenauer Laufzeit.
  - Ohne timeBuzzer immer sichtbar (sonst „Keine Erfassung“), mit timeBuzzer nur während einer
    Erfassung.
  - Bei laufender Erfassung schiebt sie sich nach 5 s auf den grünen Balken mit „»“ zusammen
    (gleiche Höhe); Maus darüber klappt sie auf, 1 s nach dem Verlassen ist sie wieder zu
    (`overlay_collapse_s`, `overlay_hover_close_s`).
  - Klick = Knopfdruck, Doppelklick = Übersicht. Abschaltbar mit `"overlay": false`.

### Übersicht
- **Monatsübersicht:** Restbudget der im Monat gebuchten Vorgänge unter jedem Projekt, wie in der
  Tagesansicht.
- Überschrift „Projekte“ über der Kreisgrafik, etwas mehr Abstand zum Faktura-Ring.
- **Kreisgrafiken unter Windows geglättet** (ohne kantige Ränder). Braucht einmalig
  `pip install pillow`; ohne Pillow läuft alles wie bisher.

### Entfallen
- Das kurze Info-Popup nach dem Start einer Erfassung (Option `start_popup_s`) – die Einblendung
  unten links ersetzt es. Das Popup bei Berührung des Knopfs bleibt.

### Behoben
- macOS: Absturz beim Drücken der Taste (zuerst durch das Paket pynput, dann durch einen nicht
  gehaltenen Rückruf). Die Taste läuft jetzt über die macOS-eigene Funktion.

### Sonstiges
- README: ausführliche Beschreibung aller Optionen der `config.json` mit Standardwerten.
- `requirements.txt`: `pillow` (optional, Windows) und `pynput` (optional, nur Linux).

### Aktualisieren
- `buzzer_zep.py` ersetzen, Programm neu starten.
- Einmal „Projekte & Budgets aktualisieren“ ausführen (Fakturierbarkeit je Vorgang).
- Windows, für glatte Kreisgrafiken: `"%LOCALAPPDATA%\buzzer_zep\venv\Scripts\pip" install pillow`.
- `config.json`: Eintrag `start_popup_s` kann entfallen; neue Optionen siehe README (alle optional).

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
