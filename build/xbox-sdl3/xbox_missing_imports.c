/* SPDX-License-Identifier: GPL-2.0-or-later
 * 2026-12-21: linked into SDL3.dll for the Xbox package. The console's USER32/IMM32 lack these three functions
 * (system-imports-missing.csv from the console), so an SDL3.dll importing them does not load at all (127).
 * Defining them here keeps the import library's entries out of the DLL: each call resolves the function at
 * run time and, where the system has none, fails the way the API documents. USER32's two are called through
 * their __imp_ pointers (winuser.h declares them dllimport); SDL calls IMM32's directly (mingw's imm.h does
 * not), so that one is defined under its own name. imm.h is not included, to keep that definition legal. */
#include <windows.h>

#define MISSING ((FARPROC)(INT_PTR)1)
static FARPROC resolve(FARPROC *slot, const wchar_t *dll, const char *name) {
    FARPROC f = *slot;
    if (!f) {
        HMODULE m = GetModuleHandleW(dll);
        if (!m) m = LoadLibraryExW(dll, NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
        f = m ? GetProcAddress(m, name) : NULL;
        if (!f) f = MISSING;
        *slot = f;
    }
    return f == MISSING ? NULL : f;
}

static FARPROC create_icon_slot, raw_input_slot, ime_file_slot;

static HICON WINAPI xs_CreateIconFromResourceEx(PBYTE bits, DWORD size, BOOL icon, DWORD version, int cx, int cy, UINT flags) {
    typedef HICON(WINAPI * F)(PBYTE, DWORD, BOOL, DWORD, int, int, UINT);
    F f = (F)resolve(&create_icon_slot, L"user32.dll", "CreateIconFromResourceEx");
    if (!f) { SetLastError(ERROR_CALL_NOT_IMPLEMENTED); return NULL; }
    return f(bits, size, icon, version, cx, cy, flags);
}
static UINT WINAPI xs_GetRawInputBuffer(PRAWINPUT data, PUINT size, UINT header) {
    typedef UINT(WINAPI * F)(PRAWINPUT, PUINT, UINT);
    F f = (F)resolve(&raw_input_slot, L"user32.dll", "GetRawInputBuffer");
    if (!f) { SetLastError(ERROR_CALL_NOT_IMPLEMENTED); return (UINT)-1; }
    return f(data, size, header);
}
UINT WINAPI ImmGetIMEFileNameA(HKL layout, LPSTR name, UINT length) {
    typedef UINT(WINAPI * F)(HKL, LPSTR, UINT);
    F f = (F)resolve(&ime_file_slot, L"imm32.dll", "ImmGetIMEFileNameA");
    if (!f) { if (name && length) name[0] = 0; return 0; }
    return f(layout, name, length);
}

void *__imp_CreateIconFromResourceEx = (void *)xs_CreateIconFromResourceEx;
void *__imp_GetRawInputBuffer = (void *)xs_GetRawInputBuffer;
