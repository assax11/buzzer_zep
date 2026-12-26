#ifdef ARDUINO
#include "board.h"
#else
#include <LovyanGFX.hpp>
#endif
#include <math.h>
#include <string.h>
#include <vector>
#include "fonts.h"
#include "ui.h"
#include "config.h"

static lgfx::VLWfont fZeit, fZeit2, fSek, fGross, fText, fKlein;
static lgfx::PointerWrapper dZeit, dZeit2, dSek, dGross, dText, dKlein;

static const int C = 120, RING = 9;
static const uint32_t BG = 0x101312, WHITE = 0xF4F6F4, GREY = 0x9AA59C, TRACK = 0x2C332E;

void ui_begin() {
  dZeit.set(font_zeit, sizeof font_zeit);
  dZeit2.set(font_zeit2, sizeof font_zeit2);
  dSek.set(font_sek, sizeof font_sek);
  dGross.set(font_gross, sizeof font_gross);
  dText.set(font_text, sizeof font_text);
  dKlein.set(font_klein, sizeof font_klein);
  fZeit.loadFont(&dZeit);
  fZeit2.loadFont(&dZeit2);
  fSek.loadFont(&dSek);
  fGross.loadFont(&dGross);
  fText.loadFont(&dText);
  fKlein.loadFont(&dKlein);
}

// nutzbare Breite des runden Displays für eine Textzeile um y mit Zeilenhöhe h
static int margin = 6;
static int chord(int y, int h) {
  int d = abs(y - C) + h / 2, r = C - RING - margin;
  return d >= r ? 0 : (int)(2 * sqrtf((float)(r * r - d * d)));
}

static void popUtf8(std::string& s) {
  while (!s.empty() && (s.back() & 0xC0) == 0x80) s.pop_back();
  if (!s.empty()) s.pop_back();
}

template <class G> static std::string fit(G& g, std::string s, int w) {
  if (g.textWidth(s.c_str()) <= w) return s;
  while (!s.empty() && g.textWidth((s + "…").c_str()) > w) popUtf8(s);
  while (!s.empty() && s.back() == ' ') s.pop_back();
  return s + "…";
}

// Umbruch in genau n Zeilen, Mitte cy; false = passt nicht (letzte Zeile wäre gekürzt)
template <class G>
static bool wrap(G& g, const std::string& s, int n, int cy, int lh, std::vector<std::string>& out) {
  out.clear();
  size_t i = 0;
  for (int k = 0; k < n; k++) {
    int w = chord(cy + (2 * k - n + 1) * lh / 2, lh);
    std::string line;
    if (k == n - 1) {
      line = s.substr(i);
      bool ok = g.textWidth(line.c_str()) <= w;
      out.push_back(fit(g, line, w));
      return ok;
    }
    while (i < s.size()) {
      size_t e = s.find(' ', i);
      if (e == std::string::npos) e = s.size();
      std::string word = s.substr(i, e - i), cand = line.empty() ? word : line + " " + word;
      if (g.textWidth(cand.c_str()) > w) {
        if (line.empty()) {            // überlanges Wort hart trennen
          std::string part = word;
          while (part.size() > 1 && g.textWidth(part.c_str()) > w) popUtf8(part);
          line = part;
          i += part.size();
        }
        break;
      }
      line = cand;
      i = e + 1;
    }
    if (i > s.size()) i = s.size();
    out.push_back(line);
  }
  return false;
}

template <class G>
static void block(G& g, const std::string& s, int maxLines, int cy, const lgfx::IFont* big, int bigLh,
                  const lgfx::IFont* small, int smallLh, uint32_t col, int moreSmall = 0) {
  std::vector<std::string> l;
  const lgfx::IFont* f[2] = {big, small};
  int lh[2] = {bigLh, smallLh}, use = 0;
  bool ok = false;
  for (int k = 0; k < 2 && !ok; k++) {
    if (!f[k]) continue;
    use = k;
    g.setFont(f[k]);
    for (int n = 1; n <= maxLines + (k ? moreSmall : 0) && !ok; n++) ok = wrap(g, s, n, cy, lh[k], l);
  }
  g.setTextColor(g.color888(col >> 16, col >> 8 & 255, col & 255));
  int n = l.size();
  for (int k = 0; k < n; k++) g.drawString(l[k].c_str(), C, cy + (2 * k - n + 1) * lh[use] / 2);
}

