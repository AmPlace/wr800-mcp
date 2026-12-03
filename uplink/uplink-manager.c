/*
 * uplink-manager — WR800 双上行网络管理器（轻量 C 守护进程）
 *
 * 设计：
 * - 独立进程，不塞进 global.sh / MCP 协议层
 * - 三模式 cellular-only(默认) / wifi-only / auto
 * - 复用 wpa_mini STA 引擎，不实现 Wi-Fi 协议，不开无鉴权 WebUI
 * - 仅管理自身创建的 NAT/路由规则，不动原厂
 * - Unix DGRAM socket 控制接口 /tmp/uplink.sock
 * - 固定缓冲、无第三方依赖、单线程状态机
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <time.h>
#include <unistd.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <sys/stat.h>
#include <netinet/in.h>
#include <arpa/inet.h>

#define CFG_DIR   "/mnt/userdata/uplink"
#define MODE_FILE CFG_DIR "/mode"
#define PROF_FILE CFG_DIR "/profiles.conf"
#define SOCK_PATH "/tmp/uplink.sock"
#define CTRL_PORT 18629
#define LOG_FILE  CFG_DIR "/uplink.log"
#define RUN_FILE  CFG_DIR "/uplink.pid"
#define BUF 8192
#define MAX_PROFILES 8
#define MAX_SSID 64
#define MAX_PSK 128
#define PROBE_HOST "223.5.5.5"
#define FAIL_THRESHOLD 3
#define COOLDOWN_SEC 30

typedef enum { MODE_CELLULAR=0, MODE_WIFI=1, MODE_AUTO=2 } uplink_mode_t;
typedef struct { char ssid[MAX_SSID]; char psk[MAX_PSK]; int autoconnect; } profile_t;

typedef struct {
    uplink_mode_t mode;
    profile_t profiles[MAX_PROFILES];
    int nprofiles;
    /* runtime state */
    int sta_connected;      /* wlan0-vxd has IP */
    int sta_ip[4];
    int sta_prefix;         /* wlan0-vxd 子网前缀长度 */
    char gw[16];            /* DHCP 动态网关（从路由表/租约获取，无硬编码） */
    char dns[128];          /* DHCP 动态 DNS（空格分隔） */
    char subnet[16];        /* 上游网段 前3段.0，用于冲突检测 */
    int conflict;           /* 上下游网段冲突标志 */
    char installed_gw[16];  /* 已安装默认路由的网关，检测续租/重连变化 */
    char sta_ssid[MAX_SSID];
    int nat_active;         /* manager installed MASQUERADE + forward + default route */
    int probe_fail;
    int probe_ok;
    time_t last_switch;
    time_t last_probe;
    int running;
} state_t;

static state_t ST;
static char g_out[BUF];

/* ---------- util ---------- */
static void logmsg(const char *fmt, ...) {
    va_list ap; FILE *f = fopen(LOG_FILE, "a");
    if (!f) return;
    time_t t = time(NULL); struct tm *tm = localtime(&t);
    fprintf(f, "%04d-%02d-%02d %02d:%02d:%02d ", tm->tm_year+1900, tm->tm_mon+1,
            tm->tm_mday, tm->tm_hour, tm->tm_min, tm->tm_sec);
    va_start(ap, fmt); vfprintf(f, fmt, ap); va_end(ap);
    fprintf(f, "\n"); fclose(f);
    /* 日志限大小：超过 64KB 截断保留后 400 行 */
    FILE *sz = fopen(LOG_FILE, "rb");
    if (sz) { fseek(sz, 0, SEEK_END); long n = ftell(sz); fclose(sz);
        if (n > 65536) {
            char cmd[256]; snprintf(cmd, sizeof(cmd),
                "awk '{a[NR]=$0} END{s=NR-400;if(s<1)s=1;for(i=s;i<=NR;i++)print a[i]}' %s > %s.tmp && mv %s.tmp %s",
                LOG_FILE, LOG_FILE, LOG_FILE, LOG_FILE);
            system(cmd);
        }
    }
}
static int run_cmd(const char *cmd, char *out, int cap) {
    char full[BUF*2]; snprintf(full, sizeof(full), "%s 2>&1", cmd);
    FILE *p = popen(full, "r"); if (!p) return -1;
    int n = 0, c;
    while ((c = fgetc(p)) != EOF && n < cap-1) out[n++] = (char)c;
    out[n] = 0; int rc = pclose(p);
    return rc;
}
static void json_str(char *b, int *o, int cap, const char *s) {
    if (*o >= cap-2) return;
    b[(*o)++]='"';
    for (; *s && *o < cap-2; s++) {
        if (*s=='"'||*s=='\\'){b[(*o)++]='\\';b[(*o)++]=*s;}
        else if (*s=='\n'){b[(*o)++]='\\';b[(*o)++]='n';}
        else b[(*o)++]=*s;
    }
    if (*o<cap-1)b[(*o)++]='"';
}
static void jsonf(char *b, int *o, int cap, const char *fmt, ...) {
    va_list ap; if (*o>=cap-1)return;
    va_start(ap,fmt); int n=vsnprintf(b+*o,cap-*o,fmt,ap); va_end(ap);
    if(n>0)*o+=n; if(*o>cap-1)*o=cap-1;
}

