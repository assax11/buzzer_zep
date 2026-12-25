# buzzer_knopf – Firmware für den Drehknopf (VIEWE UEDX24240013-MD50E)

## Aufspielen mit VS Code und PlatformIO
1. Ordner an einen kurzen Pfad ohne Umlaute, Akzente und OneDrive legen, z. B. `C:\Projekte\buzzer_knopf`.
2. VS Code: **File > Open Folder** und genau diesen Ordner (mit `platformio.ini`) öffnen.
   Beim ersten Mal lädt PlatformIO Compiler und Bibliotheken; das dauert.
3. buzzer_zep beenden (`buzzer_stop.vbs`), denn nur ein Programm kann den COM-Port nutzen.
4. Knopf per USB-C-Datenkabel einstecken, dabei **nicht drücken**.
5. Einmalig in der PlatformIO-Leiste: **knopf > Custom > Original sichern**.
   Ergebnis: `original_firmware.bin` (4 MB). Zurück geht es mit **Original zurückspielen**.
6. **knopf > General > Upload** (oder der Pfeil → unten in der Statusleiste).
   Danach zeigt das Display „Kein Kontakt“: richtig, solange buzzer_zep nicht läuft.

**Mac:** Statt der `.vbs`-Datei `timeBuzzer Stop` verwenden; der Anschluss heißt `/dev/cu.usbmodem…`.

## Wenn es klemmt
| Problem | Abhilfe |
|---|---|
| Display bleibt am Rechner dunkel, am Netzteil läuft es | USB-A-Adapter oder Hub dazwischenschalten; direkt von USB-C auf USB-C bekommt der Knopf evtl. keinen Strom |
| Streifen oder falsche Pixel | `freq_write` in `include/board.h` auf 40000000 |
| Lauflicht zu schnell, zu hell oder unerwünscht | `RING_…` in `include/config.h` |
| Kein Port / „Failed to connect“ | Knopf gedrückt halten, USB einstecken, loslassen, Upload wiederholen. Danach einmal neu einstecken. |
| „Access denied“ / Port belegt | buzzer_zep oder den Serial Monitor beenden |
| Falsches ESP-Board wird bespielt | `upload_port` in `platformio.ini` eintragen, anderes Board abziehen |
| Bau scheitert an einem Pfad mit `é` | Leeren Ordner `C:\.platformio` anlegen, VS Code neu starten |
| Bild gespiegelt, gedreht, falsche Farben | `LCD_ROTATION`, `LCD_INVERT`, `LCD_RGB_ORDER` in `include/config.h` |
| Drehen falsch herum / springt zu viel oder zu wenig | `ENC_INVERT`, `ENC_STEPS_PER_DETENT` in `include/config.h` |

## Aufbau
- `gehaeuse/` SolidCraft-Modell des Gehäuses, Druck- und Montagehinweise
- `include/config.h` Pins und Stellschrauben, `src/ui.cpp` Anzeige, `src/main.cpp` Eingaben und Protokoll
- `include/fonts.h` erzeugte Schriften (Inter, SIL OFL 1.1, Lizenz in `include/OFL.txt`), neu erzeugen mit `tools/schrift.py`
