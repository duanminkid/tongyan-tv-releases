# 瞳妍TV 2.9.54（versionCode 246）改动说明

修「直播明明在播，却被判定没有恢复，然后线路被停/被换」的误判。

## 判定链（原样）

`PlayerActivity.bufferWatch` 每 400 ms 跑一次，直播走 `LiveRecovery.observe(now, shouldAdvance, moving, bufferedMs)`：

```java
boolean moving = state == Player.STATE_READY && positionIncreased
        && (firstFrame || audioSelected && !videoSelected);
if (moving && !firstFrame) { if (++movingTicks >= 5) acceptFirstFrame(); }
```

- 连续 `NO_PROGRESS_MS = 30 s` 没有进展 → `STALLED` → `failLiveLine("直播长时间未恢复", true)`。
- `MAX_STALL_MS = 60 s` 是第二条兜底。
- `STABLE`（连续走满 10 s）才算恢复，触发 `liveLinePolicy.stable()` + `rememberStableRoute`。

## 根因一：首帧兜底是死代码

`moving` 的定义里已经含 `firstFrame`，所以 `if (moving && !firstFrame)` 永远不成立 —— 注释想吊的「渲染首帧回调在部分固件上会丢」的兜底，实际上从来没生效过。于是：

1. 首帧回调一丢（部分盒子在 surface 复用、换线重连时丢），`firstFrame` 永久为 false；
2. `moving` 恒为 false，即画面走着也判「没有进展」；
3. 30 s 后 `STALLED`；
4. 更糟的是 `liveLinePolicy.watching()` 只在 `acceptFirstFrame()` 里调，`watching` 一直是 false → `failure()` 返回 `FALLBACK`，直接换线/试下一条 —— 观众看到的就是「播着播着自己断、线路停」。

修法：把 `moving` 抽成 `LiveRecovery.moving(ready, positionIncreased, firstFrame, audioOnly)`，兜底改成独立条件 `state==READY && positionIncreased && !firstFrame && !audioOnly`，连续 5 拍（≈2 s）就 `acceptFirstFrame()`。

## 根因二：state 挂在 BUFFERING 时没有任何「在播」证据

有的固件在直播换 playlist、追直播边缘期间 `getPlaybackState()` 长时间停在 `BUFFERING`：位置不前进、`isPlaying()` 返回 false，但画面明明还在走。此时只剩「可播放缓冲增长 ≥ 500 ms」一条路，而 HLS 追到 `targetOffset=24 s` 后缓冲基本不动 —— 30 s 一到同样误判断流。

修法两条：

- `LiveRecovery.observe(...)` 增加 `playing` 参数，`flowing = moving || playing`，只要播放器自报在播就不计断流时间。
- `PlayerActivity` 新增渲帧心跳：`AnalyticsListener.onVideoFrameProcessingOffset` 累加 `renderTicks`（`volatile`，播放线程写、UI 线程读），每拍比较 `renderTicks != lastRenderTicks` 得到 `framesAdvanced`，最终 `flowing = player.isPlaying() || framesAdvanced` 送进 `observe`，`STALLED` 分支再加 `!flowing` 前置。

渲帧回调是这条链上最硬的事实 —— 帧真的送出去渲染了，就不可能是断流。

## 验证

- `LiveRecoveryTest` 新增两条：`playingWithoutAFirstFrameOrMovingHeadIsNeverStalled`（120 s 位置不动但自报在播，永不出 STALLED）、`movingNeedsPlayableContentNotJustTheFirstFrameCallback`（四种 `moving()` 组合）。
- `gradle --offline :app:testDebugUnitTest :app:lintRelease :app:assembleRelease` 全绿。
