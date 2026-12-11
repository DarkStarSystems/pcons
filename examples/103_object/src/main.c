/* SPDX-License-Identifier: MIT */
#include <stdio.h>

#include "answer.h"
#include "greeting.h"

int main(void)
{
    printf("%s, the answer is %d\n", greeting(), answer());
    return 0;
}
