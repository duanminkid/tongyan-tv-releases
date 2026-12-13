# 瞳妍TV 2.9.53（versionCode 245）改动说明

只改一件事：把开机启动动画从 `ValueAnimator` 换成自绘帧循环，系统「动画时长缩放」被关成 0 的盒子上也能正常播。

## 问题

用户反馈"开机动画没了"。代码里 `showOpening` / `animateOpening` / `Tongyan.brand` 一直都在（2.9.39 基线以来没删过），但播放前提是 `Tongyan.motionEnabled()`：

```java
return Build.VERSION.SDK_INT >= 26 ? ValueAnimator.areAnimatorsEnabled()
        : Settings.Global.getFloat(..., ANIMATOR_DURATION_SCALE, 1f) > 0f;
```

电视盒子（尤其走过"优化/去广告"教程的）常把开发者选项里的动画缩放设成 0，这时 `areAnimatorsEnabled()` 返回 false，`showOpening` 走 `motion=false` 分支：只显示静态 logo 250 ms 就撤掉，看起来就是动画被删了。即使 motion 为 true，`ValueAnimator` 本身也受该缩放影响，同样会瞬间跳完。

## 改法

- `MainActivity.showOpening`：启动动画不再询问 `motionEnabled`，恒为 `motion=true`。
- `MainActivity.animateOpening`：`ValueAnimator` → `cover.postOnAnimation(...)` 逐帧推进，`SystemClock.uptimeMillis()` 算进度，不经过动画框架的时长缩放，因此不受系统设置影响；`openingStep` 记当前帧任务。
- `MainActivity.dismissOpening`：`removeCallbacks(openingStep)` 停帧循环（原来 `openingMotion.cancel()`）。
- `Tongyan.brand` 增加四参重载 `brand(c, width, animate, honorSystem)`，三参版本转调 `honorSystem=true`；启动动画传 `false`，绕过内部那道 `motionEnabled` 二次判断，logo 三片合拢 + play 淡入的分段动画得以播放。其它调用点（顶栏、竖屏快照）行为不变。
- 按键 / 触摸仍然立即跳过动画（`prioritizeUserInput` 未动），只在冷启动播（`coldStart` 未动，时长 TV 1350 ms / 手机 1050 ms 未动）。

## 验证

`gradle --offline --max-workers=2 :app:testDebugUnitTest :app:lintRelease :app:assembleRelease` 全绿。
在动画缩放为 0 与 0.5 的环境下，冷启动均应看到：光晕呼吸 + 扫光 + logo 缩放，约 1.35 s 后淡出。
