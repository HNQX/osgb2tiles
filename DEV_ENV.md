# OSGB-3DTiles 开发环境速查

## 关键路径

| 项目 | 路径 |
|------|------|
| 项目根目录 | `C:\Users\WORK\Documents\GitHub\osgb2tiles` |
| **编译输出 exe** | `build\bin\osgb2tiles.exe` |
| **自包含运行目录** | `build\bin\` （**完全自包含，无需系统环境变量**）|
| ↳ 所有 Release DLL | `build\bin\*.dll`（90 个，含 OSG/GDAL/WebP 等）|
| ↳ OSG 读取插件 | `build\bin\osgPlugins-3.6.5\`（91 个，含 osgdb_osg.dll 等）|
| ↳ PROJ 数据库 | `build\bin\proj\proj.db`（坐标转换数据库）|
| ↳ GDAL 数据 | `build\bin\gdal-data\`（169 个数据文件）|
| vcpkg 根目录 | `C:\vcpkg`（manifest 模式，依赖写在 `vcpkg.json`）|
| vcpkg 安装的 DLL 源 | `build\vcpkg_installed\x64-windows\bin\` |
| VS 编译器环境脚本 | `C:\Program Files (x86)\Microsoft Visual Studio\2019\BuildTools\VC\Auxiliary\Build\vcvars64.bat` |

---

## 重新编译（修改 C++ 源码后）

```cmd
:: 在项目根目录的 PowerShell 中执行：
cmd /c "call `"C:\Program Files (x86)\Microsoft Visual Studio\2019\BuildTools\VC\Auxiliary\Build\vcvars64.bat`" && cd build && nmake /S"
```

