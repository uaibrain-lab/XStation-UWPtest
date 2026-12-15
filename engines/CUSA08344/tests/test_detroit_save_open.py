# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the real save file open/close transaction against a temporary disk."""
import os
from pathlib import Path
import subprocess
import tempfile

src = (Path(__file__).resolve().parents[1] / 'src/runtime_file.c')
# Compile the production path translation, open and close implementation.
# The trailing platform/guest-service adapters are not needed for this test.
production = src.read_text().split('static int host_fd(int fd)', 1)[0]
test = r'''
#include <assert.h>
#include <sys/wait.h>

void runtime_quit_on_open(const char *guest) {(void)guest;}

static void write_original(void) {
    FILE *f = fopen("save/old", "wb");
    assert(f);
    assert(fwrite("checkpoint", 1, 10, f) == 10);
    assert(!fclose(f));
}
static void expect(const char *path, const char *bytes, size_t len) {
    char got[32];
    FILE *f = fopen(path, "rb");
    assert(f);
    assert(fread(got, 1, sizeof(got), f) == len);
    assert(!memcmp(got, bytes, len));
    assert(!fclose(f));
}
static void close_open(const char *guest, int flags) {
    int64_t fd = do_open(guest, flags, 0600);
    assert(fd >= 3);
    assert(!do_close((int)fd));
}
int main(void) {
    assert(!mkdir("save", 0700));
    assert(!runtime_file_mount("/savedata0", "save"));
    write_original();

    /* Empty creation is an actual save mutation even without a write call. */
    int64_t fd = do_open("/savedata0/new", 1 | 0x200 | 0x800, 0600);
    assert(fd >= 3);
    assert(access("save/new", F_OK) == -1);
    assert(!do_close((int)fd));
    expect("save/new", "", 0);

    /* Truncation must be committed on close, but not before it. */
    fd = do_open("/savedata0/old", 2 | 0x400, 0600);
    assert(fd >= 3);
    expect("save/old", "checkpoint", 10);
    assert(!do_close((int)fd));
    expect("save/old", "", 0);

    /* Opening an existing save for update or create without truncate is inert. */
    write_original();
    struct stat before, after;
    assert(!stat("save/old", &before));
    close_open("/savedata0/old", 2);
    close_open("/savedata0/old", 2 | 0x200);
    expect("save/old", "checkpoint", 10);
    assert(!stat("save/old", &after));
    assert(before.st_ino == after.st_ino);
    assert(do_open("/savedata0/old", 1 | 0x200 | 0x800, 0600) == -EEXIST);
    assert(do_open("/savedata0/missing", 1 | 0x400, 0600) == -ENOENT);

    /* An interrupted truncation preserves the original and is cleaned on remount. */
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
        int64_t pending = do_open("/savedata0/old", 1 | 0x400, 0600);
        _exit(pending >= 3 ? 0 : 1);
    }
    int status;
    assert(waitpid(child, &status, 0) == child);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);
    expect("save/old", "checkpoint", 10);
    runtime_file_unmount("/savedata0");
    assert(!runtime_file_mount("/savedata0", "save"));
    expect("save/old", "checkpoint", 10);
    DIR *dir = opendir("save");
    assert(dir);
    for (struct dirent *entry; (entry = readdir(dir));)
        assert(!temp_name(entry->d_name));
    closedir(dir);
    puts("PASS: empty create, truncate-on-close, inert update/create, EEXIST, ENOENT, interrupted truncation/recovery");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    c, exe = p / 'save_open.c', p / 'save_open'
    c.write_text(production + test)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-pthread',
                    '-I', str(src.parent), str(c), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], cwd=tmp, check=True)
