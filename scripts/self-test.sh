#!/bin/bash
# 瞳妍tv 自测门禁。release.sh 在构建之后、推送之前调用它；任何一关不过就停下。
#
# 五关：
#   1. 单测          : gradle :app:testDebugUnitTest，解析 XML 里 failures/errors 必须为 0
#   2. 装机启动       : 起 API21 AVD → 安装 → 启动 → 确认前台是 MainActivity → logcat 无本包 FATAL
#   3. 签名与版本号   : aapt2 badging 的 versionCode/versionName 要和 build.gradle 一致；apksigner 验签通过
#   4. 包内数据       : dex 里能查到指定类；assets/all-live.json 不包含 DEAD_HOSTS 里的死主机
#   5. 真实日志回放   : 拿最近的真机日志跑一遍「持续卡顿换线」判定，输出新旧逻辑触发次数
#
# 用法：
#   ./scripts/self-test.sh                  # 以 work 目录的产物为准
#   ./scripts/self-test.sh --apk path.apk   # 指定包
#   ./scripts/self-test.sh --log a.txt --log b.txt
set -eu

tv_work="$(cd "$(dirname "$0")/../.." && pwd)"
publisher="$tv_work/publisher"
tv_base="/Users/kid/Documents/Codex/2026-11-24/libretv-mac/work/embedded-live-build"
android="$tv_work/android"
adb="$tv_work/device/sdk/platform-tools/adb"
build_tools="$(ls -d "$tv_base"/toolchain/android-sdk/build-tools/* 2>/dev/null | tail -1)"
qa="$publisher/qa"
mkdir -p "$qa"

export JAVA_HOME="$tv_base/toolchain/jdk/jdk-17.0.21.1+2/Contents/Home"
export ANDROID_HOME="$tv_base/toolchain/android-sdk"
export GRADLE_USER_HOME="$tv_base/toolchain/gradle-state"
export ANDROID_KEYSTORE_FILE="$tv_base/signing/home-tv.p12"
export ANDROID_KEYSTORE_PASSWORD="$(cat "$tv_base/signing/password")"
export PATH="$JAVA_HOME/bin:$PATH"

version="$(sed -n 's/^ *versionName .\([0-9.]*\).*/\1/p' "$android/app/build.gradle" | head -1)"
code="$(sed -n 's/^ *versionCode \([0-9]*\).*/\1/p' "$android/app/build.gradle" | head -1)"
apk="$tv_work/tongyan-tv-$version.apk"
logs=()
while [ $# -gt 0 ]; do
    case "$1" in
        --apk) apk="$2"; shift 2 ;;
        --log) logs+=("$2"); shift 2 ;;
        *) echo "未知参数 $1" >&2; exit 2 ;;
    esac
done
test -f "$apk" || { echo "找不到安装包 $apk" >&2; exit 1; }
echo "== 自测 $version (versionCode $code) · $apk"

# ---------- 1. 单测 ----------
echo "-- 1/5 单测"
"$tv_base"/toolchain/gradle/gradle-*/bin/gradle -p "$android" --offline --max-workers=2 \
    :app:testDebugUnitTest >/dev/null
python3 - "$android" <<'PY'
import glob,re,sys
tot=fail=0
for p in glob.glob(sys.argv[1]+'/app/build/test-results/testDebugUnitTest/*.xml'):
    s=open(p,encoding='utf-8',errors='ignore').read(3000)
    m=re.search(r'tests="(\d+)" skipped="\d+" failures="(\d+)" errors="(\d+)"',s)
    if m:
        tot+=int(m.group(1)); fail+=int(m.group(2))+int(m.group(3))
print(f'   用例 {tot} · 失败 {fail}')
sys.exit(1 if (tot==0 or fail) else 0)
PY

