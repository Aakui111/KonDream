#define UNICODE
#define _UNICODE
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#include <wchar.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>

typedef void (*py_set_python_home_fn)(const wchar_t *);
typedef int (*py_main_fn)(int, wchar_t **);

static const wchar_t *WEIGHTS_REL = L"app\\outputs\\fubuki_rust_lora_3000_merged\\Irodori-TTS-v5-Small";
static const size_t HEADER_LEN = 125080u;
static const uint64_t N_BF16 = 4747741324ULL / 2ULL;
static const uint64_t TAIL_LEN = 102414ULL;
static const uint64_t EXPECTED_OUT = 4747968818ULL;
static const size_t CHUNK_BYTES = 1024u * 1024u;

static void show_err(const wchar_t *msg) {
    MessageBoxW(NULL, msg, L"KonDream", MB_OK | MB_ICONERROR);
}

static int file_size_u64(const wchar_t *path, uint64_t *out_size) {
    WIN32_FILE_ATTRIBUTE_DATA fad;
    if (!GetFileAttributesExW(path, GetFileExInfoStandard, &fad)) {
        return 0;
    }
    if (fad.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
        return 0;
    }
    ULARGE_INTEGER u;
    u.LowPart = fad.nFileSizeLow;
    u.HighPart = fad.nFileSizeHigh;
    *out_size = u.QuadPart;
    return 1;
}

static int file_exists_regular(const wchar_t *path) {
    DWORD attr = GetFileAttributesW(path);
    return attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY);
}

static void cleanup_expanded_weights(const wchar_t *home_dir) {
    wchar_t compact_path[MAX_PATH * 2];
    wchar_t model_path[MAX_PATH * 2];
    wchar_t partial_path[MAX_PATH * 2];
    swprintf(compact_path, MAX_PATH * 2, L"%s\\%s\\compact.safetensors", home_dir, WEIGHTS_REL);
    if (!file_exists_regular(compact_path)) {
        return;
    }
    swprintf(model_path, MAX_PATH * 2, L"%s\\%s\\model.safetensors", home_dir, WEIGHTS_REL);
    swprintf(partial_path, MAX_PATH * 2, L"%s\\%s\\KonDream.partial", home_dir, WEIGHTS_REL);
    DeleteFileW(model_path);
    DeleteFileW(partial_path);
}

