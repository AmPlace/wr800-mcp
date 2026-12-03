#!/usr/bin/env python3
"""WR800 离线 mock 设备：只监听 127.0.0.1，复现 proc_get/proc_post 契约。
不接触真实设备。用于 client.py 的只读流程与适配层开发的回归测试。

用法：
    python3 wr800/mock_server.py --port 18080
    WR800_PASSWORD=admin python3 -c "
      import sys; sys.path.insert(0,'wr800')
      from client import WR800Client
      c=WR800Client(host='127.0.0.1:18080', password='admin')
      print(c.login(), c.status(), c.sms_list())"
"""

import argparse
import base64
import json
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATUS = {
    "loginfo": "ok",
    "cr_version": "MZ32SA_CN_XX_TH_P42U14_W_03_20230926",
    "wa_version": "7520V3SCSDKV2.01.01.02P42U14",
    "hw_version": "ej6A",
    "modem_main_state": "modem_connect",
    "pin_status": "0",
    "network_type": "LTE",
    "sub_network_type": "FDD-LTE",
    "network_provider": "CHINA MOBILE",
    "signalbar": "4",
    "lte_rsrp": "-95",
    "lte_rsrq": "-11",
    "lte_snr": "12",
    "rssi": "-70",
    "cell_id": "01234567",
    "ppp_status": "ppp_connect",
    "wan_ipaddr": "10.123.45.67",
    "simcard_roam": "0",
    "sim_imsi": "460110000000000",
    "battery_charging": "1",
    "battery_vol_percent": "87",
    "wifi_cur_state": "1",
    "wifi_band": "2.4G",
    "wan_apn": "cmnet",
    "apn_mode": "auto",
}

DEVICE_INFO = {
    "ziccid": "89860000000000000000",
    "imei": "000000000000000",
    "imsi": "460000000000000",
    "cr_version": STATUS["cr_version"],
    "hw_version": STATUS["hw_version"],
}

SMS_CAPACITY = {
    "sms_nv_total": "500",
    "sms_sim_total": "250",
    "sms_nv_rev_total": "3",
    "sms_sim_rev_total": "0",
    "sms_nv_send_total": "1",
    "sms_sim_send_total": "0",
    "sms_nv_draftbox_total": "0",
    "sms_sim_draftbox_total": "0",
}

# content 为每 4 位 hex = 一个 UTF-16 码元
def _enc(text):
    return "".join(format(ord(c), "04X") for c in text)

MESSAGES = [
    {"id": "3", "number": "10086", "date": "26,12,03,13,45,00,+8",
     "content": _enc("余额充足"), "tag": "1", "mem_store": "1"},
    {"id": "2", "number": "10010", "date": "26,12,02,09,12,30,+8",
     "content": _enc("流量提醒"), "tag": "1", "mem_store": "1"},
    {"id": "1", "number": "10000", "date": "26,12,01,20,01,11,+8",
     "content": _enc("欢迎使用"), "tag": "1", "mem_store": "1"},
]

WRITE_LOG = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # 静默；写操作统一记到 WRITE_LOG

    def _send(self, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/reqproc/proc_get":
            self._send({"error": "not found"})
            return
        q = urllib.parse.parse_qs(parsed.query)
        cmd = q.get("cmd", [""])[0]
        if "multi_data" in q:
            out = {}
            for k in filter(None, cmd.split(",")):
                out[k] = STATUS.get(k, DEVICE_INFO.get(k, ""))
            self._send(out)
            return
        if cmd == "sms_capacity_info":
            self._send(SMS_CAPACITY)
            return
        if cmd == "sms_data_total":
            mem = q.get("mem_store", ["1"])[0]
            msgs = MESSAGES if mem == "1" else []
            page = int(q.get("page", ["0"])[0])
            per = int(q.get("data_per_page", ["20"])[0])
            self._send({"messages": msgs[page * per:(page + 1) * per],
                        "total": len(msgs)})
            return
        if cmd == "loginfo":
            self._send({"loginfo": "ok"})
            return
        if cmd == "sms_parameter_info":
            self._send({"sms_parameter_info": "mock"})
            return
        self._send({cmd: ""})

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/reqproc/proc_post":
            self._send({"error": "not found"})
            return
        n = int(self.headers.get("Content-Length", "0"))
        data = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
        data = {k: v[0] for k, v in data.items()}
        gid = data.get("goformId", "")
        WRITE_LOG.append({"goformId": gid, "data": data})
        if gid == "LOGIN":
            try:
                pwd = base64.b64decode(data.get("password", "")).decode("utf-8")
            except Exception:
                pwd = ""
            self._send({"result": "0" if pwd == "admin" else "3"})
            return
        # 写操作一律只记日志、不产生状态变化；便于验证"默认只读"
        self._send({"result": "success"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18080)
    args = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("WR800 mock on http://127.0.0.1:{}/reqproc/ (Ctrl-C stop)".format(args.port))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nwrite log entries:", len(WRITE_LOG))
        srv.server_close()


if __name__ == "__main__":
    main()
