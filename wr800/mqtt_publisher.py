#!/usr/bin/env python3
"""WR800 MQTT 状态上报（中间节点）+ Home Assistant MQTT Discovery。

边界：
- 运行在【中间节点】，不是设备上。数据源是 bridge 的 /api/status（同一底层接口，不重复网络控制逻辑）。
- 优先 paho-mqtt；否则内置零依赖 MQTT 3.1.1（CONNECT w/ LWT / PUBLISH / PINGREQ）。
- HA Discovery：自动创建传感器实体 + 在线状态(LWT)，无需手抄 YAML。
- 区分 publisher 在线 vs 设备数据新鲜度：bridge 连续失败会发布 offline（availability）。
- device_id 参数化：topic / client_id / uniq_id / Discovery / availability 全部隔离，支持多设备。
- Broker 用户名/密码鉴权（凭据不写日志、不入库）。

用法：
    python3 wr800/mqtt_publisher.py --broker 127.0.0.1:1883 --device-id wr800-living \
        --bridge-url http://127.0.0.1:8080/api/status --interval 30 \
        --user myuser --password mypass --discovery-prefix homeassistant
凭据亦可用环境变量 WR800_MQTT_USER / WR800_MQTT_PASS。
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

# HA Discovery 实体表：仅使用 bridge /api/status 实际返回的字段
# (key, name, device_class, unit)  —— 不列出不在白名单的 lte_rsrp
STATUS_ENTITIES = [
    ("wan_ipaddr", "WAN IP", None, None),
    ("network_type", "Network Type", None, None),
    ("sub_network_type", "Sub Network", None, None),
    ("network_provider", "Operator", None, None),
    ("signalbar", "Signal", None, None),
    ("modem_main_state", "Modem State", None, None),
    ("ppp_status", "PPP Status", None, None),
    ("battery_vol_percent", "Battery", "battery", "%"),
    ("battery_charging", "Charging", None, None),
    ("wifi_cur_state", "WiFi AP", None, None),
    ("cr_version", "Firmware", None, None),
]
FW_VERSION = "MZ32SA_CN_XX_TH_P42U14_W_03_20230926"
STALE_THRESHOLD = 3   # 连续 N 轮 bridge 失败 -> 发布 offline（数据过期）


def _encode_remaining_length(n):
    out = bytearray()
    while True:
        b = n % 128
        n //= 128
        out.append(b | 0x80 if n else b)
        if not n:
            break
    return bytes(out)


def _mqtt_str(s):
    b = s.encode("utf-8") if isinstance(s, str) else bytes(s)
    return struct.pack("!H", len(b)) + b


class MqttTinyClient:
    """零依赖 MQTT 3.1.1：CONNECT(+LWT+可选鉴权) / PUBLISH / SUBSCRIBE / PING / DISCONNECT。"""

    def __init__(self, client_id="wr800-pub", keepalive=60, timeout=5,
                 will_topic=None, will_payload=None, user=None, password=None):
        self.client_id = client_id.encode("utf-8")
        self.keepalive = keepalive
        self.timeout = timeout
        self.will_topic = (will_topic or "").encode("utf-8")
        self.will_payload = (will_payload or "").encode("utf-8")
        self.user = user.encode("utf-8") if user else None
        self.password = password.encode("utf-8") if password else None
        self.sock = None

    def connect(self, host, port=1883):
        self.sock = socket.create_connection((host, int(port)), timeout=self.timeout)
        flags = 0x02
        if self.will_topic:
            flags |= 0x04 | 0x20           # Will + Will Retain (QoS 0)
        if self.user:
            flags |= 0x80                  # Username
            if self.password:
                flags |= 0x40              # Password
        variable = (struct.pack("!H", 4) + b"MQTT" + bytes([4, flags])
                    + struct.pack("!H", self.keepalive))
        payload = _mqtt_str(self.client_id)
        if self.will_topic:
            payload += _mqtt_str(self.will_topic) + _mqtt_str(self.will_payload)
        if self.user:
            payload += _mqtt_str(self.user)
            if self.password:
                payload += _mqtt_str(self.password)
        body = variable + payload
        self.sock.sendall(b"\x10" + _encode_remaining_length(len(body)) + body)
        ack = b""
        while len(ack) < 4:
            chunk = self.sock.recv(4 - len(ack))
            if not chunk:
                break
            ack += chunk
        if len(ack) < 4 or ack[0] != 0x20 or ack[3] != 0:
            raise RuntimeError("MQTT CONNACK failed rc={}".format(ack[3] if len(ack) >= 4 else "short"))
        return self

    def publish(self, topic, obj, retain=False):
        topic_b = topic.encode("utf-8")
        if not isinstance(obj, (str, bytes)):
            obj = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        payload_b = obj.encode("utf-8") if isinstance(obj, str) else obj
        body = _mqtt_str(topic_b) + payload_b
        fixed = 0x30 | (0x01 if retain else 0)
        self.sock.sendall(bytes([fixed]) + _encode_remaining_length(len(body)) + body)

    def subscribe(self, topic):
        # QoS0 订阅，packet id 必须非 0（P3-1）
        body = struct.pack("!H", 1) + _mqtt_str(topic) + b"\x00"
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

    def __init__(self, client_id="wr800-pub", keepalive=60, timeout=5,
                 will_topic=None, will_payload=None, user=None, password=None):
        self._cli = _paho.Client(client_id=client_id)
        self._cli._wr800_will = (will_topic, will_payload)
        self._cli._wr800_auth = (user, password)
        self.keepalive = keepalive

    def connect(self, host, port=1883):
        wt, wp = self._cli._wr800_will
        if wt:
            self._cli.will_set(topic=wt, payload=wp or "offline", qos=0, retain=True)
        u, pw = self._cli._wr800_auth
        if u:
            self._cli.username_pw_set(u, pw)
        self._cli.connect(host, int(port), self.keepalive)
        self._cli.loop_start()
        return self

    def publish(self, topic, obj, retain=False):
        payload = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
        self._cli.publish(topic, payload, qos=0, retain=retain)

    def subscribe(self, topic):
        self._cli.subscribe(topic, qos=0)

    def ping(self):
        pass  # paho loop 自动保活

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


def publish_discovery(client, base_topic, avail_topic, prefix, device_id, display_name):
    """发布 HA MQTT Discovery 配置（retain），device_id 隔离所有标识。"""
    dev = {
        "identifiers": [device_id],
        "name": display_name,
        "manufacturer": "XinXun / ZTE Microelectronics",
        "model": "WR800 (MZ32SA / ZX297520V3)",
        "sw_version": FW_VERSION,
    }
    for key, name, dev_cla, unit in STATUS_ENTITIES:
        cfg = {
            "uniq_id": "{}_{}".format(device_id, key),
            "name": "{} {}".format(display_name, name),
            "stat_t": base_topic,
            "val_tpl": "{{ value_json." + key + " | default('unknown') }}",
            "avty_t": avail_topic,
            "pl_avail": "online",
            "pl_not_avail": "offline",
            "dev": dev,
        }
        if dev_cla:
            cfg["dev_cla"] = dev_cla
        if unit:
            cfg["unit_of_meas"] = unit
        topic = "{}/sensor/{}_{}/config".format(prefix, device_id, key)
        client.publish(topic, cfg, retain=True)
    print("published {} HA discovery entities (device={} prefix={})".format(
        len(STATUS_ENTITIES), device_id, prefix))


def main():
    ap = argparse.ArgumentParser(description="WR800 MQTT status publisher + HA Discovery")
    ap.add_argument("--broker", default=os.environ.get("WR800_MQTT_BROKER", ""),
                    help="MQTT broker，host 或 host:port；留空则优雅退出")
    ap.add_argument("--device-id", default=os.environ.get("WR800_DEVICE_ID", "wr800"),
                    help="设备唯一 ID，隔离 topic/uniq_id/Discovery/availability")
    ap.add_argument("--name", default=None, help="HA 显示名（默认 = device-id）")
    ap.add_argument("--topic", default=None, help="状态主题（默认 {device-id}/status）")
    ap.add_argument("--interval", type=int, default=30, help="上报间隔秒")
    ap.add_argument("--bridge-url", default="http://127.0.0.1:8080/api/status")
    ap.add_argument("--user", default=os.environ.get("WR800_MQTT_USER", ""),
                    help="Broker 用户名（不写日志）")
    ap.add_argument("--password", default=os.environ.get("WR800_MQTT_PASS", ""),
                    help="Broker 密码（不写日志）")
    ap.add_argument("--no-paho", action="store_true", help="强制使用内置零依赖实现")
    ap.add_argument("--discovery-prefix", default="homeassistant", help="HA Discovery 前缀；空=禁用")
    args = ap.parse_args()

    if not args.broker:
        print("未指定 --broker / WR800_MQTT_BROKER，MQTT 上报未启用，退出。")
        return 0

    device_id = args.device_id.strip() or "wr800"
    display_name = args.name or device_id
    base_topic = args.topic or "{}/status".format(device_id)
    avail_topic = base_topic + "/availability"          # 与数据主题明确区分（P3-3）
    host, port = parse_broker(args.broker)
    kw = dict(client_id="{}-pub".format(device_id), keepalive=60, timeout=5,
              will_topic=avail_topic if args.discovery_prefix else None,
              will_payload="offline", user=args.user or None, password=args.password or None)
    client = build_client(prefer_paho=not args.no_paho, **kw)
    connected = False

    def do_connect():
        client.connect(host, port)
        if args.discovery_prefix:
            client.publish(avail_topic, "online", retain=True)
            publish_discovery(client, base_topic, avail_topic, args.discovery_prefix,
                              device_id, display_name)

    # 首次连接纳入重连循环（P2-12）：broker 未就绪时持续退避重试，而非一次退出
    reconnect_delay = 5
    while not connected:
        try:
            do_connect()
            connected = True
            print("connected to {}:{} as {} (backend={})".format(
                host, port, device_id, "paho" if isinstance(client, PahoAdapter) else "tiny"))
        except Exception as e:
            print("broker connect failed ({}), retry in {}s".format(type(e).__name__, reconnect_delay))
            time.sleep(reconnect_delay)
            reconnect_delay = min(reconnect_delay * 2, 60)

    stale = 0
    last_ping = time.time()
    try:
        while True:
            data = fetch_status(args.bridge_url)
            if data is None:
                stale += 1
                if stale == STALE_THRESHOLD and args.discovery_prefix:
                    # 数据过期：显式发布 offline（区分 publisher 在线 vs 设备数据在线，P1-11）
                    client.publish(avail_topic, "offline", retain=True)
                    print("data stale for {} rounds; availability=offline".format(stale))
            else:
                if stale >= STALE_THRESHOLD and args.discovery_prefix:
                    client.publish(avail_topic, "online", retain=True)
                stale = 0
                try:
                    client.publish(base_topic, data)
                    print("published {} fields to {}".format(len(data), base_topic))
                except (OSError, RuntimeError, BrokenPipeError) as e:
                    print("publish failed ({}); reconnect".format(type(e).__name__))
                    try: client.disconnect()
                    except Exception: pass
                    while True:
                        time.sleep(reconnect_delay)
                        try:
                            do_connect(); reconnect_delay = 5; break
                        except Exception as e2:
                            print("reconnect failed ({})".format(type(e2).__name__))
                            reconnect_delay = min(reconnect_delay * 2, 60)
                    continue
            # tiny client 定时 PING 保活（P2-13）
            if not isinstance(client, PahoAdapter) and time.time() - last_ping >= 30:
                try: client.ping(); last_ping = time.time()
                except OSError: pass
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
