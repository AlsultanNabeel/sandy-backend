#include "config.h"
#if ENABLE_PROVISION

#include "sandy_events.h"
#include "sandy_nvs.h"
#include "sandy_provision.h"
#include "sandy_wifi.h"
#include "sandy_screen.h"
#include "sandy_status.h"
#include "sandy_identity.h"
#include "sandy_remote.h"
#include "sandy_health.h"
#include "sandy_face.h"
#include "sandy_reach.h"

#include <string.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>

#include "esp_wifi.h"
#include "esp_netif.h"
#include "esp_log.h"
#include "esp_http_server.h"
#include "esp_system.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "lwip/sockets.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

// 32-byte SSID, each byte at the longest entity (6 chars), plus NUL.
#define SSID_ESC_MAX (32 * 6 + 1)

static void html_escape(const char *in, char *out, size_t cap) {
    size_t k = 0;
    for (; *in && k + 6 < cap; in++) {  // room for the longest entity + NUL
        const char *r = NULL;
        switch (*in) {
            case '"':  r = "&quot;"; break;
            case '\'': r = "&#39;";  break;
            case '<':  r = "&lt;";   break;
            case '>':  r = "&gt;";   break;
            case '&':  r = "&amp;";  break;
            default:   break;
        }
        if (r) {
            size_t l = strlen(r);
            memcpy(out + k, r, l);
            k += l;
        } else {
            out[k++] = *in;
        }
    }
    out[k] = '\0';
}

static const char *TAG = "provision";

// A setup page that could not bind its port is tried again after this long.
#define PROVISION_RETRY_MS 30000
// With the setup network up for want of a server, the server is asked again this often.
#define PROVISION_PROBE_MS 60000

static httpd_handle_t s_httpd = NULL;
static volatile bool  s_active = false;
static bool           s_for_server;   // raised on a working network that reaches no server
static char           s_ap_ssid[33];
static esp_netif_t   *s_ap_netif;   // created once; start_ap may run again

// The page is trying a network (`provision_post`), then says on her face how it went, until
// `s_said_until`: the watcher leaves the page up meanwhile, though the station may have an
// address for a moment, and puts the setup code back after.
static atomic_bool    s_testing;
static atomic_llong   s_said_until;   // uptime ms; 0 = nothing said
#define PROVISION_SAY_MS 6000

bool provision_is_active(void) { return s_active; }

// Whether this request came over her own setup network. The page answers on every address she
// has: with her home network up and the internet out, anyone on it could move her elsewhere
// without the password on her face.
static bool from_setup_network(httpd_req_t *req) {
    const int fd = httpd_req_to_sockfd(req);
    uint8_t ends[2][4];
    for (int i = 0; i < 2; i++) {
        struct sockaddr_storage a;
        socklen_t len = sizeof(a);
        const int e = i ? getpeername(fd, (struct sockaddr *)&a, &len)
                        : getsockname(fd, (struct sockaddr *)&a, &len);
        if (e != 0) return false;
        // An IPv4 address on an IPv6 socket is its last four bytes.
        if (a.ss_family == AF_INET6) {
            memcpy(ends[i], (const uint8_t *)&((struct sockaddr_in6 *)&a)->sin6_addr + 12, 4);
        } else {
            memcpy(ends[i], &((struct sockaddr_in *)&a)->sin_addr, 4);
        }
    }
    static const uint8_t HERS[4] = { 192, 168, 4, 1 };
    return memcmp(ends[0], HERS, 4) == 0 && memcmp(ends[1], HERS, 3) == 0;
}

static esp_err_t refuse(httpd_req_t *req) {
    return httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "only from her setup network");
}

