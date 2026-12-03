"""只读探测：展示设备信息/SIM/网络/短信，不执行任何写操作。

用法：
    export WR800_PASSWORD=admin      # 或从 --password 传（会进 shell 历史，建议环境变量）
    python3 wr800/probe.py
"""

import argparse
import json
import sys

from client import WR800Client, decode_sms_content


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="192.168.100.1")
    ap.add_argument("--password", default=None)
    args = ap.parse_args()

    c = WR800Client(host=args.host, password=args.password)

    print("== 登录 ==")
    try:
        ok, code = c.login()
        print("login: ok={} code={}".format(ok, code))
    except Exception as e:
        print("login failed:", e)
        sys.exit(1)

    print("\n== 只读状态 ==")
    try:
        st = c.status()
        for k in ("cr_version", "wa_version", "hw_version", "modem_main_state",
                  "pin_status", "network_type", "network_provider", "signalbar",
                  "cell_id", "ppp_status", "wan_ipaddr", "simcard_roam",
                  "battery_vol_percent", "wan_apn", "apn_mode"):
            print("  {:20} {}".format(k, st.get(k, "")))
    except Exception as e:
        print("status failed:", e)

    print("\n== 设备/SIM 标识 ==")
    try:
        di = c.device_info()
        for k, v in di.items():
            if "iccid" in k or "imsi" in k:
                s = str(v)
                # 只显示前缀，避免完整标识落到日志
                print("  {:16} len={} prefix={}".format(k, len(s), s[:6]))
            else:
                print("  {:16} {}".format(k, v))
    except Exception as e:
        print("device_info failed:", e)

    print("\n== SIM 槽位 ==")
    try:
        print("  ", json.dumps(c.sim_slot(), ensure_ascii=False))
    except Exception as e:
        print("sim_slot failed:", e)

    print("\n== 短信容量 ==")
    try:
        print("  ", json.dumps(c.sms_capacity(), ensure_ascii=False))
    except Exception as e:
        print("sms_capacity failed:", e)

    print("\n== 短信列表（只读，展示前 5 条）==")
    for mem in (0, 1):
        try:
            r = c.sms_list(mem_store=mem, per_page=5)
            msgs = r.get("messages", [])
            print("  mem_store={} count={}".format(mem, len(msgs)))
            for m in msgs[:5]:
                txt = decode_sms_content(m.get("content", ""))
                print("    [{}] {}: {}".format(m.get("id"), m.get("number"), txt[:60]))
        except Exception as e:
            print("  mem_store={} failed: {}".format(mem, e))

    print("\n完成；未执行任何写操作。")


if __name__ == "__main__":
    main()