// ---------------------------------------------------------------- Übertragung
static bool tilesValid = false;                     // false = Display weicht evtl. von den Prüfsummen ab

// Drehung um beliebige Winkel: gezeichnet wird immer gerade, erst beim Übertragen wird gedreht.
// Der Ring sieht in jeder Lage gleich aus und wird darum unverändert kopiert.
static const int FP = 14;                           // Festkomma-Stellen
static const int R_ALL = C - RING - 2, R_SCALE = 94;
static int tiltR = R_ALL;                           // innerhalb dieses Radius wird gedreht
static int tiltCos = 1 << FP, tiltSin = 0;

void ui_tilt(int deg) {
  tiltCos = lroundf(cosf(deg * (float)M_PI / 180) * (1 << FP));
  tiltSin = lroundf(sinf(deg * (float)M_PI / 180) * (1 << FP));
  tilesValid = false;
}

// zwei Farben mischen, w = 0..32; Kanäle liegen gespreizt in einem Wort (G in der oberen Hälfte)
static inline uint32_t spread(uint16_t c) {
  uint32_t v = __builtin_bswap16(c);
  return (v | v << 16) & 0x07E0F81F;
}
static inline uint32_t mix(uint32_t a, uint32_t b, uint32_t w) {
  return ((a * (32 - w) + b * w) >> 5) & 0x07E0F81F;
}

// eine Bildzeile des Displays ab x berechnen
static void IRAM_ATTR tiltRow(const uint16_t* buf, int x, int y, int w, uint16_t* out) {
  const int W = 2 * C, dy = y - C, d2 = tiltR * tiltR - dy * dy;
  int half = d2 < 0 ? -1 : (int)sqrtf(d2);
  int from = half < 0 ? x + w : std::min(x + w, std::max(x, C - half));
  int to = half < 0 ? x + w : std::max(from, std::min(x + w, C + half + 1));
  const uint16_t* row = buf + y * W;
  memcpy(out, row + x, (from - x) * 2);
  int sx = (C << FP) + tiltCos * (from - C) + tiltSin * dy;
  int sy = (C << FP) - tiltSin * (from - C) + tiltCos * dy;
  uint16_t* o = out + (from - x);
  for (int i = from; i < to; i++, sx += tiltCos, sy -= tiltSin) {
    const uint16_t* p = buf + (sy >> FP) * W + (sx >> FP);
    uint16_t a = p[0], b = p[1], c = p[W], d = p[W + 1];
    if (a == b && a == c && a == d) {               // einfarbige Fläche, der häufigste Fall
      *o++ = a;
      continue;
    }
    uint32_t fx = sx >> (FP - 5) & 31, fy = sy >> (FP - 5) & 31;
    uint32_t v = mix(mix(spread(a), spread(b), fx), mix(spread(c), spread(d), fx), fy);
    *o++ = __builtin_bswap16((uint16_t)(v | v >> 16));
  }
  memcpy(o, row + to, (x + w - to) * 2);
}

static bool tilted(LGFX_Sprite& g) {
  return tiltSin && g.getBuffer() && g.getColorDepth() == lgfx::rgb565_2Byte;
}

// Rechteck des Displays (nicht der Zeichenfläche) übertragen
static void blit(LGFX_Sprite& g, lgfx::LGFX_Device& lcd, int x, int y, int w, int h) {
  if (!tilted(g)) {
    lcd.setClipRect(x, y, w, h);
    g.pushSprite(&lcd, 0, 0);
    return;
  }
  static uint16_t part[2 * C * 10];
  const int rows = sizeof part / sizeof part[0] / w;
  lcd.clearClipRect();
  for (int from = y; from < y + h; from += rows) {
    int n = std::min(rows, y + h - from);
    for (int k = 0; k < n; k++) tiltRow((const uint16_t*)g.getBuffer(), x, from + k, w, part + k * w);
    lcd.pushImage(x, from, w, n, (const lgfx::swap565_t*)part);
  }
}

