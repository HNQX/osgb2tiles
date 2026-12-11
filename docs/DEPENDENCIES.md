# 依赖清单（完整）

> 本文件记录**本分支已实测通过**的依赖组合，用于复现编译环境与分发运行时。
> 依赖由 vcpkg manifest 模式安装，版本由 `vcpkg.json` 的 `builtin-baseline` 提交
> `2b79905aad2ce7189465c685f90636347f3ba767` 锁定。

---

## 1. 构建机需要（系统级）

| 依赖 | 版本 | 必需 | 用途 |
|---|---|---|---|
| Windows | 10 x64 / 11 x64 | ✅ | 目标平台 |
| Visual Studio / Build Tools | 2019 16.x 或 2022 17.x | ✅ | MSVC x64 工具链（C++17） |
| MSVC 工具集 | 14.29（实测）/ 14.3x / 14.4x | ✅ | 编译 |
| Windows SDK | 10.0.19041+ | ✅ | `windows.h`、`dwmapi` 等 |
| CMake | ≥ 3.20（实测 3.29+） | ✅ | 生成 NMake 工程 |
| Git | 任意 | ✅ | vcpkg 拉取 ports/baseline |
| vcpkg | 由 baseline 决定 | ✅ | 依赖管理器 |

## 2. 直接依赖（`vcpkg.json` 声明）

| 包 | 版本 | features | 用途 |
|---|---|---|---|
| `osg` | 3.6.5 | `plugins` | OSG 读写 `.osgb`、场景图、`osgPlugins-3.6.5` |
| `gdal` | 3.12.4 | `tools`（含 recommended-features） | 坐标系转换（任意 SRS → WGS84） |
| `proj` | 9.9.0 | `net`, `tiff` | GDAL 的坐标引擎；运行时需 `proj.db` |
| `tinygltf` | 3.0.0 | — | 写出 GLB / 读回 GLB 做合并 |
| `nlohmann-json` | 3.12.0 | — | `tileset.json`、配置解析 |
| `meshoptimizer` | 1.3 | — | 网格简化 / 顶点重排 |
| `draco` | 1.5.9 | — | 几何 Draco 压缩（`--draco`，编译期 `HAVE_DRACO`） |
| `ktx` | 4.4.2 | — | KTX2 / Basis Universal 纹理压缩（`--compress-tex ktx2`，`HAVE_KTX`） |
| `libwebp` | 1.6.0 | `libwebpmux`, `nearlossless`, `simd`, `unicode` | WebP 纹理输出 |
| `stb` | 2026-08-02 | — | header-only JPEG/PNG 编解码 |
| `cxxopts` | 3.3.1 | — | 命令行参数解析 |

## 3. 主要传递依赖（由 vcpkg 自动解析，无需手动装）

`geos 3.15.1`、`libspatialite 5.1.0`、`sqlite3 3.54.1`、`libxml2 2.15.4`、`libkml 1.3.0`、
`hdf5 2.3.0`、`netcdf-c 4.9.3`、`curl 8.23.0`、`openssl 3.5.10`、`openjpeg 2.5.4`、
`libtiff 4.7.2`、`libjpeg-turbo 3.2.1`、`libpng 1.6.59`、`libgeotiff 1.7.4`、`zlib 1.4`、
`zstd 1.6.0`、`lz4 1.11.1`、`liblzma 5.8.5`、`bzip2 1.0.8`、`brotli 1.2.1`、`lerc 4.1.1`、
`qhull 8.0.2`、`pcre2 10.49`、`expat 2.11.0`、`libiconv 1.19.1`、`freexl 2.0.0`、
`uriparser 1.0.3`、`libgta 1.0.8`、`jasper 4.2.9`、`openjph 0.32.0`、`libaec 1.1.8`、
`openexr 3.5.5`、`imath 3.2.3`、`freetype 2.15.0`、`libsquish 1.15`、`nvtt 2.1.2`、
`giflib 6.1.3`、`minizip 1.4`、`libdeflate 1.27`、`libpq 18.4`、`boost-* 1.92.0`（headers）等。

> 完整列表见构建机上的 `build\vcpkg_installed\vcpkg\status`，或 CI 运行日志。

## 4. 运行时需要的文件（分发包内容）

> 下表针对 **CI 产出的便携包 `osgb2tiles-win64.zip`**（解压后为扁平目录 `osgb2tiles-win64\`）。
> 旧离线编译包的 `1-run\` / `2-src\` 布局与此不同，见 `docs/PORTABLE_PACKAGE.md`。

| 项 | 数量 | 缺失后果 |
|---|---|---|
| `osgb2tiles.exe` | 1 | — |
| `osgb_viewer.exe` | 1 | 无法预览 |
| `启动PythonGUI.cmd` + `osgb2tiles_gui.py` + `python\`（内置便携 Python） | 1 组 | 没有完整 Python GUI（推荐入口） |
| `启动GUI.cmd` + `Osgb2TilesGUI.ps1` | 2 | 没有轻量 PowerShell 界面（备用） |
| `*.dll`（顶层） | 61 | 启动即报「缺少 xxx.dll」 |
| `osgPlugins-3.6.5\` | 91 个文件 | `Could not find plugin to read objects` |
| `proj\`（含 `proj.db`） | 29 个文件 | `proj.db not found`、拿不到原点经纬度 |
| `gdal\` | 169 个文件 | GDAL 部分驱动缺失 |
| MSVC 运行库（`msvcp140*.dll` / `vcruntime140*.dll` / `concrt140.dll` / `vccorlib140.dll`，共 10 个） | 已含在上方 61 个 `*.dll` 内 | **目标机无需另装 VC++ 运行库**；若被误删则启动报 `0xC0000135` |

合计 **3710 个文件 / 185.7 MB**（解压后），发布 zip 约 **66.3 MB**。
其中 `python\` 约 3363 个文件 / 86 MB（内置便携 Python 3.12.10，本地解压实测）——
这是体积相比旧离线包口径（355 文件 / 99 MB）大幅增长的原因。

> 总数取自 CI「打包」步骤的实测输出（构建 #18，提交 `95ebe05`）。依赖或 Python 版本变化时会变，
> 以当次构建日志为准；包内 `BUILD-INFO.txt` 记录该包由哪次提交 / 哪次运行编译。

## 5. 校验依赖是否齐全

CI 便携包**不含** `verify.ps1`（该脚本属旧离线包，从未入库、CI 也不打包）。
在解压后的 `osgb2tiles-win64\` 目录内直接检查：

```powershell
Test-Path .\proj\proj.db                      # 必须 True
Test-Path .\osgPlugins-3.6.5\osgdb_osg.dll    # 必须 True（注册 .osg/.osgb 的读取插件）
(Get-ChildItem *.dll).Count                   # 应为 61
Test-Path .\python\pythonw.exe                # 必须 True（内置便携 Python）

# 便携 Python 与 GUI 依赖自检（CI 打包时已跑过同样检查）
.\python\python.exe -c "import tkinter, pyproj; print('python OK')"

# CLI 自检
.\osgb2tiles.exe --help
```

包内 `BUILD-INFO.txt` 可确认该包由哪次提交 / 哪次 CI 运行编译。

> AI生成
