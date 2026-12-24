// The display itself: the ST7789 panel, its backlight, LVGL's buffers and the task that draws.

#include "sandy_face_priv.h"
#include "sandy_health.h"

#include "driver/gpio.h"
#include "driver/ledc.h"
#include "driver/spi_master.h"
#include "esp_check.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_panel_vendor.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/task.h"

static const char *TAG = "face";

// 5 ms: at 2 ms the priority-22 esp_timer task woke 500×/s.
#define LVGL_TICK_PERIOD_MS     5

// DMA buffers must be internal RAM, which voice TLS needs; 20 lines is enough
// for the mostly small repaints.
#define LCD_BUF_LINES           20

static esp_lcd_panel_handle_t s_panel = NULL;
static lv_disp_t             *s_disp  = NULL;
static lv_disp_drv_t          s_drv;
static lv_disp_draw_buf_t     s_draw_buf;
static lv_color_t             s_buf1[TFT_WIDTH * LCD_BUF_LINES];
static lv_color_t             s_buf2[TFT_WIDTH * LCD_BUF_LINES];

// ─── LVGL flush plumbing ───
static bool _on_flush_ready(esp_lcd_panel_io_handle_t io,
                             esp_lcd_panel_io_event_data_t *edata, void *user_ctx) {
    lv_disp_flush_ready((lv_disp_drv_t *)user_ctx);
    return false;
}
static void _flush_cb(lv_disp_drv_t *drv, const lv_area_t *area, lv_color_t *map) {
    // A failed SPI queue never signals ready and would freeze LVGL; signal now.
    if (esp_lcd_panel_draw_bitmap(s_panel, area->x1, area->y1, area->x2 + 1, area->y2 + 1,
                                  map) != ESP_OK) {
        lv_disp_flush_ready(drv);
    }
}
static void _tick_cb(void *arg) { lv_tick_inc(LVGL_TICK_PERIOD_MS); }

void face_lvgl_task(void *arg) {
    health_watch();
    for (;;) {
        health_feed();
        if (xSemaphoreTake(s_mutex, pdMS_TO_TICKS(10)) == pdTRUE) {
            uint32_t ms = lv_timer_handler();
            xSemaphoreGive(s_mutex);
            // At a 100 Hz tick, short delays round to 0 and only yield; always sleep a tick.
            TickType_t t = pdMS_TO_TICKS(ms > 50 ? 50 : ms);
            vTaskDelay(t ? t : 1);
        } else {
            vTaskDelay(pdMS_TO_TICKS(10));
        }
    }
}

// ─── LCD hardware init ───
esp_err_t face_lcd_init(void) {
    ledc_timer_config_t bl_timer = {
        .speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = LEDC_TIMER_8_BIT,
        .timer_num = LEDC_TIMER_2, .freq_hz = 5000, .clk_cfg = LEDC_AUTO_CLK,
    };
    ESP_RETURN_ON_ERROR(ledc_timer_config(&bl_timer), TAG, "backlight timer");
    ledc_channel_config_t bl_ch = {
        .gpio_num = PIN_TFT_BLK, .speed_mode = LEDC_LOW_SPEED_MODE,
        .channel = LEDC_CHANNEL_2, .timer_sel = LEDC_TIMER_2, .duty = 200, .hpoint = 0,
    };
    ESP_RETURN_ON_ERROR(ledc_channel_config(&bl_ch), TAG, "backlight channel");

    spi_bus_config_t bus = {
        .mosi_io_num = PIN_TFT_MOSI, .miso_io_num = -1, .sclk_io_num = PIN_TFT_SCLK,
        .quadwp_io_num = -1, .quadhd_io_num = -1, .max_transfer_sz = TFT_WIDTH * LCD_BUF_LINES * 2,
    };
    ESP_RETURN_ON_ERROR(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO), TAG, "spi bus");

    esp_lcd_panel_io_handle_t io;
    esp_lcd_panel_io_spi_config_t io_cfg = {
        .dc_gpio_num = PIN_TFT_DC, .cs_gpio_num = PIN_TFT_CS,
        .pclk_hz = 40 * 1000 * 1000, .lcd_cmd_bits = 8, .lcd_param_bits = 8,
        .spi_mode = 0, .trans_queue_depth = 10,
        .on_color_trans_done = _on_flush_ready, .user_ctx = &s_drv,
    };
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_io_spi((esp_lcd_spi_bus_handle_t)SPI2_HOST, &io_cfg, &io),
                        TAG, "panel io");

    esp_lcd_panel_dev_config_t panel_cfg = {
        .reset_gpio_num = PIN_TFT_RST, .rgb_ele_order = LCD_RGB_ELEMENT_ORDER_RGB, .bits_per_pixel = 16,
    };
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_st7789(io, &panel_cfg, &s_panel), TAG, "st7789");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_reset(s_panel), TAG, "reset");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_init(s_panel), TAG, "init");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_invert_color(s_panel, true), TAG, "invert");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_set_gap(s_panel, 0, 0), TAG, "gap");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_disp_on_off(s_panel, true), TAG, "display on");
    return ESP_OK;
}

esp_err_t face_lvgl_init(void) {
    lv_init();
    lv_disp_draw_buf_init(&s_draw_buf, s_buf1, s_buf2, TFT_WIDTH * LCD_BUF_LINES);
    lv_disp_drv_init(&s_drv);
    s_drv.hor_res = TFT_WIDTH;
    s_drv.ver_res = TFT_HEIGHT;
    s_drv.flush_cb = _flush_cb;
    s_drv.draw_buf = &s_draw_buf;
    s_drv.user_data = &s_drv;
    s_disp = lv_disp_drv_register(&s_drv);

    const esp_timer_create_args_t tick_args = { .callback = _tick_cb, .name = "lvgl_tick" };
    esp_timer_handle_t tick_timer;
    ESP_RETURN_ON_ERROR(esp_timer_create(&tick_args, &tick_timer), TAG, "lvgl tick");
    ESP_RETURN_ON_ERROR(esp_timer_start_periodic(tick_timer, LVGL_TICK_PERIOD_MS * 1000),
                        TAG, "lvgl tick start");
    return ESP_OK;
}