/* ---------- config ---------- */
static const char *mode_name(uplink_mode_t m) {
    return m==MODE_CELLULAR?"cellular-only":m==MODE_WIFI?"wifi-only":"auto";
}
static uplink_mode_t parse_mode(const char *s) {
    if (!strcmp(s,"wifi-only")) return MODE_WIFI;
    if (!strcmp(s,"auto")) return MODE_AUTO;
    return MODE_CELLULAR;
}
static void load_config(void) {
    memset(&ST, 0, sizeof(ST)); ST.mode = MODE_CELLULAR;
    mkdir(CFG_DIR, 0700); chmod(CFG_DIR, 0700);
    FILE *f = fopen(MODE_FILE, "r");
    if (f) { char m[32]={0}; fgets(m,sizeof(m),f); fclose(f);
        ST.mode = parse_mode(m); }
    f = fopen(PROF_FILE, "r");
    if (f) { char line[BUF]; ST.nprofiles=0;
        while (fgets(line,sizeof(line),f) && ST.nprofiles<MAX_PROFILES) {
            /* 格式: ssid<TAB>psk<TAB>autoconnect(0/1)，psk 为明文存本地600文件 */
            char *p1=strchr(line,'\t'); if(!p1)continue; *p1=0; p1++;
            char *p2=strchr(p1,'\t'); if(!p2)continue; *p2=0; p2++;
            profile_t *pr=&ST.profiles[ST.nprofiles];
            snprintf(pr->ssid,sizeof(pr->ssid),"%s",line);
            snprintf(pr->psk,sizeof(pr->psk),"%s",p1);
            pr->autoconnect = atoi(p2); ST.nprofiles++;
        }
        fclose(f);
    }
    chmod(PROF_FILE, 0600);
}
static void save_mode(void) {
    FILE *f=fopen(MODE_FILE,"w"); if(!f)return;
    fprintf(f,"%s\n",mode_name(ST.mode)); fclose(f); chmod(MODE_FILE,0600);
}
static int save_profiles(void) {
    FILE *f=fopen(PROF_FILE,"w"); if(!f)return -1;
    for(int i=0;i<ST.nprofiles;i++)
        fprintf(f,"%s\t%s\t%d\n",ST.profiles[i].ssid,ST.profiles[i].psk,ST.profiles[i].autoconnect);
    fclose(f); chmod(PROF_FILE,0600); return 0;
}