// ─── The access point's identity ───
// The name carries only the code's last four characters: the whole code pairs the robot,
// and anyone in range can read a network name. WPA2 with a password made fresh each boot
// and shown only on her face (QR and text), so it cannot be derived from anything.
#define AP_PASS_LEN 10
static void build_ap_identity(char *ssid, size_t ssid_cap,
                              char *pass, size_t pass_cap) {
    const char *code = identity()->pair_code;
    const size_t n = strlen(code);
    snprintf(ssid, ssid_cap, "Sandy-%s", n > 4 ? code + n - 4 : code);

    static char s_pass[AP_PASS_LEN + 1];
    if (!s_pass[0]) {
        // No 0/o, 1/l/i: read off a screen and typed on a phone.
        static const char ALPHABET[] = "abcdefghjkmnpqrstuvwxyz23456789";
        for (int i = 0; i < AP_PASS_LEN; i++) {
            s_pass[i] = ALPHABET[esp_random() % (sizeof(ALPHABET) - 1)];
        }
    }
    snprintf(pass, pass_cap, "%s", s_pass);
}

// ─── The page ───
// Plain HTML, no assets: this network has no internet.
static const char PAGE_HEAD[] =
    "<!doctype html><html><head><meta charset=utf-8>"
    "<meta name=viewport content='width=device-width,initial-scale=1'>"
    "<title>Sandy</title><style>"
    "body{font-family:-apple-system,system-ui,sans-serif;margin:0;padding:24px;"
    "background:#111;color:#eee}h1{font-size:20px;margin:0 0 4px}"
    "p{color:#999;margin:0 0 20px;font-size:14px}"
    "label{display:block;margin:14px 0 6px;font-size:14px}"
    "select,input{width:100%;box-sizing:border-box;padding:12px;font-size:16px;"
    "border-radius:10px;border:1px solid #333;background:#1c1c1c;color:#eee}"
    "button{width:100%;margin-top:22px;padding:14px;font-size:16px;border:0;"
    "border-radius:10px;background:#f5c518;color:#111;font-weight:600}"
    ".ar{direction:rtl;text-align:right}"
    "</style></head><body><h1>Sandy · ساندي</h1>"
    "<p>Choose the network she should join.</p>"
    "<p class=ar>اختار الشبكة اللي بدها تدخل عليها.</p>"
    "<form method=POST action=/provision>"
    "<label>Network · الشبكة</label><select name=ssid>";

static const char PAGE_TAIL[] =
    "</select>"
    "<label>Hidden network · شبكة مخفية (اكتب اسمها)</label>"
    "<input name=hidden maxlength=32 autocomplete=off "
    "placeholder='Only if it is not listed · بس إذا مش بالقائمة'>"
    "<label>Password · كلمة السر</label>"
    "<input name=pass type=password placeholder='Leave empty if open · فاضية إذا مفتوحة'>"
    "<button type=submit>Connect · اتصل</button></form>"
    "<p style='margin-top:24px;font-size:12px'>She will test it, and that she can reach "
    "the internet through it, before saving. If it fails, this page comes back.</p>"
    "<p class=ar style='font-size:12px'>رح تجرّبها، وتتأكّد إنه في إنترنت منها، قبل ما "
    "تحفظها. إذا ما زبطت، بترجع هالصفحة.</p></body></html>";

// Strongest first.
static int by_signal(const void *a, const void *b) {
    return ((const wifi_ap_record_t *)b)->rssi - ((const wifi_ap_record_t *)a)->rssi;
}

