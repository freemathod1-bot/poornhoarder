#!/usr/bin/env python3
"""
Standalone embed-URL resolver (single file). Returns EMBED urls only - never stream links.

    python resolve_embed.py "https://dood.watch/d/yf1wzl7rq2yv"
    python resolve_embed.py "<pornhoarder page url>"
    python resolve_embed.py rmibbiuz1bmp --provider voe
    python resolve_embed.py 603692            # TMDB/IMDb id (needs DB_URL or DATABASE_FILE)
    python resolve_embed.py                   # BATCH: reads input_horder_url_list.txt -> embedurls.json

Deps: requests (cloudscraper optional).  Env (all optional):
    PROXIES (extra proxies, comma list; added after the hardcoded pool)
    DATABASE_FILE, DB_URL, DB_TOKEN
Writes embed.json, and in GitHub Actions: $GITHUB_OUTPUT + $GITHUB_STEP_SUMMARY.
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import random
import re
import sys
import time
import datetime
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse

import requests

try:
    import cloudscraper  # type: ignore
except Exception:
    cloudscraper = None

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36")
BROWSER_HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}

DEFAULT_LIST = "input_horder_url_list.txt"
DEFAULT_JSON = "embedurls.json"
LOCAL_DB_FILE = os.getenv("DATABASE_FILE", "custom_merged_data.json")
DB_URL = os.getenv("DB_URL", "")
DB_TOKEN = os.getenv("DB_TOKEN", "")

# provider -> (host hints for detection, template for bare ids)
PROVIDERS: Dict[str, Tuple[Tuple[str, ...], str]] = {
    "vidara": (("vidara.so",), "https://vidara.so/e/{id}"),
    "lulustream": (("lulustream.com", "lplaygo.com", "luluvdo.com", "lulu.st"), "https://lulustream.com/e/{id}"),
    "streamruby": (("streamruby.com", "rubystm.com", "rubyvidhub.com", "stmruby.com"), "https://streamruby.com/embed-{id}.html"),
    "voe": (("voe.sx", "voe-unblock", "loritrainingstate.com"), "https://voe.sx/e/{id}"),
    "mixdrop": (("mixdrop.", "mxdrop.", "mdy48tn97.com"), "https://mixdrop.ag/e/{id}"),
    "streamtape": (("advtpe.com", "streamtape.", "shavetape.", "tapepops.", "adblocktape."), "https://advtpe.com/e/{id}/"),
    "vidmoly": (("vidmoly.biz", "vidmoly.to", "vidmoly.net", "vidmoly.me"), "https://vidmoly.biz/embed-{id}.html"),
    "savefiles": (("savefiles.com",), "https://savefiles.com/e/{id}"),
    "vids_st": (("vids.st",), "https://vids.st/e/{id}"),
    "streamplay": (("streamplay.to", "straemplay.org"), "https://streamplay.to/embed-{id}.html"),
    "streamwish": (("streamwish.", "vibuxer.com", "hglink.to", "dhcplay.com", "strwish.com", "awish.pro", "dwish.pro",
                    "hlswish.com", "embedwish.com", "sfastwish.com", "flaswish.com", "cdnwish.com", "wishembed.pro"),
                   "https://streamwish.to/e/{id}"),
    "pornhoarder": (("pornhoarder.tv", "pornhoarder.st", "pornhoarder.gd", "pornhoarder.net"), ""),
    "byse": (("bysejikuar", "bikebyse.com", "byse.com"), "https://bysejikuar.com/e/{id}"),
    "dood": (("dood", "playmogo", "playmongo", "ds2play", "ds2video", "d000d", "d0000d", "d-s.io", "vidply"),
             "https://playmogo.com/e/{id}"),
}
ALIASES = {"doodstream": "dood", "playmogo": "dood", "bysejikuar": "byse", "lulu": "lulustream",
           "lplaygo": "lulustream", "advtpe": "streamtape", "vidsst": "vids_st", "vids.st": "vids_st",
           "wish": "streamwish", "vibuxer": "streamwish", "hglink": "streamwish", "ph": "pornhoarder"}
E_STYLE = {"dood", "byse", "vidara", "lulustream", "voe", "mixdrop", "streamtape", "savefiles", "vids_st", "streamwish"}
FIXED_HOST = {"byse": "bysejikuar.com", "vidara": "vidara.so"}
DB_PRIORITY = ["vidara", "lulustream", "streamruby", "streamwish", "vidmoly", "voe", "savefiles",
               "mixdrop", "streamtape", "vids_st", "streamplay", "byse", "dood"]


def _parse_proxy(raw: str) -> Optional[str]:
    s = raw.strip()
    if not s:
        return None
    if "://" in s:
        return s
    p = s.split(":")
    if len(p) >= 4:
        return f"http://{p[2]}:{':'.join(p[3:])}@{p[0]}:{p[1]}"
    if len(p) == 2:
        return f"http://{p[0]}:{p[1]}"
    return None


# Hardcoded proxy pool (host:port:user:pass)
PROXY_RAW_LIST: List[str] = [
    "45.38.107.97:6014:viqhajod:aisg6z1gsn25",
    "198.23.243.226:6361:viqhajod:aisg6z1gsn25",
    "38.154.185.97:6370:viqhajod:aisg6z1gsn25",
    "198.46.161.42:5092:viqhajod:aisg6z1gsn25",
    "64.137.10.153:5803:viqhajod:aisg6z1gsn25",
    "104.164.49.38:7693:viqhajod:aisg6z1gsn25",
    "23.26.71.145:5628:viqhajod:aisg6z1gsn25",
    "104.239.107.47:5699:viqhajod:aisg6z1gsn25",
    "23.27.208.120:5830:viqhajod:aisg6z1gsn25",
    "23.229.19.94:8689:viqhajod:aisg6z1gsn25",
]

# Env PROXIES (optional) is appended after the hardcoded pool
PROXIES: List[str] = [x for x in (_parse_proxy(r) for r in
                                  PROXY_RAW_LIST + os.getenv("PROXIES", "").split(",")) if x]

# Indices verified to pass pornhoarder.gd without a Cloudflare 403
PH_CLEAN_PROXY_INDICES: List[int] = [5, 6, 7]


def _candidates() -> List[Optional[int]]:
    """Direct first, then verified-clean proxies, then the rest."""
    clean = [i for i in PH_CLEAN_PROXY_INDICES if i < len(PROXIES)]
    random.shuffle(clean)
    rest = [i for i in range(len(PROXIES)) if i not in clean]
    random.shuffle(rest)
    return [None] + clean + rest


def _session(engine: str, proxy_index: Optional[int]):
    if engine == "cloudscraper" and cloudscraper is not None:
        s = cloudscraper.create_scraper(browser={"browser": "chrome", "platform": "windows", "mobile": False})
    else:
        s = requests.Session()
    s.trust_env = False
    s.headers.update(BROWSER_HEADERS)
    if proxy_index is not None:
        s.proxies = {"http": PROXIES[proxy_index], "https": PROXIES[proxy_index]}
    return s


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def fix_url(s: str) -> str:
    s = s.strip().strip("\"'")
    if s.startswith("https:/") and not s.startswith("https://"):
        s = "https://" + s[7:]
    elif s.startswith("http:/") and not s.startswith("http://"):
        s = "http://" + s[6:]
    return s


def extract_video_id(s: str) -> str:
    s = s.strip()
    m = re.search(r"embed-([A-Za-z0-9_-]+)\.html", s)
    if m:
        return m.group(1)
    m = re.search(r"/(?:e|v|d|embed|videos)/([A-Za-z0-9_-]+)", s)
    if m:
        return m.group(1)
    if re.match(r"^[A-Za-z0-9_-]+$", s):
        return s
    return s.rstrip("/").split("/")[-1].split("?")[0]


def detect_provider(url_or_id: str, hint: str = "") -> str:
    h = ALIASES.get((hint or "").strip().lower(), (hint or "").strip().lower())
    if h in PROVIDERS:
        return h
    raw = (url_or_id or "").strip()
    lower = raw.lower()
    for name, (hints, _t) in PROVIDERS.items():
        if any(x in lower for x in hints):
            return name
    if re.match(r"^https?://.+\.(?:m3u8|mp4|webm)(?:$|[?#])", raw, re.IGNORECASE):
        return "direct"
    return "auto"


def normalize_embed(provider: str, target: str) -> str:
    if not target.startswith("http"):
        return PROVIDERS[provider][1].format(id=extract_video_id(target))
    if provider in E_STYLE:
        p = urlparse(target)
        host = FIXED_HOST.get(provider, p.netloc)
        tail = "/" if provider == "streamtape" else ""
        return f"{p.scheme or 'https'}://{host}/e/{extract_video_id(target)}{tail}"
    return target


def iframe_html(embed_url: str) -> str:
    return (f'<iframe src="{html_lib.escape(embed_url, quote=True)}" width="100%" height="100%" frameborder="0" '
            'allow="autoplay; fullscreen; picture-in-picture; encrypted-media" allowfullscreen></iframe>')


def build_result(provider: str, target: str, **extra) -> dict:
    embed = normalize_embed(provider, target)
    return {"status": "success", "provider": provider, "video_id": extract_video_id(embed),
            "embed_url": embed, "iframe": iframe_html(embed), **extra}


# ---------------------------------------------------------------------------
# PornHoarder page -> host embed url
# ---------------------------------------------------------------------------

PH_IFRAME_RE = re.compile(r'<iframe[^>]+src=["\'](https?://[^"\']+)["\']', re.IGNORECASE)
PH_PLAYER_RE = re.compile(r'(?:<iframe[^>]+src=["\']|"embedUrl"\s*:\s*")(https?://[^"\']+player\.php\?[^"\']+)',
                          re.IGNORECASE)


def _ph_embed_from_player(session, player_url: str, referer: str) -> str:
    p = urlparse(player_url)
    with session.post(player_url, data={"play": ""},
                      headers={"Referer": referer, "Origin": f"{p.scheme}://{p.netloc}"},
                      timeout=(8, 15), stream=True, allow_redirects=True) as resp:
        resp.raise_for_status()
        resp.encoding = resp.encoding or "utf-8"
        buf = ""
        for chunk in resp.iter_content(chunk_size=16384, decode_unicode=True):
            if not chunk:
                continue
            buf += chunk
            m = PH_IFRAME_RE.search(buf)
            if m and "player.php" not in m.group(1):
                return m.group(1)
            if len(buf) > 65536:
                buf = buf[-4096:]
    raise RuntimeError("Embed iframe not found in player.php response")


def resolve_pornhoarder(url: str) -> dict:
    parsed = urlparse(url)
    if parsed.netloc.lower().replace("www.", "") in ("pornhoarder.tv", "pornhoarder.st"):
        fetch_url = urlunparse(parsed._replace(netloc="pornhoarder.gd"))
    else:
        fetch_url = url

    last_err = None
    for px in _candidates():
        for engine in ("cloudscraper", "requests"):
            if engine == "cloudscraper" and cloudscraper is None:
                continue
            s = _session(engine, px)
            try:
                title = thumb = None
                if "player.php" in fetch_url:
                    inner = _ph_embed_from_player(s, fetch_url, "https://pornhoarder.gd/")
                else:
                    r = s.get(fetch_url, timeout=(8, 15), allow_redirects=True)
                    r.raise_for_status()
                    m = PH_PLAYER_RE.search(r.text)
                    if not m:
                        raise RuntimeError("player.php URL not found on PornHoarder page")
                    player_url = m.group(1).replace("\\/", "/")
                    tm = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', r.text, re.I)
                    im = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', r.text, re.I)
                    title = html_lib.unescape(tm.group(1).strip()) if tm else None
                    thumb = im.group(1).strip() if im else None
                    inner = _ph_embed_from_player(s, player_url, str(r.url))

                ip = detect_provider(inner)
                if ip in PROVIDERS and ip != "pornhoarder":
                    res = build_result(ip, inner)
                else:
                    res = {"status": "success", "provider": "unknown", "video_id": extract_video_id(inner),
                           "embed_url": inner, "iframe": iframe_html(inner)}
                res["source_page"] = url
                if title:
                    res["title"] = title
                if thumb:
                    res["poster_url"] = thumb
                return res
            except Exception as e:
                last_err = e

    hint = (" (PornHoarder blocks datacenter IPs with 403 - set the PROXIES secret/env to clean proxies)"
            if "403" in str(last_err) else "")
    raise RuntimeError(f"PornHoarder resolution failed: {last_err}{hint}")


# ---------------------------------------------------------------------------
# Database (TMDB/IMDb id -> host links)
# ---------------------------------------------------------------------------

def load_db() -> list:
    if os.path.exists(LOCAL_DB_FILE):
        try:
            with open(LOCAL_DB_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
        except Exception as e:
            print(f"warn: local DB load failed: {e}", file=sys.stderr)
    if DB_URL:
        try:
            h = {"User-Agent": UA}
            if DB_TOKEN:
                h["Authorization"] = f"Bearer {DB_TOKEN}"
            r = requests.get(DB_URL, headers=h, timeout=20)
            r.raise_for_status()
            data = r.json()
            if isinstance(data, list):
                return data
        except Exception as e:
            print(f"warn: remote DB fetch failed: {e}", file=sys.stderr)
    return []


def find_in_db(q: str) -> Optional[dict]:
    q = q.strip().lower()
    for e in load_db():
        if not isinstance(e, dict):
            continue
        combo = str(e.get("tmdb/imdb") or "").strip().lower()
        if combo and (combo == q or q in [p.strip() for p in combo.split("/")]):
            return e
    return None


# ---------------------------------------------------------------------------
# Resolve
# ---------------------------------------------------------------------------

def resolve(target: str, hint: str = "") -> dict:
    target = fix_url(target)

    if not target.startswith("http") and not hint:  # database id
        entry = find_in_db(target)
        if not entry:
            raise ValueError(f"'{target}' not found in database (set DB_URL/DATABASE_FILE), "
                             "or pass --provider for a bare host video id.")
        embeds = []
        for v in entry.values():
            if isinstance(v, str) and v.startswith("http"):
                p = detect_provider(v)
                if p in DB_PRIORITY:
                    embeds.append({"provider": p, "embed_url": normalize_embed(p, v)})
        embeds.sort(key=lambda x: DB_PRIORITY.index(x["provider"]))
        if not embeds:
            raise ValueError("No supported embed hosts in this database entry")
        return {"status": "success", "title": entry.get("title"), "provider": embeds[0]["provider"],
                "embed_url": embeds[0]["embed_url"], "iframe": iframe_html(embeds[0]["embed_url"]),
                "embeds": embeds}

    provider = detect_provider(target, hint)
    if provider == "pornhoarder":
        return resolve_pornhoarder(target)
    if provider == "direct":
        raise ValueError("Direct media links (.m3u8/.mp4) are stream links, not embeds - not supported.")
    if provider == "auto":
        raise ValueError("Unknown host. Use a supported host URL, or a bare id with --provider <name>.")
    return build_result(provider, target)


# ---------------------------------------------------------------------------
# CLI / GitHub Actions
# ---------------------------------------------------------------------------

def _append(env_key: str, text: str):
    path = os.getenv(env_key)
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def read_url_list(path: str) -> List[str]:
    """One URL/id per line. Blank lines and lines starting with # are ignored. Duplicates removed."""
    seen, out = set(), []
    with open(path, "r", encoding="utf-8-sig") as f:
        for line in f:
            u = line.strip()
            if not u or u.startswith("#") or u in seen:
                continue
            seen.add(u)
            out.append(u)
    return out


