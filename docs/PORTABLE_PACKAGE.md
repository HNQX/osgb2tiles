# 可移植包结构（`OSGB-3DTiles-portable`）

```
OSGB-3DTiles-portable\            总 3.73 GB / 21536 文件
├─ START-HERE.txt                 入口：3 分钟上手（先看这个）
├─ verify.ps1                    完整性自检：必需文件 / DLL / 插件 / proj.db
├─ 清单.txt                       全量文件清单（相对路径 + 字节数），用于比对"有没有漏文件"
├─ 1-run\                        直接运行（免安装，99 MB / 355 文件）
│   ├─ osgb2tiles.exe            转换器（含 b3dm/glb 修复 + 中文路径修复）
│   ├─ osgb_viewer.exe           模型 / 3D Tiles 预览器
│   ├─ Osgb2TilesGUI.exe         图形界面
│   ├─ Osgb2TilesGUI.ps1         界面源码
│   ├─ 启动GUI.cmd               备用启动
│   ├─ 使用说明.txt              用户手册
│   ├─ *.dll                     60 个运行库
│   ├─ osgPlugins-3.6.5\         91 个文件，缺了报 "Could not find plugin"
│   ├─ proj\                     proj.db，缺了报 "proj.db not found"
│   └─ gdal\                     GDAL 数据，169 个文件
├─ 2-src\                        源码 + 离线编译环境
│   ├─ OSGB-3DTiles-main\        完整工程（源码约 0.3 MB + build\vcpkg_installed 3.5 GB 预编译依赖）
│   ├─ vcpkg\                    精简 vcpkg（scripts/ports/versions/triplets + vcpkg.exe，27 MB）
│   ├─ build.cmd                 一键编译（双击）
│   └─ build.ps1                 同上（PowerShell，UTF-8 BOM）
└─ 0-docs\                       文档
    ├─ 01-快速开始.md
    ├─ 02-移植到新电脑.md
    ├─ 03-依赖清单.md
    ├─ 04-中文路径说明.md
    ├─ 05-GitHub自动编译.md
    └─ 06-常见问题.md
```

## 为什么目录名是 `1-run` / `2-src` / `0-docs`

编译路径含中文会让 MSVC 的 `link.exe` 报 `invalid argument`。所以**包的目录名统一 ASCII**，
文档内容仍是中文。数据目录、输出目录不含此限制（可用中文）。

## 换电脑三步

1. 整个 `OSGB-3DTiles-portable` 拷过去（3.7 GB，建议用移动硬盘或局域网共享）。
2. 装 VS2019/2022（"使用 C++ 的桌面开发"）+ CMake。
3. 双击 `2-src\build.cmd`；产物 `2-src\OSGB-3DTiles-main\build-new\bin\osgb2tiles.exe`，并自动同步到 `1-run\`。

**全程离线**：`build.ps1` 用 `-DVCPKG_MANIFEST_MODE=OFF -DVCPKG_INSTALLED_DIR=<包>\2-src\OSGB-3DTiles-main\build\vcpkg_installed`
直接复用包内已编译好的依赖，不联网、不重编 gdal/osg。

## 只想运行，不想编译

直接用 `1-run\`（99 MB），可以把 `1-run` 单独拷走，不必带 `2-src`。

## 完整性自检

```powershell
powershell -ExecutionPolicy Bypass -File verify.ps1
```

输出示例：

```
[OK]   osgb2tiles.exe         1211392 字节
[OK]   proj\proj.db           真实存在
[OK]   osgPlugins-3.6.5       91 个文件
[OK]   DLL                    60 个
[OK]   2-src\vcpkg            vcpkg.exe 存在
[OK]   2-src\...\build\vcpkg_installed   已装依赖存在
结论：依赖完整，可运行 / 可编译
```

任一项 `[缺失]` 就说明拷贝过程中丢文件了，从源机按路径补齐即可。
