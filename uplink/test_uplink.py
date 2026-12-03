#!/usr/bin/env python3
"""Uplink Manager 离线回归：控制协议 + 模式切换 + 配置持久化 + 凭据脱敏。

运行：python3 uplink/test_uplink.py
"""
import json, os, socket, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = "/tmp/uplink-manager"
CTL = "/tmp/uplink-ctl"
PORT = 18629
PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond: PASS += 1; print("PASS  ", name)
    else: FAIL += 1; print("FAIL  ", name, detail)


def ctl(cmd, *args):
    r = subprocess.run([CTL, cmd, *args], capture_output=True, text=True, timeout=5)
    out = r.stdout.strip()
    try: return json.loads(out)
    except Exception: return {"_raw": out, "_err": r.stderr.strip()}


def free_port():
    s=socket.socket();s.bind(("127.0.0.1",0));p=s.getsockname()[1];s.close();return p


def main():
    if not os.path.exists(BIN) or not os.path.exists(CTL):
        print("build first: gcc uplink-manager.c / uplink-ctl.c"); sys.exit(2)
    # 清理旧配置，确保从 cellular-only 起步
    for f in ["/mnt/userdata/uplink/mode", "/mnt/userdata/uplink/profiles.conf"]:
        try: os.remove(f)
        except OSError: pass
    m = subprocess.Popen([BIN, "--foreground"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2)
    try:
        # 默认模式
        st = ctl("STATUS")
        check("default cellular-only", st.get("mode") == "cellular-only", st)
        check("status valid json", "sta_connected" in st and "capability" in st, st)
        check("dynamic gw/dns fields", all(k in st for k in ("gw","dns","subnet","conflict")), st)
        check("no gateway when disconnected", st.get("gw") == "" and st.get("conflict") == 0, st)

        caps = ctl("CAPS")
        check("caps 3 modes", caps.get("modes") == ["cellular-only","wifi-only","auto"], caps)
        check("auto-fallback marked unverified", "unverified" in caps.get("auto_fallback",""), caps)

        # 模式切换
        check("set wifi-only", ctl("MODE_SET","wifi-only").get("ok") is True)
        check("get wifi-only", ctl("MODE_GET").get("mode") == "wifi-only")
        check("set auto", ctl("MODE_SET","auto").get("ok") is True)
        check("get auto", ctl("MODE_GET").get("mode") == "auto")

        # profiles 凭据脱敏
        check("profile add", ctl("PROFILE_ADD","TestNet","DUMMY_VALUE").get("ok") is True)
        profs = ctl("PROFILES")
        check("profile listed", len(profs) == 1 and profs[0]["ssid"] == "TestNet", profs)
        check("psk not leaked", "DUMMY_VALUE" not in json.dumps(profs) and profs[0].get("psk_set") == 1, profs)
        check("profile del", ctl("PROFILE_DEL","TestNet").get("ok") is True)
        check("profile empty", len(ctl("PROFILES")) == 0)

        # 恢复
        check("restore", ctl("RESTORE").get("mode") == "cellular-only")
        check("mode after restore", ctl("MODE_GET").get("mode") == "cellular-only")

        # 未知命令
        check("unknown cmd", "error" in ctl("FOOBAR"))
    finally:
        m.terminate(); m.wait()
    print("\n结果: {} passed, {} failed".format(PASS, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
