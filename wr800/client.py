"""
WR800 (MZ32SA / ZX297520V3) 原厂 Web API 只读适配器。

设计约束：
- 零依赖，只用 Python 标准库。
- 默认只读。所有写操作（切卡/发短信/改 APN/重启）单独方法，且需显式 allow_write=True。
- 管理员密码从参数或环境变量 WR800_PASSWORD 读取，绝不硬编码、不写日志。
- 不记录 Cookie / 认证头。

接口来源：本机精确固件 pull/etc_ro/web/js/com.js + pull/bin/goahead + 实测。
"""

import base64
import json
import os
import urllib.parse
import urllib.request


DEFAULT_HOST = "192.168.100.1"

# 只读字段分组（来自 com.js 状态批量查询与实测）
STATUS_FIELDS = [
    "loginfo", "cr_version", "wa_version", "hw_version",
    "modem_main_state", "pin_status", "pinnumber", "puknumber",
    "network_type", "sub_network_type", "network_provider", "signalbar",
    "lte_rsrp", "lte_rsrq", "lte_snr", "rssi", "rscp", "cell_id",
    "ppp_status", "wan_ipaddr", "simcard_roam",
    "battery_charging", "battery_vol_percent",
    "wifi_cur_state", "wifi_band", "MAX_Station_num",
    "blc_wan_mode", "ethwan_mode", "ethwan_priority",
    "wan_apn", "apn_mode", "net_select_mode",
]

DEVICE_INFO_FIELDS = [
    "ziccid", "imei", "imsi", "sim_imsi", "iccid", "sim_iccid",
    "cr_version", "hw_version", "msisdn",
]

SMS_CAPACITY_FIELDS = "sms_capacity_info"


class WR800Error(Exception):
    pass


class WR800Client:
    def __init__(self, host=DEFAULT_HOST, password=None, timeout=8):
        self.base = "http://{}".format(host)
        self.timeout = timeout
        # 密码只存内存，不落盘、不打印
        self._password = password if password is not None else os.environ.get("WR800_PASSWORD")
        self._logged_in = False

    # ---------- 底层 ----------

    def _get(self, params):
        url = self.base + "/reqproc/proc_get?" + urllib.parse.urlencode(params)
        try:
            with urllib.request.urlopen(url, timeout=self.timeout) as r:
                body = r.read().decode("utf-8", "replace")
        except Exception as e:
            raise WR800Error("GET failed: {}".format(type(e).__name__))
        try:
            return json.loads(body)
        except ValueError:
            raise WR800Error("GET returned non-JSON: {}".format(body[:80]))

    def _post(self, data):
        payload = urllib.parse.urlencode(data).encode("ascii")
        req = urllib.request.Request(
            self.base + "/reqproc/proc_post",
            data=payload,
            headers={
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "X-Requested-With": "XMLHttpRequest",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = r.read().decode("utf-8", "replace")
        except Exception as e:
            raise WR800Error("POST failed: {}".format(type(e).__name__))
        try:
            return json.loads(body)
        except ValueError:
            raise WR800Error("POST returned non-JSON: {}".format(body[:80]))

    # ---------- 认证 ----------

    def login(self, password=None):
        pwd = password if password is not None else self._password
        if not pwd:
            raise WR800Error(
                "no password: pass password= or set env WR800_PASSWORD"
            )
        # 前端 PASSWORD_ENCODE=true 时用 Base64
        enc = base64.b64encode(pwd.encode("utf-8")).decode("ascii")
        res = self._post({"goformId": "LOGIN", "password": enc})
        code = res.get("result")
        # 0=成功, 4=已登录；其余为失败
        self._logged_in = code in ("0", 4, "4")
        return self._logged_in, code

    def is_logged_in(self):
        # 实测 loginfo 不绑 Cookie，是全局状态
        return self._get({"cmd": "loginfo"}).get("loginfo") == "ok"

    # ---------- 只读查询 ----------

    def status(self, fields=None):
        return self._get({
            "multi_data": 1,
            "cmd": ",".join(fields if fields is not None else STATUS_FIELDS),
        })

    def device_info(self):
        return self._get({"multi_data": 1, "cmd": ",".join(DEVICE_INFO_FIELDS)})

    def sms_capacity(self):
        return self._get({"cmd": SMS_CAPACITY_FIELDS})

    def sms_unread(self):
        """未读计数（只读）。cmd=sms_unread_num → sms_dev_unread_num / sms_sim_unread_num。

        注意：mock 与无 SIM 设备上该 cmd 可能返回空串，调用方需容错。
        """
        return self._get({"cmd": "sms_unread_num"})

    def sms_list(self, page=0, per_page=20, mem_store=1, tags=10, order="order by id desc"):
        """mem_store: 0=NV, 1=SIM。返回 messages[]。"""
        return self._get({
            "cmd": "sms_data_total",
            "page": page,
            "data_per_page": per_page,
            "mem_store": mem_store,
            "tags": tags,
            "order_by": order,
        })

    def sms_parameters(self):
        return self._get({"cmd": "sms_parameter_info"})

    def sim_slot(self):
        return self._get({"multi_data": 1, "cmd": "simcard_type,esimSlot,sim_slot"})

    def network_scan(self, allow_write=False):
        """触发扫网是写操作（会改 modem 状态），默认拒绝。"""
        if not allow_write:
            raise WR800Error("network_scan is a write op; pass allow_write=True")
        return self._post({"goformId": "SCAN_NETWORK"})

    def scan_result(self):
        return self._get({"cmd": "m_netselect_status,m_netselect_contents"})

    # ---------- 写操作（显式开启）----------

    def _require_write(self, allow_write):
        if not allow_write:
            raise WR800Error("write op disabled; pass allow_write=True")

    def switch_slot(self, esim_selected, password=None, allow_write=False):
        """esimSelected: 0=ESIM1, 1=ESIM2, 2=SIM(物理)。切卡密码=IMEI后6位+999。"""
        self._require_write(allow_write)
        data = {"goformId": "ESIM_SLOT_SELECT", "esimSelected": esim_selected}
        if password is not None:
            data["password"] = password
        return self._post(data)

    def set_apn_auto(self, allow_write=False):
        self._require_write(allow_write)
        return self._post({"goformId": "APN_PROC_EX", "apn_mode": "auto"})

    def set_bearer_auto(self, allow_write=False):
        """恢复自动选网：BearerPreference=NETWORK_auto。"""
        self._require_write(allow_write)
        return self._post({
            "goformId": "SET_BEARER_PREFERENCE",
            "BearerPreference": "NETWORK_auto",
        })

    def send_sms(self, number, message, encode_type="UNICODE", allow_write=False):
        """发送短信。message 需按前端规则编码（UTF-16 每码元 4 位 hex）。"""
        self._require_write(allow_write)
        return self._post({
            "goformId": "SEND_SMS",
            "notCallback": "true",
            "Number": number,
            "MessageBody": message,
            "encode_type": encode_type,
            "ID": -1,
        })

    def reboot(self, allow_write=False):
        self._require_write(allow_write)
        return self._post({"goformId": "REBOOT_DEVICE"})


def decode_sms_content(hexstr):
    """短信 content: 每 4 位 hex 表示一个 UTF-16 码元。"""
    if not hexstr:
        return ""
    try:
        units = [int(hexstr[i:i + 4], 16) for i in range(0, len(hexstr), 4)]
        return "".join(chr(u) for u in units)
    except ValueError:
        return hexstr
