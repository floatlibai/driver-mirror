# ------------------------------------------------------------------------------------------------------------
# Copyright (c) 2025 Huawei Technologies Co., Ltd.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# ------------------------------------------------------------------------------------------------------------

if (${PRODUCT} STREQUAL ascend910B)
    add_subdirectory(v2)
elseif(${PRODUCT} STREQUAL ascend950)
    add_subdirectory(v3)
endif()

option(ASCEND_BUILD_CHECKPOINT "Build experimental process checkpoint companion for an installed HAL" OFF)
if(ASCEND_BUILD_CHECKPOINT)
    add_subdirectory(checkpoint)
endif()
