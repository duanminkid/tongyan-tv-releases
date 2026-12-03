#!/usr/bin/env python3
"""Probe public CMS and M3U candidates and atomically publish a bounded source list."""
import concurrent.futures
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import time
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit

DIR = Path(__file__).resolve().parent
BASE = "https://raw.githubusercontent.com/duanminkid/tongyan-tv-releases/main/catalog/"
UPSTREAM = [
    "https://raw.githubusercontent.com/wangshaojie/LibreTV-App/main/sources/latest.json",
    "https://raw.githubusercontent.com/TVboxorg/TVbox/main/dist/official.json",
    "https://raw.githubusercontent.com/thevip001/tvbox-agg/main/聚合接口/点播-采集站.json",
    "https://raw.githubusercontent.com/lubin776/tvbox-api-backup/main/tvbox/海量采集聚合接口.json",
]
IPTV = "https://iptv-org.github.io/iptv/"
LIVE = [IPTV + path + ".m3u" for path in (
    "countries/cn", "countries/hk", "countries/mo", "countries/tw",
    "languages/zho", "categories/news", "categories/kids", "categories/education", "categories/documentary",
)] + ["https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8"]
KIND = {
    "education": r"教育|科教|课程|公开课|知识|教学",
    "anime": r"动漫|动画|番剧",
    "variety": r"综艺",
    "tv": r"剧集|连续剧|电视剧|[港台国产韩美日泰欧美海外台湾香港韩国泰国日本]+剧|^短剧$",
    "movie": r"电影|动作片|剧情片|喜剧片|恐怖片|科幻片|爱情片|悬疑片|纪录片",
}
FILTER = re.compile(r"成人|情色|福利|伦理|情色|AV资源|18禁|解说|花絮|预告|Geo-blocked|Not 24/7", re.I)
DYNAMIC = {"ac", "wd", "ids", "pg", "t"}
NOW = int(time.time())
USE_SYSTEM_PROXY = os.environ.get("TONGYAN_LOCAL_PROXY") == "1" and not os.environ.get("GITHUB_ACTIONS")
CCTV = "https://api.cntv.cn/NewVideo/"
EDUCATION = (
    ("cctv-poems", "getVideoListByAlbumIdNew?id=VIDAUw4U4rxtLHnKuKP9dFZV240226&serviceId=tvcctv&n=40&mode=0&pub=1",
     r"^《千秋诗颂》\s+([^/]+)$", 180, True),
    ("cctv-textbooks", "getVideoListByColumn?id=TOPC1575253587571324&n=20&sort=desc&mode=0&serviceId=tvcctv",
     r"^《跟着书本去旅行》\s+\d{8}\s+(.+)$", 720, False),
    ("cctv-wisdom-dance", "getVideoListByColumn?id=TOPC1451559205464876&n=20&sort=desc&mode=2&serviceId=tvcctv",
     r"^\[小小智慧树\]跳舞真开心[：:]\s*(.+)$", 90, False),
)
WOW_ALIASES = ("WOW学英语", "Wow英语", "Steve and Maggie", "WattsEnglish", "瓦茨英语")
WOW_TITLE = re.compile(r"wow(?:tv)?(?:学)?英语|steveandmaggie|wattsenglish|瓦茨英语", re.I)


def address(value):
    value = value.strip()
    parts = urlsplit(value)
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password
            or parts.port not in (None, 80, 443) or parts.fragment or len(value) > 750
            or not re.fullmatch(r"[a-zA-Z0-9.:-]+", parts.hostname)
            or re.search(r"[\s\x00-\x1f]", value) or "." not in parts.hostname
            or parts.hostname.endswith((".local", ".internal", ".localhost", ".test"))):
        raise ValueError("invalid public URL")
    try:
        literal = ipaddress.ip_address(parts.hostname)
    except ValueError:
        literal = None
    if literal and not literal.is_global:
        raise ValueError("nonpublic address")
    return parts