// Rechteck der Zeichenfläche -> umschließendes Rechteck auf dem Display
static void tiltBox(int& x, int& y, int& w, int& h) {
  int x0 = 2 * C, y0 = 2 * C, x1 = 0, y1 = 0;
  for (int k = 0; k < 4; k++) {
    int dx = x + (k & 1 ? w : -1) - C, dy = y + (k & 2 ? h : -1) - C;
    int px = C + ((tiltCos * dx - tiltSin * dy) >> FP), py = C + ((tiltSin * dx + tiltCos * dy) >> FP);
    x0 = std::min(x0, px), y0 = std::min(y0, py), x1 = std::max(x1, px + 2), y1 = std::max(y1, py + 2);
  }
  x = std::max(0, x0), y = std::max(0, y0);
  w = std::min(2 * C, x1) - x, h = std::min(2 * C, y1) - y;
}

void ui_push(LGFX_Sprite& g, lgfx::LGFX_Device& lcd) {
  static const int TW = 48, TH = 20, NX = 2 * C / TW, NY = 2 * C / TH;
  static uint32_t sums[NX * NY];
  const uint32_t* buf = (const uint32_t*)g.getBuffer();
  if (!buf || g.getColorDepth() != lgfx::rgb565_2Byte) {
    g.pushSprite(&lcd, 0, 0);
    return;
  }
  uint8_t todo[NY] = {};                            // zu übertragende Kacheln des Displays, 1 Bit je Spalte
  for (int ty = 0; ty < NY; ty++)
    for (int tx = 0; tx < NX; tx++) {
      uint32_t h = 2166136261u;
      for (int y = ty * TH; y < (ty + 1) * TH; y++) {
        const uint32_t* p = buf + (y * 2 * C + tx * TW) / 2;       // je Wort zwei Pixel
        for (int i = 0; i < TW / 2; i++) h = (h ^ p[i]) * 16777619u, h ^= h >> 15;
      }
      uint32_t& old = sums[ty * NX + tx];
      if (tilesValid && old == h) continue;
      old = h;
      todo[ty] |= 1 << tx;
      if (!tilted(g)) continue;
      int x = tx * TW, y = ty * TH, w = TW, hh = TH;
      tiltBox(x, y, w, hh);
      if (w <= 0 || hh <= 0) continue;
      for (int b = y / TH; b <= (y + hh - 1) / TH; b++)
        for (int a = x / TW; a <= (x + w - 1) / TW; a++) todo[b] |= 1 << a;
    }
  lcd.startWrite();
  for (int ty = 0; ty < NY; ty++)
    for (int tx = 0; tx < NX; tx++)
      if (todo[ty] >> tx & 1) blit(g, lcd, tx * TW, ty * TH, TW, TH);
  lcd.clearClipRect();
  lcd.endWrite();
  tilesValid = true;
}

// ---------------------------------------------------------------- Symbole der Desktop-App
// Steht am Textanfang eines dieser Zeichen, wird es als Symbol über dem Text gezeichnet.
static const char* const SYMBOLS[] = {"✕", "✔", "←", "▶", "↩"};

static int takeSymbol(std::string& s) {
  for (int i = 0; i < 5; i++) {
    size_t n = strlen(SYMBOLS[i]);
    if (s.compare(0, n, SYMBOLS[i])) continue;
    s.erase(0, n);
    while (!s.empty() && s[0] == ' ') s.erase(0, 1);
    return i;
  }
  return -1;
}

