# 变更记录

### 修复：日志宏与 Windows SDK `ERROR` 宏冲突导致 CI 编译失败

- 现象：CI #36（8f7c21d）在「编译」步骤失败，首个报错位于 `OsgbReader.cpp:100`
  （C2589 'constant': illegal token on right side of '::'）。
- 根因：日志级别预判优化（0000485）把 `LogLevel::ERROR` 写进了 `LOG_ERROR`
  宏体。wingdi.h——OSG 头链引入 windows.h 时携带——定义了 `#define ERROR 0`；
  翻译单元在包含 OSG 头之后展开 `LOG_ERROR`，`LogLevel::ERROR` 被预处理替换为
  `LogLevel::0`，语法崩溃。旧版宏体只调用小写成员函数 `error()`，从不出现
  `ERROR` 字面量，故从未触发。
- 修复：`LogLevel` 枚举成员统一改名 `DBG / INF / WRN / ERR`（`DEBUG` 一并
  避开，防不同 SDK 环境同型问题）；`LOG_*` 宏体与全部引用点同步更名，与
  include 顺序无关；日志输出标签字符串（ERROR/DEBUG/...）保持不变。
  顺带修正：`log()` 内 urgent 判定恢复为 `>= WRN`（WARN 与 ERROR 都立即刷出）。

### 修复：b3dm 输出在 Cesium 中整体立起 90°（轴向预旋转缺失）

- 现象：v2.3.2 及之前版本以默认 b3dm 格式输出时，Cesium 中城市平面竖立
  成"墙"（整体多旋转 90°）；独立 .glb 输出正常（因其已带 Z-up→Y-up
  预旋转矩阵）。
- 根因：写出端两处（`GlbWriter`、`TopLevelMerger::writeMergedTile`）的旧
  注释判断「b3dm 内嵌 glTF 按规范是 Z-up，不能加旋转」为误读。glTF 装在
  b3dm（3D Tiles 1.0）还是独立 .glb（1.1）里，对 Cesium 而言都是 Y-up：
  CesiumJS（含 1.97+ ModelExperimental，实测 1.147）在
  `tileset.asset.gltfUpAxis` 缺省时一律按 Axis.Y 解读内容并施加
  Y-up→Z-up 变换。Z-up 顶点无预旋转 → 被多转 90° → 立起。
- 修复：两条写出路径统一加绕 X 轴 -90° 预旋转（与独立 glb 既有做法一致），
  先把 Z-up 顶点转成 Y-up，与 Cesium 的变换抵消。
- 既有 b3dm 数据不重转的应急方案：在根 tileset.json 的 `asset` 中加
  `"gltfUpAxis": "Z"`（Cesium 读取该字段可改变所有内容的 up 轴解读，
  2026-12-16 对 dao1 数据集实测有效）。注意该字段与预旋转互斥：带预旋转的
  新数据不要再加此字段，否则反向立起。

### 性能优化：日志/界面管道不再拖慢转换（CPU 占用低根因）

- 现象：开启详细日志时，PowerShell GUI 进程占满 ~1 个逻辑核，
  `osgb2tiles.exe` 平均仅 4%~9% CPU、经常等待。
- 根因一（PowerShell GUI，`gui/Osgb2TilesGUI.ps1`）：`Pump-Stream` 用
  `-join $buf[0..($n-1)]` 逐字符走 PowerShell 数组索引（8192 字符/块，
  极慢），且 `Add-Log` 每条日志都 `AppendText + SelectionStart +
  ScrollToCaret`，界面消化不过来，管道背压反过来卡住转换进程。
  - 修复：改用 `[string]::new($buf, 0, $n)` 零拆分取子串；日志先写入
    `StringBuilder`，每个 Timer Tick（300ms）批量 `AppendText +
    ScrollToCaret` 一次；日志超过 80 万字符时保留后半 40 万字符。