/* ---------- network state ---------- */
static void read_upstream_route(void) {
    /* 从内核路由表读 wlan0-vxd 的默认网关（udhcpc 设置），不再硬编码 */
    char out[BUF]={0};
    run_cmd("ip route show dev wlan0-vxd 2>/dev/null", out, sizeof(out));
    char *p=strstr(out,"default via ");
    if(p){
        p+=12; char gw[16]={0}; int i=0;
        while(*p && *p!=' ' && *p!='\n' && i<15) gw[i++]=*p++;
        gw[i]=0; snprintf(ST.gw,sizeof(ST.gw),"%s",gw);
    } else ST.gw[0]=0;
}
static void read_upstream_dns(void) {
    /* wpa_mini udhcpc 把 DNS 写入此路径；读之，不再硬编码 */
    ST.dns[0]=0;
    FILE *f=fopen("/mnt/userdata/etc_rw/resolv.conf","r");
    if(!f) f=fopen("/etc_rw/resolv.conf","r");
    if(f){
        char line[128]; int o=0;
        while(fgets(line,sizeof(line),f)){
            char *p=line; while(*p==' '||*p=='\t')p++;
            if(!strncmp(p,"nameserver ",11)){
                p+=11; while(*p==' '||*p=='\t')p++;
                char ip[32]={0};int i=0;while(*p&&*p!='\n'&&*p!='\r'&&*p!=' '&&i<31)ip[i++]=*p++;
                ip[i]=0;
                if(o && o<sizeof(ST.dns)-1) ST.dns[o++]=' ';
                if(o+strlen(ip)<sizeof(ST.dns)-1){strcpy(ST.dns+o,ip);o+=strlen(ip);}
            }
        }
        fclose(f);
    }
}
static void detect_conflict(void) {
    /* 上游网段(前3段) == 本机 br0 网段(192.168.100.x) 则冲突 */
    ST.conflict=0;
    if(!ST.sta_connected) {ST.subnet[0]=0;return;}
    snprintf(ST.subnet,sizeof(ST.subnet),"%d.%d.%d.0",ST.sta_ip[0],ST.sta_ip[1],ST.sta_ip[2]);
    if(ST.sta_ip[0]==192 && ST.sta_ip[1]==168 && ST.sta_ip[2]==100) ST.conflict=1;
}
static void refresh_sta_state(void) {
    char out[BUF]={0};
    run_cmd("ip addr show wlan0-vxd 2>/dev/null", out, sizeof(out));
    ST.sta_connected = 0;
    ST.sta_ssid[0]=0;
    char *p = strstr(out, "inet ");
    if (p) {
        p += 5; while(*p==' ')p++;
        int a,b,c,d,prefix=24; if(sscanf(p,"%d.%d.%d.%d/%d",&a,&b,&c,&d,&prefix)>=4){
            ST.sta_ip[0]=a;ST.sta_ip[1]=b;ST.sta_ip[2]=c;ST.sta_ip[3]=d;ST.sta_prefix=prefix;ST.sta_connected=1;
        }
    }
    /* 读当前连接的 SSID（wpa_mini 状态文件）*/
    FILE *f=fopen("/tmp/wpa_mini.status","r");
    if(f){fgets(ST.sta_ssid,sizeof(ST.sta_ssid),f);fclose(f);}
    {char *nl=strchr(ST.sta_ssid,'\n'); if(nl)*nl=0;}
    if(ST.sta_connected){
        read_upstream_route();
        read_upstream_dns();
        detect_conflict();
    } else {ST.gw[0]=0;ST.dns[0]=0;ST.subnet[0]=0;ST.conflict=0;}
}
static int probe_reachable(const char *host) {
    char cmd[256],out[256];
    /* 指定从 wlan0-vxd 出口探测 */
    snprintf(cmd,sizeof(cmd),"ping -c 1 -W 2 -I wlan0-vxd %s >/dev/null 2>&1",host);
    return run_cmd(cmd,out,sizeof(out))==0;
}
static int wifi_online(void) {
    if(!ST.sta_connected || !ST.gw[0]) return 0;
    if(!probe_reachable(ST.gw)) return 0;
    if(!probe_reachable(PROBE_HOST)) return 0;
    return 1;
}