template <class G> static void symbol(G& g, int k, int x, int y) {
  static const uint32_t COL[] = {0xFF6B60, 0x5BD66B, WHITE, 0x5BD66B, WHITE};
  uint32_t c = g.color888(COL[k] >> 16, COL[k] >> 8 & 255, COL[k] & 255);
  auto line = [&](float x0, float y0, float x1, float y1) { g.drawWideLine(x + x0, y + y0, x + x1, y + y1, 2.2f, c); };
  if (k == 0) {
    line(-10, -10, 10, 10), line(-10, 10, 10, -10);
  } else if (k == 1) {
    line(-12, 1, -4, 9), line(-4, 9, 12, -9);
  } else if (k == 2) {
    line(-13, 0, 13, 0), line(-13, 0, -4, -9), line(-13, 0, -4, 9);
  } else if (k == 3) {
    g.fillTriangle(x - 8, y - 11, x - 8, y + 11, x + 12, y, c);
    line(-8, -11, -8, 11), line(-8, 11, 12, 0), line(12, 0, -8, -11);
  } else {
    line(-13, -4, 6, -4), line(-13, -4, -6, -11), line(-13, -4, -6, 3);
    for (int i = 0; i < 8; i++) {                 // Bogen rechts
      float a = (i / 8.0f - 0.5f) * (float)M_PI, b = ((i + 1) / 8.0f - 0.5f) * (float)M_PI;
      line(6 + 7 * cosf(a), 3 + 7 * sinf(a), 6 + 7 * cosf(b), 3 + 7 * sinf(b));
    }
    line(6, 10, -4, 10);
  }
}

// ---------------------------------------------------------------- Ausrichtung einstellen
static const uint32_t YELLOW = 0xFFB400;

template <class G> static void menuButton(G& g, int k, int x, int y, bool selected) {
  auto rgb = [&](uint32_t c) { return g.color888(c >> 16, c >> 8 & 255, c & 255); };
  g.fillSmoothCircle(x, y, 24, rgb(selected ? YELLOW : GREY));
  if (!selected) g.fillSmoothCircle(x, y, 22, rgb(BG));
  uint32_t c = rgb(selected ? BG : WHITE);
  auto line = [&](float x0, float y0, float x1, float y1) { g.drawWideLine(x + x0, y + y0, x + x1, y + y1, 1.5f, c); };
  if (k == 1) {                                     // zwei gegenläufige Pfeile: auf den Kopf stellen
    line(-7, 11, -7, -11), line(-7, -11, -12, -5), line(-7, -11, -2, -5);
    line(7, -11, 7, 11), line(7, 11, 2, 5), line(7, 11, 12, 5);
  } else if (k == 4) {                              // nein
    line(-8, -8, 8, 8), line(-8, 8, 8, -8);
  } else if (k == 5) {                              // ja
    line(-10, 1, -3, 8), line(-3, 8, 10, -7);
  } else if (k == 3) {                              // Kreispfeil gegen den Uhrzeigersinn: zurücksetzen
    g.fillArc(x, y, 14, 11, 235, 360, c);
    g.fillArc(x, y, 14, 11, 0, 160, c);
    g.fillTriangle(x - 4, y - 5, x - 11, y - 16, x - 15, y - 2, c);
  } else {                                          // Bogen mit zwei Spitzen über einer Linie: kippen
    g.fillArc(x, y + 3, 15, 12, 190, 350, c);
    for (int m = -1; m <= 1; m += 2) g.fillTriangle(x + m * 8, y, x + m * 19, y, x + m * 13, y + 8, c);
    line(-7, 12, 7, 12);
  }
}

// Linie = künftige Waagerechte (dreht sich mit dem Bild), Skala außen steht fest
template <class G> static void drawTilt(G& g, int deg) {
  auto rgb = [&](uint32_t c) { return g.color888(c >> 16, c >> 8 & 255, c & 255); };
  for (int a = 0; a < 360; a += 10) {
    bool on = (a - deg + 360) % 180 == 0, big = a % 30 == 0;
    float s = sinf(a * (float)M_PI / 180), c = cosf(a * (float)M_PI / 180), in = on ? 97 : big ? 100 : 108;
    g.drawWideLine(C + in * c, C + in * s, C + 116 * c, C + 116 * s, on ? 2.2f : 1.0f, rgb(on ? YELLOW : big ? WHITE : GREY));
  }
  g.drawWideLine(C - 90, C, C + 90, C, 1.5f, rgb(WHITE));
  char t[12];
  snprintf(t, sizeof t, "%s%d°", deg > 0 ? "+" : deg < 0 ? "−" : "", abs(deg));
  block(g, t, 1, 88, &fGross, 32, (lgfx::IFont*)nullptr, 0, WHITE);
  block(g, "Drücken = OK", 1, 148, &fText, 24, (lgfx::IFont*)nullptr, 0, GREY);
}