static int expand_compact_weights(const wchar_t *home_dir) {
    wchar_t dir[MAX_PATH * 2];
    wchar_t compact_path[MAX_PATH * 2];
    wchar_t header_path[MAX_PATH * 2];
    wchar_t target_path[MAX_PATH * 2];
    wchar_t partial_path[MAX_PATH * 2];

    swprintf(dir, MAX_PATH * 2, L"%s\\%s", home_dir, WEIGHTS_REL);
    swprintf(compact_path, MAX_PATH * 2, L"%s\\compact.safetensors", dir);
    swprintf(header_path, MAX_PATH * 2, L"%s\\header.bin", dir);
    swprintf(target_path, MAX_PATH * 2, L"%s\\model.safetensors", dir);
    swprintf(partial_path, MAX_PATH * 2, L"%s\\KonDream.partial", dir);

    uint64_t existing_size = 0;
    if (file_size_u64(target_path, &existing_size) && existing_size == EXPECTED_OUT) {
        return 0;
    }

    uint64_t compact_size = 0;
    uint64_t header_size = 0;
    if (!file_size_u64(compact_path, &compact_size) || !file_size_u64(header_path, &header_size)) {
        fwprintf(stderr, L"Missing compact.safetensors or header.bin\n");
        return 1;
    }
    if (header_size != HEADER_LEN) {
        fwprintf(stderr, L"Invalid header.bin size\n");
        return 1;
    }

    unsigned char *header_buf = (unsigned char *)malloc(HEADER_LEN);
    unsigned char *src_buf = (unsigned char *)malloc(CHUNK_BYTES);
    unsigned char *dst_buf = (unsigned char *)malloc(CHUNK_BYTES * 2u);
    if (!header_buf || !src_buf || !dst_buf) {
        free(header_buf);
        free(src_buf);
        free(dst_buf);
        return 1;
    }

    FILE *hf = NULL;
    FILE *in = NULL;
    FILE *out = NULL;
    int rc = 1;

    hf = _wfopen(header_path, L"rb");
    if (!hf || fread(header_buf, 1, HEADER_LEN, hf) != HEADER_LEN) {
        goto done;
    }
    fclose(hf);
    hf = NULL;

    in = _wfopen(compact_path, L"rb");
    if (!in) {
        goto done;
    }
    unsigned char len_bytes[8];
    if (fread(len_bytes, 1, 8, in) != 8) {
        goto done;
    }
    uint64_t hlen = 0;
    for (int i = 0; i < 8; i++) {
        hlen |= ((uint64_t)len_bytes[i]) << (8 * i);
    }
    if (hlen > UINT64_MAX - 8ULL) {
        goto done;
    }
    uint64_t start = hlen + 8ULL;
    if (compact_size < start || (compact_size - start) != (N_BF16 + TAIL_LEN)) {
        fwprintf(stderr, L"Invalid compact.safetensors size\n");
        goto done;
    }
    if (_fseeki64(in, (long long)start, SEEK_SET) != 0) {
        goto done;
    }

    out = _wfopen(partial_path, L"wb");
    if (!out) {
        goto done;
    }
    if (fwrite(header_buf, 1, HEADER_LEN, out) != HEADER_LEN) {
        goto done;
    }

    uint64_t left = N_BF16;
    while (left > 0) {
        size_t n = (left < CHUNK_BYTES) ? (size_t)left : CHUNK_BYTES;
        if (fread(src_buf, 1, n, in) != n) {
            goto done;
        }
        size_t pairs = n / 2u;
        for (size_t i = 0; i < pairs; i++) {
            unsigned char *d = dst_buf + i * 4u;
            const unsigned char *s = src_buf + i * 2u;
            d[0] = 0;
            d[1] = 0;
            d[2] = s[0];
            d[3] = s[1];
        }
        if (fwrite(dst_buf, 1, pairs * 4u, out) != pairs * 4u) {
            goto done;
        }
        left -= (uint64_t)n;
    }

    uint64_t tail_left = TAIL_LEN;
    while (tail_left > 0) {
        size_t n = (tail_left < CHUNK_BYTES) ? (size_t)tail_left : CHUNK_BYTES;
        if (fread(src_buf, 1, n, in) != n) {
            goto done;
        }
        if (fwrite(src_buf, 1, n, out) != n) {
            goto done;
        }
        tail_left -= (uint64_t)n;
    }

    if (fflush(out) != 0) {
        goto done;
    }
    fclose(out);
    out = NULL;
    fclose(in);
    in = NULL;

    if (!MoveFileExW(partial_path, target_path, MOVEFILE_REPLACE_EXISTING)) {
        goto done;
    }
    rc = 0;

done:
    if (hf) fclose(hf);
    if (in) fclose(in);
    if (out) fclose(out);
    if (rc != 0) {
        DeleteFileW(partial_path);
    }
    free(header_buf);
    free(src_buf);
    free(dst_buf);
    return rc;
}

