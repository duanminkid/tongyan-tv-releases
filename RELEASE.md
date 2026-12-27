# 瞳妍tv 发版规范

本文件是发版的唯一规范。改流程先改这里，不要在命令行里临时发明新步骤。任何一步失败先读日志再动手，不整套重来。

- 构建与发版入口：`work/release.sh`（本机，依赖 `work/` 目录布局）
- 自测门禁：`publisher/scripts/self-test.sh`
- 日志回放：`publisher/scripts/log-replay.py`

### 可选增量更新

从 2.9.69 起，使用已发布的旧版与通过门禁的新版签名 APK 生成 `dist/tongyan-tv-旧版-to-新版.tyd`。先用旧客户端验证补丁下载、损坏时回退、还原结果逐字节一致和覆盖启动，再同 APK 一起提交。工作流上传目标版本匹配的补丁，完整包校验清单仍只含 APK。2.9.69 必须附带 2.9.68 的补丁。发布后核对最新版本元数据、两个文件的摘要和回下载结果。补丁异常时撤下对应 .tyd，保留完整包。

## 一键发版

```bash
cd /Users/kid/Documents/Codex/2026-12-05/bang/work
./release.sh
```

依次做六件事，任一步失败即中断：

1. `build.sh`：单测 + `lintRelease` + `assembleRelease`，产出 `tongyan-tv-<版本>.apk` 与 `SHA256SUMS.txt`。
2. **`scripts/self-test.sh` 自测门禁**（见下节）。不过就不发。
3. apk 拷进 `publisher/dist/`，提交并推 `main`。
4. 打 `v<版本>` 标签强推，`publisher/.github/workflows/publish-release.yml` 用 `gh release create/upload` 建 release 并挂 apk 与 `SHA256SUMS.txt`。
5. `launchctl kickstart` 触发 `com.kid.tongyan-book-sync`，把包同步进内网 SMB `book`（192.168.3.8）并写签名清单。
6. 自检 release 资产与 `book-sync.state`，对不上就以非零退出。

推送走 SSH 远端 `git@github.com:duanminkid/tongyan-tv-releases.git`，与 `gh` 的只读 PAT 无关。

## 自测门禁（硬规则）

**没有自测的包不发。** 这条是 2.9.63 事故的直接产物：那一版只跑了构建和单测，把一个「卡顿累计从不复位」的判定发了出去，用户在电视上看到的是「缓冲没了、直接断、四条线路全重试」。

`self-test.sh` 五关，全过才继续：

| 关 | 检查 | 失败意味着 |
| --- | --- | --- |
| 1 单测 | `:app:testDebugUnitTest` 解析 XML，用例数 > 0 且 `failures+errors = 0` | 判定逻辑有回归，先补/修测试 |
| 2 装机启动 | 起 API21 AVD（`work/start-avd.sh legacy`，port 5564）→ `install -r` → 启动 → 前台必须是 `MainActivity` → logcat 无本包 FATAL，并留截图 `publisher/qa/self-test-<版本>.png` | 装不上、启动崩、白屏 |
| 3 签名与版本 | `aapt2 badging` 的 `versionCode`/`versionName` 与 `build.gradle` 一致；`apksigner verify` 通过 | 版本号没改、签名不对，装不上覆盖 |
| 4 包内数据 | 解包 `classes*.dex` 与 `assets/all-live.json`，脚本顶部 `dead_hosts` 里的死主机不得残留（dex、频道数据都查） | 死链又被打进包 |
| 5 日志回放 | 跑最近两份真机 `diag-*.txt`，输出旧/新判定的触发次数，并核对日志里的换线行前后 12 秒是否真没有画面推进 | 判定会误杀流畅播放 |

```bash
# 单独跑
bash publisher/scripts/self-test.sh
bash publisher/scripts/self-test.sh --apk /path/to/app-release.apk --log /path/to/diag.txt
python3 publisher/scripts/log-replay.py "/Users/kid/Library/Application Support/tongyan/logs/diag-*.txt"
```

看回放输出：出现「前 12 秒内有 N 拍画面在走 → 属误判」，说明判定又在杀正常播放，**必须修完再发**。

### 自测的边界（不要假装验过）

- API21 AVD 没有 H.264 解码器，直播一律 `ERROR_CODE_DECODING_FAILED`。模拟器只能证明「装得上、起得来、不崩、列表正常、换线流程走得动」，**画面质量与流畅度验不了**。
- tv 变体（`start-avd.sh tv`，android-31 android-tv）长期停在 `adb unauthorized`，目前用不了；要动电视布局的改动，先用 `phone`/`legacy` 验，再在真机上看。
- 真机 adb 不可用（`192.168.3.77 offline`、`192.168.3.84 unauthorized`）。所以凡是播放行为相关改动，交付时必须附一句「画面层未经真机验证」，不许写成已验证。
- 交付话术固定：「做了什么自测 / 哪些验证不了 / 你需要看什么」。

## 发版前三件小事

1. `android/app/build.gradle`：`versionCode` 加 1、`versionName` 改新版本（2.9.64 对应 versionCode 256）。
2. 写 `publisher/notes-<版本>.md`：三五条口语化，先讲用户会看到什么，再讲原因。
3. 新增判定逻辑必须带单元测试；纯 UI 调整至少要有截图。

## 片源清单（catalog）的发布方式

清单与安装包各自发布，不同步。