- 根因二（转换器，`src/Logger.h`）：每条日志都在全局 `mutex` 内直接
  `fprintf(stdout) + fflush()`。管道写满时阻塞持锁线程，所有打印线程
  连带停摆；DEBUG 关闭时 LOG 宏仍拼接字符串。
  - 修复：改为每线程内部缓冲（64KB 或 100ms 批量刷出，WARN/ERROR 立即刷），
    换出缓冲后再写，不持锁做 I/O；宏先判断级别，关闭时零字符串开销。
    进程退出时显式 flush。
---

### 修复：UASTC KTX2 编码内部线程竞态导致偶发整体挂死

- 现象：v2.3.1 全量转换（科学岛数据 355 块，`--threads 8`，`--ktx2-mode
  uastc`）在收尾阶段单块挂死：最后一块约 5 万次纹理编码中的 1 次
  `ktxTexture2_CompressBasisEx` 永不返回，该块 Stage3 future 永不完成、
  tileset.json 不写；其余 354 块照常完成后主进程永久等待。挂死时全进程
  零 CPU、输出零写入，过程中可观测一个 basisu 内部线程从创建起无调度。
- 根因：`bp.threadCount = isUastc ? 2u : 1u`——UASTC 模式让 libktx/basisu
  每次编码使用 2 个内部线程，其内部 job 分发存在极小概率唤醒丢失；多个
  外层瓦片线程并发编码时触发。
- 修复：UASTC 也固定 `threadCount = 1`。并行度完全由外层瓦片线程提供
  （与 ETC1S 既有策略一致），单次编码内部无线程、竞态路径不存在；外层
  8 线程已吃满 CPU，无吞吐损失。
- 数据侧拼救：同参数的完整产出可按缺失文件拼回（缺 glb + 块 tileset.json
  + 根 tileset.json + top/），引用均为相对路径，已实测拼接后 357 个
  tileset / 42730 个资产全部可达。

### 性能优化：Block 级并行 + 根合并提取缓存

- 背景：实测 42,541 文件 / 13.99 GB 的多块数据（科学岛），8 线程跑 48.5
  分钟全程平均 CPU 仅 0.54 核——单块流水线的 Stage1 读取（小文件顺序
  打开 + OSGB 反序列化）是串行喂料口，Stage2/Stage3 大部分时间在等料。
- **Block 级并行**（`main.cpp`）：多个根块并发进入流水线（≥8 线程 2 块
  并发、≥16 线程 4 块；单块或 <8 线程保持串行，行为与旧版一致）。每块
  Stage2/Stage3 工作数取 `poolThreads/并行块数`，Stage3 总数恒 ≤ 池线程
  数。共享 ThreadPool 只承载 Stage3——Stage3 仅消费各自块的队列、不等待
  其他池任务，无死锁环；读取并发安全（OSG DatabasePager 本身即多线程
  readNodeFile 设计，Registry 有内部锁）。并行前串行预热读一个根文件，
  提前完成 osgb 插件加载。块级异常在线程内捕获，不再拖垮整批。
  队列容量与内存占用与串行版持平（每块 worker 减半 × 2 块）。
- **根节点合并提取缓存**（`TopLevelMerger`）：合并树自底向上每层重组多
  个块，旧实现逐层重新读盘解析每个块根 glb（356 块 × ~6 层 ≈ 2000 次
  tinygltf 解析 + Draco 解码 + JPEG 解码）。现在按 `rootTilePath` 缓存
  提取结果（含纹理预缩 256x256，与 atlas 槽位口径一致；提取失败负缓存），
  每块只解码一次。实测科学岛数据合并阶段 7.5 分钟（190 个 Top*.glb），
  预计降至约 2 分钟。注意 atlas 像素由旧「每次最近邻」变为「一次双线
  性」，远景观感无差异。

### 修复：`--format glb` 在 Cesium 中躺倒 90°（轴向口径）

