/* Test subscription predicates without injecting hardware faults. */
#include <assert.h>
#include <stdbool.h>
#include <string.h>

enum { DRV_ERROR_NO_EVENT=7, DRV_ERROR_NOT_SUPPORT=8, DRV_ERROR_INNER_ERR=9 };
struct dms_event_filter {
    unsigned long long filter_flag;
    unsigned int event_id;
    unsigned char severity;
    unsigned short node_type;
};
struct dms_event_para {
    unsigned int deviceid;
    unsigned int event_id;
    unsigned char severity;
    unsigned short node_type;
    unsigned short sub_node_type;
    unsigned char event_info[32];
};
static int tgid=172;
static int drvDeviceGetBareTgid(void) { return tgid; }
static int uda_dev_is_exist(unsigned int physical, bool *present)
{
    *present=(physical==2 || physical==3);
    return physical>15 ? 23 : 0;
}
static int drvDeviceGetIndexByPhyId(unsigned int physical, unsigned int *logical)
{
    *logical=physical-2;
    return 0;
}
static int memcpy_s(void *dest,size_t size,const void *src,size_t bytes)
{
    if (bytes>size) return 1;
    memcpy(dest,src,bytes);
    return 0;
}
#include "../legacy-fault.inc"

int main(void)
{
    struct dms_event_filter f={9,0x80e18400U,3,42};
    struct dms_event_para e={.deviceid=2,.event_id=f.event_id,.severity=3,.node_type=42};
    memcpy(e.event_info,&tgid,sizeof(tgid));
    assert(legacy_match_event(-1,&f,&e)==0);
    assert(legacy_match_event(0,&f,&e)==0);
    assert(legacy_match_event(1,&f,&e)==DRV_ERROR_NO_EVENT);
    e.deviceid=6;
    assert(legacy_match_event(-1,&f,&e)==DRV_ERROR_NO_EVENT);
    e.deviceid=49;
    assert(legacy_match_event(-1,&f,&e)==23);
    e.deviceid=2;
    e.event_id=0x80cb8009U;
    assert(legacy_match_event(-1,&f,&e)==DRV_ERROR_NO_EVENT);
    e.event_id=f.event_id;
    tgid++;
    assert(legacy_match_event(-1,&f,&e)==DRV_ERROR_NO_EVENT);
    tgid=-1;
    assert(legacy_match_event(-1,&f,&e)==DRV_ERROR_INNER_ERR);
    f.filter_flag=6;
    e.severity=2;
    assert(legacy_match_event(-1,&f,&e)==DRV_ERROR_NO_EVENT);
    e.severity=3;
    e.node_type=7;
    assert(legacy_match_event(-1,&f,&e)==DRV_ERROR_NO_EVENT);
    e.sub_node_type=42;
    assert(legacy_match_event(-1,&f,&e)==0);
    f.filter_flag=16;
    assert(legacy_match_event(-1,&f,&e)==DRV_ERROR_NOT_SUPPORT);
    return 0;
}