- 点播源：写进 `publisher/catalog/candidates.json` 的 `verifiedVod`，字段 `{name,url,kinds,verifiedAt,note}`；`verifiedAt` 用 unix 秒，超过 30 天自动失效。`verifiedVod` 不做探活（Actions 在海外，国内 CDN 会误判死源），必须本机 `curl` 验过再填。
- 直播源：M3U/TXT **整条播放列表**加进 `catalog/refresh.py` 的 `LIVE` 常量；单个 `频道名+流地址` 才加 `candidates.json` 的 `live`。播放列表塞进 `live` 会被 `live_candidate()` 丢掉。
- 别手改 `catalog/latest.json`：它是 `refresh.py` 的产物。唯一例外是紧急回滚，此时 revision 必须比线上更大，且随后补进 `candidates.json`。
- 推送 `catalog/candidates.json`、`catalog/refresh.py`、`.github/workflows/source-catalog.yml` 会自动触发刷新；也可手动 run。结果 commit 为 `Refresh verified source catalog`。

## 内置频道数据（assets/all-live.json）

- 频道与线路直接打进包，**不能热更**；改这里必须发新包。
- 死主机整台清掉：先本机 `curl` 确认整域 404/无响应，再按主机批量删线路，删完把只剩死链的频道一并移除，避免「点进去没有线路」。
- 2026-12-13 清过一次 `45.192.97.170`：2872 条线路、662 个只挂死链的频道，频道总数 3643 → 2346。
- 清完写进 `self-test.sh` 的 `dead_hosts`，让门禁盯着它不再回包。

## 直播源本机探活（Actions 拉不到的国内台）

Actions 跑在海外，国内 CDN 在那边基本拉不到，直接探活会被当死源删掉。本地补：

```bash
cd publisher/catalog
TONGYAN_LOCAL_PROXY=1 python3 probe_live_local.py --max 900 --workers 40 --keep 180
git -C .. add catalog/candidates.json catalog/refresh.py catalog/probe_live_local.py
git -C .. commit -m "Add locally verified live channels" && git -C .. push origin HEAD:main
```

- `TONGYAN_LOCAL_PROXY=1` 让 `refresh.read()` 走系统代理（本机 DNS 常返回非公网地址）。
- 判据与 `refresh.refreshed_live` 一致（HLS 播放列表 + 末段媒体字节），每条连测两次，结果写 `candidates.json` 的 `verifiedLive`。
- `verifiedLive` 免探活、30 天有效，合并后写 `live.m3u`（上限 200 条）。

## 发版后核对（30 秒）

```bash
gh release view v<版本> --repo duanminkid/tongyan-tv-releases --json tagName,assets
cat "/Users/kid/Library/Application Support/tongyan/book-sync.state"
```

- release 里必须有 `tongyan-tv-<版本>.apk` 和 `SHA256SUMS.txt`，大小与本地一致。
- `book-sync.state` 应等于 `v<版本>`；停旧版本就 `bash work/book-sync.sh` 手动跑。
- 应用内「设置-更新」读的是 `releases/latest`，不用改配置。

## 常见故障

- `git push` 被拒（remote contains work）：`git pull --rebase --autostash origin main` 后重推。
- Actions `Refresh ... source catalog` 失败：几乎都是并发推送导致非快进，重跑该 workflow。
- `book 同步` 报 `api.github.com ... EOF`：瞬时抖动，`book-sync.sh` 自带三次重试。
- raw.githubusercontent.com 有约 5 分钟缓存，核对清单用提交号路径 `<sha>/catalog/latest.json`。
- book 上旧 apk 报 `Resource busy`：先用 `: > 文件` 清空再删，仍删不掉就留着（不影响新版）。

## 版本记录

| 版本 | versionCode | 要点 |
| --- | --- | --- |
| 2.9.51 | 243 | 安装包复用、下载目录迁到应用私有目录 |
| 2.9.52 | 244 | 线路核验上限、线路刷新按钮、失效线路标注、更新三选与进度小标、清单扩容 |
| 2.9.60 | 252 | 起播阶段死链 15 秒硬超时（原 45 秒） |
| 2.9.61 | 253 | 撤回当天几处播放判定，回到 2.9.57 行为 |
| 2.9.62 | 254 | 修 `BEHIND_LIVE_WINDOW` 反复重建播放器（不再显示恒久「正在连接」） |
| 2.9.63 | 255 | 加「持续卡顿 12 秒换线」 —— **有 bug，判定累计不复位，误杀流畅播放** |
| 2.9.64 | 256 | 判定抽成 `LiveCongestion` + 6 条单测；补回误删五行；清 `45.192.97.170` 死主机；自测门禁落地 |

## 五大联赛线路自动维护（launchd 每周五、六、日 10:10 与 16:40）

比赛集中在周末，所以只在周五到周日跑，一天两趟。

入口 `work/sports-auto.sh`，plist `~/Library/LaunchAgents/com.kid.tongyan-sports-auto.plist`，日志 `probe/reports/sports-auto-<时间>.log` 与 `/tmp/tongyan-sports-auto.log`。

流程：`probe/sports_catalog.py --apply` 连测分组现有线路（只留能出画面的）→ 命中白名单的池内新源补进来（`auto_sources.CANON`）→ 写 `candidates.json` 的 `verifiedSports` → 推送触发 `source-catalog.yml` 重建 `latest.json`。

**不发 apk**：`refresh.py` 把 `verifiedSports` 写进 `latest.json` 的 `liveRoutes`，应用端 `SourceRefresh.applyLive` 按 number+name 并入同名频道，缺失频道自动新建。单测 `LiveAccessTest.catalogSportsRoutesJoinTheFiveLeagueGroupWithoutReinstalling` 与 `catalogCanAddANewFiveLeagueChannelOutsideTheApkAsset` 锁这条链路。

手动：`cd work/probe && python3 sports_catalog.py`（干跑）→ `--apply` 后提交推送；探活器 `probe/probe3.py urls.txt 40 out.jsonl`。
