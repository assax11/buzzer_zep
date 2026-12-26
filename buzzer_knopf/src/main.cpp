// Drehknopf für buzzer_zep: meldet Drehen und Drücken per USB, zeigt Ring und Text vom PC an.
//
// Protokoll (Zeilen, UTF-8):
//   Knopf -> PC   H buzzer_knopf 1 <Version>   Antwort auf ?
//                 R <n>                        gedreht, n Rasten (rechts positiv)
//                 N                            war getrennt, bitte Farbe und Anzeige neu schicken
//                 P 1 / P 0                    gedrückt / losgelassen
//   PC -> Knopf   ?                            wer bist du?
//                 E                            Rohsignale des Drehgebers (Antwort: E <µs> <Wert> ... E ende)
//                 T                            Messwerte des Laufeffekts (Antwort: T ...)
//                 M <n> | M P | M              Test: Menü drehen, drücken, abfragen (gilt nicht als Verbindung)
//                 L <r> <g> <b>                Ringfarbe 0-127
//                 S\t<mode>\t<titel>\t<text>\t<fuss>\t<level>\t<sekunden>\t<pos>\t<anzahl>
#include <Arduino.h>
#include <Preferences.h>
#include <esp_timer.h>
#include <atomic>
#include "board.h"
#include "ui.h"

static Board lcd;
static LGFX_Sprite canvas(&lcd);
static View view;

// ---------------------------------------------------------------- Eingaben (alle 0,5 ms)
static std::atomic<int> turns{0};
static QueueHandle_t presses;

// Aufzeichnung der Rohsignale zur Fehlersuche (Befehl E): Zeit in µs, Bit 0-1 Pegel, Bit 2 Raste gezählt
static const int TRACE = 1500;
static uint32_t traceT[TRACE];
static uint8_t traceV[TRACE];
static volatile int traceN = 0;
static void trace(uint8_t v) {
  int n = traceN;
  if (n < TRACE) traceT[n] = micros(), traceV[n] = v, traceN = n + 1;
}

static void sample(void*) {
  static const int8_t STEP[16] = {0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};
  static uint8_t lastRaw = 0xFF, stable = 0xFF;
  static int acc = 0, dir = 0;
  uint8_t raw = digitalRead(PIN_ENC_A) << 1 | digitalRead(PIN_ENC_B);
  if (stable == 0xFF) stable = raw;
  if (raw != lastRaw) trace(raw);
  if (raw == lastRaw && raw != stable) {          // zwei gleiche Proben = entprellt
    int d = STEP[stable << 2 | raw];
    if ((stable ^ raw) == 3) d = 2 * dir;         // Zwischenschritt verpasst: Richtung beibehalten
    else dir = d;
    auto count = [&](int s) {
      turns += ENC_INVERT ? -s : s;
      trace(raw | 4 | (s > 0 ? 8 : 0));
    };
    if (ENC_STEPS_PER_DETENT == 2) {
      // Der Knopf ruht an der Kante von A (gemessen: mal davor, mal dahinter). Dort zu zählen hieße:
      // ein Klick gar nicht, der nächste doppelt. B wechselt in der Mitte zwischen zwei Rasten.
      if (((stable ^ raw) & 1) && d) count(d > 0 ? 1 : -1);
    } else {
      acc += d;
      while (abs(acc) >= ENC_STEPS_PER_DETENT) {
        int s = acc > 0 ? 1 : -1;
        acc -= s * ENC_STEPS_PER_DETENT;
        count(s);
      }
    }
    stable = raw;
  }
  lastRaw = raw;

  static bool down = false;
  static int cnt = 0;
  bool now = digitalRead(PIN_BUTTON) == LOW;
  if (now == down) {
    cnt = 0;
  } else if (++cnt >= BUTTON_DEBOUNCE_MS * 2) {
    down = now;
    cnt = 0;
    uint8_t e = down;
    xQueueSend(presses, &e, 0);
  }
}