- 顶点保持本地 ENU（Z-up，米），而 glTF 2.0 规定 Y-up；3D Tiles 1.1 直挂
  .glb 时 Cesium 会对内容施加 Y-up→Z-up 变换，导致 Z-up 内容被多转 90°。
  实测旧产物：glb 节点 `matrix` 为空，POSITION 包围盒最小延展轴为 Z。
- 现在独立 .glb 的根节点写入绕 X 轴 -90° 旋转矩阵（列主序
  `1,0,0,0, 0,0,-1,0, 0,1,0,0, 0,0,0,1`），先把内容转成 Y-up，与 Cesium
  的变换抵消，净结果仍与 tileset.json 的 Z-up 包围盒一致。
- **b3dm 不受影响**：3D Tiles 1.0 规定内嵌 glTF 就是 Z-up，加旋转反而会
  倒置。`GlbWriter::writeGlb` 以 `glbData == nullptr` 区分独立 glb 与
  b3dm 内存序列化，仅前者加旋转。
- `TopLevelMerger::writeMergedTile` 有独立的 glTF 写出路径，同步按输出
  扩展名处理；`extractFromTile` 直接读 POSITION 原始数据、不应用源节点
  变换，故不会双重旋转。
- 顺带修正 glb 内 `asset.generator` 由 `"osgb2tiles 1.0"` 改为 `"2.2"`
  （上次版本号统一遗漏此处）。
- 验证：旋转矩阵数值校验通过（Z-up→Y-up、Cesium 转回 Z-up、东/北方向
  不变、行列式 +1、正交）；b3dm 路径未加旋转。姿态仍需 Cesium 真机确认。

### 修复：大疆智图（DJI Terra）目录布局被误判为多个根块

- 大疆智图输出以 `Block.osgb` 为整棵 PagedLOD 树的唯一根，同目录散放的
  `<taskid>4.osgb`、`<taskid>40.osgb` … 与各子目录都是它的子孙节点。
  旧扫描逻辑把「输入目录下散放的每个 .osgb」都当成独立根块，实测一份
  1170 个 .osgb 的数据被识别成 **94 个根块**，同一份几何被重复转换。
- 更严重的后果：输出子目录名取「根文件的父目录名」，那 85 个散放文件的
  父目录相同，于是全部写进同一个 `Data/<taskid>/`，`tileset.json` 被反复
  覆盖（实测从 532 B 被覆写成 383 KB），产物残缺、全局 tileset 指向错误。
- 现在 `OsgbReader::scan` 识别到目录内存在 `Block.osgb` 即以它为该目录唯一根，
  其余条目交给 PagedLOD 遍历。**输入目录直接指大疆原始目录即可**，无需改名
  或建目录联接。ContextCapture 一层/两层布局行为不变（回归 6/6 通过）。
- 输出目录名改为以根文件 stem 为基名并保证全局唯一（重名时回退
  「父目录名_基名」与递增序号），彻底消除撞名；ContextCapture 下 stem 与
  父目录名本就一致，行为不变。
- 连带修复：根节点合并原先按「目录名」拼根瓦片文件名
  （`Data/<dir>/<dir>.glb`），而实际文件名取自根文件 stem（大疆为
  `Block.glb`），多块大疆数据会找不到文件。改由 `processBlock` 记录
  `BlockResult::rootTilePath` 真实路径，合并直接取用。

### 3D Tiles 版本声明随输出格式切换

- `--format glb`（tileset.json 直挂 .glb，属 3D Tiles 1.1 用法）现在声明
  `asset.version = "1.1"`；`--format b3dm` 保持 `"1.0"` 不变，兼容性优先。
- 不再输出 `asset.gltfUpAxis`：该字段是 1.0 容器时代（内嵌 glTF 规定 Z-up）的
  过渡字段，glTF 2.0 自身即 Y-up。块级 / 全局 / top 三层 tileset.json 同步
  （`main.cpp`、`TopLevelMerger.cpp`；`TilesetBuilder.cpp` 为未接线的旧代码，一并对齐）。
