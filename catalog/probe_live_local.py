#!/usr/bin/env python3
"""本机探活直播源，把国内 CDN 能播的台写回 candidates.json 的 verifiedLive。

Actions 在海外，国内 CDN 拉不到的流会被 refresh.py 当成死源删掉。这个脚本在你本机
网络下按 refresh.py 同一套判据（HLS 播放列表 + 末段媒体字节）实测，结果进
verifiedLive，刷新任务对已验证条目免探活、30 天内有效。

用法：
    python3 probe_live_local.py            # 探活并写回 candidates.json
    python3 probe_live_local.py --dry-run  # 只打印结果
    python3 probe_live_local.py --max 120 --workers 24
"""
import argparse
import concurrent.futures
import json
import re
import time
from pathlib import Path

import refresh

DIR = Path(__file__).resolve().parent
KEEP = re.compile(r"央视|CCTV|卫视|频道|电视|影视|剧场|新闻|体育|少儿|纪录|影视|4K|高清|HD|凤凰|翡翠|TVB|台")
SKIP_GROUP = re.compile(r"XXX|成人|Ethnic|Shopping|Religion|Legislature|Weather", re.I)


def candidates():
    rows = {}
    for feed in refresh.LIVE:
        for row in refresh.safe(refresh.live_rows, feed) or ():
            if SKIP_GROUP.search(row["name"] + " " + row["group"]):
                continue
            rows.setdefault(row["url"], row)
    return rows


def ranked(rows):
    def score(row):
        text = row["name"] + " " + row["group"]
        chinese = bool(re.search(r"[\u4e00-\u9fff]", text))
        return (0 if KEEP.search(text) else 1, 0 if chinese else 1, len(row["name"]))
    return sorted(rows.values(), key=score)


def probe(row):
    """两次都过才算活，避免瞬时抖动写进清单。"""
    first = refresh.safe(refresh.refreshed_live, row)
    if not first:
        return None
    time.sleep(0.4)
    second = refresh.safe(refresh.refreshed_live, row)
    return second


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--max", type=int, default=160, help="最多探活多少条候选")
    parser.add_argument("--workers", type=int, default=24)
    parser.add_argument("--keep", type=int, default=160, help="最终保留多少条")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    pool = candidates()
    todo = ranked(pool)[:args.max]
    print(f"候选 {len(pool)} 条，本轮探活 {len(todo)} 条，并发 {args.workers}")
    started = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        alive = [row for row in pool.map(probe, todo) if row]
    print(f"通过 {len(alive)} 条，用时 {time.time() - started:.0f}s")

    now = int(time.time())
    verified = []
    seen = set()
    per_name = {}
    for row in alive:
        key = (row["name"], row["url"])
        if key in seen or per_name.get(row["name"], 0) >= 2:
            continue
        seen.add(key)
        per_name[row["name"]] = per_name.get(row["name"], 0) + 1
        verified.append({"name": row["name"], "group": row.get("group") or "补充",
                         "url": row["url"], "format": row.get("format") or "hls",
                         "verifiedAt": now,
                         "note": "本机双次探活通过"})
    verified = verified[:args.keep]
    print(f"去重限流后 {len(verified)} 条（同名最多 2 条，上限 {args.keep}）")
    for row in verified[:20]:
        print(f"  {row['group']} / {row['name']}  {row['url'][:70]}")
    if args.dry_run:
        return

    path = DIR / "candidates.json"
    data = json.loads(path.read_text())
    previous = {row["url"]: row for row in data.get("verifiedLive", [])
                if now - int(row.get("verifiedAt", 0)) < 30 * 86400}
    fresh = {row["url"]: row for row in verified}
    merged = list(fresh.values()) + [row for url, row in previous.items() if url not in fresh]
    data["verifiedLive"] = merged
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(f"candidates.json 里 verifiedLive = {len(merged)} 条")


if __name__ == "__main__":
    main()