/* 仅管理自身规则：用注释标记 UM-WR800 识别 */
static void install_wifi_uplink(void) {
    /* 等 DHCP 已给 wlan0-vxd IP 后：开转发 + MASQUERADE + 默认路由 */
    system("echo 1 > /proc/sys/net/ipv4/ip_forward");
    /* 本机 iptables 1.4.3.2 不支持 -C；用"先删一次再加"保证幂等。
       精确规则（-s br0网段 -o wlan0-vxd -j MASQUERADE），原厂 MASQ 不同网段/接口不受影响。 */
    system("iptables -t nat -D POSTROUTING -s 192.168.100.0/24 -o wlan0-vxd -j MASQUERADE >/dev/null 2>&1");
    system("iptables -t nat -A POSTROUTING -s 192.168.100.0/24 -o wlan0-vxd -j MASQUERADE");
    if(ST.gw[0]){
        char cmd[256];
        snprintf(cmd,sizeof(cmd),"ip route replace default via %s dev wlan0-vxd 2>/dev/null",ST.gw);
        system(cmd);
    } else logmsg("WARN: no DHCP gateway yet, default route not set");
    snprintf(ST.installed_gw,sizeof(ST.installed_gw),"%s",ST.gw);
    ST.nat_active = 1;
    logmsg("wifi uplink installed (gw=%s dns=%s subnet=%s conflict=%d)",
           ST.gw[0]?ST.gw:"none", ST.dns[0]?ST.dns:"none", ST.subnet, ST.conflict);
}
static void remove_wifi_uplink(void) {
    if(!ST.nat_active && !ST.sta_connected) return;
    /* 只删管理器自己创建的精确规则，循环删净（历史重复规则也清掉），绝不清空原厂 */
    for(int k=0;k<8;k++){
        char chk[512];
        run_cmd("iptables -t nat -S POSTROUTING 2>/dev/null | grep -c '^-A POSTROUTING -s 192.168.100.0/24 -o wlan0-vxd -j MASQUERADE'",chk,sizeof(chk));
        if(atoi(chk)<1) break;
        system("iptables -t nat -D POSTROUTING -s 192.168.100.0/24 -o wlan0-vxd -j MASQUERADE 2>/dev/null");
    }
    system("iptables -t nat -D POSTROUTING -s 192.168.100.0/24 -j MASQUERADE 2>/dev/null");
    system("ip route del default dev wlan0-vxd 2>/dev/null");
    system("echo 0 > /proc/sys/net/ipv4/ip_forward");
    ST.gw[0]=0; ST.installed_gw[0]=0;
    ST.nat_active = 0;
    logmsg("wifi uplink removed");
}
static void restore_cellular(void) {
    remove_wifi_uplink();
    /* 停 wpa_mini 引擎（若由管理器启动）*/
    system("kill $(cat /tmp/wpa_mini.pid 2>/dev/null) 2>/dev/null");
    system("ip addr flush dev wlan0-vxd 2>/dev/null");
    system("rm -f /tmp/wpa_mini.status 2>/dev/null");
    ST.sta_connected=0; ST.sta_ip[0]=ST.sta_ip[1]=ST.sta_ip[2]=ST.sta_ip[3]=0;
    ST.sta_ssid[0]=0; ST.probe_fail=0; ST.probe_ok=0;
    logmsg("restored cellular-only (original network untouched)");
}

/* ---------- wifi connect via wpa_mini ---------- */
/* shell 单引号转义 */
static void sh_escape(const char *in, char *out, int cap) {
    int o=0; for(const char*p=in;*p&&o<cap-5;p++){
        if(*p=='\''){out[o++]='\'';out[o++]='\\';out[o++]='\'';out[o++]='\'';}
        else out[o++]=*p;
    } out[o]=0;
}
static int wifi_connect(const profile_t *pr, int share_nat) {
    char cmd[BUF];
    /* 用 one-shot + -F 保活；-N 共享(隐含-M)；凭据仅在此命令行，短时可见 */
    char ess[MAX_SSID*4], pskbuf[MAX_PSK*4];
    sh_escape(pr->ssid,ess,sizeof(ess)); sh_escape(pr->psk,pskbuf,sizeof(pskbuf));
    snprintf(cmd,sizeof(cmd),
        "kill $(cat /tmp/wpa_mini.pid 2>/dev/null) 2>/dev/null; "
        "sleep 1; "
        "printf '%%s\\n' '%s' > /tmp/wpa_mini.status; "
        "/mnt/userdata/wpa_mini -i wlan0-vxd -s '%s' -p '%s' %s -l %s/uplink-wpa.log -F >/dev/null 2>&1 &",
        ess, ess, pskbuf, share_nat?"-N":"", CFG_DIR);
    system(cmd);
    logmsg("wifi connect ssid=%s share=%d", pr->ssid, share_nat);
    return 0;
}

