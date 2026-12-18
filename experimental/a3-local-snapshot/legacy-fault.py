"""Apply the 26.2.rc1 subscription predicates to an unfiltered legacy event."""
from pathlib import Path

source = Path('stock-src/src/ascend_hal/dms/fault/dms_fault.c')
text = source.read_text()
assert 'sizeof(input.cmd_src) + sizeof(input.timeout)' in text
marker = 'static int dms_wait_fault_event('
call = '    ret = dms_event_para_to_event_info(&event_para, &event_tmp);'
assert text.count(marker)==text.count(call)==1
helper = Path('legacy-fault.inc').read_text()
text = text.replace(marker, helper+'\n'+marker).replace(call, '''    ret = legacy_match_event(dev_id, (struct dms_event_filter *)filter, &event_para);
    if (ret != 0) {
        return ret;
    }
'''+call)
source.write_text(text)