> **注意**：cmake 不在系统 PATH，但 build 目录已有 CMakeCache.txt，直接用 nmake 增量编译即可，无需重新 cmake configure。
> 若修改了 CMakeLists.txt 或 vcpkg.json（如新增依赖），需先重新 configure：
> ```cmd
> cmd /c "call `"...\vcvars64.bat`" && cmake -S . -B build -DCMAKE_TOOLCHAIN_FILE=C:/vcpkg/scripts/buildsystems/vcpkg.cmake -DVCPKG_TARGET_TRIPLET=x64-windows -DCMAKE_BUILD_TYPE=Release"
> ```

---

## 新增 vcpkg 依赖后的 DLL 部署

新增依赖并重编后，把新 DLL 也复制到 `build\bin\`：

```powershell
# 示例：复制所有 webp 相关 DLL
Get-ChildItem "build\vcpkg_installed\x64-windows\bin" -Filter "*.dll" |
  Where-Object { $_.Name -match "关键词" } |
  ForEach-Object { Copy-Item $_.FullName "build\bin\" -Force }
```

---

## 启动 GUI

```powershell
cd C:\Users\WORK\Documents\GitHub\osgb2tiles
python osgb2tiles_gui.py
```

GUI 会自动使用 `build\bin\osgb2tiles.exe`（优先），找不到时用同目录的 exe。

---

## 常见错误排查

| 错误 | 原因 | 解决 |
|------|------|------|
| 退出码 `3221225781` (0xC0000135) | DLL 缺失 | 检查 `build\bin\` 是否有所有依赖 DLL |
| `cmake 不是内部命令` | cmake 不在 PATH | 用上述完整 `cmd /c "call vcvars64 && nmake"` 命令 |
| `vcpkg install` 报错 manifest mode | vcpkg 为 manifest 模式 | 修改 `vcpkg.json` 后直接跑 cmake configure，自动安装 |
| GUI 找不到 exe | exe 不在 `build\bin` 或同目录 | 确保编译后 exe 在 `build\bin\osgb2tiles.exe` |

---

## 源码结构

```
src/
├── Config.h              # 所有配置项（含 Transform7P 结构体）
├── main.cpp              # CLI 入口、loadJsonConfig、线程调度
├── GeometryConverter.cpp # ENU→ECEF + Bursa-Wolf 七参数变换
├── TextureProcessor.cpp  # JPEG / PNG / WebP 纹理编码
├── GlbWriter.cpp         # 写出 GLB / B3DM 文件
├── TilesetBuilder.cpp    # 生成 tileset.json
├── OsgbReader.cpp        # 读取 OSGB 几何/纹理
├── OsgbMetaReader.cpp    # 读取元数据坐标（GDAL/GK）
└── MeshSimplifier.cpp    # meshoptimizer 网格简化
```

---

## GUI 打包为单文件 EXE（PyInstaller）【已弃用】

> **已弃用，不要按此操作。** `osgb2tiles_gui.spec` 从未提交入库（仓库与全历史均查无此文件），
> 因此 `pyinstaller --clean osgb2tiles_gui.spec` 无法执行，`osgb2tiles_gui.exe` 也从未存在。
>
> **替代方案**：CI 已在便携包内内置 Python 3.12.10（含 tkinter / pyproj），
> 解压后双击 `启动PythonGUI.cmd` 即运行完整 GUI，无需打包单文件 exe。
> 见 `docs/使用说明.md`、`docs/BUILD_WINDOWS.md`。

<details>
<summary>历史做法（仅存档，已失效）</summary>

```powershell
pyinstaller --clean osgb2tiles_gui.spec
# 输出：dist\osgb2tiles_gui.exe（约 17 MB，含 Python 运行时 + pyproj）
# 打包完成后同步到 build\bin\：
Copy-Item "dist\osgb2tiles_gui.exe" "build\bin\osgb2tiles_gui.exe" -Force
Copy-Item "osgb2tiles_gui.ico"     "build\bin\osgb2tiles_gui.ico"  -Force
```

原说明（依赖已丢失的 `.spec`）：配置 pyproj + PROJ 数据库（七参数坐标转换必需）、
`console=False` 不显示控制台黑窗、排除 matplotlib/numpy/torch 等无关大库以保持体积最小。

</details>

---

## 打包 Windows 安装包（Inno Setup）【已弃用】

> **已弃用，不要按此操作。** 安装包不在自动发布链路内，CI 从不调用 ISCC。
> `osgb2tiles_setup.iss` 仅作历史遗留保留在仓库根，文件头已列明全部阻塞点：
> 缺 `osgb2tiles_gui.spec`（无法生成 GUI exe）、缺 `vcredist_x64.exe`、
> 源路径依赖本机 `build\bin\`、图标位置不符。（版本号已统一为 `2.2`，不再是阻塞点。）
>
> **替代方案**：直接分发 CI 便携包 `osgb2tiles-win64.zip`（固定下载地址见 README）。
> 若将来确实需要安装器，应改为打包便携包内容（含 `python\`）、
> GUI 入口指向 `启动PythonGUI.cmd`，而不是恢复 PyInstaller 单文件 exe 路线。

<details>
<summary>历史做法（仅存档，已失效）</summary>

ISCC.exe 为用户级安装、不在 PATH，需写全路径（旧开发机路径已失效，按本机实际安装位置替换）：

```powershell
& "<本机 Inno Setup 6>\ISCC.exe" "osgb2tiles_setup.iss"
# 曾输出：dist\OSGB2Tiles_v2.2_Setup.exe（约 70 MB）
```

打包来源 `build\bin\`（含 GUI/CLI exe、所有 DLL、vcredist）。

</details>

---

## 完整发布流程（修改代码后）

发布由 GitHub Actions 完成，不再手工打包安装器：

| 步骤 | 操作 | 说明 |
|------|------|------|
| 1 推送 main | `git push origin main` | 触发 CI 编译 + 打包（产物在 Actions Artifacts，30 天保留） |
| 2 打版本标签 | 双击仓库根 `发布新版本.bat`，输入 tag / Token / 可选代理 | 创建并推送附注 tag，触发同款构建 |
| 3 建 Release | Releases → Draft a new release 选该 tag，从 Artifacts 上传 `osgb2tiles-win64.zip` + `.sha256`，勾选 Latest | 正式发布；`releases/latest` 固定下载地址指向最新正式版 |

- 手动重跑：Actions 页面 `workflow_dispatch`，或 `gh workflow run "Windows Build & Release"`。
- 并发行为：main 推送互相取消；标签与手动构建各自独立分组、排队跑完。详见 `docs/CI.md`。
- 本机编译注意：`build_main.bat` / `build_gdal_tools.bat` / `run_convert.bat` 仍硬编码旧开发机路径（`C:\Users\hubiao\...`）与 VS2019 NMake 环境，在本机不可直接运行；CI 用 Ninja + `windows-2022`，本机复现编译见 `docs/BUILD_WINDOWS.md`。分发一律以 CI 产物为准。

> 旧四步手工流程（编译 C++ → PyInstaller 打包 GUI → 同步到 `build\bin` → ISCC 打安装包）已弃用，见上两节。

> AI生成