// Eigene Aufgabe mit Vorrang vor dem Zeichnen: jede Raste geht sofort einzeln an den PC. Liefe das in
// loop(), würden sich beim schnellen Drehen Rasten anstauen und Listen mehrere Zeilen springen.
// Ohne Verbindung gehen die Eingaben an das Menü für die Ausrichtung.
static std::atomic<bool> linked{false};
static std::atomic<int> menuTurns{0}, menuPresses{0};

static void report(void*) {
  for (;;) {
    uint8_t e;
    // Drehung vor dem Druck melden, damit der zuletzt gewählte Eintrag bestätigt wird
    int n = turns.exchange(0);
    if (n && linked) Serial.printf("R %d\n", n);
    else menuTurns += n;
    while (xQueueReceive(presses, &e, 0)) {
      if (linked) Serial.printf("P %d\n", e);
      else menuPresses += e;
    }
    vTaskDelay(pdMS_TO_TICKS(2));
  }
}

// ---------------------------------------------------------------- Nachrichten vom PC
static bool dirty = true;
static uint32_t lastMsg = 0, runBase = 0;
static bool held = false;                         // Rückfrage: Dunkelphase des grünen Blinkens übergangen
static uint32_t frames = 0, workSum = 0, workMax = 0, gapMax = 0, statFrom = 0;   // Messwerte, µs
// ---------------------------------------------------------------- Ausrichtung, bleibt im Flash gespeichert
static bool flipped = false;                      // um 180° gedreht (zusätzlich zu LCD_ROTATION)
static int tilt = 0, savedTilt = 0;               // Winkel darin, im Uhrzeigersinn
static uint32_t menuAt = 0;                       // letzte Eingabe

static void orient() {
  lcd.setRotation((LCD_ROTATION & 4) | ((LCD_ROTATION + (flipped ? 2 : 0)) & 3));
  ui_tilt(tilt);
  dirty = true;
}

static void loadOrientation() {
  Preferences p;
  if (p.begin("knopf", true)) {                   // schlägt fehl, solange nie gespeichert wurde
    flipped = p.getBool("gedreht", false);
    tilt = savedTilt = constrain(p.getInt("winkel", 0), -TILT_MAX, TILT_MAX);
    p.end();
  }
  orient();
}

static void saveOrientation() {
  Preferences p;
  if (!p.begin("knopf", false)) return;
  if (p.getBool("gedreht", false) != flipped) p.putBool("gedreht", flipped);
  if (p.getInt("winkel", 0) != tilt) p.putInt("winkel", tilt);
  p.end();
  savedTilt = tilt;
}

static void menuShow(const char* mode, int sel) {
  view.mode = mode, view.sel = sel, view.tilt = tilt;
  lcd.setBrightness(view.mode == "lost" ? BRIGHT_LOST : BRIGHT_ON);
  dirty = true;
}

// lost --drücken--> menu --Symbol wählen, drücken--> 180° drehen, tilt oder confirm (Rückfrage)
static void menu(uint32_t now) {
  int n = menuTurns.exchange(0), p = menuPresses.exchange(0);
  bool asking = view.mode == "confirm", open = asking || view.mode == "menu", turning = view.mode == "tilt";
  if (!n && !p) {
    if ((open || turning) && now - menuAt > (turning ? TILT_TIMEOUT_MS : MENU_TIMEOUT_MS)) {
      if (turning) tilt = savedTilt, orient();
      menuShow("lost", 0);
    }
    return;
  }
  menuAt = now;
  if (!open && !turning) {                        // im Leerlauf zählt nur der Druck
    if (p) menuShow("menu", 2);                   // Start in der Mitte
    return;
  }
  if (n && turning) {
    int t = constrain(tilt + n * TILT_STEP, -TILT_MAX, TILT_MAX);
    if (t != tilt) tilt = t, orient(), menuShow("tilt", 0);
  } else if (n) {                                 // je Bewegung ein Symbol weiter, an den Enden ist Schluss
    static uint32_t movedAt = 0;
    static int movedDir = 0;
    int dir = n > 0 ? 1 : -1;
    if (dir != movedDir || now - movedAt >= SELECT_PAUSE_MS) {
      int sel = constrain(view.sel + dir, 1, asking ? 2 : 3);
      if (sel != view.sel) menuShow(asking ? "confirm" : "menu", sel);
      movedAt = now, movedDir = dir;
    }
  }
  if (!p) return;
  if (turning) {
    saveOrientation();
    menuShow("lost", 0);
  } else if (asking && view.sel == 1) {
    menuShow("menu", 3);
  } else if (asking) {                            // zurück zur Lage aus LCD_ROTATION
    flipped = false, tilt = 0;
    orient();
    saveOrientation();
    menuShow("lost", 0);
  } else if (view.sel == 1) {
    if (p & 1) flipped = !flipped, orient(), saveOrientation();
  } else if (view.sel == 3) {
    menuShow("confirm", 1);
  } else if (view.sel == 2) {
    menuShow("tilt", 0);
  }
}

