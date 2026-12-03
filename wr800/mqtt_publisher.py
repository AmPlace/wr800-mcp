#!/usr/bin/env python3
"""WR800 MQTT 状态上报（中间节点）+ Home Assistant MQTT Discovery。

边界：
- 运行在【中间节点】，不是设备上。数据源是 bridge 的 /api/status（同一底层接口，不重复网络控制逻辑）。
- 优先 paho-mqtt；否则内置零依赖 MQTT 3.1.1（CONNECT w/ LWT / PUBLISH / SUBSCRIBE / PINGREQ）。
- HA Discovery：自动创建传感器实体 + 在线状态(LWT)，无需手抄 YAML。
- 断线重连、状态过期由 HA availability 处理；控制通过 bridge 两段确认，不在 MQTT 里重写设备逻辑。

用法：
    python3 wr800/mqtt_publisher.py --broker 127.0.0.1:1883 --topic wr800/status \
        --interval 30 --bridge-url http://127.0.0.1:8080/api/status \
        --discovery-prefix homeassistant
"""

import argparse
import json
import os
import socket
import struct
import time
import urllib.error
import urllib.request

try:
    import paho.mqtt.client as _paho
    HAS_PAHO = True
except ImportError:
    HAS_PAHO = False

# HA Discovery 实体表：仅使用 bridge /api/status 实际返回的字段（research 审查确认）
# (key, name, device_class, unit)  —— 不列出不在白名单的 lte_rsrp
STATUS_ENTITIES = [
    ("wan_ipaddr", "WR800 WAN IP", None, None),
    ("network_type", "WR800 Network Type", None, None),
    ("sub_network_type", "WR800 Sub Network", None, None),
    ("network_provider", "WR800 Operator", None, None),
    ("signalbar", "WR800 Signal", None, None),
    ("modem_main_state", "WR800 Modem State", None, None),
    ("ppp_status", "WR800 PPP Status", None, None),
    ("battery_vol_percent", "WR800 Battery", "battery", "%"),
    ("battery_charging", "WR800 Charging", None, None),
    ("wifi_cur_state", "WR800 WiFi AP", None, None),
    ("cr_version", "WR800 Firmware", None, None),
]
DEVICE_INFO = {
    "identifiers": ["wr800-mz32sa"],
    "name": "WR800",
    "manufacturer": "XinXun / ZTE Microelectronics",
    "model": "WR800 (MZ32SA / ZX297520V3)",
    "sw_version": "MZ32SA_CN_XX_TH_P42U14_W_03_20230926",
}


def _encode_remaining_length(n):
    out = bytearray()
    while True:
        b = n % 128
        n //= 128
        out.append(b | 0x80 if n else b)
        if not n:
            break
    return bytes(out)


class MqttTinyClient:
    """零依赖 MQTT 3.1.1：CONNECT(+LWT) / PUBLISH / SUBSCRIBE / PING / DISCONNECT。"""

    def __init__(self, client_id="wr800-bridge", keepalive=60, timeout=5,
                 will_topic=None, will_payload=None):
        self.client_id = client_id.encode("utf-8")
        self.keepalive = keepalive
        self.timeout = timeout
        self.will_topic = (will_topic or "").encode("utf-8")
        self.will_payload = (will_payload or "").encode("utf-8")
        self.sock = None

    def connect(self, host, port=1883):
        self.sock = socket.create_connection((host, int(port)), timeout=self.timeout)
        # flags: clean session(0x02) + will flag(0x04) + will retain(0x20)
        flags = 0x02
        if self.will_topic:
            flags |= 0x04 | 0x20
        variable = (struct.pack("!H", 4) + b"MQTT" + bytes([4, flags])
                    + struct.pack("!H", self.keepalive))
        payload = struct.pack("!H", len(self.client_id)) + self.client_id
        if self.will_topic:
            payload += (struct.pack("!H", len(self.will_topic)) + self.will_topic
                        + struct.pack("!H", len(self.will_payload)) + self.will_payload)
        body = variable + payload
        self.sock.sendall(b"\x10" + _encode_remaining_length(len(body)) + body)
        ack = self.sock.recv(4)
        if len(ack) < 4 or ack[0] != 0x20 or ack[3] != 0:
            raise RuntimeError("MQTT CONNACK failed: {}".format(ack.hex()))
        return self

    def publish(self, topic, obj, retain=False):
        topic_b = topic.encode("utf-8")
        if not isinstance(obj, (str, bytes)):
            obj = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        payload_b = obj.encode("utf-8") if isinstance(obj, str) else obj
        body = struct.pack("!H", len(topic_b)) + topic_b + payload_b
        fixed = 0x30 | (0x01 if retain else 0)
        self.sock.sendall(bytes([fixed]) + _encode_remaining_length(len(body)) + body)

    def subscribe(self, topic):
        """订阅控制主题（QoS0）。"""
        topic_b = topic.encode("utf-8")
        body = struct.pack("!H", 0) + struct.pack("!H", len(topic_b)) + topic_b + b"\x00"
        self.sock.sendall(b"\x82" + _encode_remaining_length(len(body)) + body)

    def ping(self):
        self.sock.sendall(b"\xc0\x00")

    def disconnect(self):
        if self.sock:
            try:
                self.sock.sendall(b"\xe0\x00")
            except OSError:
                pass
            self.sock.close()
            self.sock = None


