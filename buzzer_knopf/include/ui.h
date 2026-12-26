// Zeichnet die Anzeige. Hardwareunabhängig, damit sie sich am PC testen lässt.
#pragma once
#include <string>
#include <stdint.h>

struct View {
  std::string mode = "lost";   // lost | menu | confirm | tilt | idle | run | list | info
  std::string title, text, foot;
  std::string level;           // "", ok, low, over: Farbe der Fußzeile
  long seconds = 0;            // run: erfasste Zeit
  int pos = 0, count = 0;      // list: Position in der Liste
  uint8_t r = 0, g = 0, b = 0; // Ring 0-255
  int sel = 0;                 // menu: gewähltes Symbol, 1 = 180°, 2 = frei drehen, 3 = zurücksetzen; confirm: 1 = nein, 2 = ja
  int tilt = 0;                // tilt: angezeigter Winkel (gedreht wird mit ui_tilt)
};

void ui_begin();
void ui_tilt(int deg);         // Bild beim Übertragen im Uhrzeigersinn drehen, danach neu zeichnen
template <class Gfx> void ui_draw(Gfx& g, const View& v);

// Bild übertragen, aber nur die Kacheln, die sich geändert haben (schnelles Blättern in Listen)
void ui_push(LGFX_Sprite& g, lgfx::LGFX_Device& lcd);

// nur die Sekunden neu zeichnen und übertragen (lcd darf fehlen)
void ui_seconds(LGFX_Sprite& g, const View& v, lgfx::LGFX_Device* lcd);

// Ringeffekte: RUN = heller Schweif, der im Uhrzeigersinn durch den grünen Ring wandert,
// PULSE = gelber Ring wird im Ruhezustand langsam hell und dunkel
enum class Ring { STILL, RUN, PULSE };
Ring ui_ring_effect(const View& v);
void ui_ring_glow(LGFX_Sprite& g, const View& v, uint32_t ms);   // in das fertige Bild zeichnen
void ui_ring_push(LGFX_Sprite& g, lgfx::LGFX_Device& lcd);       // nur geänderte Ringstücke übertragen
