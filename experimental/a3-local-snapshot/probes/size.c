#include <stdio.h>
#include <sys/ioctl.h>
#include <stdint.h>
#include <stdbool.h>
#include "svm_cmd.h"
int main(){printf("%zu %lx\n",sizeof(struct devmm_ioctl_arg),DEVMM_SVM_ALLOC_PROC_STRUCT);}
