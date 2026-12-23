// Display-Anschluss des VIEWE UEDX24240013-MD50E für LovyanGFX
#pragma once
#define LGFX_USE_V1
#include <LovyanGFX.hpp>
#include "config.h"

class Board : public lgfx::LGFX_Device {
  lgfx::Bus_SPI bus_;
  lgfx::Panel_GC9A01 panel_;
  lgfx::Light_PWM light_;

 public:
  Board() {
    {
      auto c = bus_.config();
      c.spi_host = SPI2_HOST;
      c.spi_mode = 0;
      c.freq_write = 80000000;                // wie die Demo des Herstellers; bei Bildfehlern 40000000
      c.spi_3wire = true;
      c.use_lock = true;
      c.dma_channel = SPI_DMA_CH_AUTO;
      c.pin_sclk = PIN_LCD_SCK;
      c.pin_mosi = PIN_LCD_MOSI;
      c.pin_miso = -1;
      c.pin_dc = PIN_LCD_DC;
      bus_.config(c);
      panel_.setBus(&bus_);
    }
    {
      auto c = panel_.config();
      c.pin_cs = PIN_LCD_CS;
      c.pin_rst = -1;
      c.pin_busy = -1;
      c.panel_width = 240;
      c.panel_height = 240;
      c.readable = false;
      c.invert = LCD_INVERT;
      c.rgb_order = LCD_RGB_ORDER;
      c.bus_shared = false;
      panel_.config(c);
    }
    {
      auto c = light_.config();
      c.pin_bl = PIN_LCD_BL;
      c.invert = false;
      c.freq = 20000;
      c.pwm_channel = 0;
      light_.config(c);
      panel_.setLight(&light_);
    }
    setPanel(&panel_);
  }
};
