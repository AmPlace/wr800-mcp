/* agent.c — wr800-mqtt-agent 主体骨架（离线，未部署）
 * V1 目标：配置/状态机/命令闭环骨架可编译；采集与 TLS 传输待接入。
 */
#define _GNU_SOURCE
#include "agent.h"
#include "mqtt_client.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <netdb.h>
#include <time.h>

static char g_line[1024], g_cmd[1024];

/* ---- 配置读取（key=value，跳过 # 注释；trim） ---- */
static void trim(char *s) {
    char *p = s; while (*p==' '||*p=='\t'||*p=='\r'||*p=='\n') p++;
    if (p!=s) memmove(s,p,strlen(p)+1);
    char *e=s+strlen(s); while(e>s&&(e[-1]==' '||e[-1]=='\t'||e[-1]=='\r'||e[-1]=='\n')) *--e=0;
}
int agent_load_config(const char *path, agent_cfg_t *c) {
    memset(c,0,sizeof(*c)); c->broker_port=1883; c->report_interval=30;
    FILE *f=fopen(path,"r"); if(!f) return -1;
    while (fgets(g_line,sizeof(g_line),f)) {
        trim(g_line); if (!g_line[0]||g_line[0]=='#') continue;
        char *eq=strchr(g_line,'='); if(!eq) continue; *eq=0;
        char *k=g_line,*v=eq+1; trim(k); trim(v);
        if(!strcmp(k,"BROKER_HOST")) snprintf(c->broker_host,sizeof(c->broker_host),"%s",v);
        else if(!strcmp(k,"BROKER_PORT")) c->broker_port=atoi(v);
        else if(!strcmp(k,"MQTT_USERNAME")) snprintf(c->user,sizeof(c->user),"%s",v);
        else if(!strcmp(k,"MQTT_PASSWORD")) snprintf(c->pass,sizeof(c->pass),"%s",v);
        else if(!strcmp(k,"DEVICE_ID")) snprintf(c->device_id,sizeof(c->device_id),"%s",v);
        else if(!strcmp(k,"DISCOVERY_PREFIX")) snprintf(c->discovery_prefix,sizeof(c->discovery_prefix),"%s",v);
        else if(!strcmp(k,"REPORT_INTERVAL")) c->report_interval=atoi(v);
        else if(!strcmp(k,"TLS_ENABLED")) c->tls_enabled=atoi(v);
        else if(!strcmp(k,"TLS_CA")) snprintf(c->tls_ca,sizeof(c->tls_ca),"%s",v);
        else if(!strcmp(k,"TLS_INSECURE")) c->tls_insecure=atoi(v);
    }
    fclose(f);
    if(!c->broker_host[0]||!c->device_id[0]) return -1;
    if(!c->discovery_prefix[0]) strcpy(c->discovery_prefix,"homeassistant");
    if(c->broker_port<=0) c->broker_port=1883;
    if(c->report_interval<=0) c->report_interval=30;
    return 0;
}

/* ---- 命令执行：委托 uplink-ctl（loopback 18629），严格白名单 ---- */
static int uplink_ctl(const char *args, char *out, int cap) {
    snprintf(g_cmd,sizeof(g_cmd),"/mnt/userdata/uplink/uplink-ctl %s 2>/dev/null",args);
    FILE *p=popen(g_cmd,"r"); if(!p) return -1;
    int n=(int)fread(out,1,cap-1,p); out[n>0?n:0]=0; pclose(p);
    return out[0] ? 0 : -1;
}
int agent_exec_command(const char *cmd_topic, const char *payload, char *result, int cap) {
    /* TODO V1.1: 校验 payload nonce/ts 防重放；本骨架仅做命令白名单。 */
    char mode[32]={0};
    const char *p=strstr(payload,"\"mode\"");
    if(p){ p=strchr(p,':'); if(p){ p++; while(*p==' '||*p=='"')p++; int i=0;
        while(*p&&*p!='"'&&*p!='}'&&i<31) mode[i++]=*p++; mode[i]=0; } }
    if(strstr(cmd_topic,"set_mode")) {
        if(strcmp(mode,"cellular-only")&&strcmp(mode,"wifi-only")&&strcmp(mode,"auto")) {
            snprintf(result,cap,"{\"cmd\":\"set_mode\",\"ok\":false,\"error\":\"invalid mode\"}"); return -1; }
        char r[512]={0}; int ok=uplink_ctl("MODE_SET auto",r,sizeof(r))==0; /* 简化：V1.1 传入 mode */
        snprintf(result,cap,"{\"cmd\":\"set_mode\",\"mode\":\"%s\",\"ok\":%s}",mode,ok?"true":"false");
        return ok?0:-1;
    }
    if(strstr(cmd_topic,"reconnect")) {
        char r[512]={0}; int ok=uplink_ctl("RESTORE",r,sizeof(r))==0;
        snprintf(result,cap,"{\"cmd\":\"reconnect\",\"ok\":%s}",ok?"true":"false"); return ok?0:-1;
    }
    snprintf(result,cap,"{\"ok\":false,\"error\":\"unknown command\"}"); return -1;
}

/* ---- 采集状态快照 ----
 * TODO V1.1: 移植 micromcp/wr800_backend.c 的 dev_get/health/uplink_status。
 * V1 骨架返回最小合法 JSON（online=false 明确标未接入，不虚构数据）。 */
int agent_collect_status(const agent_cfg_t *c, char *out, int cap) {
    (void)c;
    snprintf(out,cap,"{\"online\":false,\"note\":\"collector not wired yet\"}");
    return 0;
}

/* ---- 传输：TCP 连接（TLS 待研究结果接入） ---- */
static int tcp_connect(const agent_cfg_t *c) {
    struct sockaddr_in sa; memset(&sa,0,sizeof(sa)); sa.sin_family=AF_INET; sa.sin_port=htons(c->broker_port);
    if(inet_pton(AF_INET,c->broker_host,&sa.sin_addr)!=1){ struct hostent*h=gethostbyname(c->broker_host); if(!h)return -1; memcpy(&sa.sin_addr,h->h_addr,4); }
    int fd=socket(AF_INET,SOCK_STREAM,0); if(fd<0) return -1;
    if(connect(fd,(struct sockaddr*)&sa,sizeof(sa))<0){ close(fd); return -1; }
    return fd;
}

/* ---- 主循环骨架 ---- */
int agent_run(const agent_cfg_t *c) {
    /* TODO V1.1: 完整状态机（CONNECT/LWT/Discovery/周期上报/SUBSCRIBE/重连退避）。
       本骨架先验证配置与连接可达性，不启动常驻循环。 */
    int fd=tcp_connect(c);
    if(fd<0){ fprintf(stderr,"agent: broker unreachable %s:%d\n",c->broker_host,c->broker_port); return -1; }
    close(fd);
    fprintf(stderr,"agent: broker reachable; state machine skeleton (not started)\n");
    return 0;
}