static int run_embedded_python(const wchar_t *home_dir, int py_argc, wchar_t **py_argv) {
    wchar_t runtime_dir[MAX_PATH * 2];
    wchar_t dlls_dir[MAX_PATH * 2];
    wchar_t app_dir[MAX_PATH * 2];
    wchar_t py_dll_path[MAX_PATH * 2];

    swprintf(runtime_dir, MAX_PATH * 2, L"%s\\runtime", home_dir);
    swprintf(dlls_dir, MAX_PATH * 2, L"%s\\runtime\\DLLs", home_dir);
    swprintf(app_dir, MAX_PATH * 2, L"%s\\app", home_dir);
    swprintf(py_dll_path, MAX_PATH * 2, L"%s\\runtime\\python312.dll", home_dir);

    if (!file_exists_regular(py_dll_path)) {
        show_err(L"缺少 runtime\\python312.dll，请完整解压程序包。");
        return 1;
    }

    DWORD old_len = GetEnvironmentVariableW(L"PATH", NULL, 0);
    size_t extra_len = wcslen(runtime_dir) + wcslen(dlls_dir) + 8u;
    size_t total_len = old_len + extra_len;
    wchar_t *new_path = (wchar_t *)malloc(total_len * sizeof(wchar_t));
    if (new_path) {
        if (old_len > 0) {
            wchar_t *old_path = (wchar_t *)malloc(old_len * sizeof(wchar_t));
            if (old_path) {
                GetEnvironmentVariableW(L"PATH", old_path, old_len);
                swprintf(new_path, total_len, L"%s;%s;%s", runtime_dir, dlls_dir, old_path);
                free(old_path);
            } else {
                swprintf(new_path, total_len, L"%s;%s", runtime_dir, dlls_dir);
            }
        } else {
            swprintf(new_path, total_len, L"%s;%s", runtime_dir, dlls_dir);
        }
        SetEnvironmentVariableW(L"PATH", new_path);
        free(new_path);
    }

    SetDllDirectoryW(runtime_dir);
    SetCurrentDirectoryW(app_dir);

    HMODULE py_mod = LoadLibraryExW(py_dll_path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!py_mod) {
        show_err(L"无法加载 runtime\\python312.dll。");
        return 1;
    }

    py_set_python_home_fn set_home = (py_set_python_home_fn)GetProcAddress(py_mod, "Py_SetPythonHome");
    py_main_fn py_main = (py_main_fn)GetProcAddress(py_mod, "Py_Main");
    if (!set_home || !py_main) {
        FreeLibrary(py_mod);
        show_err(L"python312.dll 缺少必要入口函数。");
        return 1;
    }

    set_home(runtime_dir);
    return py_main(py_argc, py_argv);
}

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE hPrev, LPWSTR lpCmdLine, int nCmdShow) {
    (void)hInst; (void)hPrev; (void)nCmdShow;

    wchar_t full_exe_path[MAX_PATH * 2];
    DWORD len = GetModuleFileNameW(NULL, full_exe_path, MAX_PATH * 2);
    if (len == 0 || len >= MAX_PATH * 2) {
        if (!(lpCmdLine && wcsstr(lpCmdLine, L"--expand") != NULL)) {
            show_err(L"无法确定程序目录。");
        }
        return 1;
    }

    wchar_t exe_path[MAX_PATH * 2];
    wcscpy(exe_path, full_exe_path);
    wchar_t *slash = wcsrchr(exe_path, L'\\');
    if (slash) *slash = L'\0';

    if (lpCmdLine && wcsstr(lpCmdLine, L"--expand") != NULL) {
        return expand_compact_weights(exe_path);
    }

    if (lpCmdLine && wcsstr(lpCmdLine, L"--multiprocessing-fork") != NULL) {
        int raw_argc = 0;
        LPWSTR *raw_argv = CommandLineToArgvW(GetCommandLineW(), &raw_argc);
        if (!raw_argv || raw_argc <= 0) {
            return 1;
        }
        int rc = run_embedded_python(exe_path, raw_argc, raw_argv);
        LocalFree(raw_argv);
        return rc;
    }

    HANDLE mutex = CreateMutexW(NULL, FALSE, L"Local\\KonDream.Portable.1");
    if (!mutex || GetLastError() == ERROR_ALREADY_EXISTS) {
        if (mutex) CloseHandle(mutex);
        show_err(L"KonDream 已在运行，请切换至已有窗口。");
        return 1;
    }

    HANDLE job = CreateJobObjectW(NULL, NULL);
    if (job) {
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION jeli;
        ZeroMemory(&jeli, sizeof(jeli));
        jeli.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        SetInformationJobObject(job, JobObjectExtendedLimitInformation, &jeli, sizeof(jeli));
        AssignProcessToJobObject(job, GetCurrentProcess());
    }

    wchar_t app_dir[MAX_PATH * 2];
    wchar_t script_path[MAX_PATH * 2];
    swprintf(app_dir, MAX_PATH * 2, L"%s\\app", exe_path);
    swprintf(script_path, MAX_PATH * 2, L"%s\\app\\desktop_window.py", exe_path);

    if (!file_exists_regular(script_path)) {
        CloseHandle(mutex);
        show_err(L"缺少 app\\desktop_window.py，请完整解压程序包。");
        return 1;
    }

    SetEnvironmentVariableW(L"KONDREAM_LAUNCHER", full_exe_path);
    SetEnvironmentVariableW(L"PET_VOICE_GPU_BACKUP_ROOT", app_dir);
    SetEnvironmentVariableW(L"PYTHONUTF8", L"1");

    int raw_argc = 0;
    LPWSTR *raw_argv = CommandLineToArgvW(GetCommandLineW(), &raw_argc);
    int extra_argc = (raw_argv && raw_argc > 1) ? (raw_argc - 1) : 0;
    int py_argc = 8 + extra_argc;
    wchar_t **py_argv = (wchar_t **)calloc((size_t)(py_argc + 1), sizeof(wchar_t *));
    if (!py_argv) {
        if (raw_argv) LocalFree(raw_argv);
        CloseHandle(mutex);
        return 1;
    }

    py_argv[0] = full_exe_path;
    py_argv[1] = L"-E";
    py_argv[2] = L"-s";
    py_argv[3] = L"-B";
    py_argv[4] = L"-X";
    py_argv[5] = L"utf8";
    py_argv[6] = L"-u";
    py_argv[7] = script_path;
    for (int i = 0; i < extra_argc; i++) {
        py_argv[8 + i] = raw_argv[1 + i];
    }
    py_argv[py_argc] = NULL;

    int rc = run_embedded_python(exe_path, py_argc, py_argv);

    free(py_argv);
    if (raw_argv) LocalFree(raw_argv);

    cleanup_expanded_weights(exe_path);
    CloseHandle(mutex);
    return rc;
}
