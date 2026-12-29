// The board around sandy_link.c, on a computer. Prints what the link did to it, one line each:
// CMD <channel> <value length> <limited>, KEY <hex|->, EVENT <kind> <why>, STATUS <n>.
// `argv`: the server's port, then "ir" to catch a remote's code once the first command came.
#include "host.h"

#include <arpa/inet.h>
#include <poll.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#include "sandy_commands.h"
#include "sandy_events.h"
#include "sandy_health.h"
#include "sandy_identity.h"
#include "sandy_link.h"
#include "sandy_net_busy.h"
#include "sandy_reach.h"
#include "sandy_status.h"
#include "sandy_types.h"
#include "sandy_voice.h"
#include "sandy_audio_ctl.h"
#include "sandy_clock.h"
#include "sandy_wifi.h"

#define SAY(...) (printf(__VA_ARGS__), putchar('\n'), fflush(stdout))

static sandy_identity_t s_id = {.node_id = "sandy8421", .device_id = "sandy8421"};
static bool s_catch_ir;

int64_t esp_timer_get_time(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return ((int64_t)t.tv_sec * 1000000 + t.tv_nsec / 1000) * SPEED;
}
void vTaskDelay(int ms) { usleep((useconds_t)(ms * 1000 / SPEED)); }
int xTaskCreate(TaskFunction_t f, const char *n, int stack, void *arg, int prio, void *out) {
    (void)n; (void)stack; (void)prio; (void)out;
    f(arg);
    return pdPASS;
}

static void *s_items[4];
static int s_count;
QueueHandle_t xQueueCreate(int len, int size) { (void)len; (void)size; return s_items; }
int xQueueSend(QueueHandle_t q, const void *item, int w) {
    (void)q; (void)w;
    if (s_count == 4) return pdFALSE;
    memcpy(&s_items[s_count++], item, sizeof(void *));
    return pdTRUE;
}
int xQueueReceive(QueueHandle_t q, void *item, int w) {
    (void)q; (void)w;
    if (!s_count) return pdFALSE;
    memcpy(item, &s_items[0], sizeof(void *));
    memmove(s_items, s_items + 1, sizeof(void *) * (size_t)--s_count);
    return pdTRUE;
}

// ── The socket ──
struct host_transport { int fd, frame, left; };
static struct host_transport s_t = {.fd = -1};
esp_transport_list_handle_t esp_transport_list_init(void) { return &s_t; }
int esp_transport_list_add(esp_transport_list_handle_t l, esp_transport_handle_t t, const char *n) {
    (void)l; (void)t; (void)n;
    return 0;
}
int esp_transport_list_destroy(esp_transport_list_handle_t l) { (void)l; return 0; }
esp_transport_handle_t esp_transport_ssl_init(void) { return &s_t; }
esp_transport_handle_t esp_transport_tcp_init(void) { return &s_t; }
esp_transport_handle_t esp_transport_ws_init(esp_transport_handle_t b) { return b; }
void esp_transport_ws_set_path(esp_transport_handle_t t, const char *p) { (void)t; SAY("PATH %s", p); }
int esp_transport_connect(esp_transport_handle_t t, const char *host, int port, int ms) {
    (void)ms;
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons((uint16_t)port)};
    inet_pton(AF_INET, host, &a.sin_addr);
    t->fd = socket(AF_INET, SOCK_STREAM, 0);
    t->left = 0;
    return connect(t->fd, (struct sockaddr *)&a, sizeof(a));
}
int esp_transport_ws_get_upgrade_request_status(esp_transport_handle_t t) { (void)t; return 101; }
int esp_transport_ws_send_raw(esp_transport_handle_t t, int op, const char *b, int len, int ms) {
    (void)op; (void)ms;
    uint32_t n = htonl((uint32_t)len);
    if (send(t->fd, &n, 4, 0) != 4) return -1;
    return (int)send(t->fd, b, (size_t)len, 0);
}
int esp_transport_poll_read(esp_transport_handle_t t, int ms) {
    struct pollfd p = {.fd = t->fd, .events = POLLIN};
    return poll(&p, 1, ms / SPEED);
}
int esp_transport_read(esp_transport_handle_t t, char *b, int len, int ms) {
    (void)ms;
    if (!t->left) {
        uint32_t n;
        if (recv(t->fd, &n, 4, MSG_WAITALL) != 4) return -1;
        t->frame = t->left = (int)ntohl(n);
    }
    // In pieces, as TLS records come.
    int want = t->left < 700 ? t->left : 700;
    int n = (int)recv(t->fd, b, (size_t)(want < len ? want : len), 0);
    if (n <= 0) return -1;
    t->left -= n;
    return n;
}
int esp_transport_ws_get_read_payload_len(esp_transport_handle_t t) { return t->frame; }
bool esp_transport_ws_get_fin_flag(esp_transport_handle_t t) { (void)t; return true; }
int esp_transport_close(esp_transport_handle_t t) { close(t->fd); t->fd = -1; return 0; }