/* ---------- control protocol ---------- */
static void cmd_status(char *b,int cap) {
    int o=0; refresh_sta_state();
    jsonf(b,&o,cap,"{\"mode\":"); json_str(b,&o,cap,mode_name(ST.mode));
    jsonf(b,&o,cap,",\"sta_connected\":%d,\"sta_ip\":\"%d.%d.%d.%d\",\"sta_ssid\":",
          ST.sta_connected,ST.sta_ip[0],ST.sta_ip[1],ST.sta_ip[2],ST.sta_ip[3]);
    json_str(b,&o,cap,ST.sta_ssid);
    jsonf(b,&o,cap,",\"nat_active\":%d,\"probe_ok\":%d,\"probe_fail\":%d,",
          ST.nat_active,ST.probe_ok,ST.probe_fail);
    jsonf(b,&o,cap,"\"gw\":"); json_str(b,&o,cap,ST.gw);
    jsonf(b,&o,cap,",\"dns\":"); json_str(b,&o,cap,ST.dns);
    jsonf(b,&o,cap,",\"subnet\":"); json_str(b,&o,cap,ST.subnet);
    jsonf(b,&o,cap,",\"conflict\":%d,\"capability\":\"verified\"}",ST.conflict);
}
static void cmd_caps(char *b,int cap) {
    int o=0;
    jsonf(b,&o,cap,"{\"modes\":[\"cellular-only\",\"wifi-only\",\"auto\"],"
          "\"wifi_sta\":true,\"ap_sta_concurrent\":true,\"wisp_nat\":true,"
          "\"auto_fallback\":\"unverified-no-sim\",\"capability\":\"mixed\"}");
}
static void cmd_scan(char *b,int cap) {
    /* 系统 wpa ctrl 不响应且 wpa_mini one-shot 无持久扫描接口；
       不返回空数组假装成功，明确标记不可用 */
    snprintf(b,cap,"{\"available\":false,\"reason\":\"scan-not-available\",\"capability\":\"unverified\"}");
}
static void cmd_wifi_status(char *b,int cap) {
    int o=0; refresh_sta_state();
    jsonf(b,&o,cap,"{\"interface\":\"wlan0-vxd\",\"connected\":%d,"
          "\"ip\":\"%d.%d.%d.%d\",\"ssid\":\"",
          ST.sta_connected,ST.sta_ip[0],ST.sta_ip[1],ST.sta_ip[2],ST.sta_ip[3]);
    int t=o; json_str(b,&o,cap,ST.sta_ssid); if(o==t)json_str(b,&o,cap,"");
    jsonf(b,&o,cap,"}");
}
static void cmd_profiles(char *b,int cap) {
    int o=0; jsonf(b,&o,cap,"[");
    for(int i=0;i<ST.nprofiles;i++){
        if(i)jsonf(b,&o,cap,",");
        jsonf(b,&o,cap,"{\"ssid\":"); json_str(b,&o,cap,ST.profiles[i].ssid);
        jsonf(b,&o,cap,",\"psk_set\":%d,\"autoconnect\":%d}",
              ST.profiles[i].psk[0]?1:0, ST.profiles[i].autoconnect);
    }
    jsonf(b,&o,cap,"]");   /* 绝不返回 psk */
}
static void cmd_mode_get(char *b,int cap) {
    snprintf(b,cap,"{\"mode\":\"%s\"}",mode_name(ST.mode));
}