def read(url, limit=384 * 1024, *, ranged=False, referrer=None):
    for _ in range(4):
        p = address(url)
        host = p.hostname
        args = ["curl", "-q", "-gsS", "--connect-timeout", "3", "--max-time", "6",
                "--max-filesize", str(limit), "-A", "LibreTV-App/1.0 Android",
                "--write-out", "\n%{http_code}\t%{redirect_url}"]
        if not USE_SYSTEM_PROXY:
            port = p.port or (443 if p.scheme == "https" else 80)
            resolved = {x[4][0] for x in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
            if not resolved or any(not ipaddress.ip_address(ip).is_global for ip in resolved):
                raise ValueError("nonpublic DNS result")
            ip = sorted(resolved, key=lambda ip: (":" in ip, ip))[0]
            if ":" in ip:
                ip = "[" + ip + "]"
            args += ["--noproxy", "*", "--resolve", f"{host}:{port}:{ip}"]
        if ranged:
            args += ["--range", "0-4095"]
        if referrer:
            args += ["--referer", referrer]
        target = urlunsplit(p._replace(path=quote(p.path, safe="/%:@!$&'()*+,;=-._~")))
        response = subprocess.run(args + ["--url", target], capture_output=True, timeout=8)
        body, _, tail = response.stdout.rpartition(b"\n")
        status, _, redirect = tail.decode("utf-8", errors="replace").partition("\t")
        if status in ("301", "302", "303", "307", "308") and redirect:
            url = urljoin(url, redirect)
            continue
        if response.returncode != 0 or status not in ("200", "206"):
            raise OSError(status or "network failure")
        return body, url
    raise OSError("too many redirects")


def load(url):
    return json.loads(read(url)[0])


def sources(data):
    if isinstance(data, list):
        rows = data
    elif "api_site" in data:
        rows = data["api_site"].values()
    else:
        rows = data.get("sources") or [s for s in data.get("sites", ()) if isinstance(s, dict)
                and s.get("searchable", 1) != 0 and str(s.get("type", 1)) in ("0", "1")]
    for row in rows:
        if not isinstance(row, dict) or any(row.get(f) for f in ("adult", "isAdult", "is_adult")):
            continue
        name = row.get("name") or "公开点播源"
        url = row.get("url") or row.get("baseUrl") or row.get("api") or ""
        if not row.get("enabled", True) or FILTER.search(name + url):
            continue
        try:
            p = address(url)
            if not re.search(r"/(api\.php/provide/vod|api/vod|api/v1/vod|api/provide/vod|at/json|inc/apijson)(?:/|$)", p.path, re.I):
                continue
            query = [(k, v) for k, v in parse_qsl(p.query) if k == "at" and v == "json"]
            yield {"name": name[:60], "url": urlunsplit(p._replace(query=urlencode(query)))}
        except ValueError:
            continue


def cms(url, **query):
    p = urlsplit(url)
    values = [(k, v) for k, v in parse_qsl(p.query) if k not in DYNAMIC]
    return load(urlunsplit(p._replace(query=urlencode(values + list(query.items())))))


def media(url, referrer=None):
    for _ in range(3):
        p = address(url)
        if re.search(r"error|expired|placeholder|pirate", p.path, re.I):
            return False
        if re.search(r"\.(mp4|ts|m4s|aac)$", p.path, re.I):
            body, _ = read(url, 128 * 1024, ranged=True, referrer=referrer)
            return len(body) >= 24 and (body[0] in (0x47, 0xff) or
                   any(box in body[:64] for box in (b"ftyp", b"styp", b"moof")))
        body, final = read(url, 256 * 1024, referrer=referrer)
        text = body.decode("utf-8-sig", errors="replace")
        if not text.startswith("#EXTM3U"):
            return False
        links = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]
        if not links:
            return False
        if "#EXTINF:" in text:
            url = urljoin(final, links[-1])
            data, _ = read(url, 128 * 1024, ranged=True, referrer=referrer)
            return len(data) >= 24 and (data[0] in (0x47, 0xff) or
                   any(box in data[:64] for box in (b"ftyp", b"styp", b"moof")))
        url = urljoin(final, links[0])
    return False


def vod_probe(candidate):
    url = candidate["url"]
    by_kind = {}
    for row in cms(url, ac="list").get("class", ()):
        name = row.get("type_name", "")
        for kind, pattern in KIND.items():
            if re.search(pattern, name) and not FILTER.search(name) and row.get("type_id"):
                by_kind.setdefault(kind, row["type_id"])
                break
    supported = []
    for kind, type_id in by_kind.items():
        try:
            rows = cms(url, ac="videolist", pg=1, t=type_id).get("list") or []
            matching = [r for r in rows if not FILTER.search(r.get("vod_name", "")) and
                        (str(r.get("type_id")) == str(type_id) or re.search(KIND[kind], r.get("type_name", "")))]
            for row in matching[:2]:
                if not row.get("vod_id"):
                    continue
                if not row.get("vod_play_url"):
                    details = cms(url, ac="detail", ids=row["vod_id"]).get("list") or []
                    row = details[0] if details else row
                routes = re.findall(r"https?://[^\s$#]+", row.get("vod_play_url", ""))
                for route in routes[:2]:
                    try:
                        if media(route):
                            supported.append(kind)
                            break
                    except (OSError, ValueError, subprocess.SubprocessError):
                        continue
                if kind in supported:
                    break
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            continue
    return dict(candidate, kinds=sorted(supported)) if supported else None


