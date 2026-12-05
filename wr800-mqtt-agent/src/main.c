/* main.c — wr800-mqtt-agent 入口（骨架） */
#include "agent.h"
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv) {
    const char *cfg_path = "/mnt/userdata/wr800-mqtt-agent/config";
    int once = 0;
    for (int i=1;i<argc;i++) {
        if(!strcmp(argv[i],"--config") && i+1<argc) cfg_path=argv[++i];
        else if(!strcmp(argv[i],"--once")) once=1;
        else if(!strcmp(argv[i],"--help")) {
            printf("usage: wr800-mqtt-agent [--config PATH] [--once]\n"); return 0; }
    }
    agent_cfg_t cfg;
    if(agent_load_config(cfg_path,&cfg)<0){
        fprintf(stderr,"agent: cannot load config %s (need BROKER_HOST, DEVICE_ID)\n",cfg_path);
        return 1;
    }
    char status[AGENT_STATUS_BUF];
    if(agent_collect_status(&cfg,status,sizeof(status))==0)
        printf("status: %s\n",status);
    if(once) return 0;
    return agent_run(&cfg);
}