- 轴向后续：glb 内容顶点为本地 ENU（Z-up）且 glb 节点原无旋转矩阵，
  `--format glb` 在 Cesium 中会躺倒 90°，已在上一条「轴向口径」修复中
  为独立 glb 节点加入 X 轴 -90° 旋转（b3dm 按规范就是 Z-up，不受影响）。

### 默认参数调整（默认值即“最合适”组合）

| 参数 | 旧默认 | 新默认 | 理由 |
|---|---|---|---|
| `--threads` | `4` | **`8`** | 典型 8 核机器一开头就跑满；仍支持 `0`=自动 |
| `--tex-format` | `ktx2` | **`jpg`** | 编码最快（330 MB ≈ 50 s）、兼容性最好 |
| `--ktx2-mode` | `etc1s` | **`uastc`** | 选 KTX2 时不再默认进最慢档 |
| `--compress-tex` | `false` | **`true`** | 否则 `--tex-format` 形同虚设 |
| `--ktx2-mipmaps` | `true` | **`false`** | libktx 4.x 下该开关根本不能用（恒为 KTX_FALSE），避免误导 |

同时两套 GUI（Python / PowerShell）的默认值、下拉框默认项、线程数范围同步。

### 修复：WebP 纹理在 Cesium 里不显示

- `GlbWriter` 只处理了 `image/ktx2`，`image/webp` 既没声明 `EXT_texture_webp`
  也没写 `texture.extensions`，导致 Cesium 识别不到贴图格式（不报错，只是白模）。
- 现在输出 webp 时会声明 `EXT_texture_webp` 并在 texture 上写扩展（`source` 回退保留）。

---

## 性能优化：转换速度（本分支）

### 修复：KTX2 / ETC1S 编码被全局锁串行化（最大瓶颈）

- 旧实现 `TextureProcessor::encodeKtx2Raw()` 用一把 `static std::mutex` 把所有
  ETC1S 编码串行化，**`--threads` 对纹理压缩完全无效**（N 线程里只有 1 个在干活）。
- 现在改为「并发度 = 线程数」的计数信号量（`ConcurrencyLimiter`）：既保留并行，
  又不会超订 CPU；单张纹理内部 `threadCount` 固定为 1（ETC1S）/ 2（UASTC），
  避免“外层 N × 内层 N”的线程抢占。

### 修复：每个 `.osgb` 被完整解析两次

- 旧 `processBlock()` 先 `buildOsgbTree()` 递归 `readNodeFile` 整棵树（只为拿 bbox
  和 PagedLOD 子引用），随后 reader 线程又读一遍同一个文件。
- 现在合并为一次读取：Stage1 读取线程同时产出瓦片树结构和转换作业（同一份
  `osg::Node` 直接交给 Stage2），并用 `subtreeCache` 去重（PagedLOD 是 DAG，同一
  子文件常被多个父节点引用）。`buildOsgbTree()` 已删除。

### 修复：GUI 无条件加 `--verbose`

- `osgb2tiles_gui.py` 原来固定拼 `--verbose`，每个节点都刷 DEBUG 日志，且经 Python
  逐行读管道。现在改为跟随界面“详细日志”勾选项（默认关闭）。
- `gui/Osgb2TilesGUI.ps1`（另一套 PowerShell 界面）同理：`$chkVerbose.Checked`
  默认值从 `$true` 改为 `$false`。

### 其他

- GUI 线程数默认值改为 `0`（自动 = 用满所有核），下拉框新增 `0` 选项。
  `gui/Osgb2TilesGUI.ps1` 的 `numThreads` 取值范围也改为 `0-64`，默认 `0`。
- KTX2 面板增加 ETC1S/UASTC 速度提示，切换模式即时刷新。

---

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

> AI生成
