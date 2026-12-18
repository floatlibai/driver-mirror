import ctypes as C
from pathlib import Path
import re

header = Path("/usr/local/Ascend/cann/include/driver/ascend_hal_define.h").read_text()
name = "FEATURE_SVM_PROCESS_DEVICE_MEM_SNAPSHOT"
feature = int(re.search(rf"{name}\s*=\s*(\d+)", header).group(1))
hal = C.CDLL("libascend_hal.so")
hal.halSupportFeature.argtypes = [C.c_uint32, C.c_int]
hal.halSupportFeature.restype = C.c_bool
for dev in (0, 1):
    print(dev, name, feature, hal.halSupportFeature(dev, feature))