static uint32_t draws = 0, drawSum = 0, pushSum = 0;

static void onLine(const std::string& s) {
  if (s.empty()) return;
  if (s == "?") {
    Serial.print("H buzzer_knopf 1 " FW_VERSION "\n");
  } else if (s == "E") {                          // Aufzeichnung ausgeben und neu beginnen
    int n = traceN;
    for (int i = 0; i < n; i++) {
      Serial.printf("E %lu %u\n", (unsigned long)traceT[i], traceV[i]);
      if (i % 16 == 15) delay(2);
    }
    Serial.print("E ende\n");
    traceN = 0;
  } else if (s == "T") {
    uint32_t ms = millis() - statFrom;
    Serial.printf("T %lu Bilder in %lu ms, Arbeit mittel %lu us, max %lu us, Abstand max %lu us\n",
                  (unsigned long)frames, (unsigned long)ms, (unsigned long)(frames ? workSum / frames : 0),
                  (unsigned long)workMax, (unsigned long)gapMax);
    Serial.printf("T %lu volle Bilder, Zeichnen mittel %lu us, Uebertragen mittel %lu us\n", (unsigned long)draws,
                  (unsigned long)(draws ? drawSum / draws : 0), (unsigned long)(draws ? pushSum / draws : 0));
    draws = drawSum = pushSum = 0;
    frames = workSum = workMax = gapMax = 0;
    statFrom = millis();
  } else if (s[0] == 'M') {
    if (linked) return;
    if (s == "M P") menuPresses++;
    else menuTurns += atoi(s.c_str() + 1);
    menu(millis());
    Serial.printf("M %s Symbol %d, gedreht %d, Winkel %d, gespeichert %d\n", view.mode.c_str(), view.sel, flipped, tilt, savedTilt);
    return;
  } else if (s[0] == 'L') {
    int r, g, b;
    if (sscanf(s.c_str(), "L %d %d %d", &r, &g, &b) != 3) return;
    auto c = [](int v) { return (uint8_t)(constrain(v, 0, 127) * 2); };
    // In der Rückfrage lässt der PC den Ring grün blinken. Hier läuft stattdessen das Lauflicht durch.
    held = view.mode == "list" && ui_ring_effect(view) == Ring::RUN && !r && !g && !b;
    if (!held) {
      bool pulse = ui_ring_effect(view) == Ring::PULSE;
      bool same = view.r == c(r) && view.g == c(g) && view.b == c(b);
      view.r = c(r), view.g = c(g), view.b = c(b);
      // Beim Pulsieren zählt nur die Farbe, die Helligkeitsstufen vom PC lösen kein Neuzeichnen aus
      if (!same && !(pulse && ui_ring_effect(view) == Ring::PULSE)) dirty = true;
    }
  } else if (s[0] == 'S') {
    std::string f[9];
    size_t a = 0;
    int n = 0;
    while (n < 9) {
      size_t e = s.find('\t', a);
      f[n++] = s.substr(a, e == std::string::npos ? e : e - a);
      if (e == std::string::npos) break;
      a = e + 1;
    }
    if (n < 9) return;
    bool wasRun = view.mode == "run" && f[1] == "run";
    view.mode = f[1], view.title = f[2], view.text = f[3], view.foot = f[4], view.level = f[5];
    if (held && view.mode != "list") view.r = view.g = view.b = 0, held = false;   // Aus gilt jetzt doch
    view.seconds = atol(f[6].c_str());
    view.pos = atoi(f[7].c_str()), view.count = atoi(f[8].c_str());
    // Der PC schickt ganze Sekunden: kleine Abweichungen ignorieren, sonst springt die Anzeige
    uint32_t base = millis() - (uint32_t)view.seconds * 1000u;
    if (!wasRun || abs((int32_t)(base - runBase)) > 1500) runBase = base;
    view.seconds = (millis() - runBase) / 1000;
    dirty = true;
  } else {
    return;
  }
  lastMsg = millis();
  if (!linked) {
    linked = true;
    if (tilt != savedTilt) saveOrientation();     // mitten im Einstellen: Winkel übernehmen
    if (view.mode == "tilt" || view.mode == "menu" || view.mode == "confirm") view.mode = "lost";
    view.sel = 0;
    menuTurns = menuPresses = 0;
    dirty = true;
    lcd.setBrightness(BRIGHT_ON);
    Serial.print("N\n");                          // Anzeige noch einmal vollständig schicken
  }
}