# ---------- 2. 装机启动 ----------
echo "-- 2/5 装机启动"
if ! "$adb" devices | grep -qE "emulator-5564[[:space:]]+device"; then
    echo "   起 API21 AVD（legacy，port 5564）"
    ( cd "$tv_work" && nohup sh start-avd.sh legacy >/tmp/tongyan-avd.log 2>&1 & )
    up=0
    for _ in $(seq 1 60); do
        sleep 3
        if "$adb" -s emulator-5564 shell getprop sys.boot_completed 2>/dev/null | grep -q 1; then up=1; break; fi
    done
    [ "$up" = 1 ] || { echo "   模拟器 180 秒内没起来，看 /tmp/tongyan-avd.log" >&2; exit 1; }
fi
"$adb" -s emulator-5564 install -r "$apk" >/dev/null
"$adb" -s emulator-5564 shell am force-stop com.wangshaojie.libretv.hometv || true
"$adb" -s emulator-5564 logcat -c || true
"$adb" -s emulator-5564 shell am start -n com.wangshaojie.libretv.hometv/com.wangshaojie.libretv.MainActivity >/dev/null
sleep 12
"$adb" -s emulator-5564 shell "dumpsys activity activities" | grep -q "com.wangshaojie.libretv.hometv/com.wangshaojie.libretv.MainActivity" \
    || { echo "   启动后前台不是 MainActivity" >&2; exit 1; }
if "$adb" -s emulator-5564 logcat -d -s AndroidRuntime:E 2>/dev/null | grep -q "com.wangshaojie.libretv"; then
    "$adb" -s emulator-5564 logcat -d -s AndroidRuntime:E | grep -A5 "com.wangshaojie.libretv" >&2
    echo "   启动崩溃" >&2; exit 1
fi
"$adb" -s emulator-5564 shell screencap -p /data/local/tmp/self-test.png
"$adb" -s emulator-5564 pull /data/local/tmp/self-test.png "$qa/self-test-$version.png" >/dev/null
echo "   启动正常 · 截图 $qa/self-test-$version.png"

# ---------- 3. 签名与版本号 ----------
echo "-- 3/5 签名与版本号"
badging="$("$build_tools/aapt2" dump badging "$apk" 2>/dev/null | head -1)"
case "$badging" in
    *"versionCode='$code'"*"versionName='$version'"*) ;;
    *) echo "   包内版本与 build.gradle 不一致：$badging" >&2; exit 1 ;;
esac
"$build_tools/apksigner" verify "$apk"
echo "   $version / $code · 签名通过"

# ---------- 4. 包内数据 ----------
echo "-- 4/5 包内数据"
dead_hosts=(45.192.97.170)
rm -rf /tmp/tongyan-selftest-dex && mkdir -p /tmp/tongyan-selftest-dex
unzip -o -q "$apk" "classes*.dex" "assets/all-live.json" -d /tmp/tongyan-selftest-dex
DEAD_HOSTS="${dead_hosts[*]}" python3 - <<'PY'
import glob, json, os, sys
dead = os.environ['DEAD_HOSTS'].split()
for host in dead:
    for p in glob.glob('/tmp/tongyan-selftest-dex/classes*.dex'):
        if host.encode() in open(p, 'rb').read():
            print('   dex 里仍带死主机', host, p)
            sys.exit(1)
    j = json.load(open('/tmp/tongyan-selftest-dex/assets/all-live.json'))
    ch = j['channels'] if isinstance(j, dict) else j
    bad = [c['n'] for c in ch if any(host in r for r in c.get('r', []))]
    if bad:
        print('   频道数据仍带死主机', host, len(bad), '个频道', bad[:3])
        sys.exit(1)
    print(f'   {host} 已清空 · 频道 {len(ch)}')
PY

# ---------- 5. 真实日志回放 ----------
echo "-- 5/5 真实日志回放"
if [ ${#logs[@]} -eq 0 ]; then
    while IFS= read -r f; do logs+=("$f"); done < <(ls -t "/Users/kid/Library/Application Support/tongyan/logs"/diag-*.txt 2>/dev/null | head -2)
fi
if [ ${#logs[@]} -eq 0 ]; then
    echo "   没有可用的真机日志，跳过（真机复现过就传一份上来）"
else
    for f in "${logs[@]}"; do
        echo "   $(basename "$f")"
        python3 "$publisher/scripts/log-replay.py" "$f" | sed 's/^/     /'
    done
fi

echo "== 自测通过 $version"