class PahoAdapter:
    """有 paho-mqtt 时使用，接口与 MqttTinyClient 对齐。"""

    def __init__(self, client_id="wr800-bridge", keepalive=60, timeout=5,
                 will_topic=None, will_payload=None):
        self._cli = _paho.Client(client_id=client_id)
        self._cli._wr800_will = (will_topic, will_payload)
        self.keepalive = keepalive

    def connect(self, host, port=1883):
        wt, wp = self._cli._wr800_will
        if wt:
            self._cli.will_set(topic=wt, payload=wp or "offline", qos=0, retain=True)
        self._cli.connect(host, int(port), self.keepalive)
        self._cli.loop_start()
        return self

    def publish(self, topic, obj, retain=False):
        payload = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
        self._cli.publish(topic, payload, qos=0, retain=retain)

    def subscribe(self, topic):
        self._cli.subscribe(topic, qos=0)

    def ping(self):
        pass  # paho loop 自动维持

    def disconnect(self):
        self._cli.loop_stop()
        self._cli.disconnect()


def build_client(prefer_paho=True, **kw):
    return PahoAdapter(**kw) if (prefer_paho and HAS_PAHO) else MqttTinyClient(**kw)


def fetch_status(url, timeout=8):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError, OSError) as e:
        print("bridge unreachable ({}); skip this round".format(type(e).__name__))
        return None


def parse_broker(value):
    value = value.strip()
    if ":" in value:
        host, port = value.rsplit(":", 1)
        return host, int(port)
    return value, 1883


def publish_discovery(client, base_topic, prefix="homeassistant"):
    """发布 HA MQTT Discovery 配置（retain），一次调用后 HA 自动建实体。"""
    status_topic = base_topic
    avail_topic = base_topic + "/status"
    for key, name, dev_cla, unit in STATUS_ENTITIES:
        cfg = {
            "uniq_id": "wr800_{}".format(key),
            "name": name,
            "stat_t": status_topic,
            "val_tpl": "{{ value_json.{} | default('unknown') }}".format(key),
            "avty_t": avail_topic,
            "pl_avail": "online",
            "pl_not_avail": "offline",
            "dev": DEVICE_INFO,
        }
        if dev_cla:
            cfg["dev_cla"] = dev_cla
        if unit:
            cfg["unit_of_meas"] = unit
        topic = "{}/sensor/wr800_{}/config".format(prefix, key)
        client.publish(topic, cfg, retain=True)
    print("published {} HA discovery entities (prefix={})".format(len(STATUS_ENTITIES), prefix))


def main():
    ap = argparse.ArgumentParser(description="WR800 MQTT status publisher + HA Discovery")
    ap.add_argument("--broker", default=os.environ.get("WR800_MQTT_BROKER", ""),
                    help="MQTT broker，host 或 host:port；留空则优雅退出")
    ap.add_argument("--topic", default="wr800/status")
    ap.add_argument("--interval", type=int, default=30, help="上报间隔秒")
    ap.add_argument("--bridge-url", default="http://127.0.0.1:8080/api/status")
    ap.add_argument("--no-paho", action="store_true", help="强制使用内置零依赖实现")
    ap.add_argument("--discovery-prefix", default="homeassistant",
                    help="HA Discovery 前缀；空字符串=禁用")
    args = ap.parse_args()

    if not args.broker:
        print("未指定 --broker / WR800_MQTT_BROKER，MQTT 上报未启用，退出。")
        return 0

    host, port = parse_broker(args.broker)
    avail_topic = args.topic + "/status"
    kw = dict(keepalive=60, timeout=5,
              will_topic=avail_topic if args.discovery_prefix else None,
              will_payload="offline")
    client = build_client(prefer_paho=not args.no_paho, **kw)

    def do_connect():
        client.connect(host, port)
        if args.discovery_prefix:
            client.publish(avail_topic, "online", retain=True)
            publish_discovery(client, args.topic, args.discovery_prefix)

    try:
        do_connect()
    except Exception as e:
        print("MQTT broker 连接失败（{}:{}: {}），优雅退出。".format(host, port, e))
        return 0

    print("publishing {} -> {}:{} every {}s (backend={})".format(
        args.bridge_url, host, port, args.interval,
        "paho" if isinstance(client, PahoAdapter) else "tiny"))
    reconnect_delay = 5
    try:
        while True:
            data = fetch_status(args.bridge_url)
            if data:
                try:
                    client.publish(args.topic, data)
                    print("published {} fields to {}".format(len(data), args.topic))
                except (OSError, RuntimeError, BrokenPipeError) as e:
                    # 断线重连：指数退避上限 60s
                    print("MQTT publish failed ({}); reconnect in {}s".format(type(e).__name__, reconnect_delay))
                    try:
                        client.disconnect()
                    except Exception:
                        pass
                    time.sleep(reconnect_delay)
                    reconnect_delay = min(reconnect_delay * 2, 60)
                    try:
                        do_connect()
                        reconnect_delay = 5
                    except Exception as e2:
                        print("reconnect failed ({}); will retry".format(type(e2).__name__))
                    continue
            time.sleep(max(1, args.interval))
    except KeyboardInterrupt:
        print("\nstopped.")
    finally:
        try:
            if args.discovery_prefix:
                client.publish(avail_topic, "offline", retain=True)
        except Exception:
            pass
        client.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