def live_rows(url):
    body, final = read(url, 2 * 1024 * 1024)
    text = body.decode("utf-8-sig", errors="replace")
    if not text.startswith("#EXTM3U"):
        return []
    rows = []
    info = ""
    for line in text.splitlines():
        if line.startswith("#EXTINF:"):
            info = line
        elif info and line and not line.startswith("#"):
            name = re.sub(r"\s*\(\d+p\)\s*$", "", info.rpartition(",")[2]).strip()
            group = re.search(r'group-title="([^"]+)"', info)
            group = group[1] if group else "直播"
            referrer = re.search(r'http-referrer="([^"]+)"', info)
            try:
                dest = urljoin(final, line.strip())
                p = address(dest)
                if (name and not FILTER.search(info) and not p.query and p.path.lower().endswith(".m3u8")
                        and not referrer and "XXX" not in group.upper()):
                    rows.append({"name": name[:80], "group": group[:32], "url": dest})
            except ValueError:
                pass
            info = ""
    return rows


def safe(function, value):
    try:
        return function(value)
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return None


def parallel(function, values):
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        return [result for result in pool.map(lambda value: safe(function, value), values) if result]


def stable(rows, proposed, key, cap):
    table = {key(row): {**row, "checked": NOW} for row in proposed}
    for row in rows:
        if NOW - row.get("checked", 0) < 72 * 3600 or not proposed:
            table.setdefault(key(row), row)
    return list(table.values())[:cap]