// ---------------------------------------------------------------- Sekunden, klein hinter der Zeit
static int base = 119;                              // Grundlinie der Zeit
static int secX = -1, secW = 0;                     // -1 = kein Platz oder andere Ansicht

template <class G> static void drawSeconds(G& g, const View& v) {
  char t[4];
  snprintf(t, sizeof t, "%02d", (int)(v.seconds % 60));
  g.setFont(&fSek);
  g.setTextDatum(lgfx::baseline_left);
  g.setTextColor(g.color888(GREY >> 16, GREY >> 8 & 255, GREY & 255));
  g.drawString(t, secX, base);
  g.setTextDatum(lgfx::middle_center);
}

void ui_seconds(LGFX_Sprite& g, const View& v, lgfx::LGFX_Device* lcd) {
  if (secX < 0 || v.mode != "run") return;
  int y = base - 20, h = 22;
  g.fillRect(secX, y, secW, h, g.color888(BG >> 16, BG >> 8 & 255, BG & 255));
  drawSeconds(g, v);
  if (!lcd) return;
  tilesValid = false;
  int x = secX, w = secW;
  if (tilted(g)) tiltBox(x, y, w, h);
  lcd->startWrite();
  blit(g, *lcd, x, y, w, h);
  lcd->clearClipRect();
  lcd->endWrite();
}

template <class Gfx> void ui_draw(Gfx& g, const View& v) {
  secX = -1;
  int inner = v.mode == "tilt" ? R_SCALE : R_ALL;
  if (inner != tiltR) tiltR = inner, tilesValid = false;
  auto rgb = [&](uint32_t c) { return g.color888(c >> 16, c >> 8 & 255, c & 255); };
  g.setTextDatum(lgfx::middle_center);
  g.fillScreen(rgb(0));
  if (ui_ring_effect(v) == Ring::PULSE)           // Ränder bleiben stehen, darum dunkelste Stufe
    g.fillSmoothCircle(C, C, C - 1, g.color888(PULSE_R * PULSE_MIN / 255, PULSE_G * PULSE_MIN / 255, PULSE_B * PULSE_MIN / 255));
  else if (v.r || v.g || v.b) g.fillSmoothCircle(C, C, C - 1, g.color888(v.r, v.g, v.b));
  g.fillSmoothCircle(C, C, C - 1 - RING, rgb(BG));

  uint32_t fc = v.level == "over" ? 0xFF6B60 : v.level == "low" ? 0xFFC247 : GREY;
  if (v.mode == "lost") {
    block(g, "Nicht verbunden", 2, 86, &fGross, 34, &fText, 24, WHITE);
    block(g, "Zeiterfassung am PC starten", 2, 154, &fText, 25, &fKlein, 21, GREY);
  } else if (v.mode == "menu") {
    static const char* const TITLE[] = {"", "Um 180° drehen", "Bildschirminhalt drehen", "Zurücksetzen"};
    static const char* const HELP[] = {"", "Stellt das Bild auf den Kopf",
                                       "In 10°-Schritten nach links oder rechts", "Bild gerade, USB-Anschluss hinten"};
    bool two = v.sel == 2;                          // langer Titel braucht zwei Zeilen
    block(g, TITLE[v.sel], 2, two ? 78 : 68, &fText, 24, (lgfx::IFont*)nullptr, 0, WHITE);
    block(g, HELP[v.sel], 2, two ? 122 : 110, &fKlein, 21, (lgfx::IFont*)nullptr, 0, GREY);
    menuButton(g, 1, C - 62, 165, v.sel == 1);
    menuButton(g, 2, C, 187, v.sel == 2);
    menuButton(g, 3, C + 62, 165, v.sel == 3);
  } else if (v.mode == "confirm") {
    block(g, "Zurücksetzen?", 1, 68, &fText, 24, (lgfx::IFont*)nullptr, 0, WHITE);
    block(g, v.sel == 2 ? "Ja, Bild gerade, USB-Anschluss hinten" : "Nein, nichts ändern", 2, 110,
          &fKlein, 21, (lgfx::IFont*)nullptr, 0, GREY);
    menuButton(g, 4, C - 36, 172, v.sel == 1);
    menuButton(g, 5, C + 36, 172, v.sel == 2);
  } else if (v.mode == "tilt") {
    drawTilt(g, v.tilt);
  } else if (v.mode == "run") {
    block(g, v.title, 1, 50, &fText, 24, &fKlein, 20, GREY);
    char t[16];
    long m = v.seconds / 60;
    snprintf(t, sizeof t, "%ld:%02ld", m / 60, m % 60);
    g.setFont(&fSek);
    secW = g.textWidth("00") + 2;
    g.setFont(&fZeit);
    base = 119;
    int w = g.textWidth(t), gap = 5, all = w + gap + secW, room = chord(97, 45) + 6;
    if (all > room) {                               // ab 10 Stunden: etwas kleinere Zeit
      g.setFont(&fZeit2);
      base = 116;
      w = g.textWidth(t), all = w + gap + secW, room = chord(97, 38) + 6;
    }
    bool sec = all <= room;                         // erst ab 100 Stunden kein Platz mehr
    int x = C - (sec ? all : w) / 2;
    g.setTextColor(rgb(WHITE));
    g.setTextDatum(lgfx::baseline_left);
    g.drawString(t, x, base);
    g.setTextDatum(lgfx::middle_center);
    if (sec) {
      secX = x + w + gap;
      drawSeconds(g, v);
    }
    block(g, v.text, 2, 154, &fText, 24, &fKlein, 20, WHITE);
    if (!v.foot.empty()) block(g, v.foot, 1, 194, &fKlein, 20, (lgfx::IFont*)nullptr, 0, fc);
  } else {                                        // idle, list, info
    if (!v.title.empty()) block(g, v.title, 1, 52, &fText, 24, &fKlein, 20, GREY);
    margin = v.mode == "list" ? 14 : 6;           // Platz für den Rollbalken
    std::string text = v.text;
    int sym = takeSymbol(text);
    if (sym >= 0) {
      symbol(g, sym, C, 86);
      block(g, text, 2, 142, &fGross, 32, &fText, 25, WHITE, 1);
    } else {
      block(g, text, 3, 116, &fGross, 32, &fText, 25, WHITE);
    }
    margin = 6;
    if (!v.foot.empty()) block(g, v.foot, 1, 186, &fText, 24, &fKlein, 20, fc);
    if (v.mode == "list" && v.count > 1) {        // Rollbalken am rechten Rand
      float span = 64, len = span / v.count;
      if (len < 9) len = 9;
      float a = -span / 2 + (span - len) * v.pos / (v.count - 1);
      g.fillArc(C, C, 106, 102, -span / 2, span / 2, rgb(TRACK));
      g.fillArc(C, C, 106, 102, a, a + len, rgb(WHITE));
    }
  }
}

