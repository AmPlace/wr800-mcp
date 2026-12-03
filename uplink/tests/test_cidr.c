#include <stdio.h>
#include <stdint.h>
static int overlap(uint32_t ip1,int p1,uint32_t ip2,int p2){
    uint32_t m1=p1==0?0:(0xFFFFFFFFu<<(32-p1));
    uint32_t m2=p2==0?0:(0xFFFFFFFFu<<(32-p2));
    uint32_t m=m1<m2?m1:m2;
    return (ip1&m)==(ip2&m);
}
#define IP(a,b,c,d) (((a)<<24)|((b)<<16)|((c)<<8)|(d))
int main(){
    int pass=0,fail=0;
    #define T(desc,ip,p,exp) do{int r=overlap(IP(192,168,100,1),24,IP ip,p);printf("%-45s => %d %s\n",desc,r,r==exp?"OK":"FAIL");r==exp?pass++:fail++;}while(0)
    T("192.168.100.x/24 vs br0/24 (overlap)",(192,168,100,5),24,1);
    T("192.168.101.5/23 contains br0 100.x (overlap)",(192,168,101,5),23,1);
    T("192.168.20.5/16 = 192.168.0.0/16 contains br0",(192,168,20,5),16,1);
    T("192.168.101.5/24 no overlap",(192,168,101,5),24,0);
    T("10.0.0.1/8 no overlap",(10,0,0,1),8,0);
    T("192.168.99.5/24 no overlap",(192,168,99,5),24,0);
    printf("pass=%d fail=%d\n",pass,fail);
    return fail?1:0;
}
