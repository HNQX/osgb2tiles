# GitHub Actions 自动编译与发布

工作流文件：`.github/workflows/build.yml`（替换了上游只在打 tag 时跑的三平台 workflow）。

## 触发条件

| 事件 | 行为 |
|---|---|
| 推送到 `main` | 编译 → 上传 artifact → **更新滚动 Release `latest`** |
| 推送 `v*` 标签 | 同上（并发不取消，保证 tag 版一定跑完） |
| 手动 `workflow_dispatch` | 编译 → 上传 artifact（不更新 Release） |

## 干了些啥

1. `actions/checkout@v4` 取源码（仓库里不含任何二进制，约 1 MB）。
2. `ilammy/msvc-dev-cmd@v1` 载入 MSVC x64 环境（等价 `vcvars64.bat`）。
3. **把 vcpkg 钉到 `vcpkg.json` 里的 `builtin-baseline` 提交**再 bootstrap，保证依赖版本与本机一致：
   ```powershell
   git init $root; git -C $root remote add origin https://github.com/microsoft/vcpkg.git
   git -C $root fetch --depth 1 origin 2b79905a...
   git -C $root checkout --force FETCH_HEAD
   & $root\bootstrap-vcpkg.bat -disableMetrics
   ```
4. `actions/cache@v4` 缓存 vcpkg **二进制包**（`VCPKG_BINARY_SOURCES=clear;files,...`）。
   命中缓存时 gdal / osg / ktx 等不再重编。
5. CMake 配置（NMake Makefiles, Release）→ `cmake --build` → 冒烟测试（`--help`、`proj.db`、`osgPlugins-*`）。
6. 打包 `build\bin` + `gui\` + `docs\使用说明.md` → `osgb2tiles-win64.zip` + `.sha256`。
7. `actions/upload-artifact@v4` 保留 30 天；`gh release` 更新 `latest`（标题带时间与提交号，附件 `--clobber` 覆盖）。

## 耗时预期

| 场景 | 耗时 |
|---|---|
| 首次（冷缓存） | 60–90 分钟（gdal + osg + ktx + draco 全量编译） |
| 之后（命中二进制缓存） | 5–10 分钟 |
| 只改业务源码 | 3–5 分钟（依赖走缓存 + ccache 无，NMake 增量不跨运行） |

> 依赖未变时请**不要改动 `vcpkg.json`**：缓存 key 由 `hashFiles('vcpkg.json')` 计算，一改就冷编译。

## 产物与下载地址

- Release 页：`https://github.com/HNQX/osgb2tiles/releases/tag/latest`
- 固定下载链接（每次推送覆盖，地址不变）：
  `https://github.com/HNQX/osgb2tiles/releases/latest/download/osgb2tiles-win64.zip`
- 校验：同页 `osgb2tiles-win64.zip.sha256`。
- 每次运行的临时产物：Actions → 该次运行 → Artifacts（30 天）。

## 想出新版本号怎么办

- **滚动 latest（当前策略）**：地址固定，永远是最新一次 `main` 构建。
- 想留历史版本：`git tag v1.0.5 && git push origin v1.0.5`，同时会重跑一次编译并更新 `latest`。
  若要"每个 tag 各自一个 Release"，把 workflow 里 `Update rolling release` 步骤的 `$tag` 改成 `$env:GITHUB_REF_NAME` 即可。

## 常见失败排查

| 阶段 | 现象 | 处理 |
|---|---|---|
| vcpkg 准备 | `git fetch ... 失败` | baseline 提交号与 `vcpkg.json` 不一致，或网络抖动，重跑 |
| 配置 | `vcpkg install` 报 port 编译失败 | 看日志定位具体 port；可临时 `-DVCPKG_BINARY_SOURCES=clear` 重试 |
| 配置 | `find_package(OpenSceneGraph)` 失败 | vcpkg 安装未完成，检查配置步骤是否提前退出 |
| 编译 | `nmake` fatal error | 见 [BUILD_WINDOWS.md](BUILD_WINDOWS.md) 常见坑 |
| 打包 | `Compress-Archive` 报路径过长 | 已用 `dist\osgb2tiles-win64` 短路径，若改目录名请保持短 |
| 发布 | `gh release ...` 403 | 确认 job 有 `permissions: contents: write` |
