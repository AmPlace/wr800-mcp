/* uplink control client: uplink-ctl <CMD> [args...]
 * 通过 TCP loopback 127.0.0.1:18629 与 uplink-manager 通信，打印响应。
 */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#define CTRL_PORT 18629
int main(int argc,char**argv){
    if(argc<2){fprintf(stderr,"usage: uplink-ctl CMD [args...]\n");return 2;}
    int fd=socket(AF_INET,SOCK_STREAM,0);if(fd<0){perror("socket");return 1;}
    struct sockaddr_in a;memset(&a,0,sizeof(a));a.sin_family=AF_INET;
    a.sin_port=htons(CTRL_PORT);inet_pton(AF_INET,"127.0.0.1",&a.sin_addr);
    if(connect(fd,(struct sockaddr*)&a,sizeof(a))<0){perror("connect (manager running?)");close(fd);return 1;}
    struct timeval tv={3,0};setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&tv,sizeof(tv));
    char req[8192]={0};int o=0;
    for(int i=1;i<argc;i++){int n=snprintf(req+o,sizeof(req)-o,"%s%s",i>1?"\t":"",argv[i]);o+=n;}
    if(send(fd,req,strlen(req),0)<0){perror("send");close(fd);return 1;}
    char resp[8192];ssize_t n=recv(fd,resp,sizeof(resp)-1,0);
    if(n<0){perror("recv");close(fd);return 1;}
    resp[n]=0;printf("%s\n",resp);close(fd);return 0;
}
