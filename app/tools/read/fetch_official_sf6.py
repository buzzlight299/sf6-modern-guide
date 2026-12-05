#!/usr/bin/env python3
"""
SF6 公式パッチ＆フレーム取得ツール（Read-only + キャッシュ保存）

Buckler's Boot Camp（バトル変更リスト）および公式フレームデータページから
最新アップデート日付・対象キャラの直近変更点・フレーム表を取得し、
data/cache/ に構造化JSONとしてキャッシュする。

Usage:
    python app/tools/read/fetch_official_sf6.py aki
    python app/tools/read/fetch_official_sf6.py aki --refresh --history-depth 6
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
CACHE_DIR = REPO_ROOT / "data" / "cache"

BATTLE_CHANGE_BASE = "https://www.streetfighter.com/6/buckler/ja-jp/battle_change"
FRAME_DATA_URL_TMPL = "https://www.streetfighter.com/6/ja-jp/character/{slug}/frame"
MOVELIST_URL_TMPL = "https://www.streetfighter.com/6/ja-jp/character/{slug}/movelist"

SLUG_PATTERN = re.compile(r"^[a-z0-9_]+$")
NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL
)
TAG_RE = re.compile(r"<[^>]+>")
TR_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.DOTALL)
CELL_RE = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.DOTALL)
IMG_SRC_RE = re.compile(r'<img[^>]*src="([^"]*)"[^>]*>')

SLUG_ALIASES: dict[str, str] = {
    "a.k.i.": "aki",
    "a.k.i": "aki",
    "アキ": "aki",
    "春麗": "chunli",
    "chun-li": "chunli",
    "ディージェイ": "deejay",
    "dee-jay": "deejay",
    "エドモンド本田": "ehonda",
    "e.honda": "ehonda",
    "ベガ": "vega_mbison",
    "mbison": "vega_mbison",
    "m.bison": "vega_mbison",
    "豪鬼": "gouki_akuma",
    "akuma": "gouki_akuma",
    "gouki": "gouki_akuma",
}


def normalize_slug(raw: str) -> str:
    cleaned = raw.strip().lower()
    if cleaned in SLUG_ALIASES:
        return SLUG_ALIASES[cleaned]
    if raw.strip() in SLUG_ALIASES:
        return SLUG_ALIASES[raw.strip()]
    slug = re.sub(r"[^a-z0-9_]", "", cleaned)
    if not slug or not SLUG_PATTERN.match(slug):
        raise ValueError(f"不正なキャラクター名です: {raw!r}")
    return slug


def http_get_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ja-JP,ja;q=0.9,en-US;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def strip_html(text: str) -> str:
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.IGNORECASE)
    text = TAG_RE.sub("", text)
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def extract_next_data(page_html: str) -> dict[str, Any]:
    match = NEXT_DATA_RE.search(page_html)
    if not match:
        raise RuntimeError("__NEXT_DATA__ が公式HTMLから見つかりませんでした。")
    return json.loads(match.group(1))


def fetch_latest_patch_overview(timeout: int = 15) -> dict[str, Any]:
    page_html = http_get_text(BATTLE_CHANGE_BASE, timeout=timeout)
    data = extract_next_data(page_html)
    adjust = data["props"]["pageProps"]["adjust"]
    versions = [
        {"id": str(v["id"]), "title": str(v["title"])}
        for v in adjust.get("versions", [])
    ]
    latest_fighters = [
        str(f.get("fighter_url_name", "")) for f in adjust.get("fighter", [])
    ]
    return {
        "current_version": str(adjust.get("current_version", "")),
        "current_title": str(adjust.get("title", "")),
        "latest_changed_fighters": latest_fighters,
        "versions": versions,
        "source_url": BATTLE_CHANGE_BASE,
    }


def fetch_character_patch_history(
    slug: str,
    versions: list[dict[str, str]],
    depth: int = 6,
    timeout: int = 15,
) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    for ver in versions[:depth]:
        ver_id = ver["id"]
        ver_title = ver["title"]
        url = f"{BATTLE_CHANGE_BASE}/{ver_id}/{slug}"
        try:
            page_html = http_get_text(url, timeout=timeout)
            data = extract_next_data(page_html)
            adjust = data["props"]["pageProps"]["adjust"]
        except (urllib.error.URLError, KeyError, RuntimeError):
            continue

        fighter_entry = next(
            (
                f
                for f in adjust.get("fighter", [])
                if f.get("fighter_url_name") == slug
            ),
            None,
        )
        if not fighter_entry:
            history.append(
                {
                    "version_id": ver_id,
                    "title": ver_title,
                    "has_changes": False,
                    "source_url": url,
                    "changes": [],
                }
            )
            continue

        changes: list[dict[str, Any]] = []
        for item in fighter_entry.get("detail", []):
            move_title = strip_html(str(item.get("title", "")))
            notes = []
            for body_item in item.get("body", []):
                if isinstance(body_item, dict):
                    notes.append(
                        {
                            "category": strip_html(
                                str(body_item.get("category", ""))
                            ),
                            "text": strip_html(str(body_item.get("text", ""))),
                        }
                    )
                else:
                    notes.append({"category": "", "text": strip_html(str(body_item))})
            changes.append({"move": move_title, "notes": notes})

        history.append(
            {
                "version_id": ver_id,
                "title": ver_title,
                "has_changes": True,
                "source_url": url,
                "changes": changes,
            }
        )
    return history


def fetch_frame_data(slug: str, timeout: int = 15) -> dict[str, Any]:
    url = FRAME_DATA_URL_TMPL.format(slug=slug)
    try:
        page_html = http_get_text(url, timeout=timeout)
    except urllib.error.URLError as exc:
        return {"source_url": url, "error": str(exc), "moves": []}

    def _img_token(match: re.Match[str]) -> str:
        name = Path(match.group(1)).stem
        return f"{{{name}}}"

    processed = IMG_SRC_RE.sub(_img_token, page_html)
    moves: list[dict[str, str]] = []
    current_section = ""

    for tr_match in TR_RE.finditer(processed):
        cells = [strip_html(c.group(1)) for c in CELL_RE.finditer(tr_match.group(1))]
        if not cells:
            continue
        if len(cells) == 1 and cells[0]:
            current_section = cells[0]
            continue
        if cells[0] == "技名" or len(cells) < 7:
            continue
        moves.append(
            {
                "section": current_section,
                "name": cells[0],
                "startup": cells[1],
                "active": cells[2],
                "recovery": cells[3],
                "on_hit": cells[4],
                "on_block": cells[5],
                "cancel": cells[6],
                "damage": cells[7] if len(cells) > 7 else "",
                "notes": cells[-1] if len(cells) > 8 else "",
            }
        )

    return {
        "source_url": url,
        "movelist_url": MOVELIST_URL_TMPL.format(slug=slug),
        "move_count": len(moves),
        "moves": moves,
    }


def is_cache_fresh(cache_path: Path, max_age_hours: int) -> bool:
    if not cache_path.exists():
        return False
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
        fetched_at = datetime.fromisoformat(payload["fetched_at"])
        return datetime.now(timezone.utc) - fetched_at < timedelta(hours=max_age_hours)
    except Exception:
        return False


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description="Buckler's Boot Camp から最新パッチ日付・キャラ変更点・フレーム表を取得してキャッシュする"
    )
    parser.add_argument("character", help="対象キャラクター（例: aki, luke, cammy）")
    parser.add_argument("--history-depth", type=int, default=6)
    parser.add_argument("--max-age-hours", type=int, default=24)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--timeout", type=int, default=15)
    args = parser.parse_args()

    try:
        slug = normalize_slug(args.character)
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    char_cache_path = CACHE_DIR / f"{slug}_official.json"
    latest_cache_path = CACHE_DIR / "latest_patches.json"

    if not args.refresh and is_cache_fresh(char_cache_path, args.max_age_hours):
        payload = json.loads(char_cache_path.read_text(encoding="utf-8"))
        source_mode = "CACHE_HIT"
    else:
        try:
            overview = fetch_latest_patch_overview(timeout=args.timeout)
            patch_history = fetch_character_patch_history(
                slug, overview["versions"], depth=args.history_depth, timeout=args.timeout
            )
            frame_data = fetch_frame_data(slug, timeout=args.timeout)
        except Exception as exc:
            print(f"[ERROR] 公式データの取得に失敗しました: {exc}", file=sys.stderr)
            return 1

        now_iso = datetime.now(timezone.utc).isoformat()
        latest_payload = {"fetched_at": now_iso, **overview}
        latest_cache_path.write_text(
            json.dumps(latest_payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        last_char_change = next(
            (p for p in patch_history if p["has_changes"]), None
        )
        payload = {
            "fetched_at": now_iso,
            "character_slug": slug,
            "latest_patch": {
                "version_id": overview["current_version"],
                "title": overview["current_title"],
                "character_changed_in_latest": slug in overview["latest_changed_fighters"],
                "source_url": overview["source_url"],
            },
            "latest_character_patch": (
                {
                    "version_id": last_char_change["version_id"],
                    "title": last_char_change["title"],
                    "source_url": last_char_change["source_url"],
                    "change_count": len(last_char_change["changes"]),
                }
                if last_char_change
                else None
            ),
            "patch_history": patch_history,
            "frame_data": frame_data,
        }
        char_cache_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        source_mode = "FETCHED"

    lp = payload["latest_patch"]
    lcp = payload["latest_character_patch"]
    print(f"[{source_mode}] character={slug}")
    print(
        f"  最新パッチ: {lp['title']} (id={lp['version_id']}) "
        f"| 対象キャラ調整: {'あり' if lp['character_changed_in_latest'] else 'なし'}"
    )
    if lcp:
        print(
            f"  直近キャラ調整: {lcp['title']} (id={lcp['version_id']}, {lcp['change_count']}件) "
            f"| {lcp['source_url']}"
        )
    print(f"  公式フレーム抽出数: {payload['frame_data'].get('move_count', 0)}技")
    print(f"  キャッシュ保存先: {char_cache_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
