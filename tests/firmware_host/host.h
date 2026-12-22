// Just enough of ESP-IDF to run main/sandy_link.c on a computer (tests/test_firmware_link.py).
// Its clock runs SPEED times faster than the wall's. A "websocket" here is a TCP socket with
// four length bytes before each message.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define SPEED 20

typedef int esp_err_t;
typedef void esp_http_client_event_t;
enum { ESP_OK = 0, ESP_ERR_NO_MEM = 1, ESP_ERR_INVALID_STATE = 2 };
#define ESP_LOGI(tag, ...) ((void)(tag), fprintf(stderr, "I " __VA_ARGS__), fputc('\n', stderr))
#define ESP_LOGW ESP_LOGI
#define ESP_LOGE ESP_LOGI

#define MALLOC_CAP_SPIRAM 0
#define MALLOC_CAP_INTERNAL 0
#define heap_caps_malloc(n, caps) malloc(n)
#define heap_caps_get_minimum_free_size(caps) 1000u
#define esp_get_free_heap_size() 2000u
#define esp_get_minimum_free_heap_size() 1000u
#define mbedtls_platform_zeroize(p, n) ((void)(p), (void)(n))
#define esp_random() ((uint32_t)rand())
int64_t esp_timer_get_time(void);

typedef void *QueueHandle_t;
typedef void (*TaskFunction_t)(void *);
enum { pdFALSE = 0, pdTRUE = 1, pdPASS = 1 };
#define pdMS_TO_TICKS(ms) (ms)
void vTaskDelay(int ms);
int xTaskCreate(TaskFunction_t f, const char *name, int stack, void *arg, int prio, void *out);
QueueHandle_t xQueueCreate(int len, int size);
int xQueueSend(QueueHandle_t q, const void *item, int wait);
int xQueueReceive(QueueHandle_t q, void *item, int wait);

typedef struct host_transport *esp_transport_handle_t;
typedef void *esp_transport_list_handle_t;
enum { WS_TRANSPORT_OPCODES_TEXT = 1, WS_TRANSPORT_OPCODES_FIN = 0x80 };
typedef int ws_transport_opcodes_t;
#define esp_crt_bundle_attach NULL
#define esp_transport_ssl_crt_bundle_attach(t, f) ((void)(t))
esp_transport_list_handle_t esp_transport_list_init(void);
int esp_transport_list_add(esp_transport_list_handle_t l, esp_transport_handle_t t, const char *n);
int esp_transport_list_destroy(esp_transport_list_handle_t l);
esp_transport_handle_t esp_transport_ssl_init(void);
esp_transport_handle_t esp_transport_tcp_init(void);
esp_transport_handle_t esp_transport_ws_init(esp_transport_handle_t base);
void esp_transport_ws_set_path(esp_transport_handle_t t, const char *path);
int esp_transport_connect(esp_transport_handle_t t, const char *host, int port, int ms);
int esp_transport_ws_get_upgrade_request_status(esp_transport_handle_t t);
int esp_transport_ws_send_raw(esp_transport_handle_t t, int op, const char *b, int len, int ms);
int esp_transport_poll_read(esp_transport_handle_t t, int ms);
int esp_transport_read(esp_transport_handle_t t, char *b, int len, int ms);
int esp_transport_ws_get_read_payload_len(esp_transport_handle_t t);
bool esp_transport_ws_get_fin_flag(esp_transport_handle_t t);
int esp_transport_close(esp_transport_handle_t t);
