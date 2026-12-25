#include "sandy_range.h"
#include "sandy_range_rules.h"
#include "sandy_face.h"
#include "sandy_net_busy.h"
#include "sandy_nvs.h"
#include "config.h"

#include <stdatomic.h>

#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_rom_sys.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"

static const char *TAG = "range";

#define RANGE_NS        "sandy"
#define RANGE_KEY       "near_on"
// Between looks: his approach is seen in half a second, and the last ping's echoes are gone.
#define RANGE_EVERY_MS  150
// With nothing in reach the sensor holds its pulse for 38 ms; copies of it a little longer.
#define RANGE_ECHO_MS   60
#define RANGE_TRIES     5

static atomic_bool  s_fitted;
static atomic_bool  s_on;        // off until he turns it on
static TaskHandle_t s_waiting;   // the task the echo's end wakes
static volatile int64_t s_rose_us;
static volatile int64_t s_echo_us;

// Both edges of the echo. A flash write can hold this back and stretch one reading: the rules
// want several that agree.
static void echo_isr(void *arg) {
    (void)arg;
    const int64_t now = esp_timer_get_time();
    if (gpio_get_level(PIN_RANGE_ECHO)) {
        s_rose_us = now;
        return;
    }
    if (!s_rose_us) return;   // the end of a pulse whose start was not ours
    s_echo_us = now - s_rose_us;
    s_rose_us = 0;
    BaseType_t woke = pdFALSE;
    if (s_waiting) vTaskNotifyGiveFromISR(s_waiting, &woke);
    portYIELD_FROM_ISR(woke);
}

// One ping. The echo's length in microseconds, or -1 when no pulse came back: no sensor there.
static int64_t ping(void) {
    ulTaskNotifyTake(pdTRUE, 0);   // a late echo of the ping before
    s_rose_us = 0;
    gpio_set_level(PIN_RANGE_TRIG, 1);
    esp_rom_delay_us(12);
    gpio_set_level(PIN_RANGE_TRIG, 0);
    return ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(RANGE_ECHO_MS)) ? s_echo_us : -1;
}

static void range_task(void *arg) {
    (void)arg;
    s_waiting = xTaskGetCurrentTaskHandle();
    range_state_t state = {0};
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(RANGE_EVERY_MS));
        if (!atomic_load(&s_on)) {
            state = (range_state_t){0};
            continue;
        }
        const int64_t echo = ping();
        if (!range_came_near(&state, echo < 0 ? 0 : range_cm(echo), esp_timer_get_time() / 1000))
            continue;
        // A call, the radio or an update is hers to finish; the face itself holds a focus
        // session, a mood he chose and a reaction under way.
        const net_owner_t busy = net_owner();
        if (busy == NET_OWNER_VOICE || busy == NET_OWNER_RADIO || busy == NET_OWNER_OTA) continue;
        ESP_LOGI(TAG, "somebody came near");
        face_idle_beat("welcome", "", 0, false);
    }
}

esp_err_t range_init(void) {
    const gpio_config_t trig = { .pin_bit_mask = 1ULL << PIN_RANGE_TRIG, .mode = GPIO_MODE_OUTPUT };
    // Held low with nothing wired, or a loose pin would read as an echo.
    const gpio_config_t echo = { .pin_bit_mask = 1ULL << PIN_RANGE_ECHO, .mode = GPIO_MODE_INPUT,
                                 .pull_down_en = GPIO_PULLDOWN_ENABLE,
                                 .intr_type = GPIO_INTR_ANYEDGE };
    esp_err_t e = gpio_config(&trig);
    if (e == ESP_OK) e = gpio_set_level(PIN_RANGE_TRIG, 0);
    if (e == ESP_OK) e = gpio_config(&echo);
    if (e != ESP_OK) return e;
    e = gpio_install_isr_service(0);
    if (e != ESP_OK && e != ESP_ERR_INVALID_STATE) return e;   // already there is fine
    s_waiting = xTaskGetCurrentTaskHandle();
    if ((e = gpio_isr_handler_add(PIN_RANGE_ECHO, echo_isr, NULL)) != ESP_OK) return e;

    bool answered = false;
    for (int i = 0; i < RANGE_TRIES && !answered; i++) answered = ping() >= 0;
    s_waiting = NULL;
    if (!answered) {
        gpio_isr_handler_remove(PIN_RANGE_ECHO);
        gpio_reset_pin(PIN_RANGE_TRIG);
        gpio_reset_pin(PIN_RANGE_ECHO);
        ESP_LOGI(TAG, "no distance sensor");
        return ESP_OK;
    }
    nvs_handle_t h;
    int32_t on = 0;
    if (nvs_open(RANGE_NS, NVS_READONLY, &h) == ESP_OK) {
        nvs_get_i32(h, RANGE_KEY, &on);   // absent leaves it off
        nvs_close(h);
    }
    atomic_store(&s_on, on != 0);
    if (xTaskCreate(range_task, "range", 3072, NULL, 2, NULL) != pdPASS) return ESP_ERR_NO_MEM;
    atomic_store(&s_fitted, true);
    ESP_LOGI(TAG, "distance sensor on GPIO%d/%d, %s", PIN_RANGE_TRIG, PIN_RANGE_ECHO,
             on ? "on" : "off");
    return ESP_OK;
}

bool range_fitted(void) { return atomic_load(&s_fitted); }
bool range_is_on(void)  { return atomic_load(&s_on); }

void range_set_on(bool on) {
    atomic_store(&s_on, on);
    nvs_save_deferred(RANGE_NS, RANGE_KEY, NVS_VAL_I32, on ? 1 : 0);
}
