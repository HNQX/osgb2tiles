# Windows 编译指南

三条路，按需要选：

| 方式 | 适用场景 | 首次耗时 | 需要联网 |
|---|---|---|---|
| A. GitHub Actions | 本机编译吃力、想要"提交即出新版" | 60–90 分钟（云端，不用管） | 云端需要 |
| B. 本机全量 vcpkg | 要改依赖、要调试第三方库 | 1–2 小时（只一次） | 需要（走代理） |
| C. 移植包离线编译 | 换电脑、无网络、只想快点出 exe | 1–3 分钟 | **不需要** |

---

## A. GitHub Actions（推荐）

推送 `main`、打 `v*` 标签或手动触发即编译，产物是一个 `osgb2tiles-win64.zip`（Actions Artifacts，30 天保留）；打 `v*` 标签时 CI 自动创建该版本号的正式 Release。详见 [CI.md](CI.md)。

---

## B. 本机全量编译

### 前置

| 工具 | 版本 | 说明 |
|---|---|---|
| Visual Studio | 2019 (16.x) 或 2022 (17.x) | 勾选「使用 C++ 的桌面开发」工作负载 |
| Windows SDK | 10.0.19041 以上 | VS 安装器里一起勾 |
| CMake | ≥ 3.20 | `pip install cmake` 或官网安装包 |
| Git | 任意 | vcpkg 需要 |
| vcpkg | 不限定版本 | `vcpkg.json` 的 `builtin-baseline` 会把依赖钉到固定提交 |

> 本机已验证：MSVC 14.29.30133（VS2019 工具集）。VS2022 的 14.3x/14.4x 亦可，代码为标准 C++17。

### 步骤

```bat
:: 1) 准备 vcpkg（任意目录，例如 C:\vcpkg）
git clone https://github.com/microsoft/vcpkg.git C:\vcpkg
C:\vcpkg\bootstrap-vcpkg.bat -disableMetrics

:: 2) 配置（首次会自动下载并编译全部依赖，1–2 小时）
cd /d <本仓库根目录>
cmake -S . -B build -G "NMake Makefiles" ^
  -DCMAKE_BUILD_TYPE=Release ^
  "-DCMAKE_TOOLCHAIN_FILE=C:/vcpkg/scripts/buildsystems/vcpkg.cmake" ^
  -DVCPKG_TARGET_TRIPLET=x64-windows

:: 3) 编译
cd build
call "C:\Program Files (x86)\Microsoft Visual Studio\2019\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
nmake
```

Release 配置会在编译器支持时启用 IPO/LTO（MSVC `/GL` + `/LTCG`），只影响 `osgb2tiles.exe`，不会启用特定 CPU 指令集。若链接时间过长或需对比，可在 CMake 配置时加 `-DOSGB2TILES_ENABLE_IPO=OFF`。

产物：`build\bin\osgb2tiles.exe`、`build\bin\osgb_viewer.exe`，以及自动部署到 `build\bin` 的：

- `osgPlugins-3.6.5\`（OSG 插件）
- `proj\`（`proj.db`）
- `gdal\`（GDAL 数据）
- 全部依赖 DLL 与 MSVC 运行库（由 `CMakeLists.txt` 的 POST_BUILD 规则完成）

> 网络受限时给 git/cmake/vcpkg 设置代理：`set HTTPS_PROXY=http://127.0.0.1:10808`。

### 常见坑

| 现象 | 原因 / 处理 |
|---|---|
| `link.exe` 报 `invalid argument` | **编译目录路径里含中文**。把仓库/构建目录换成纯 ASCII 路径（数据目录含中文没问题） |
| `nmake` 退出码 1，但日志只有 warning | PowerShell 把 cmd 的 stderr 当 NativeCommandError，看 `build\bin` 是否已生成 exe |
| `Could not find plugin to read objects` | `build\bin` 里缺 `osgPlugins-*`，检查 `VCPKG_INSTALLED_DIR` 是否指向真实安装目录 |
| `proj.db not found` | 缺 `build\bin\proj\proj.db`，同上 |
| PowerShell 脚本中文乱码 / 语法错误 | `.ps1` 必须存成 **UTF-8 带 BOM**（Windows PowerShell 5.1 按 ANSI 读无 BOM 文件） |

---

## C. 移植包离线编译（`OSGB-3DTiles-portable`）

包内已带 `vcpkg`（精简）与**预编译好的** `build\vcpkg_installed`（约 3.5 GB），不联网、不重编第三方库：

```bat
:: 双击即可，或命令行：
D:\DATA\QGIS\OSGB-3DTiles-portable\2-src\build.cmd
```

脚本做的事：

```bat
cmake -S OSGB-3DTiles-main -B build-new -G "NMake Makefiles" ^
  -DCMAKE_BUILD_TYPE=Release ^
  "-DCMAKE_TOOLCHAIN_FILE=..\vcpkg\scripts\buildsystems\vcpkg.cmake" ^
  -DVCPKG_MANIFEST_MODE=OFF ^
  "-DVCPKG_INSTALLED_DIR=<包>\2-src\OSGB-3DTiles-main\build\vcpkg_installed"

nmake
```

- `VCPKG_MANIFEST_MODE=OFF` 是关键：直接用包内已编译好的依赖，跳过 `vcpkg install`（不联网、不做 ABI 校验）。
- 编译完成后自动把新 exe 同步到 `1-run\`。
- 移植包结构见 [移植说明](PORTABLE_PACKAGE.md)。

> AI生成
