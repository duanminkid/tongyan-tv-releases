#!/usr/bin/env python3
"""真机诊断日志回放：「画面持续卡顿换线」判定在真实序列上会做什么。

用法：python3 log-replay.py <diag-*.txt> [...]

打印两种实现的触发时刻：
  旧（2.9.63）：卡顿累计从不复位 —— 流畅播完之后一缓冲就误判
  新（LiveCongestion）：画面走一拍就清零，要连续 12 秒才换线
两者出现差异，就是这一版修掉的那类误判。
"""
import glob
import re
import sys

THRESHOLD = 12.0
LIMIT = 3
SWITCH = re.compile(r'(\d\d:\d\d:\d\d\.\d+) .*画面持续卡顿 12 秒')
ROW = re.compile(
    r'(\d\d:\d\d:\d\d\.\d+) .*t\+(-?\d+)s state=(\d) play=(true|false) '
    r'pos=(-?\d+) buf=(\d+) moving=(\w+) flowing=(\w+) first=(\w+)')


def parse(path):
    rows = []
    for line in open(path, encoding='utf-8', errors='ignore'):
        m = ROW.search(line)
        if m:
            rows.append(dict(
                t=m.group(1), state=int(m.group(3)),
                flowing=m.group(8) == 'true', first=m.group(9) == 'true'))
    return rows


def sec(t):
    h, m, s = t.split(':')
    return int(h) * 3600 + int(m) * 60 + float(s)


def simulate(rows, reset_when_flowing):
    since = None
    fired = []
    tried = 0
    for r in rows:
        now = sec(r['t'])
        if reset_when_flowing and r['flowing']:
            since = None
        congested = r['first'] and not r['flowing'] and r['state'] != 4
        if congested:
            if since is None:
                since = now
            elif now - since >= THRESHOLD and tried < LIMIT:
                fired.append((r['t'], round(now - since, 1)))
                tried += 1
                since = None
    return fired


def switches(path):
    out = []
    for line in open(path, encoding='utf-8', errors='ignore'):
        m = SWITCH.search(line)
        if m:
            out.append(m.group(1))
    return out


def audit(path, rows):
    """日志自己记下的换线时刻，和它前后 12 秒的画面证据对不对得上。"""
    marks = switches(path)
    if not marks:
        return
    print(f'  日志记录的「持续卡顿换线」{len(marks)} 次')
    for t in marks:
        end = sec(t)
        window = [r for r in rows if end - 12.0 <= sec(r['t']) <= end]
        moving = [r['t'] for r in window if r['flowing']]
        if moving:
            print(f'   {t} 前 12 秒内有 {len(moving)} 拍画面在走（{moving[0]}…{moving[-1]}）'
                  f' → 与「连续 12 秒只有缓冲」矛盾，属误判')
        else:
            print(f'   {t} 前 12 秒内确实没有画面推进 → 判定成立')


def main(paths):
    for path in paths:
        rows = parse(path)
        print(f'{path.split("/")[-1]} · 样本 {len(rows)}')
        if not rows:
            print('  没有可解析的播放采样，跳过')
            continue
        audit(path, rows)
        old = simulate(rows, reset_when_flowing=False)
        new = simulate(rows, reset_when_flowing=True)
        print(f'  旧逻辑（不复位）触发 {len(old)} 次' + (f'：{old}' if old else ''))
        print(f'  新逻辑（复位）  触发 {len(new)} 次' + (f'：{new}' if new else ''))
        if old and not new:
            print('  → 旧逻辑的触发在流畅播放序列上是误判，新逻辑没有跟着跳线')
        elif not old and not new:
            print('  → 两种实现在这份日志上都不换线')
    return 0


if __name__ == '__main__':
    args = sys.argv[1:]
    if not args:
        args = sorted(glob.glob(
            '/Users/kid/Library/Application Support/tongyan/logs/diag-*.txt'))
    sys.exit(main(args))