// ── The rest of her ──
static bool s_has_key;
int voice_hello(char *out, size_t cap, const char *more) {   // the test signs it
    return snprintf(out, cap, "{\"type\":\"hello\",\"device_id\":\"%s\"%s%s}", s_id.device_id,
                    s_has_key ? ",\"kv\":2" : "", more);
}
bool voice_key_store(const char *hex) {
    const bool changed = s_has_key != (hex != NULL);
    s_has_key = hex != NULL;
    SAY("KEY %s", hex ? hex : "-");
    return changed;
}
void commands_run(const char *ch, const char *v, bool limited, command_ack_t ack) {
    SAY("CMD %s %d %d", ch, (int)strlen(v), limited);
    ack(strcmp(v, "bad") != 0);
    if (s_catch_ir) {
        s_catch_ir = false;
        SAY("IR %d", link_send_ir("9000,4500,560"));
    }
}
const char *commands_outputs_json(void) { return "[{\"id\":\"volume\",\"kind\":\"audio\"}]"; }
const char *commands_capabilities_json(void) { return "[\"audio\",\"events\"]"; }
void events_add(const char *k, const char *w, const char *d) { (void)d; SAY("EVENT %s %s", k, w); }
void events_flush(bool (*send)(const char *json), int max) {
    static bool sent;
    (void)max;
    if (!sent) sent = send("{\"k\":\"wake\",\"why\":\"heard\"}");
}
void status_set(sandy_part_t p, sandy_status_t s) { (void)p; SAY("STATUS %d", s == SANDY_ST_REKEY); }
int health_json(char *out, size_t cap) { return snprintf(out, cap, "\"safe\":false,\"boots\":3"); }
bool health_safe_mode(void) { return false; }
void health_watch(void) {}
void health_unwatch(void) {}
void health_feed(void) {}
const sandy_identity_t *identity(void) { return &s_id; }
bool identity_complete(void) { return true; }
net_owner_t net_owner(void) { return NET_OWNER_NONE; }
void reach_mark(void) {}
bool clock_ok(void) { return true; }
void clock_refuse(void) { SAY("CLOCK"); }
bool wifi_sandy_is_connected(void) { return true; }
const char *wifi_sandy_ip(void) { return "192.168.1.7"; }
const char *wifi_sandy_ssid(void) { return "Ho\"me"; }
int wifi_sandy_rssi(void) { return -50; }
volatile sandy_mood_t g_current_mood;
int mic_get_level(sandy_mic_ch_t c) { (void)c; return 1; }
int mic_get_gain(sandy_mic_ch_t c) { (void)c; return 100; }
bool mic_is_muted(sandy_mic_ch_t c) { (void)c; return false; }
int spk_get_volume(void) { return 55; }
bool range_fitted(void) { return false; }
bool range_is_on(void) { return false; }
bool face_new_look(void) { return false; }

int main(int argc, char **argv) {
    snprintf(s_id.voice_uri, sizeof(s_id.voice_uri), "ws://127.0.0.1:%s/voice", argv[1]);
    s_catch_ir = argc > 2 && !strcmp(argv[2], "ir");
    return link_start();
}