template void ui_draw<LGFX_Sprite>(LGFX_Sprite&, const View&);

// ---------------------------------------------------------------- Laufeffekt
// Nur voll gedeckte Ringpixel; die geglätteten Ränder bleiben stehen.
static const int R_IN = C - RING, R_OUT = C - 2;
static const int TURN = 4096, BAND = 8;             // Winkelschritte je Umdrehung; Streifenhöhe
struct RingPixel { uint16_t index, angle; };        // angle: Bit 0-11 im Uhrzeigersinn ab oben, 12-14 Raster
static std::vector<RingPixel> ringPixels;
static uint32_t changed[2];                         // geänderte Streifen: links, rechts

Ring ui_ring_effect(const View& v) {
  if (RING_ANIM && v.mode != "lost" && v.g && !v.r && !v.b) return Ring::RUN;
  if (PULSE_ANIM && v.mode == "idle" && v.r && v.g && !v.b) return Ring::PULSE;
  return Ring::STILL;
}

static void ringInit() {
  static const uint8_t BAYER[4][4] = {{0, 4, 1, 5}, {6, 2, 7, 3}, {1, 5, 0, 4}, {7, 3, 6, 2}};
  ringPixels.reserve(5100);
  for (int y = 0; y < 2 * C; y++)
    for (int x = 0; x < 2 * C; x++) {
      int dx = x - C, dy = y - C, d2 = dx * dx + dy * dy;
      if (d2 < R_IN * R_IN || d2 > R_OUT * R_OUT) continue;
      int a = lroundf(atan2f(dx, -dy) * (TURN / 2 / (float)M_PI)) & (TURN - 1);
      ringPixels.push_back({(uint16_t)(y * 2 * C + x), (uint16_t)(a | BAYER[y & 3][x & 3] << 12)});
    }
}

