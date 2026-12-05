/* agent.h — wr800-mqtt-agent 主体骨架 */
#ifndef AGENT_H
#define AGENT_H

#define AGENT_BUF 4096
#define AGENT_STATUS_BUF 2048

typedef struct {
    char broker_host[128];
    int broker_port;
    char user[64], pass[64];
    char device_id[64];
    char discovery_prefix[64];
    int report_interval;
    int tls_enabled;
    char tls_ca[256];
    int tls_insecure;
} agent_cfg_t;

/* 配置：从 key=value 文件读，返回 0 成功；必填缺失返回 -1 */
int agent_load_config(const char *path, agent_cfg_t *cfg);

/* 采集设备状态快照到 out（JSON），复用原厂 API/health；返回 0 成功。
   V1 骨架可返回占位；实现时移植 backend 的 dev_get/health。 */
int agent_collect_status(const agent_cfg_t *cfg, char *out, int cap);

/* 执行控制命令（set_mode/reconnect），委托 uplink-ctl loopback；回写 result JSON。 */
int agent_exec_command(const char *cmd_topic, const char *payload, char *result, int cap);

/* 主循环骨架（连接/发现/上报/订阅/重连），阻塞运行。 */
int agent_run(const agent_cfg_t *cfg);

#endif
