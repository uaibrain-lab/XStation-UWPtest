// SPDX-License-Identifier: GPL-2.0-or-later
// Detroit launcher save copies (DetroitSaves in source/game_app.cpp), run on Linux: the FromApp file calls are
// mapped to std::filesystem, with injectable failures. The namespace itself is extracted from game_app.cpp.
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cwchar>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>
#include <cwctype>
namespace fs = std::filesystem;
using BOOL = int; using DWORD = uint32_t; using WORD = uint16_t; using HANDLE = void*;
#define FALSE 0
#define TRUE 1
#define INVALID_HANDLE_VALUE ((HANDLE)(intptr_t)-1)
#define FILE_ATTRIBUTE_DIRECTORY 0x10u
#define FILE_ATTRIBUTE_NORMAL 0x80u
#define ERROR_ALREADY_EXISTS 183u
struct FILETIME { DWORD dwLowDateTime, dwHighDateTime; };
struct SYSTEMTIME { WORD wYear, wMonth, wDayOfWeek, wDay, wHour, wMinute, wSecond, wMilliseconds; };
union ULARGE_INTEGER { struct { DWORD LowPart, HighPart; }; uint64_t QuadPart; };
struct WIN32_FILE_ATTRIBUTE_DATA { DWORD dwFileAttributes; };
struct WIN32_FIND_DATAW { DWORD dwFileAttributes; FILETIME ftLastWriteTime; wchar_t cFileName[260]; };
enum GET_FILEEX_INFO_LEVELS { GetFileExInfoStandard };
enum FINDEX_INFO_LEVELS { FindExInfoBasic };
enum FINDEX_SEARCH_OPS { FindExSearchNameMatch };
static DWORD last_error = 0;
DWORD GetLastError() { return last_error; }
static std::string P(const wchar_t* w) { std::string s; for (; *w; ++w) s += *w == L'\\' ? '/' : char(*w); return s; }
static int fail_copy_at = -1, copies = 0, fail_move_at = -1, moves = 0;
BOOL GetFileAttributesExFromAppW(const wchar_t* p, GET_FILEEX_INFO_LEVELS, void* out) {
    std::error_code ec; const auto st = fs::status(P(p), ec);
    if (ec || !fs::exists(st)) { last_error = 2; return FALSE; }
    static_cast<WIN32_FILE_ATTRIBUTE_DATA*>(out)->dwFileAttributes = fs::is_directory(st) ? FILE_ATTRIBUTE_DIRECTORY : FILE_ATTRIBUTE_NORMAL;
    return TRUE;
}
struct Find { std::vector<fs::directory_entry> e; size_t i = 0; };
static void Fill(const fs::directory_entry& e, WIN32_FIND_DATAW* d) {
    d->dwFileAttributes = e.is_directory() ? FILE_ATTRIBUTE_DIRECTORY : FILE_ATTRIBUTE_NORMAL;
    const auto t = uint64_t(fs::last_write_time(e.path()).time_since_epoch().count());
    d->ftLastWriteTime = {DWORD(t), DWORD(t >> 32)};
    const auto n = e.path().filename().string(); size_t k = 0;
    for (; k < n.size() && k < 259; ++k) d->cFileName[k] = wchar_t(n[k]);
    d->cFileName[k] = 0;
}
HANDLE FindFirstFileExFromAppW(const wchar_t* pattern, FINDEX_INFO_LEVELS, void* data, FINDEX_SEARCH_OPS, void*, DWORD) {
    std::string dir = P(pattern); dir.resize(dir.size() - 2); // "\*"
    std::error_code ec; auto* f = new Find;
    for (const auto& e : fs::directory_iterator(dir, ec)) f->e.push_back(e);
    if (ec || f->e.empty()) { delete f; last_error = 2; return INVALID_HANDLE_VALUE; }
    Fill(f->e[0], static_cast<WIN32_FIND_DATAW*>(data)); f->i = 1; return f;
}
BOOL FindNextFileW(HANDLE h, WIN32_FIND_DATAW* d) { auto* f = static_cast<Find*>(h); if (f->i >= f->e.size()) return FALSE; Fill(f->e[f->i++], d); return TRUE; }
BOOL FindClose(HANDLE h) { delete static_cast<Find*>(h); return TRUE; }
BOOL CreateDirectoryFromAppW(const wchar_t* p, void*) { std::error_code ec; if (fs::exists(P(p))) { last_error = ERROR_ALREADY_EXISTS; return FALSE; } return fs::create_directory(P(p), ec) ? TRUE : (last_error = 3, FALSE); }
BOOL CopyFileFromAppW(const wchar_t* a, const wchar_t* b, BOOL) { if (copies++ == fail_copy_at) { last_error = 112; return FALSE; } std::error_code ec; fs::copy_file(P(a), P(b), fs::copy_options::overwrite_existing, ec); return ec ? (last_error = 5, FALSE) : TRUE; }
BOOL MoveFileFromAppW(const wchar_t* a, const wchar_t* b) { if (moves++ == fail_move_at) { last_error = 5; return FALSE; } std::error_code ec; if (fs::exists(P(b))) { last_error = ERROR_ALREADY_EXISTS; return FALSE; } fs::rename(P(a), P(b), ec); return ec ? (last_error = 5, FALSE) : TRUE; }
BOOL DeleteFileFromAppW(const wchar_t* p) { std::error_code ec; return fs::remove(P(p), ec) ? TRUE : FALSE; }
BOOL RemoveDirectoryFromAppW(const wchar_t* p) { std::error_code ec; return fs::remove(P(p), ec) ? TRUE : FALSE; }
BOOL SetFileAttributesFromAppW(const wchar_t*, DWORD) { return TRUE; }
BOOL FileTimeToLocalFileTime(const FILETIME* a, FILETIME* b) { *b = *a; return TRUE; }
BOOL FileTimeToSystemTime(const FILETIME*, SYSTEMTIME* s) { *s = {2026, 12, 1, 21, 9, 30, 0, 0}; return TRUE; }
int _wcsicmp(const wchar_t* a, const wchar_t* b) { for (; *a && towlower(*a) == towlower(*b); ++a, ++b) {} return int(towlower(*a)) - int(towlower(*b)); }
std::wstring localPath;
#include "detroit_saves_extract.inc"