static void setPixel(uint16_t* buf, int index, uint16_t c) {
  if (buf[index] == c) return;
  buf[index] = c;
  changed[index % (2 * C) >= C] |= 1u << (index / (2 * C * BAND));
}

static void ringPulse(LGFX_Sprite& g, uint16_t* buf, uint32_t ms) {
  static uint32_t from = 0, last = 0;
  if (!last || ms - last > 500) from = ms;          // nach einer Pause wieder dunkel beginnen
  last = ms;
  float k = 0.5f - 0.5f * cosf((ms - from) % PULSE_MS * 2 * (float)M_PI / PULSE_MS);
  float level = (PULSE_MIN + (255 - PULSE_MIN) * k) / 255;
  uint16_t color[8];                                // Raster wie beim Laufeffekt gegen grobe Stufen
  for (int d = 0; d < 8; d++) {
    auto c = [&](int full, int add) { return full ? std::min(255, (int)(full * level) + add) : 0; };
    color[d] = __builtin_bswap16(g.color565(c(PULSE_R, d), c(PULSE_G, d / 2), c(PULSE_B, d)));
  }
  for (const RingPixel& p : ringPixels) setPixel(buf, p.index, color[p.angle >> 12]);
}

void ui_ring_glow(LGFX_Sprite& g, const View& v, uint32_t ms) {
  uint16_t* buf = (uint16_t*)g.getBuffer();
  if (!buf || g.getColorDepth() != lgfx::rgb565_2Byte) return;   // Notbetrieb mit 256 Farben: ohne Effekt
  static uint8_t white[TURN];                       // Weißanteil je Abstand hinter der hellsten Stelle
  if (ringPixels.empty()) {
    ringInit();
    const int tail = RING_TAIL_DEG * TURN / 360, front = RING_FRONT_DEG * TURN / 360;
    for (int i = 0; i < TURN; i++) {
      float k = i < tail ? 1 - i / (float)tail : i > TURN - front ? 1 - (TURN - i) / (float)front : 0;
      white[i] = lroundf(k * k * (3 - 2 * k) * RING_GLOW);       // weich ein- und auslaufend
    }
  }
  if (ui_ring_effect(v) == Ring::PULSE) return ringPulse(g, buf, ms);
  // Raster gleicht die groben Farbstufen (5 Bit) aus, sonst wandern sichtbare Kanten mit
  uint16_t color[256 + 8];
  for (int w = 0; w < 256 + 8; w++) {
    int c = std::min(w, 255);
    color[w] = __builtin_bswap16(g.color565(c, v.g + (255 - v.g) * c / 255, c));
  }
  int head = (uint64_t)(ms % RING_ROUND_MS) * TURN / RING_ROUND_MS;
  for (const RingPixel& p : ringPixels) {
    uint16_t c = color[white[(head - p.angle) & (TURN - 1)] + (p.angle >> 12)];
    setPixel(buf, p.index, c);
  }
}

void ui_ring_push(LGFX_Sprite& g, lgfx::LGFX_Device& lcd) {
  tilesValid = false;
  lcd.startWrite();
  for (int k = 0; k < 2 * C / BAND; k++) {
    int y = k * BAND, a = abs(y - C), b = abs(y + BAND - 1 - C);
    int nearest = y <= C && y + BAND > C ? 0 : std::min(a, b), farthest = std::max(a, b);
    if (nearest > R_OUT) continue;
    int out = ceilf(sqrtf(R_OUT * R_OUT - nearest * nearest));
    int in = farthest >= R_IN ? 0 : (int)sqrtf(R_IN * R_IN - farthest * farthest);
    if (changed[0] >> k & 1) {
      blit(g, lcd, C - out, y, out - in + 1, BAND);
    }
    if (changed[1] >> k & 1) {
      blit(g, lcd, C + in, y, out - in + 1, BAND);
    }
  }
  changed[0] = changed[1] = 0;
  lcd.clearClipRect();
  lcd.endWrite();
}
