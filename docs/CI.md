# GitHub Actions 自动编译与发布

工作流文件：`.github/workflows/build.yml`（替换了上游只在打 tag 时跑的三平台 workflow）。

## 触发条件

| 事件 | 行为 |
|---|---|
| 推送到 `main` | 编译 → 内置便携 Python → 上传 artifact → **更新滚动 Release `latest`** |
| 推送 `v*` 标签 | 编译 → 内置便携 Python → 上传 artifact → **更新滚动 Release `latest`**（标题带标签名） |
| 手动 `workflow_dispatch` | 编译 → 内置便携 Python → 上传 artifact → **更新滚动 Release `latest`** |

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
5. CMake 配置（**Ninja** + Release，runner 自带；不用 NMake 以免与多配置输出目录冲突）→ `cmake --build` → 冒烟测试（`--help`、`proj.db`、`osgPlugins-*`）。
6. 用官方 Python 3.12.10 安装器在 runner 上铺出便携运行时，`pip install -r requirements-gui.txt`（pyproj），自检 `tkinter` / `pyproj`。
7. 打包 `build\bin` + `gui\` + `python\` + `osgb2tiles_gui.py` + 图标 + `docs\使用说明.md` → `osgb2tiles-win64.zip` + `.sha256`。
8. `actions/upload-artifact@v4` 保留 30 天。
9. 独立 `release` job（ubuntu-latest，`needs: windows`）下载 artifact，`gh release` 更新 `latest`：
   标题带时间与提交号（标签构建带标签名），附件 `--clobber` 覆盖；并发组 `release-latest-update`
   全局串行，main 推送与打标签并行构建时排队更新，避免 zip / sha256 交叉覆盖。

## 耗时预期

| 场景 | 耗时 |
|---|---|
| 首次（冷缓存） | 60–90 分钟（vcpkg 首次要编 gdal + osg + ktx + draco） |
| 之后（命中二进制缓存） | 5–10 分钟 |
| 只改业务源码 | 3–5 分钟（依赖走缓存；不同运行之间无增量，每次全量重编业务代码） |

> 依赖未变时请**不要改动 `vcpkg.json`**：缓存 key 由 `hashFiles('vcpkg.json')` 计算，一改就冷编译。

## 产物与下载地址

- Release 页：`https://github.com/HNQX/osgb2tiles/releases/tag/latest`
- 固定下载链接（每次推送覆盖，地址不变）：
  `https://github.com/HNQX/osgb2tiles/releases/latest/download/osgb2tiles-win64.zip`
- 校验：同页 `osgb2tiles-win64.zip.sha256`。
- 每次运行的临时产物：Actions → 该次运行 → Artifacts（30 天）。

## 想出新版本号怎么办

- **滚动 latest（当前策略）**：地址固定，永远是最新一次完成的构建（main 推送 / `v*` 标签 / 手动触发）。
- 想留历史版本：`git tag v1.0.5 && git push origin v1.0.5`，会重跑一次编译并更新 `latest`（标题带标签名）。
  若要"每个 tag 各自一个 Release"，把 `release` job「更新滚动 Release」步骤里的 `$tag` 改成 `$env:GITHUB_REF_NAME` 即可。

## 常见失败排查

| 阶段 | 现象 | 处理 |
|---|---|---|
| vcpkg 准备 | `git fetch ... 失败` | baseline 提交号与 `vcpkg.json` 不一致，或网络抖动，重跑 |
| 配置 | `error: Invalid triplet name` | PowerShell 里 `-DNAME=$env:X` 未加引号导致变量不展开，务必用引号包住整个参数 |
| 配置 | `vcpkg install` 报 port 编译失败 | 看日志定位具体 port；可临时 `-DVCPKG_BINARY_SOURCES=clear` 重试 |
| 配置 | `find_package(OpenSceneGraph)` 失败 | vcpkg 安装未完成，检查配置步骤是否提前退出 |
| 编译 | ninja 报错 | 见 BUILD_WINDOWS.md 常见坑 |
| 打包 | `Compress-Archive` 报路径过长 | 已用 `dist\osgb2tiles-win64` 短路径，若改目录名请保持短 |
| Python | 安装器退出码非 0 / pip 失败 | 检查 python.org 下载与网络；重跑。便携 Python 目标目录为工作区 `python\`，不应提交进 Git |
| 发布 | `gh release ...` 403 / 下载 artifact 失败 | 确认 `release` job 有 `permissions: contents: write` 与 `actions: read` |
| 发布 | `gh` 报 `not a git repository` | `release` job 无 checkout，须设置 `GH_REPO: ${{ github.repository }}` |

## 运行环境

- `runs-on: windows-2022`（**不要用 `windows-latest`**：现在会落到 VS2026 预览镜像，vcpkg baseline 与 MSVC 14.5x 组合未经验证）。
- 生成器用 **Ninja**：单配置，`CMAKE_RUNTIME_OUTPUT_DIRECTORY=build/bin` 直接生效；
  换成 "Visual Studio 17 2022" 多配置时产物会跑到 `build/bin/Release`，与本项目的部署规则（把插件/proj 拷到 `build/bin`）不一致。
- 并发组按 `github.ref` + `github.event_name` 划分：main 推送的并行构建会互相取消（省 CI 分钟）；标签构建与手动构建各自独立分组、排队跑完，**不会取消进行中的推送构建**（dispatch 的 `github.ref` 同样是 `refs/heads/main`，只按 ref 分组会误取消）。Release 更新由 `release` job 的并发组 `release-latest-update` 全局串行，不会互相覆盖附件。改完文档别急着连推，等当前构建跑完。

> AI生成
