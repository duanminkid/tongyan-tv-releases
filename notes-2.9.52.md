# 瞳妍TV 2.9.52（versionCode 244）改动说明

对应四个反馈点。构建：`gradle --offline --max-workers=2 :app:testDebugUnitTest :app:lintRelease :app:assembleRelease` 全绿，产物 `app/build/outputs/apk/release/app-release.apk`，已归档 `bang/work/tongyan-tv-2.9.52.apk`（sha256 `e5cd7291c665dbf1cdfb048695a355729aa9344ca75394e8975a692bae761045`）。

## 1. 线路刷新与失效线路

- **根因一**：`SourceRefresh.java` 的核验总量上限原来是 `MAX_LIVE_ROUTES=48`，而判断条件是「快照已有行数 + 本轮通过行数 < 48」。快照攒满 48 条后 `while` 永不进入 —— 自动核验从此停摆，新线路再也进不来，老线路死了也没人补。已放宽到 480（每行几十字节）。
- **根因二**：线路只增不减。`applyLive()` 只 append，`liveSnapshot()` 只过滤 `blockedLiveRoutes()`，没有任何「连续失败就降级」的机制，所以列表里长期混着早已关站的地址。
- 新增 `RouteHistory.FAIL="route-failures"`：`fail()` 记连续失败次数（7 天过期），`failures()` 读；`record()` 出首帧就清零。`PlayerActivity.failLiveLine()` 在「放弃这条线路」（非 RETRY_SAME_LINE）时记一次。
- 「选择线路」弹框标签追加 `· 最近连不上`（≥2 次）/ `· 最近失败过`（1 次），用户不用一条条试。
- 直播页工具行新增 **刷新线路**（等价于源管理的「刷新直播与点播」，强制绕过 6 小时 / 20 分钟两道节流）。
- 源管理页底部状态行改为 `… · 上次核验 X 小时前，直播新增 N 条、点播新增 M 条`。

刷新机制（现状，未改）：
- 订阅清单 `catalog/latest.json`：成功 15 分钟 / 失败 2 分钟节流，`accept()` 拒绝 revision 回退。
- 线路核验 `SourceRefresh`：成功 6 小时 / 失败 20 分钟；空闲时由 `CachePolicy.refreshIdle` 跑，有播放器或有任务时不跑；自动模式每轮只测 3 条候选，必须 `Probe.ok` + 连续两次首帧才收；命中扫码限制页的地址进 `blockedLiveRoutes` 永久剔除。

## 2. 应用更新：后台 / 等待 / 暂停 / 进度

- 新弹框三选：**后台下载**、**现在下载**、稍后。两个下载走同一条 `GitHubUpdate.stage()` 分片逻辑、同一个 `.part.apk`，所以随时可互换（前台 →「转到后台」= 停前台任务 + 服务从断点继续）。
- 新增 `UpdateStatus`（IDLE/RUNNING/VERIFYING/PAUSED/READY/FAILED + percent/badge/detail/observe）。
- `UpdateDownloadService` 全程 publish 进度，取消时置 `discarded` 并 reset。
- 导航栏新增更新小标（`更新 42%` / `已暂停 42%` / `校验中` / `待安装` / `更新失败`），点开是更新面板：进度条 + `42% · 14.2 / 33.8 MB` + 暂停 / 继续 / 重新开始 / 取消下载 / 立即安装。
- `renderUpdateChip()` 遇到非主线程调用会切回主线程（publish 可能来自下载线程）。

## 3. 源清单扩充（`publisher/catalog/latest.json`）

- 点播 +6（实测 `?ac=list` 全部 200）：电影天堂采集 85,561 / 非凡资源 99,549 / 光速资源 120,748 / 无尽资源 127,107 / 最大资源 126,974 / 百度资源 50,031。`sourceCoverage` 已重算，`revision` 已更新。
- 直播 +3（HTTP 200 且可解析）：fanmingming 94 台、vbskycn IPv4 309 台、iptv-org 中国区 525 台。
- 未接入：1080 资源（返回 XML/RSS 不是 JSON，需要单独解析分支）、PyramidStore 与 FongMi 默认配置（实测 404）。
- 发布仍需可写 GitHub 凭据：本机 token 对 `duanminkid/tongyan-tv-releases` 只读，`gh release create` 会 403。清单文件已改好，等凭据或补发版 workflow。

## 4. 内容更新机制（未改代码，见 docs/mechanism-notes.md）

分类流：`Discover` 快照 10 分钟 TTL，每轮只取前 4 个源、每轮只加 2 页，滑到底自动续；详情缓存 12 小时；首页每行只显示 20/30 张。老片/冷门片稳定入口是**全源搜索**（无分页、无条数上限）。