// Scan on demand: the router may have just been switched on.
static esp_err_t root_get(httpd_req_t *req) {
    if (!from_setup_network(req)) return refuse(req);
    wifi_scan_config_t scan = { .show_hidden = false };
    uint16_t n = 0;
    wifi_ap_record_t *aps = NULL;

    // A connect attempt to the saved network in progress makes the scan fail: hold it.
    wifi_sandy_hold(true);
    if (!wifi_sandy_is_connected()) esp_wifi_disconnect();
    if (esp_wifi_scan_start(&scan, true) == ESP_OK &&
        esp_wifi_scan_get_ap_num(&n) == ESP_OK && n) {
        if (n > 30) n = 30;
        aps = calloc(n, sizeof(*aps));
        if (aps && esp_wifi_scan_get_ap_records(&n, aps) != ESP_OK) {
            free(aps);
            aps = NULL;
        }
    }
    wifi_sandy_hold(false);
    if (aps) qsort(aps, n, sizeof(*aps), by_signal);

    httpd_resp_set_type(req, "text/html; charset=utf-8");
    httpd_resp_send_chunk(req, PAGE_HEAD, HTTPD_RESP_USE_STRLEN);

    if (aps) {
        for (uint16_t i = 0; i < n; i++) {
            const char *ssid = (const char *)aps[i].ssid;
            if (!ssid[0]) continue;
            // One line per name: a mesh or a dual-band router repeats it.
            bool seen = false;
            for (uint16_t j = 0; j < i && !seen; j++) {
                seen = !strcmp(ssid, (const char *)aps[j].ssid);
            }
            if (seen) continue;
            // SSIDs are attacker-controlled: escape value and text, and clamp the length
            // sent to what was written (long names overran the buffer).
            char esc[SSID_ESC_MAX];
            html_escape(ssid, esc, sizeof(esc));
            char opt[2 * SSID_ESC_MAX + 32];
            int k = snprintf(opt, sizeof(opt), "<option value=\"%s\">%s</option>", esc, esc);
            if (k <= 0) continue;
            if (k >= (int)sizeof(opt)) k = (int)sizeof(opt) - 1;
            httpd_resp_send_chunk(req, opt, k);
        }
        free(aps);
    } else {
        httpd_resp_send_chunk(req,
            "<option value=\"\">— no networks found —</option>",
            HTTPD_RESP_USE_STRLEN);
    }

    httpd_resp_send_chunk(req, PAGE_TAIL, HTTPD_RESP_USE_STRLEN);
    httpd_resp_send_chunk(req, NULL, 0);
    return ESP_OK;
}

// ─── Form decoding ───

