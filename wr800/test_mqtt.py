#!/usr/bin/env python3
"""MQTT 上报离线回归：假 broker 验证 LWT / retain / Discovery / 断线重连入口。

不依赖外部 broker，用 socket 监听本地端口捕获 tiny client 发出的字节。
运行：python3 wr800/test_mqtt.py
"""
import os
import socket
import struct
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mqtt_publisher as mp

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1; print("PASS  ", name)
    else:
        FAIL += 1; print("FAIL  ", name, detail)


def fake_broker(listen_sock, captured, stop):
    try:
        conn, _ = listen_sock.accept()
        conn.settimeout(3)
        time.sleep(0.2)
        # CONNACK
        conn.sendall(b"\x20\x02\x00\x00")
        while not stop.is_set():
            try:
                data = conn.recv(8192)
                if not data:
                    break
                captured.append(data)
                # 对 PINGREQ 回 PINGRESP，对 SUBSCRIBE 回 SUBACK（最小）
                if data[:1] == b"\xc0":
                    conn.sendall(b"\xd0\x00")
                elif data[:1] == b"\x82":
                    conn.sendall(b"\x90\x03\x00\x00\x00")
            except socket.timeout:
                break
        conn.close()
    except Exception:
        pass


def parse_publish(data):
    """解析一条 MQTT PUBLISH，返回 (topic, payload_bytes, retain)。"""
    if not data or data[0] & 0xF0 != 0x30:
        return None
    retain = bool(data[0] & 0x01)
    i, mult, rl = 1, 1, 0
    while True:
        b = data[i]; i += 1
        rl += (b & 0x7F) * mult
        if not b & 0x80:
            break
        mult *= 128
    tl = struct.unpack("!H", data[i:i+2])[0]; i += 2
    topic = data[i:i+tl].decode(); i += tl
    return topic, data[i:i+rl-tl-2], retain


def main():
    # 1. tiny CONNECT 带 LWT 标志（0x02 | 0x04 | 0x20 = 0x26）
    ls = socket.socket(); ls.bind(("127.0.0.1", 0)); ls.listen(1)
    port = ls.getsockname()[1]
    captured = []; stop = threading.Event()
    t = threading.Thread(target=fake_broker, args=(ls, captured, stop), daemon=True); t.start()
    c = mp.MqttTinyClient(client_id="test", will_topic="wr800/status/status", will_payload="offline")
    c.connect("127.0.0.1", port)
    time.sleep(0.2)
    connect_pkt = captured[0] if captured else b""
    check("CONNECT packet type", connect_pkt[:1] == b"\x10", connect_pkt[:4].hex())
    # variable header: 00 04 MQTT 04 flags ...
    flags = connect_pkt[9] if len(connect_pkt) > 9 else -1
    check("LWT flags set", flags == 0x26, hex(flags))
    check("will topic present", b"wr800/status/status" in connect_pkt)

    # 2. publish retain 位
    c.publish("wr800/status", {"x": 1})
    c.publish("homeassistant/sensor/wr800_x/config", {"a": 1}, retain=True)
    time.sleep(0.2)
    pubs = [parse_publish(d) for d in captured[1:]]
    pubs = [p for p in pubs if p]
    check("two publishes captured", len(pubs) >= 2, len(pubs))
    status_pubs = [p for p in pubs if p[0] == "wr800/status"]
    disc_pubs = [p for p in pubs if p[0].startswith("homeassistant/sensor/")]
    check("status not retained", status_pubs and status_pubs[-1][2] is False, status_pubs)
    check("discovery retained", disc_pubs and disc_pubs[-1][2] is True, disc_pubs)

    # 3. Discovery 实体表（不重试 lte_rsrp）
    check("11 status entities", len(mp.STATUS_ENTITIES) == 11, len(mp.STATUS_ENTITIES))
    keys = [e[0] for e in mp.STATUS_ENTITIES]
    check("no lte_rsrp (not in bridge whitelist)", "lte_rsrp" not in keys)
    check("battery device_class", any(e[0]=="battery_vol_percent" and e[2]=="battery" for e in mp.STATUS_ENTITIES))

    # 4. Discovery payload 结构（用假 client 捕获）
    class CapClient:
        def __init__(self): self.sent=[]
        def publish(self,t,o,retain=False): self.sent.append((t,o,retain))
    cc = CapClient()
    mp.publish_discovery(cc, "wr800/status", "wr800/status/availability", "homeassistant", "wr800", "WR800")
    check("discovery topics", len(cc.sent) == 11 and all(t.startswith("homeassistant/sensor/wr800_") for t,_,_ in cc.sent))
    cfg = cc.sent[0][1]
    check("discovery has uniq/state/avail/dev",
          all(k in cfg for k in ("uniq_id","stat_t","val_tpl","avty_t","pl_avail","pl_not_avail","dev")))
    check("discovery retain all", all(r for _,_,r in cc.sent))
    # device_id 隔离：两台设备的 uniq_id / config topic 不冲突
    cc2 = CapClient()
    mp.publish_discovery(cc2, "wr800-b/status", "wr800-b/status/availability", "homeassistant", "wr800-b", "WR800-B")
    ids1 = {obj["uniq_id"] for _,obj,_ in cc.sent}
    ids2 = {obj["uniq_id"] for _,obj,_ in cc2.sent}
    check("multi-device uniq_id isolated", ids1.isdisjoint(ids2))
    topics1 = {t for t,_,_ in cc.sent}; topics2 = {t for t,_,_ in cc2.sent}
    check("multi-device config topics isolated", topics1.isdisjoint(topics2))
    check("device_id in identifiers", all(obj["dev"]["identifiers"]==["wr800"] for _,obj,_ in cc.sent))

    # broker 用户名/密码进入 CONNECT 报文
    c3 = mp.MqttTinyClient(client_id="t", will_topic=None, user="myuser", password="mypass")
    cap3=[]; ls2=socket.socket(); ls2.bind(("127.0.0.1",0)); ls2.listen(1); p2=ls2.getsockname()[1]
    def acc2():
        try:
            cn,_=ls2.accept();cn.settimeout(2);time.sleep(0.1);cap3.append(cn.recv(8192));cn.sendall(b"\x20\x02\x00\x00");cn.close()
        except Exception: pass
    threading.Thread(target=acc2,daemon=True).start()
    c3.connect("127.0.0.1",p2); time.sleep(0.3)
    cp = cap3[0] if cap3 else b""
    check("broker user/pass in CONNECT", b"myuser" in cp and b"mypass" in cp and (cp[9]&0xC0)==0xC0, cp[:14].hex())
    check("val_tpl double braces", all(t[1]["val_tpl"].startswith("{{ value_json.") and t[1]["val_tpl"].endswith("}}") for t in cc.sent), cc.sent[0][1]["val_tpl"])

    c.disconnect(); stop.set(); ls.close()
    print("\n结果: {} passed, {} failed".format(PASS, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