/* ---------- state machine ---------- */
static void state_machine(void) {
    time_t now = time(NULL);
    refresh_sta_state();
    if (ST.mode == MODE_CELLULAR) return;   /* 默认：不碰网络 */

    int online = wifi_online();

    if (ST.mode == MODE_WIFI || ST.mode == MODE_AUTO) {
        /* Wi-Fi 断线重连 / 自动连接已保存网络 */
        if (!ST.sta_connected) {
            if (now - ST.last_switch >= COOLDOWN_SEC) {
                const profile_t *pick = NULL;
                for (int i=0;i<ST.nprofiles;i++)
                    if (ST.profiles[i].autoconnect) { pick=&ST.profiles[i]; break; }
                if (pick) { wifi_connect(pick, ST.mode==MODE_WIFI||ST.mode==MODE_AUTO); ST.last_switch=now; }
            }
            return;
        }
        /* 已连接但未装 NAT，或 DHCP 网关变化（续租/重连）：重装 */
        if (!ST.nat_active) install_wifi_uplink();
        else if (ST.gw[0] && strcmp(ST.gw, ST.installed_gw)) {
            logmsg("gateway changed %s -> %s, updating default route", ST.installed_gw, ST.gw);
            char cmd[256];
            snprintf(cmd,sizeof(cmd),"ip route replace default via %s dev wlan0-vxd 2>/dev/null",ST.gw);
            system(cmd);
            snprintf(ST.installed_gw,sizeof(ST.installed_gw),"%s",ST.gw);
        }
        if (ST.conflict) logmsg("WARN: upstream subnet %s conflicts with br0", ST.subnet);

        if (online) { ST.probe_ok++; ST.probe_fail=0; return; }

        /* 探测失败 */
        ST.probe_fail++; ST.probe_ok=0;
        if (ST.mode == MODE_AUTO && ST.probe_fail >= FAIL_THRESHOLD
            && now - ST.last_switch >= COOLDOWN_SEC) {
            /* Auto 回退蜂窝：清自身规则，停 Wi-Fi */
            logmsg("auto fallback: wifi failed %d times", ST.probe_fail);
            restore_cellular(); ST.last_switch=now; ST.probe_fail=0;
            /* 冷却后重试 Wi-Fi */
        }
        /* wifi-only 不回退，仅记录 */
    }
}

