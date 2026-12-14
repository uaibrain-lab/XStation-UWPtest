/* SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include <stdio.h>
#include <windows.h>

/* Keep the current log plus four previous boots. Missing generations are
 * normal; other failures leave the current file available for append mode. */
static int rotate_boot_log194(const char* current) {
    char from[32768], to[32768];
    for (int generation = 4; generation >= 1; --generation) {
        int a = generation == 1 ? snprintf(from, sizeof(from), "%s", current)
                                : snprintf(from, sizeof(from), "%s.%d", current, generation - 1);
        int b = snprintf(to, sizeof(to), "%s.%d", current, generation);
        if (a < 0 || b < 0 || (size_t)a >= sizeof(from) || (size_t)b >= sizeof(to)) return 0;
        if (!MoveFileExA(from, to, MOVEFILE_REPLACE_EXISTING)) {
            DWORD error = GetLastError();
            if (error != ERROR_FILE_NOT_FOUND) return 0;
        }
    }
    return 1;
}
