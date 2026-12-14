# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the real log rotation helper with a filesystem-backed Win32 shim."""
import os
from pathlib import Path
import subprocess
import tempfile
import sys

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'src'
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    (p / 'windows.h').write_text(r'''
#pragma once
#include <errno.h>
#include <stdio.h>
#include <string.h>
typedef unsigned long DWORD;
#define MOVEFILE_REPLACE_EXISTING 1
#define ERROR_FILE_NOT_FOUND 2
#define ERROR_ACCESS_DENIED 5
static DWORD last_error;
static int fail_current;
static DWORD GetLastError(void) { return last_error; }
static int MoveFileExA(const char* from, const char* to, DWORD flags) {
    if (flags != MOVEFILE_REPLACE_EXISTING) return 0;
    if (fail_current && !strcmp(from, "boot.log")) {
        last_error = ERROR_ACCESS_DENIED; return 0;
    }
    if (!rename(from, to)) return 1;
    last_error = errno == ENOENT ? ERROR_FILE_NOT_FOUND : ERROR_ACCESS_DENIED;
    return 0;
}
''')
    (p / 'test.c').write_text(r'''
#include "runtime_log_rotation.h"
#include <assert.h>
static void append(int n) {
    FILE* f = fopen("boot.log", "a"); assert(f);
    assert(fprintf(f, "%d\n", n) > 0); assert(!fclose(f));
}
static void expect(const char* path, const char* contents) {
    char buf[64] = {0}; FILE* f = fopen(path, "r"); assert(f);
    fread(buf, 1, sizeof(buf)-1, f); fclose(f);
    assert(!strcmp(buf, contents));
}
int main(void) {
    for (int boot=1; boot<=6; ++boot) { assert(rotate_boot_log194("boot.log")); append(boot); }
    expect("boot.log", "6\n"); expect("boot.log.1", "5\n");
    expect("boot.log.2", "4\n"); expect("boot.log.3", "3\n");
    expect("boot.log.4", "2\n"); assert(!fopen("boot.log.5", "r"));
    fail_current=1; assert(!rotate_boot_log194("boot.log"));
    expect("boot.log", "6\n"); append(7); expect("boot.log", "6\n7\n");
    char long_path[32768]; memset(long_path, 'x', sizeof(long_path)-1);
    long_path[sizeof(long_path)-1]=0; assert(!rotate_boot_log194(long_path));
    return 0;
}
''')
    exe = p / 'test'
    subprocess.run([os.environ.get('CC','cc'), '-std=c11', '-I', str(p), '-I', str(root), str(p/'test.c'), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], cwd=p, check=True)
if len(sys.argv) == 1:
    entry = (root / 'tlou194_uwp_entry.c').read_text()
    assert all(f'rotate_boot_log194({name})' in entry for name in ('output','error','fatalpath'))
    assert 'freopen(output,"a",stdout)' in entry and 'freopen(error,"a",stderr)' in entry
    assert 'CreateFileA(fatalpath,FILE_APPEND_DATA,FILE_SHARE_READ,NULL,OPEN_ALWAYS' in entry
print('PASS: five-generation retention, missing files, failed rotation preserves current, oversized path')