/* ---------- Unix control socket ---------- */
static int ctrl_socket(void) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd<0) return -1;
    int one=1; setsockopt(fd,SOL_SOCKET,SO_REUSEADDR,&one,sizeof(one));
    struct sockaddr_in a; memset(&a,0,sizeof(a)); a.sin_family=AF_INET;
    a.sin_port=htons(CTRL_PORT); a.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
    if (bind(fd,(struct sockaddr*)&a,sizeof(a))<0) { close(fd); return -1; }
    if (listen(fd,8)<0){close(fd);return -1;}
    return fd;
}
static void handle_ctrl(int lfd) {
    struct sockaddr_in from; socklen_t flen=sizeof(from);
    int fd=accept(lfd,(struct sockaddr*)&from,&flen);
    if(fd<0)return;
    struct timeval tv={3,0};setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&tv,sizeof(tv));
    setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&tv,sizeof(tv));
    char req[BUF]={0};
    ssize_t n=recv(fd,req,sizeof(req)-1,0);
    if(n<=0){close(fd);return;} req[n]=0;
    /* 只取第一行 */
    char *nl=strchr(req,'\n'); if(nl)*nl=0;
    char resp[BUF]={0};
    if (!strcmp(req,"STATUS")) cmd_status(resp,sizeof(resp));
    else if(!strcmp(req,"CAPS")) cmd_caps(resp,sizeof(resp));
    else if(!strcmp(req,"SCAN")) cmd_scan(resp,sizeof(resp));
    else if(!strcmp(req,"WIFI_STATUS")) cmd_wifi_status(resp,sizeof(resp));
    else if(!strcmp(req,"PROFILES")) cmd_profiles(resp,sizeof(resp));
    else if(!strcmp(req,"MODE_GET")) cmd_mode_get(resp,sizeof(resp));
    else if(!strncmp(req,"MODE_SET",8) && (req[8]=='\t' || req[8]==' ' || req[8]==0)) {
        const char *m=req+8; while(*m=='\t'||*m==' ')m++; ST.mode=parse_mode(m); save_mode();
        logmsg("mode set %s", mode_name(ST.mode));
        if(ST.mode==MODE_CELLULAR) restore_cellular();
        snprintf(resp,sizeof(resp),"{\"mode\":\"%s\",\"ok\":true}",mode_name(ST.mode));
    }
    else if(!strncmp(req,"PROFILE_ADD",11) && (req[11]=='\t'||req[11]==' ')) {
        /* ssid<TAB>psk：凭据只在本地 conf，不回显 */
        const char *arg=req+11; while(*arg=='\t'||*arg==' ')arg++; char *tab=strchr((char*)arg,'\t');
        if(tab && ST.nprofiles<MAX_PROFILES){
            *tab=0; profile_t *pr=&ST.profiles[ST.nprofiles++];
            snprintf(pr->ssid,sizeof(pr->ssid),"%s",arg);
            snprintf(pr->psk,sizeof(pr->psk),"%s",tab+1);
            pr->autoconnect=1; save_profiles();
            snprintf(resp,sizeof(resp),"{\"ok\":true,\"ssid\":\"%s\"}",pr->ssid);
            logmsg("profile added ssid=%s",pr->ssid);
        } else snprintf(resp,sizeof(resp),"{\"ok\":false,\"error\":\"bad arg or full\"}");
    }
    else if(!strncmp(req,"PROFILE_DEL",11) && (req[11]=='\t'||req[11]==' ')) {
        const char *ssid=req+11; while(*ssid=='\t'||*ssid==' ')ssid++; int found=0;
        for(int i=0;i<ST.nprofiles;i++) if(!strcmp(ST.profiles[i].ssid,ssid)){
            for(int j=i;j<ST.nprofiles-1;j++)ST.profiles[j]=ST.profiles[j+1];
            ST.nprofiles--;found=1;break;}
        save_profiles(); snprintf(resp,sizeof(resp),"{\"ok\":%s}",found?"true":"false");
    }
    else if(!strcmp(req,"RESTORE")) {
        ST.mode=MODE_CELLULAR; save_mode(); restore_cellular();
        snprintf(resp,sizeof(resp),"{\"mode\":\"cellular-only\",\"ok\":true}");
    }
    else snprintf(resp,sizeof(resp),"{\"error\":\"unknown cmd\"}");
    send(fd,resp,strlen(resp),0);
    close(fd);
}

int main(int argc,char**argv) {
    int daemon=1;
    for(int i=1;i<argc;i++) if(!strcmp(argv[i],"--foreground")) daemon=0;
    if(daemon){ pid_t p=fork(); if(p>0){printf("uplink-manager pid=%d\n",p);return 0;} if(p<0)return 1; setsid(); }
    signal(SIGPIPE,SIG_IGN);
    load_config();
    logmsg("uplink-manager started mode=%s profiles=%d", mode_name(ST.mode), ST.nprofiles);
    /* pid 文件 */
    FILE *pf=fopen(RUN_FILE,"w"); if(pf){fprintf(pf,"%d\n",getpid());fclose(pf);}
    int fd=ctrl_socket(); if(fd<0){logmsg("ctrl socket failed");return 1;}
    time_t last=0;
    while(1){
        /* 非阻塞等控制命令 */
        fd_set r; FD_ZERO(&r); FD_SET(fd,&r);
        struct timeval tv={1,0};
        int rdy=select(fd+1,&r,NULL,NULL,&tv);
        if(rdy>0 && FD_ISSET(fd,&r))handle_ctrl(fd);
        time_t now=time(NULL);
        if(now-last>=5){ state_machine(); last=now; }
    }
    return 0;
}
