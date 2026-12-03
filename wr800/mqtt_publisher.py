#!/usr/bin/env python3
"""可选 MQTT 上报原型：从 bridge 的 /api/status 拉字段，发布到 MQTT 主题。

边界说明：
- MQTT 客户端运行在【中间节点】，不是设备上。若要在 WR800 本机跑，需要设备 shell + C。
- 优先用 paho-mqtt（若已安装）；否则用内置零依赖 MQTT 3.1.1 CONNECT/PUBLISH 最小实现（QoS 0）。
- 无 broker（未给 --broker 或连接失败）时优雅退出，不抛栈。

用法：
    python3 wr800/mqtt_publisher.py --broker 127.0.0.1:1883 --topic wr800/status \
        --interval 30 --bridge-url http://127.0.0.1:8080/api/status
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
    import paho.mqtt.client as _paho  # noqa: F401
    HAS_PAHO = True
except ImportError:
    HAS_PAHO = False


# ---------- 零依赖 MQTT 3.1.1 最小实现 ----------

def _encode_remaining_length(n):
    """MQTT 变长剩余长度编码（最多 4 字节）。"""
    out = bytearray()
    while True:
        b = n % 128
        n //= 128
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


class MqttTinyClient:
    """只实现 CONNECT / PUBLISH(QoS 0) / DISCONNECT，够上报状态用。"""

    def __init__(self, client_id="wr800-bridge", keepalive=60, timeout=5):
        self.client_id = client_id.encode("utf-8")
        self.keepalive = keepalive
        self.timeout = timeout
        self.sock = None

    def connect(self, host, port=1883):
        self.sock = socket.create_connection((host, int(port)), timeout=self.timeout)
        cid = self.client_id
        # variable header: [2B len]"MQTT" + level(4) + flags(clean session=0x02) + [2B]keepalive
        variable = (struct.pack("!H", 4) + b"MQTT" + bytes([4, 0x02])
                    + struct.pack("!H", self.keepalive))
        payload = struct.pack("!H", len(cid)) + cid
        body = variable + payload
        self.sock.sendall(b"\x10" + _encode_remaining_length(len(body)) + body)
        ack = self.sock.recv(4)
        # CONNACK 固定 0x20 0x02 <flags> <return code>
        if len(ack) < 4 or ack[0] != 0x20 or ack[3] != 0:
            raise RuntimeError("MQTT CONNACK failed: {}".format(ack.hex()))
        return self

    def publish(self, topic, obj):
        topic_b = topic.encode("utf-8")
        if not isinstance(obj, (str, bytes)):
            obj = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        payload_b = obj.encode("utf-8") if isinstance(obj, str) else obj
        body = struct.pack("!H", len(topic_b)) + topic_b + payload_b
        self.sock.sendall(b"\x30" + _encode_remaining_length(len(body)) + body)

    def disconnect(self):
        if self.sock:
            try:
                self.sock.sendall(b"\xe0\x00")
            except OSError:
                pass
            self.sock.close()
            self.sock = None


class PahoAdapter:
    """有 paho-mqtt 时用它，接口与 MqttTinyClient 对齐。"""

    def __init__(self, client_id="wr800-bridge"):
        self._cli = _paho.Client(client_id=client_id)

    def connect(self, host, port=1883):
        self._cli.connect(host, int(port), 60)
        self._cli.loop_start()
        return self

    def publish(self, topic, obj):
        payload = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
        self._cli.publish(topic, payload, qos=0)

    def disconnect(self):
        self._cli.loop_stop()
        self._cli.disconnect()


def build_client(prefer_paho=True):
    return PahoAdapter() if (prefer_paho and HAS_PAHO) else MqttTinyClient()


def fetch_status(url, timeout=8):
    """从 bridge 拉状态；失败返回 None，由调用方决定跳过本轮。"""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError, OSError) as e:
        print("bridge unreachable ({}); skip this round".format(type(e).__name__))
        return None


def parse_broker(value):
    """broker 支持 host 或 host:port。"""
    value = value.strip()
    if ":" in value:
        host, port = value.rsplit(":", 1)
        return host, int(port)
    return value, 1883


def main():
    ap = argparse.ArgumentParser(description="publish WR800 status to MQTT (middle-node)")
    ap.add_argument("--broker", default=os.environ.get("WR800_MQTT_BROKER", ""),
                    help="MQTT broker，host 或 host:port；留空则优雅退出")
    ap.add_argument("--topic", default="wr800/status")
    ap.add_argument("--interval", type=int, default=30, help="上报间隔秒")
    ap.add_argument("--bridge-url", default="http://127.0.0.1:8080/api/status")
    ap.add_argument("--no-paho", action="store_true", help="强制使用内置零依赖实现")
    args = ap.parse_args()

    if not args.broker:
        print("未指定 --broker / WR800_MQTT_BROKER，MQTT 上报未启用，退出。")
        return 0

    host, port = parse_broker(args.broker)
    client = build_client(prefer_paho=not args.no_paho)
    try:
        client.connect(host, port)
    except Exception as e:
        print("MQTT broker 连接失败（{}:{}: {}），优雅退出。".format(host, port, e))
        return 0

    print("publishing {} -> {}:{} every {}s (backend={})".format(
        args.bridge_url, host, port, args.interval,
        "paho" if isinstance(client, PahoAdapter) else "tiny"))
    try:
        while True:
            data = fetch_status(args.bridge_url)
            if data:
                client.publish(args.topic, data)
                print("published {} fields to {}".format(len(data), args.topic))
            time.sleep(max(1, args.interval))
    except KeyboardInterrupt:
        print("\nstopped.")
    finally:
        client.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
