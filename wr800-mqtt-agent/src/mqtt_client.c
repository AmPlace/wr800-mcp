/* mqtt_client.c — MQTT 3.1.1 最小组包/解析（设备无关） */
#include "mqtt_client.h"
#include <string.h>
#include <stdio.h>

static int put_len(char *b, int n) {
    int o = 0;
    do { unsigned char d = n % 128; n /= 128; b[o++] = d | (n ? 0x80 : 0); } while (n);
    return o;
}
static int put_str(char *b, const char *s) {
    int n = (int)strlen(s);
    b[0] = (char)(n >> 8); b[1] = (char)(n & 0xff);
    memcpy(b + 2, s, n);
    return n + 2;
}
static int frame(char *out, int type, int flags, const char *var, int vlen) {
    int o = 0;
    out[o++] = (char)((type << 4) | flags);
    o += put_len(out + o, vlen);
    if (vlen) memcpy(out + o, var, vlen);
    return o + vlen;
}

int mqtt_connect_pkt(mqtt_client_t *c, char *out, int cap) {
    char var[MQTT_BUF]; int v = 0;
    v += put_str(var + v, "MQTT");
    var[v++] = 4;                       /* protocol level 3.1.1 */
    unsigned char fl = 0x02;            /* clean session */
    if (c->will_topic[0]) fl |= 0x04 | 0x20;   /* will + retain */
    if (c->user[0]) { fl |= 0x80; if (c->pass[0]) fl |= 0x40; }
    var[v++] = (char)fl;
    var[v++] = (char)(c->keepalive >> 8); var[v++] = (char)(c->keepalive & 0xff);
    v += put_str(var + v, c->client_id);
    if (c->will_topic[0]) { v += put_str(var + v, c->will_topic); v += put_str(var + v, c->will_payload); }
    if (c->user[0]) { v += put_str(var + v, c->user); if (c->pass[0]) v += put_str(var + v, c->pass); }
    return frame(out, 1, 0, var, v);
}

int mqtt_publish_pkt(const char *topic, const char *payload, int retain, int qos,
                     int pkt_id, char *out, int cap) {
    char var[MQTT_BUF]; int v = 0;
    v += put_str(var + v, topic);
    if (qos > 0) { var[v++] = (char)(pkt_id >> 8); var[v++] = (char)(pkt_id & 0xff); }
    int plen = (int)strlen(payload);
    memcpy(var + v, payload, plen); v += plen;
    return frame(out, 3, (qos << 1) | (retain ? 1 : 0), var, v);
}

int mqtt_subscribe_pkt(const char *topic, int qos, int pkt_id, char *out, int cap) {
    char var[MQTT_BUF]; int v = 0;
    var[v++] = (char)(pkt_id >> 8); var[v++] = (char)(pkt_id & 0xff);
    v += put_str(var + v, topic); var[v++] = (char)qos;
    return frame(out, 8, 2, var, v);   /* QoS1 subscribe */
}

int mqtt_pingreq_pkt(char *out, int cap) { (void)cap; out[0] = (char)(12 << 4); out[1] = 0; return 2; }
int mqtt_disconnect_pkt(char *out, int cap) { (void)cap; out[0] = (char)(14 << 4); out[1] = 0; return 2; }

/* 读 remaining length */
static int get_len(const char *b, int len, int *mult, int *out) {
    int o = 0;
    *out = 0; *mult = 1;
    while (o < len && o < 4) {
        unsigned char d = (unsigned char)b[o++];
        *out += (d & 0x7f) * *mult;
        if (!(d & 0x80)) return o;
        *mult *= 128;
    }
    return -1;
}
int mqtt_parse(const char *buf, int len, int *type, char *topic, int topic_cap,
               char *payload, int payload_cap, int *pkt_id) {
    if (len < 2) return -1;
    int mult, rem; int h = get_len(buf + 1, len - 1, &mult, &rem);
    if (h < 0 || 1 + h + rem > len) return -1;   /* 不完整 */
    *type = (unsigned char)buf[0] >> 4;
    const char *p = buf + 1 + h; int end = (int)(p - buf) + rem;
    if (pkt_id) *pkt_id = 0;
    if (*type == MQTT_PKT_PUBLISH) {
        int tl = ((unsigned char)p[0] << 8) | (unsigned char)p[1]; p += 2;
        if (tl >= topic_cap || p + tl > buf + end) return -1;
        memcpy(topic, p, tl); topic[tl] = 0; p += tl;
        int qos = ((unsigned char)buf[0] >> 1) & 3;
        if (qos > 0) { if (pkt_id) *pkt_id = ((unsigned char)p[0] << 8) | (unsigned char)p[1]; p += 2; }
        int pl = (int)(buf + end - p);
        if (pl >= payload_cap) pl = payload_cap - 1;
        if (pl < 0) pl = 0;
        memcpy(payload, p, pl); payload[pl] = 0;
    }
    return 1 + h + rem;   /* 已消费字节数 */
}