def rotate(rows, count):
    if not rows:
        return []
    start = (NOW // 21600 * count) % len(rows)
    return (rows[start:] + rows[:start])[:count]


def atomic(path, body):
    pending = path.with_suffix(path.suffix + ".tmp")
    try:
        pending.write_text(body, encoding="utf-8")
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def without_health(rows):
    return [{k: v for k, v in row.items() if k != "checked"} for row in rows]


def read_file(name):
    path = DIR / name
    return json.loads(path.read_text()) if path.exists() else {}


def refreshed_live(row):
    return row if media(row["url"]) else None


def wow_probe(candidate):
    term = WOW_ALIASES[NOW // 21600 % len(WOW_ALIASES)]
    rows = cms(candidate["url"], ac="videolist", wd=term).get("list") or []
    return [{"source": candidate["name"], "title": r["vod_name"], "id": str(r["vod_id"])}
            for r in rows[:40] if WOW_TITLE.search(re.sub(r"[\s！!：:·]+", "", r.get("vod_name", "")))
            and r.get("vod_id") and not FILTER.search(r["vod_name"])][:5]


def education_probe(feed):
    album, query, pattern, minimum, last_first = feed
    rows = load(CCTV + query + "&p=1")["data"]["list"]
    matches = [r for r in rows if re.fullmatch(pattern, r.get("title", ""))]
    if last_first:
        matches.reverse()
    verified = []
    sample = {r["guid"]: r for r in matches[:2] + rotate(matches, 4) if r.get("guid")}
    for row in sample.values():
        guid = row.get("guid", "")
        if not re.fullmatch(r"[0-9a-f]{32}", guid):
            continue
        try:
            info = load("https://vdn.apps.cntv.cn/api/getHttpVideoInfo.do?pid=" + guid)
            video = info.get("video") or {}
            page, url = row.get("url", ""), info.get("hls_url", "")
            media_url = urlsplit(url)
            if (info.get("ack") != "yes" or info.get("title") != row["title"]
                    or any(str(info.get(field)) != str(required) for field, required in
                           (("public", 1), ("play", 1), ("is_preview", 0),
                            ("is_protected", 0), ("is_invalid_copyright", 0)))
                    or float(video.get("totalLength", 0)) < minimum
                    or media_url.hostname not in ("hls.cntv.lxdns.com", "newcntv.qcloudcdn.com")
                    or media_url.scheme != "https" or not media_url.path.endswith("/" + guid + "/main.m3u8")
                    or not page.startswith("https://") or not urlsplit(page).hostname.endswith(".cctv.com")
                    or not media(url, page)):
                continue
            verified.append({"title": re.fullmatch(pattern, row["title"])[1], "url": url,
                             "headers": {"Referer": page}})
        except (OSError, ValueError, AttributeError, TypeError, subprocess.SubprocessError):
            continue
    return (album, verified)


def channel_number(name):
    match = re.match(r"^CCTV[- ]?(\d{1,2})(\+|\b)", name, re.I)
    if match and 1 <= int(match[1]) <= 17:
        return 18 if match[1] == "5" and "+" in name else int(match[1])
    return 19 if name.upper() == "CGTN" else 0


def main():
    previous = read_file("health.json")
    seeds = read_file("candidates.json")
    previous_vod = previous.get("vod", [])
    candidates = {}
    for data in [seeds.get("vod", [])] + parallel(load, UPSTREAM):
        for row in sources(data):
            candidates.setdefault(row["url"].rstrip("/"), row)
    core = list(sources(seeds.get("vod", [])))[:10]
    core_urls = {r["url"].rstrip("/") for r in core}
    for row in previous_vod:
        candidates.setdefault(row["url"].rstrip("/"), without_health([row])[0])
    rotating = [row for key, row in candidates.items() if key not in core_urls]
    previous_candidates = [row for row in rotating if any(row["url"].rstrip("/") == old["url"].rstrip("/")
                                                          for old in previous_vod)]
    candidates_today = {row["url"].rstrip("/"): row for row in
                        core + rotate(previous_candidates, 10) + rotate(rotating, 14)}
    vod = parallel(vod_probe, candidates_today.values())
    wow_sample = rotate(list(candidates.values()), 16)
    wow_matches = [row for group in parallel(wow_probe, wow_sample) for row in group]

    live = {}
    for feed in parallel(live_rows, LIVE):
        for row in feed:
            live.setdefault(row["url"], row)
    priority = [r for r in live.values() if channel_number(r["name"])]
    broader = [r for r in live.values() if not channel_number(r["name"])]
    featured = [r for number in (1, 10, 14) for r in
                [row for row in priority if channel_number(row["name"]) == number][:2]]
    live_today = {row["url"]: row for row in rotate(previous.get("live", []), 16)
                  + featured + rotate(priority, 15) + rotate(broader, 24)}
    live_proposals = parallel(refreshed_live, live_today.values())
    education = dict(previous.get("education", {}))
    for album, proposed in parallel(education_probe, EDUCATION):
        if proposed:
            merged = {row["url"]: row for row in proposed}
            for row in education.get(album, []):
                merged.setdefault(row["url"], row)
            education[album] = list(merged.values())[:12]
    vod_rows = stable(previous_vod, vod, lambda r: r["url"].rstrip("/"), 28)
    live_rows_ok = stable(previous.get("live", []), live_proposals, lambda r: r["url"], 48)
    if not vod_rows and not live_rows_ok:
        raise SystemExit("No verified sources; last published catalog preserved.")

    serialized = ["#EXTM3U"]
    routes = []
    for row in live_rows_ok:
        number = channel_number(row["name"])
        if number:
            name = "CGTN" if number == 19 else "CCTV-5+" if number == 18 else f"CCTV-{number}"
            routes.append({"number": number, "name": name, "group": "央视", "url": row["url"]})
        title = re.sub(r'[\r\n",]', '', row["name"])
        group = re.sub(r'[\r\n"]', '', row["group"])
        serialized.extend((f'#EXTINF:-1 group-title="{group}",{title}', row["url"]))
    playlist = "\n".join(serialized) + "\n"
    data = {"version": 2, "name": "瞳妍TV片源清单", "sources": without_health(vod_rows),
            "liveSources": [{"name": "瞳妍TV · 实测直播", "url": BASE + "live.m3u"}] if live_rows_ok else [],
            "liveRoutes": routes, "education": education, "liveDigest": hashlib.sha256(playlist.encode()).hexdigest(),
            "sourceCoverage": {kind: sum(kind in row["kinds"] for row in vod_rows) for kind in KIND},
            "educationResearch": {"wowTitleMatches": len(wow_matches)}}
    previous_config = read_file("latest.json")
    if any(previous_config.get(k) != v for k, v in data.items()):
        data["revision"] = max(NOW * 1000, previous_config.get("revision", 0) + 1)
        payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        if len(payload.encode()) > 56 * 1024:
            raise SystemExit("Catalog exceeds application size limit.")
        atomic(DIR / "live.m3u", playlist)
        atomic(DIR / "latest.json", payload)
    atomic(DIR / "health.json", json.dumps({"vod": vod_rows, "live": live_rows_ok, "education": education,
                                          "wowMatches": wow_matches},
                                          ensure_ascii=False, indent=2) + "\n")
    coverage = {kind: sum(kind in row["kinds"] for row in vod) for kind in KIND}
    print(f"VOD directory candidates={len(candidates)}, checked={len(candidates_today)}, passed={len(vod)} {coverage}")
    print(f"Live candidates={len(live)}, segment verified={len(live_proposals)}, retained={len(live_rows_ok)}")
    print(f"Publisher education episodes={sum(map(len, education.values()))}")
    print(f"Wow English CMS search: tested={len(wow_sample)}, title matches awaiting edition verification={len(wow_matches)}")


if __name__ == "__main__":
    main()