static std::wstring W(const fs::path& p) { std::wstring w; for (char c : p.string()) w += c == '/' ? L'\\' : wchar_t(c); return w; }
static void Put(const fs::path& p, const std::string& text) { fs::create_directories(p.parent_path()); std::ofstream(p) << text; }
static std::string Get(const fs::path& p) { std::ifstream f(p); return std::string((std::istreambuf_iterator<char>(f)), {}); }

int main(int, char** argv) {
    const fs::path base = fs::path(argv[1]);
    fs::remove_all(base); fs::create_directories(base);
    // LocalState\Titles\CUSA08344 layout of runtime_savedata.c
    localPath = W(base / "local");
    const fs::path saves = base / "local/tlou-bb194-user/savedata";
    assert(DetroitSaves::LocalSaves() == W(saves));
    Put(saves / "1/CUSA08344/SAVE0001/data.bin", "one");
    Put(saves / "1/CUSA08344/SAVE0001.sce_sys/param.bin", "p1");
    Put(saves / "1/CUSA08344/SAVE0002/data.bin", "two");
    Put(saves / "1/CUSA08344.memory/memory.dat", "mem");
    DetroitSaves::Summary sum; DetroitSaves::Scan(W(saves), sum, 0);
    assert(sum.slots == 2 && sum.files == 4 && sum.newest.QuadPart != 0);
    assert(DetroitSaves::When(sum.newest) == L"21/12/2026 09:30");

    // Backup to the drive: everything arrives, no staging or .old left.
    const fs::path drive = base / "usb/XStation/CUSA08344/SaveBackup/savedata";
    fs::create_directories(drive.parent_path());
    uint64_t files = 0; std::wstring error;
    assert(DetroitSaves::Replace(W(saves), W(drive), L"", files, error) && files == 4);
    assert(Get(drive / "1/CUSA08344/SAVE0002/data.bin") == "two" && Get(drive / "1/CUSA08344.memory/memory.dat") == "mem");
    assert(!fs::exists(drive.string() + ".new") && !fs::exists(drive.string() + ".old"));

    // A second backup replaces the first one entirely (a slot deleted in the game is gone from the copy too).
    fs::remove_all(saves / "1/CUSA08344/SAVE0002"); Put(saves / "1/CUSA08344/SAVE0001/data.bin", "one-v2");
    files = 0; assert(DetroitSaves::Replace(W(saves), W(drive), L"", files, error) && files == 3);
    assert(Get(drive / "1/CUSA08344/SAVE0001/data.bin") == "one-v2" && !fs::exists(drive / "1/CUSA08344/SAVE0002"));

    // The drive fills up in the middle of a copy: the previous copy stays as it was, staging is removed.
    Put(saves / "1/CUSA08344/SAVE0001/data.bin", "one-v3");
    copies = 0; fail_copy_at = 1; files = 0; error.clear();
    assert(!DetroitSaves::Replace(W(saves), W(drive), L"", files, error) && !error.empty());
    fail_copy_at = -1;
    assert(Get(drive / "1/CUSA08344/SAVE0001/data.bin") == "one-v2" && !fs::exists(drive.string() + ".new"));

    // Restore from the drive keeps the console's saves beside, under the given name.
    files = 0; assert(DetroitSaves::Replace(W(drive), W(saves), L"before-restore-1", files, error) && files == 3);
    assert(Get(saves / "1/CUSA08344/SAVE0001/data.bin") == "one-v2");
    assert(Get(fs::path(saves.string() + ".before-restore-1") / "1/CUSA08344/SAVE0001/data.bin") == "one-v3");

    // Swapping the new copy in fails: the previous tree is put back where it was.
    moves = 0; fail_move_at = 1; files = 0; error.clear();
    assert(!DetroitSaves::Replace(W(drive), W(saves), L"before-restore-2", files, error));
    fail_move_at = -1;
    assert(Get(saves / "1/CUSA08344/SAVE0001/data.bin") == "one-v2" && !fs::exists(saves.string() + ".before-restore-2") &&
           !fs::exists(saves.string() + ".new"));

    // Restore onto a console with no saves yet (fresh install).
    fs::remove_all(base / "local"); fs::create_directories(base / "local/tlou-bb194-user");
    files = 0; assert(DetroitSaves::Replace(W(drive), W(saves), L"before-restore-3", files, error) && files == 3);
    assert(Get(saves / "1/CUSA08344.memory/memory.dat") == "mem");
    // A flat PC extraction becomes <folder>\GameData; an interrupted run (eboot.bin not moved yet) resumes.
    const fs::path flat = base / "usb/Detroit";
    Put(flat / "eboot.bin", "elf"); Put(flat / "sce_sys/param.sfo", "CUSA08344"); Put(flat / "sce_module/libc.prx", "libc");
    Put(flat / "SaveBackup/savedata/x", "keep");
    moves = 0; fail_move_at = 1; uint64_t moved = 0; error.clear();
    assert(!DetroitSaves::OrganizeFlat(W(flat), moved, error) && moved == 1);
    fail_move_at = -1;
    assert(fs::exists(flat / "eboot.bin"));
    moved = 0; assert(DetroitSaves::OrganizeFlat(W(flat), moved, error));
    assert(Get(flat / "GameData/eboot.bin") == "elf" && Get(flat / "GameData/sce_sys/param.sfo") == "CUSA08344");
    assert(Get(flat / "GameData/sce_module/libc.prx") == "libc" && !fs::exists(flat / "eboot.bin"));
    assert(Get(flat / "SaveBackup/savedata/x") == "keep" && !fs::exists(flat / "GameData/SaveBackup"));
    std::puts("PASS: Detroit save copies (scan, backup, replace, full drive, restore keeps previous, failed swap, fresh install), flat folder organised into GameData");
}
