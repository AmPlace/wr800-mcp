/* mqtt_client.h — 零依赖 MQTT 3.1.1 最小客户端（设备无关，可移植）
 * 支持 CONNECT(Will+user/pass)/PUBLISH(QoS0/1)/SUBSCRIBE/PING/DISCONNECT。
 * 传输层抽象：TCP 或 TLS（由上层注入 fd/io），不绑定具体 TLS 库。
 */
#ifndef MQTT_CLIENT_H
#define MQTT_CLIENT_H
#include <stdint.h>

#define MQTT_BUF 4096

typedef struct {
    char client_id[64];
    char will_topic[128], will_payload[64];
    char user[64], pass[64];
    int keepalive;
    /* 传输函数：由上层提供（socket 或 TLS） */
    int (*io_write)(void *io, const void *buf, int len);
    int (*io_read)(void *io, void *buf, int len);   /* >0 字节, 0 超时, <0 错误 */
    void *io;
} mqtt_client_t;

/* 组包（写入 out，返回字节数；上层决定用何种传输发送） */
int mqtt_connect_pkt(mqtt_client_t *c, char *out, int cap);
int mqtt_publish_pkt(const char *topic, const char *payload, int retain, int qos,
                     int pkt_id, char *out, int cap);
int mqtt_subscribe_pkt(const char *topic, int qos, int pkt_id, char *out, int cap);
int mqtt_pingreq_pkt(char *out, int cap);
int mqtt_disconnect_pkt(char *out, int cap);

/* 解析收到的字节：返回包类型，填充 topic/payload（PUBLISH）；-1=无效/不完整 */
#define MQTT_PKT_CONNACK 2
#define MQTT_PKT_PUBLISH 3
#define MQTT_PKT_PUBACK  4
#define MQTT_PKT_SUBACK  9
#define MQTT_PKT_PINGRESP 13
int mqtt_parse(const char *buf, int len, int *type, char *topic, int topic_cap,
               char *payload, int payload_cap, int *pkt_id);

#endif
