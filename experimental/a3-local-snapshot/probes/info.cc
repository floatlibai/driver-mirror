#include <driver/ascend_hal.h>
#include <cstdio>
int main() {
    unsigned count=0;
    int64_t value=0;
    int rc=drvGetDevNum(&count);
    printf("count rc=%d n=%u\n",rc,count);
    int r=halGetDeviceInfo(0,MODULE_TYPE_SYSTEM,INFO_TYPE_VERSION,&value);
    printf("version rc=%d value=0x%lx\n",r,value);
    return rc||r||value==0||count==0;
}