def run_batch(list_path: str, out_path: str, hint: str, delay: float) -> int:
    urls = read_url_list(list_path)
    if not urls:
        print(f"No URLs found in {list_path}")
        return 1
    print(f"Batch: {len(urls)} url(s) from {list_path}\n")

    results = []
    for i, u in enumerate(urls, 1):
        print(f"[{i}/{len(urls)}] {u}")
        try:
            r = resolve(u, hint)
            results.append({"input": u, **r})
            print(f"    OK  -> {r['embed_url']}")
        except Exception as e:
            results.append({"input": u, "status": "error", "error": str(e)})
            print(f"    ERR -> {e}")
        if delay and i < len(urls):
            time.sleep(delay)

    ok = [r for r in results if r.get("status") == "success"]
    payload = {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "source_list": list_path,
        "total": len(results),
        "success": len(ok),
        "failed": len(results) - len(ok),
        "embed_urls": [r["embed_url"] for r in ok],
        "results": results,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    print(f"\nSaved {len(ok)}/{len(results)} embed url(s) -> {out_path}")

    lines = [f"### Batch result: {len(ok)}/{len(results)} resolved", "",
             "| # | Input | Embed URL |", "|---|---|---|"]
    for i, r in enumerate(results, 1):
        inp = r["input"].replace("|", "%7C")
        cell = f"`{r['embed_url']}`" if r.get("status") == "success" else f"❌ {str(r.get('error'))[:120]}"
        lines.append(f"| {i} | {inp[:80]} | {cell} |")
    _append("GITHUB_STEP_SUMMARY", "\n".join(lines))
    _append("GITHUB_OUTPUT", f"resolved={len(ok)}")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="Resolve URLs/ids to EMBED urls (never stream links).")
    ap.add_argument("target", nargs="?", help="Single host URL / PornHoarder page / bare id / DB id, "
                    "or a list FILE path. Omit it to process the default list in batch mode.")
    ap.add_argument("--provider", default="", help="voe, dood, byse, mixdrop, streamwish, vidara, lulustream, ...")
    ap.add_argument("--list", default=DEFAULT_LIST, help=f"URL list file for batch mode (default: {DEFAULT_LIST})")
    ap.add_argument("--json", default=DEFAULT_JSON, help=f"Batch output file (default: {DEFAULT_JSON})")
    ap.add_argument("--out", default="embed.json", help="Single-url output file")
    ap.add_argument("--delay", type=float, default=1.0, help="Seconds between batch requests")
    a = ap.parse_args()

    # Batch mode: target is a list FILE (e.g. input_horder_url_list.txt), or no target and the default list exists
    if a.target and not a.target.lower().startswith("http") and os.path.isfile(a.target):
        sys.exit(run_batch(a.target, a.json, a.provider.strip(), a.delay))
    if not a.target and os.path.isfile(a.list):
        sys.exit(run_batch(a.list, a.json, a.provider.strip(), a.delay))

    target = a.target or input("URL> ").strip()
    try:
        res = resolve(target.strip(), a.provider.strip())
    except Exception as e:
        res = {"status": "error", "error": str(e)}
        print(json.dumps(res, indent=2))
        _append("GITHUB_STEP_SUMMARY", f"### ❌ Failed\n\n`{e}`")
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=2)
        sys.exit(1)

    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=2, ensure_ascii=False)
    print(json.dumps(res, indent=2, ensure_ascii=False))

    _append("GITHUB_OUTPUT", f"embed_url={res['embed_url']}")
    _append("GITHUB_OUTPUT", f"provider={res.get('provider', '')}")
    lines = ["### ✅ Embed URL", ""]
    if res.get("title"):
        lines += [f"**{res['title']}**", ""]
    lines += ["```", res["embed_url"], "```", "", "Iframe:", "", "```html", res["iframe"], "```"]
    if res.get("embeds"):
        lines += ["", "All hosts:", ""] + [f"- `{e['provider']}`: {e['embed_url']}" for e in res["embeds"]]
    _append("GITHUB_STEP_SUMMARY", "\n".join(lines))


if __name__ == "__main__":
    main()
