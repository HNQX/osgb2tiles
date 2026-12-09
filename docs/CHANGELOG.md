# 变更记录

## v2.1-fork（本分支）

基于上游 `VillageMoonlight/OSGB-3DTiles` v2.1（MIT，见 `LICENSE`）的 Windows 分支，聚焦"能编译、能跑、中文不出错"。

### 修复：`--format glb` 却请求 `.b3dm`

- `TopLevelMerger.cpp` 在生成 `top/tileset.json` 时把模型路径写死为 `.b3dm`，与 `--format glb` 实际写出的 `.glb` 不符 → 浏览器 404。
- 现在块级 `tileset.json` 与 top 层都跟随 `--format`（`.b3dm` / `.glb` 一致）。
- 旧输出的救急办法：把 `top\tileset.json` 里的 `.b3dm` 替换成 `.glb`。

### 修复：中文路径（数据目录 / 输出目录）不可用

三层根因，全部解决：

1. **进程启动**：无 UTF-8 manifest 时 `main(argc, argv)` 拿到的是 CP936 字节。
2. **读入侧** `WinUtils.h::toShortPath()`：原来只按 UTF-8 解码，中文变乱码。
   现改为「UTF-8 / 当前 ANSI 双解码 + `GetFileAttributesW` 校验真实存在者」，
   有 8.3 短名优先用短名，否则回退 **UTF-8**（OSG 3.6 按 `OSG_USE_UTF8_FILENAME` 解释窄路径）。
3. **写出侧** `tinygltf`：`WriteGltfSceneToFile` 内部用 `UTF8ToWchar()` 把窄字符串当 UTF-8 转宽字符，
   传 CP936 路径必然打开失败 → 全部 `Failed to write GLB`、`总转换节点: 0`。
   新增 `WinUtils.h::toUtf8Path()`（ACP → UTF-8，`GetACP()==CP_UTF8` 时透传），
   在 `GlbWriter.cpp`、`TopLevelMerger.cpp` 三处 GLB 写出点包裹。

### 新增：GitHub Actions 自动编译 + 滚动 Release

- `.github/workflows/build.yml`：Windows x64、vcpkg "固定 baseline + 二进制缓存"、NMake 编译、打包、更新 `latest` Release。
- 替换上游 `release.yml`（仅 tag 触发、三平台矩阵，其中 Linux/macOS 与本项目 `osgb_viewer`（Win32）不匹配）。

### 新增：可移植离线编译包

`OSGB-3DTiles-portable`：`1-run\`（免安装运行）+ `2-src\`（源码 + 精简 vcpkg + 预编译 `vcpkg_installed`）+ 文档。
不联网、不重编第三方库，一键 `build.cmd` 出 exe。

### 文档

`docs/使用说明.md`、`docs/BUILD_WINDOWS.md`、`docs/DEPENDENCIES.md`、`docs/CI.md`、`docs/中文路径说明.md`、`docs/PORTABLE_PACKAGE.md`。

---

## 上游 v2.1

见上游仓库：<https://github.com/VillageMoonlight/OSGB-3DTiles>
