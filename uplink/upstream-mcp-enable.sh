#!/bin/sh
# 可信上行管理入口 —— 启用（默认不启用；由用户/global.sh 显式调用才生效）
#
# 作用：在原 br0 管理入口之外，按需开启第二个 MicroMCP 实例，绑定 Wi-Fi STA
#       接口 wlan0-vxd，使家庭局域网可通过上游 DNS/主机名访问动态 IP。
#
# 安全（不可妥协）：
#   - SO_BINDTODEVICE=wlan0-vxd：内核层只在该接口收包，蜂窝 wan1/clat4 与公网
#     不可达；绝不绑 0.0.0.0 无 iface、绝不绑蜂窝接口。
#   - 独立 token（UPSTREAM_TOKEN_FILE），不与 br0 入口共享；token 不在此脚本。
#   - 默认只读：不加 --allow-write。
#   - 不改 iptables、不碰原厂防火墙、不碰热点/基带/SIM。
#   - 幂等：已在跑则不重复启动；接口无 IP 则拒绝启动。
#
# 机器专属配置（环境变量，不入库）：
#   UPSTREAM_TOKEN_FILE  可信入口 token 路径（必填，600）
#   WR800_PASSWORD       设备 goahead 密码（env 注入，不写脚本）
#   MCP_BIN              micromcp 路径（默认 /mnt/userdata/micromcp）
#   UPSTREAM_IFACE       上行接口（默认 wlan0-vxd）
#   UPSTREAM_PORT        入口端口（默认 8083，避开 br0 的 8082）

set -u
MCP_BIN="${MCP_BIN:-/mnt/userdata/micromcp}"
IFACE="${UPSTREAM_IFACE:-wlan0-vxd}"
PORT="${UPSTREAM_PORT:-8083}"
TOKF="${UPSTREAM_TOKEN_FILE:-}"
PIDF="/tmp/micromcp-upstream.pid"

die(){ echo "upstream-mcp: $*" >&2; exit 1; }
[ -n "$TOKF" ] || die "UPSTREAM_TOKEN_FILE not set"
[ -f "$TOKF" ] || die "token file not found: $TOKF"
[ -x "$MCP_BIN" ] || die "micromcp not executable: $MCP_BIN"

# 蜂窝接口绝不作为上行管理入口
case "$IFACE" in
  wan1|clat4|wwan0|eth0) die "refuse to bind cellular/WAN iface: $IFACE" ;;
esac

# 幂等：已在运行则退出
if [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF" 2>/dev/null)" 2>/dev/null; then
  echo "upstream-mcp: already running pid=$(cat "$PIDF")"; exit 0
fi

# 接口必须存在且已拿到 IP（ DHCP 租约有效）才启动；有界，无轮询
ip link show "$IFACE" >/dev/null 2>&1 || die "iface down: $IFACE"
IP=$(ip -4 addr show dev "$IFACE" 2>/dev/null | awk '/inet /{sub(/\/.*/,"",$2);print $2;exit}')
# 严格校验 IPv4 点分十进制，避免异常输出导致误启动
case "$IP" in
  *.*.*.*) ;;
  *) die "iface has no valid IPv4 (no DHCP lease): $IFACE (got: ${IP:-none})" ;;
esac
for o in $(echo "$IP" | tr '.' ' '); do
  [ "$o" -ge 0 ] 2>/dev/null && [ "$o" -le 255 ] 2>/dev/null || die "invalid IPv4: $IP"
done

# 启动第二实例：bind 0.0.0.0 在内核层被 SO_BINDTODEVICE 限定到 $IFACE
nohup "$MCP_BIN" --http --bind 0.0.0.0 --port "$PORT" \
  --iface "$IFACE" --token-file "$TOKF" \
  </dev/null >/dev/null 2>&1 &
pid=$!
echo "$pid" > "$PIDF"
sleep 1
kill -0 "$pid" 2>/dev/null || { rm -f "$PIDF"; die "instance exited immediately (iface bind failed?)"; }
echo "upstream-mcp: started pid=$pid iface=$IFACE ip=$IP port=$PORT (readonly)"