static int hexval(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

// Percent-decode: passwords often contain `+`, `%`, `&`, spaces.
static void url_decode(const char *src, char *dst, size_t cap) {
    size_t j = 0;
    for (size_t i = 0; src[i] && j + 1 < cap; i++) {
        if (src[i] == '+') {
            dst[j++] = ' ';
        } else if (src[i] == '%' && src[i + 1] && src[i + 2]) {
            int hi = hexval(src[i + 1]), lo = hexval(src[i + 2]);
            if (hi >= 0 && lo >= 0) { dst[j++] = (char)(hi * 16 + lo); i += 2; }
            else                     dst[j++] = src[i];
        } else {
            dst[j++] = src[i];
        }
    }
    dst[j] = '\0';
}

static void form_field(const char *body, const char *key, char *out, size_t cap) {
    out[0] = '\0';
    char pat[16];
    int pn = snprintf(pat, sizeof(pat), "%s=", key);
    const char *p = body;
    while ((p = strstr(p, pat))) {
        if (p == body || p[-1] == '&') break;
        p += pn;
    }
    if (!p) return;
    p += pn;
    const char *end = strchr(p, '&');
    size_t len = end ? (size_t)(end - p) : strlen(p);

    // 64-char password, fully percent-encoded = 192.
    char raw[200];
    if (len >= sizeof(raw)) len = sizeof(raw) - 1;
    memcpy(raw, p, len);
    raw[len] = '\0';
    url_decode(raw, out, cap);
}

// Every answer in English and Arabic.
static esp_err_t reply(httpd_req_t *req, const char *title, const char *body,
                       const char *title_ar, const char *body_ar) {
    char page[1280];
    snprintf(page, sizeof(page),
             "<!doctype html><meta charset=utf-8>"
             "<meta name=viewport content='width=device-width,initial-scale=1'>"
             "<body style=\"font-family:-apple-system,system-ui,sans-serif;"
             "background:#111;color:#eee;padding:24px\">"
             "<h1 style=font-size:20px>%s</h1><p style=color:#999>%s</p>"
             "<div dir=rtl><h1 style=font-size:20px>%s</h1><p style=color:#999>%s</p></div>"
             "<p><a style=color:#f5c518 href=/>Back · رجوع</a></p></body>",
             title, body, title_ar, body_ar);
    httpd_resp_set_type(req, "text/html; charset=utf-8");
    httpd_resp_sendstr(req, page);
    return ESP_OK;
}

// ─── Accepting a network ───

static esp_err_t provision_post(httpd_req_t *req) {
    if (!from_setup_network(req)) return refuse(req);
    char body[512];   // three fields, each fully percent-encoded at worst
    int total = req->content_len;
    if (total <= 0 || total >= (int)sizeof(body)) {
        return reply(req, "Too long", "That did not fit. Try a shorter name.",
                     "طويل كتير", "ما زبط. جرّب اسم أقصر.");
    }
    int got = 0;
    while (got < total) {
        int r = httpd_req_recv(req, body + got, total - got);
        if (r <= 0) return reply(req, "Interrupted", "The form did not arrive whole.",
                                 "انقطع", "الطلب ما وصل كامل. جرّب كمان مرة.");
        got += r;
    }
    body[got] = '\0';

    char ssid[33] = "", pass[65] = "", hidden[33] = "";
    form_field(body, "ssid", ssid, sizeof(ssid));
    form_field(body, "pass", pass, sizeof(pass));
    // A hidden network is typed, and wins over the list.
    form_field(body, "hidden", hidden, sizeof(hidden));
    if (hidden[0]) snprintf(ssid, sizeof(ssid), "%s", hidden);

    if (!ssid[0]) {
        return reply(req, "Pick a network", "No network was selected.",
                     "اختار شبكة", "ما اخترت ولا شبكة.");
    }

    ESP_LOGI(TAG, "trying '%s' from the setup page", ssid);
    atomic_store(&s_testing, true);
    screen_show_text("Testing...");

    // Reply first: wifi_sandy_switch tears down the link this page is served over.
    reply(req, "Connecting…",
          "Watch her screen. If it worked she restarts on your network; "
          "if not, this page comes back in a few seconds.",
          "عم تتصل…",
          "راقب شاشتها. إذا زبطت بتعيد التشغيل على شبكتك، وإذا لأ بترجع "
          "هالصفحة بعد كم ثانية.");
    vTaskDelay(pdMS_TO_TICKS(300));

    wifi_switch_result_t r = wifi_sandy_switch(ssid, pass);
    if (r == WIFI_SWITCH_OK) {
        ESP_LOGW(TAG, "'%s' accepted — restarting on it", ssid);
        screen_show_text("Connected");
        nvs_flush_deferred();   // a setting changed in the last seconds stays
        vTaskDelay(pdMS_TO_TICKS(1200));
        events_note_restart("wifi_set");
        esp_restart();
    }

    ESP_LOGW(TAG, "'%s' refused (%d) — staying in setup", ssid, (int)r);
    // Name the failure: "wrong password" for an out-of-range router misleads.
    screen_show_text(r == WIFI_SWITCH_BAD_PASSWORD ? "Wrong password"
                     : r == WIFI_SWITCH_NO_SERVER   ? "That network has no internet"
                                                    : "Could not reach that network");
    atomic_store(&s_said_until, esp_timer_get_time() / 1000 + PROVISION_SAY_MS);
    atomic_store(&s_testing, false);
    return ESP_OK;
}

// ─── Captive portal ───
// A phone joining the setup network asks a known address whether it is online. Every
// name resolves here and every unknown path is sent to the page, so the phone opens
// the page by itself instead of the owner typing an address.

static volatile bool s_dns_run;
static TaskHandle_t  s_dns_task;

// One answer for every A question: this access point.
static void dns_task(void *arg) {
    (void)arg;
    int sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    struct sockaddr_in addr = { .sin_family = AF_INET, .sin_port = htons(53),
                                .sin_addr.s_addr = htonl(INADDR_ANY) };
    struct timeval tv = { .tv_sec = 1 };   // to notice the stop flag
    if (sock < 0 || bind(sock, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        ESP_LOGE(TAG, "captive DNS could not bind port 53");
        if (sock >= 0) close(sock);
        s_dns_task = NULL;
        vTaskDelete(NULL);
    }
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

    uint8_t pkt[512];
    while (s_dns_run) {
        struct sockaddr_in from;
        socklen_t flen = sizeof(from);
        int n = recvfrom(sock, pkt, sizeof(pkt) - 16, 0, (struct sockaddr *)&from, &flen);
        // A query: header, one question; nothing else is answered.
        if (n < 12 + 5 || (pkt[2] & 0x80) || pkt[4] != 0 || pkt[5] != 1) continue;
        int q = 12;
        while (q < n && pkt[q]) q += pkt[q] + 1;   // the name's labels
        if (q + 5 > n) continue;
        const bool is_a = pkt[q + 1] == 0 && pkt[q + 2] == 1;
        int len = q + 5;                           // header + question
        pkt[2] = 0x84 | (pkt[2] & 0x01);           // response, authoritative, keep RD
        pkt[3] = 0x80;                             // recursion available, no error
        pkt[6] = 0; pkt[7] = is_a ? 1 : 0;         // answers
        pkt[8] = pkt[9] = pkt[10] = pkt[11] = 0;
        if (is_a) {
            static const uint8_t ans[] = {
                0xC0, 0x0C, 0x00, 0x01, 0x00, 0x01,  // the name above, A, IN
                0x00, 0x00, 0x00, 0x3C, 0x00, 0x04,  // 60 s, four bytes
                192, 168, 4, 1,
            };
            memcpy(pkt + len, ans, sizeof(ans));
            len += sizeof(ans);
        }
        sendto(sock, pkt, len, 0, (struct sockaddr *)&from, flen);
    }
    close(sock);
    s_dns_task = NULL;
    vTaskDelete(NULL);
}

// Any path but the page's own (`/generate_204`, `/hotspot-detect.html`, …): to the page.
static esp_err_t to_the_page(httpd_req_t *req, httpd_err_code_t err) {
    (void)err;
    httpd_resp_set_status(req, "302 Found");
    httpd_resp_set_hdr(req, "Location", "http://192.168.4.1/");
    httpd_resp_send(req, NULL, 0);
    return ESP_OK;
}

// ─── Bringing the access point up ───

// Safe mode leaves the face off, and the setup network's password is shown only there:
// without it the network was there and nobody could join it. Started here, when it is
// needed and not before, so a fault in the display cannot take the network part down.
static void setup_face_on(void) {
#if ENABLE_FACE
    static bool started;
    if (!health_safe_mode() || started) return;
    started = true;
    esp_err_t e = face_init();
    if (e == ESP_OK) ESP_LOGW(TAG, "safe mode: face on to show the setup network");
    else ESP_LOGE(TAG, "safe mode: no face for the setup code (%s)", esp_err_to_name(e));
#endif
}

// A QR that joins in one tap, and the same in text for typing. The password exists
// only here: on her face, never in the log.
static void show_setup_code(void) {
    char pass[65], msg[192], qr[128];
    build_ap_identity(s_ap_ssid, sizeof(s_ap_ssid), pass, sizeof(pass));
    snprintf(msg, sizeof(msg), "Scan to set up — or join %s\npassword %s", s_ap_ssid, pass);
    snprintf(qr, sizeof(qr), "WIFI:T:WPA;S:%s;P:%s;;", s_ap_ssid, pass);
    screen_show_qr(qr, msg);
}

// The page first, then the radio: an access point with no page behind it is a network
// nobody can use, and it showed no code on her face either.
static bool start_ap(bool for_server) {
    char pass[65];
    build_ap_identity(s_ap_ssid, sizeof(s_ap_ssid), pass, sizeof(pass));

    // Once only: a second default AP netif asserts, and start_ap is retried.
    if (!s_ap_netif) {
        s_ap_netif = esp_netif_create_default_wifi_ap();
        // Joining phones are told to ask us for names (the captive DNS below).
        esp_netif_dns_info_t dns = { .ip.type = ESP_IPADDR_TYPE_V4 };
        dns.ip.u_addr.ip4.addr = ESP_IP4TOADDR(192, 168, 4, 1);
        uint8_t offer = 1;
        esp_netif_dhcps_stop(s_ap_netif);
        esp_netif_set_dns_info(s_ap_netif, ESP_NETIF_DNS_MAIN, &dns);
        esp_netif_dhcps_option(s_ap_netif, ESP_NETIF_OP_SET, ESP_NETIF_DOMAIN_NAME_SERVER,
                               &offer, sizeof(offer));
        esp_netif_dhcps_start(s_ap_netif);
    }

#if ENABLE_REMOTE
    // The owner's build serves LAN flashing on port 80; it is handed back in stop_ap.
    remote_http_release();
#endif
    httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
    cfg.lru_purge_enable = true;
    // POST handler holds body, decode buffer and reply at once; 4 KB overflowed. It also runs
    // the switch, whose server check is a TLS handshake on top of those buffers.
    cfg.stack_size = 8192;
    if (httpd_start(&s_httpd, &cfg) != ESP_OK) {
        ESP_LOGE(TAG, "cannot bind the setup page — trying again in %d s",
                 PROVISION_RETRY_MS / 1000);
        s_httpd = NULL;
#if ENABLE_REMOTE
        remote_http_resume();
#endif
        return false;
    }
    httpd_uri_t root = { .uri = "/",          .method = HTTP_GET,  .handler = root_get };
    httpd_uri_t post = { .uri = "/provision", .method = HTTP_POST, .handler = provision_post };
    httpd_register_uri_handler(s_httpd, &root);
    httpd_register_uri_handler(s_httpd, &post);
    httpd_register_err_handler(s_httpd, HTTPD_404_NOT_FOUND, to_the_page);

    wifi_config_t ap = { 0 };
    size_t sn = strlen(s_ap_ssid);
    if (sn > sizeof(ap.ap.ssid)) sn = sizeof(ap.ap.ssid);
    memcpy(ap.ap.ssid, s_ap_ssid, sn);
    ap.ap.ssid_len = sn;
    size_t pn = strlen(pass);
    if (pn > sizeof(ap.ap.password)) pn = sizeof(ap.ap.password);
    memcpy(ap.ap.password, pass, pn);
    ap.ap.max_connection = 2;
    ap.ap.authmode = WIFI_AUTH_WPA2_PSK;
    ap.ap.channel = 1;

    // APSTA: the station side must stay up to scan and to test the chosen network.
    esp_wifi_set_mode(WIFI_MODE_APSTA);
    esp_wifi_set_config(WIFI_IF_AP, &ap);

    s_dns_run = true;
    if (!s_dns_task &&
        xTaskCreate(dns_task, "setup_dns", 3072, NULL, 3, &s_dns_task) != pdPASS) {
        // The page still works by its address; only the automatic opening is lost.
        ESP_LOGW(TAG, "no captive DNS — the page opens at http://192.168.4.1 only");
        s_dns_task = NULL;
    }

    s_active = true;
    s_for_server = for_server;
    if (!for_server) status_set(SANDY_PART_NET, SANDY_ST_NO_WIFI);

    setup_face_on();
    show_setup_code();

    // Password not logged: dev builds ship the log off the board.
    ESP_LOGW(TAG, "setup mode — join '%s' and open http://192.168.4.1", s_ap_ssid);
    return true;
}

static void stop_ap(void) {
    s_dns_run = false;   // the DNS task ends within a second
    if (s_httpd) { httpd_stop(s_httpd); s_httpd = NULL; }
    esp_wifi_set_mode(WIFI_MODE_STA);
    s_active = false;
    s_for_server = false;
    // Remove the setup code once the home network is back.
    screen_dismiss();
#if ENABLE_REMOTE
    remote_http_resume();
#endif
    ESP_LOGI(TAG, "network and server back — setup mode off");
}

// ─── The watcher ───
// Up whenever she has been without a way out long enough, at boot or later, and down as
// soon as it is back; never a restart either way.
//   - no network (at boot, the router refusing the password, or a network that worked and
//     is gone): PROVISION_WINDOW_MS, or at once with nothing saved;
//   - a network that works and reaches no server: PROVISION_NO_SERVER_MS, asked by a probe.

static void provision_task(void *arg) {
    (void)arg;
    const int step_ms = 500;
    int64_t down_since = esp_timer_get_time() / 1000;
    int64_t up_since = 0;
    int64_t retry_at = 0;   // a page that could not start waits this long, not half a second
    int64_t probe_at = 0;   // the server is asked at most once a minute

    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(step_ms));
        const int64_t now = esp_timer_get_time() / 1000;

        const int64_t said_until = atomic_load(&s_said_until);
        if (atomic_load(&s_testing) || now < said_until) {
            up_since = 0;   // the network being tried is not home, and may be gone in a second
            continue;
        }
        if (said_until) {
            atomic_store(&s_said_until, 0);
            if (s_active) show_setup_code();
        }

        if (wifi_sandy_is_connected()) {
            down_since = 0;
            if (!up_since) up_since = now;
            // Raised for no network: the network is back.
            if (s_active && !s_for_server) stop_ap();
            const int64_t seen = reach_last_ms();
            const int64_t quiet = now - (seen > up_since ? seen : up_since);
            if (s_active) {
                // Raised for no server: down at the server's next word. Being connected again
                // (after a network that failed its test) is no word from it.
                if (seen && now - seen < PROVISION_PROBE_MS) {
                    stop_ap();
                } else if (now >= probe_at) {
                    probe_at = now + PROVISION_PROBE_MS;
                    if (reach_probe() == REACH_OK) stop_ap();
                }
            } else if (quiet >= PROVISION_NO_SERVER_MS && now >= probe_at && now >= retry_at) {
                probe_at = now + PROVISION_PROBE_MS;
                if (reach_probe() == REACH_FAIL) {
                    ESP_LOGW(TAG, "on '%s' but no word from the server for %lld min — "
                             "raising the setup access point", wifi_sandy_ssid(),
                             (long long)(quiet / 60000));
                    if (!start_ap(true)) retry_at = now + PROVISION_RETRY_MS;
                }
            }
            continue;
        }
        up_since = 0;
        if (!down_since) down_since = now;
        if (s_active || now < retry_at) continue;

        const int64_t wait = wifi_sandy_ssid()[0] ? PROVISION_WINDOW_MS : 0;
        if (now - down_since >= wait) {
            ESP_LOGW(TAG, "no network for %lld s%s — raising the setup access point",
                     (long long)((now - down_since) / 1000),
                     wifi_sandy_password_rejected() ? " (password refused)" : "");
            if (!start_ap(false)) retry_at = now + PROVISION_RETRY_MS;
        }
    }
}

esp_err_t provision_init(void) {
    return xTaskCreate(provision_task, "provision", 4096, NULL, 3, NULL) == pdPASS
           ? ESP_OK : ESP_ERR_NO_MEM;
}

#endif  // ENABLE_PROVISION
