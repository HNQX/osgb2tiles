#pragma once
/**
 * WinUtils.h
 * Windows 平台工具函数（目前包含中文路径转短路径功能）
 */

#include <string>
#include <cstdio>
#include <cstdlib>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

namespace winutils_detail {

inline bool hasNonAscii(const std::string& s) {
    for (unsigned char c : s)
        if (c > 127) return true;
    return false;
}

inline std::wstring decode(int cp, DWORD flags, const std::string& s) {
    if (s.empty()) return std::wstring();
    int n = MultiByteToWideChar(cp, flags, s.c_str(), (int)s.size(), nullptr, 0);
    if (n <= 0) return std::wstring();
    std::wstring w(n, L'\0');
    MultiByteToWideChar(cp, flags, s.c_str(), (int)s.size(), &w[0], n);
    return w;
}

inline std::string encodeAcp(const std::wstring& w) {
    if (w.empty()) return std::string();
    int n = WideCharToMultiByte(CP_ACP, 0, w.c_str(), (int)w.size(), nullptr, 0,
                                nullptr, nullptr);
    if (n <= 0) return std::string();
    std::string s(n, '\0');
    WideCharToMultiByte(CP_ACP, 0, w.c_str(), (int)w.size(), &s[0], n, nullptr,
                        nullptr);
    return s;
}

inline std::string encodeUtf8(const std::wstring& w) {
    if (w.empty()) return std::string();
    int n = WideCharToMultiByte(CP_UTF8, 0, w.c_str(), (int)w.size(), nullptr, 0,
                                nullptr, nullptr);
    if (n <= 0) return std::string();
    std::string s(n, '\0');
    WideCharToMultiByte(CP_UTF8, 0, w.c_str(), (int)w.size(), &s[0], n, nullptr,
                        nullptr);
    return s;
}

inline bool existsW(const std::wstring& w) {
    return !w.empty() && GetFileAttributesW(w.c_str()) != INVALID_FILE_ATTRIBUTES;
}

} // namespace winutils_detail

/**
 * 把窄字符路径转成 osgDB / fopen 等旧式 C API 能打开的路径。
 *
 * 旧实现只按 UTF-8 解码；而 main(argc, argv) 在没有 UTF-8 manifest 的进程里
 * 拿到的是系统 ANSI(CP_ACP，中文系统为 CP936) 字节，中文路径会被解成乱码，
 * 结果是目录能枚举、但每个 .osgb 都 "file not found"。
 *
 * 现在两种编码都试，并用文件系统校验哪个是真的：
 *   1. 取磁盘上真实存在的那个解码结果
 *   2. 能拿到 8.3 短路径就返回全 ASCII 路径（最稳，osgDB 内部子引用也能解析）
 *   3. 短路径不可用（ReFS / 关闭 8.3）时返回 ACP 编码的长路径——CRT 的 fopen
 *      按 ACP 处理窄字符串，同样能打开
 */
inline std::string toShortPath(const std::string& path) {
    if (path.empty() || !winutils_detail::hasNonAscii(path)) return path;
    const bool dbg = ::getenv("OSGB2TILES_PATH_DEBUG") != nullptr;

    std::wstring wUtf8 =
        winutils_detail::decode(CP_UTF8, MB_ERR_INVALID_CHARS, path);
    std::wstring wAcp = winutils_detail::decode(CP_ACP, 0, path);

    std::wstring wpath;
    if (winutils_detail::existsW(wUtf8))
        wpath = wUtf8;
    else if (winutils_detail::existsW(wAcp))
        wpath = wAcp;
    else
        wpath = wUtf8.empty() ? wAcp : wUtf8; // 都不存在：尽力而为，让上层报错
    if (wpath.empty()) return path;

    // 8.3 短路径（全 ASCII）
    DWORD slen = GetShortPathNameW(wpath.c_str(), nullptr, 0);
    if (slen > 0) {
        std::wstring shortW(slen, L'\0');
        DWORD got = GetShortPathNameW(wpath.c_str(), &shortW[0], slen);
        if (got > 0) {
            shortW.resize(got);
            std::string narrow = winutils_detail::encodeAcp(shortW);
            if (!narrow.empty() && !winutils_detail::hasNonAscii(narrow)) {
                if (dbg)
                    fprintf(stderr, "[PATH] 8.3: %s\n", narrow.c_str());
                return narrow;
            }
        }
    }

    // 短路径不可用（卷上未启用 8.3，如本次实测的 D: 卷）：osgDB 3.6 按 UTF-8
    // 解释窄字符路径（OSG_USE_UTF8_FILENAME 构建），给 ACP 会 file not found
    std::string utf8Path = winutils_detail::encodeUtf8(wpath);
    if (!utf8Path.empty()) {
        if (dbg)
            fprintf(stderr, "[PATH] utf8: %s\n", utf8Path.c_str());
        return utf8Path;
    }
    std::string acpPath = winutils_detail::encodeAcp(wpath);
    return acpPath.empty() ? path : acpPath;
}

/**
 * 把路径转成 UTF-8 窄字符串，供 tinygltf 这类内部按 UTF-8 解释窄字符的库使用。
 *
 * tinygltf 在 Windows 上用 UTF8ToWchar() 直接把窄字符串当 UTF-8 转宽字符，
 * 拿 CP936 字节会转出乱码路径 → WriteGltfSceneToFile 返回 false（写不出 GLB）。
 * main(argc, argv) 拿到的是 ACP 字节，所以这里按 ACP 解码再编码成 UTF-8。
 */
inline std::string toUtf8Path(const std::string& path) {
    if (path.empty() || !winutils_detail::hasNonAscii(path)) return path;
    if (GetACP() == CP_UTF8) return path; // 进程字节已经是 UTF-8
    std::wstring wAcp = winutils_detail::decode(CP_ACP, 0, path);
    if (wAcp.empty()) return path;
    std::string u8 = winutils_detail::encodeUtf8(wAcp);
    return u8.empty() ? path : u8;
}

#else
// 非 Windows 平台：路径直接透传
inline std::string toShortPath(const std::string& path) { return path; }
inline std::string toUtf8Path(const std::string& path) { return path; }
#endif
