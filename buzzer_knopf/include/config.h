// Stellschrauben zum Basteln. Nach einer Änderung neu aufspielen (Upload).
#pragma once

#define FW_VERSION "0.1"

// ---- Drehgeber
#define PIN_ENC_A 7
#define PIN_ENC_B 6
#define ENC_STEPS_PER_DETENT 2   // 1 Raste = 2 Einträge? -> 4.  Erst jede 2. Raste zählt? -> 1
#define ENC_INVERT 1             // 1 = Drehrichtung umkehren

// ---- Taster
#define PIN_BUTTON 9             // auch Boot-Pin: beim Einstecken nicht drücken
#define BUTTON_DEBOUNCE_MS 10

// ---- Display (GC9A01, 240 x 240)
#define PIN_LCD_SCK 1
#define PIN_LCD_MOSI 0
#define PIN_LCD_CS 10
#define PIN_LCD_DC 4
#define PIN_LCD_BL 8
#define LCD_ROTATION 2           // 2 = USB-Kabel zeigt nach hinten, 0 = nach vorn, 1 / 3 = Vierteldrehung.
                                 // Spiegelschrift? -> 4 bis 7 probieren
#define LCD_INVERT true          // Farben wie im Negativ? -> false
#define LCD_RGB_ORDER false      // Rot und Blau vertauscht? -> true

// ---- Laufeffekt im grünen Ring (laufende Erfassung, auch bei Rückfrage und Übersicht)
#define RING_ANIM 1              // 0 = aus
#define RING_ROUND_MS 1500       // Dauer einer Umdrehung, größer = ruhiger
#define RING_TAIL_DEG 140        // Länge des Schweifs in Grad
#define RING_FRONT_DEG 40        // weicher Anlauf vor der hellsten Stelle in Grad
#define RING_FRAME_MS 16         // Abstand der Bilder: 16 = 60 Bilder/s
#define RING_GLOW 200            // Helligkeit des Schweifs 0-255 (255 = Spitze weiß)

// ---- Pulsieren des gelben Rings im Ruhezustand (den Takt macht der Knopf selbst)
#define PULSE_ANIM 1             // 0 = aus, dann gilt die Helligkeit vom PC
#define PULSE_MS 2500            // Dauer von dunkel über hell nach dunkel
#define PULSE_MIN 55             // dunkelster Punkt 0-255 (sehr dunkel, aber noch sichtbar)
#define PULSE_R 255              // Farbe an der hellsten Stelle
#define PULSE_G 180
#define PULSE_B 0

// ---- Ausrichtung einstellen (bei „Nicht verbunden“ drücken). Gespeichert wird im Flash des Knopfs, zusätzlich
//      zu LCD_ROTATION oben.
#define TILT_STEP 10             // Grad je Raste
#define TILT_MAX 90              // größter Winkel nach links und rechts
#define SELECT_PAUSE_MS 150      // weitere Rasten in dieser Zeit zählen nicht, sonst überspringt man Symbole
#define MENU_TIMEOUT_MS 5000     // so lange ohne Eingabe: Symbole wieder ausblenden
#define TILT_TIMEOUT_MS 20000    // so lange ohne Eingabe beim Drehen: neuen Winkel verwerfen

// ---- Helligkeit 0-255
#define BRIGHT_ON 200
#define BRIGHT_LOST 40           // Programm nicht verbunden

#define LINK_TIMEOUT_MS 6000     // so lange ohne Nachricht gilt das Programm als getrennt