static void readSerial() {
  static std::string buf;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') {
      onLine(buf);
      buf.clear();
    } else if (c != '\r') {
      if (buf.size() < 600) buf += c;
    }
  }
}

// ----------------------------------------------------------------
void setup() {
  Serial.setRxBufferSize(2048);
  Serial.begin(115200);
  Serial.setTxTimeoutMs(10);                      // ohne PC nicht hängen bleiben
  pinMode(PIN_ENC_A, INPUT_PULLUP);
  pinMode(PIN_ENC_B, INPUT_PULLUP);
  pinMode(PIN_BUTTON, INPUT_PULLUP);
  presses = xQueueCreate(16, 1);

  lcd.init();
  lcd.setBrightness(BRIGHT_LOST);
  canvas.setColorDepth(16);
  if (!canvas.createSprite(240, 240)) {           // zu wenig Speicher: 256 Farben statt nichts
    canvas.setColorDepth(8);
    canvas.createSprite(240, 240);
  }
  ui_begin();
  loadOrientation();

  static esp_timer_handle_t t;
  esp_timer_create_args_t a = {};
  a.callback = sample;
  a.name = "eingabe";
  esp_timer_create(&a, &t);
  esp_timer_start_periodic(t, 500);
  xTaskCreate(report, "melden", 4096, nullptr, 5, nullptr);   // loop() läuft mit Vorrang 1
}

void loop() {
  readSerial();
  uint32_t now = millis();
  if (linked && now - lastMsg > LINK_TIMEOUT_MS) {
    linked = held = false;
    menuTurns = menuPresses = 0;
    view = View();
    lcd.setBrightness(BRIGHT_LOST);
    dirty = true;
  }
  if (!linked) menu(now);
  bool tick = false;
  if (view.mode == "run") {
    long s = (now - runBase) / 1000;
    if (s / 60 != view.seconds / 60) dirty = true;
    tick = s != view.seconds;
    view.seconds = s;
  }
  static uint32_t lastFrame = 0;
  bool glow = ui_ring_effect(view) != Ring::STILL;
  if (dirty) {
    dirty = false;
    uint32_t t0 = micros();
    ui_draw(canvas, view);
    if (glow) ui_ring_glow(canvas, view, now);
    uint32_t t1 = micros();
    ui_push(canvas, lcd);
    draws++, drawSum += t1 - t0, pushSum += micros() - t1;
  } else if (tick) {
    ui_seconds(canvas, view, &lcd);
  } else if (glow && now - lastFrame >= RING_FRAME_MS) {   // Ringeffekt: gleichmäßiger Takt, nur der Ring
    lastFrame = now - lastFrame < 2 * RING_FRAME_MS ? lastFrame + RING_FRAME_MS : now;
    static uint32_t before = 0;
    uint32_t t0 = micros();
    ui_ring_glow(canvas, view, now);
    ui_ring_push(canvas, lcd);
    uint32_t work = micros() - t0;
    if (frames) gapMax = std::max(gapMax, t0 - before);
    before = t0;
    frames++, workSum += work, workMax = std::max(workMax, work);
  }
  delay(1);
}
