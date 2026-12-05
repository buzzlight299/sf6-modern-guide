#!/usr/bin/env python3
"""
YouTube 解説動画テキスト取得ツール（タイトル・投稿日・概要欄・字幕）

YouTubeのURLまたは動画IDを受け取り、以下を取得して data/cache/youtube/<id>.json へ
キャッシュしつつテキスト（またはJSON）で出力する。
  - タイトル / チャンネル名 / 投稿日 / 再生時間
  - 概要欄（チャプター・コンボレシピ等）
  - 字幕（日本語優先 → 英語、手動字幕優先 → 自動字幕）

※字幕には技名の誤変換が含まれるため、抽出したレシピは必ず公式フレーム表および
  モダン技制約マップと照合してからガイドに採用すること。

Usage:
    python app/tools/read/fetch_youtube_text.py "https://www.youtube.com/watch?v=XXXXXXXXXXX"
    python app/tools/read/fetch_youtube_text.py XXXXXXXXXXX --json --max-transcript-chars 8000
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
YT_CACHE_DIR = REPO_ROOT / "data" / "cache" / "youtube"

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def extract_video_id(url_or_id: str) -> str:
    raw = url_or_id.strip()
    if VIDEO_ID_RE.match(raw):
        return raw

    parsed = urllib.parse.urlparse(raw)
    host = parsed.netloc.lower()
    if "youtu.be" in host:
        cand = parsed.path.lstrip("/").split("/")[0]
        if VIDEO_ID_RE.match(cand):
            return cand
    if "youtube.com" in host or "youtube-nocookie.com" in host:
        qs = urllib.parse.parse_qs(parsed.query)
        if "v" in qs and VIDEO_ID_RE.match(qs["v"][0]):
            return qs["v"][0]
        parts = [p for p in parsed.path.split("/") if p]
        for idx, part in enumerate(parts):
            if part in ("shorts", "embed", "live") and idx + 1 < len(parts):
                cand = parts[idx + 1]
                if VIDEO_ID_RE.match(cand):
                    return cand

    raise ValueError(f"有効なYouTube URLまたは11文字動画IDではありません: {url_or_id!r}")


def http_get(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "ja-JP,ja;q=0.9,en-US;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def extract_json_object_after(text: str, marker: str) -> dict[str, Any] | None:
    idx = text.find(marker)
    if idx < 0:
        return None
    brace_start = text.find("{", idx + len(marker))
    if brace_start < 0:
        return None
    decoder = json.JSONDecoder()
    obj, _ = decoder.raw_decode(text, brace_start)
    return obj if isinstance(obj, dict) else None


def fetch_player_response_via_innertube(
    video_id: str, api_key: str, timeout: int = 15
) -> dict[str, Any] | None:
    """watchページ字幕URLが空を返す場合の InnerTube Android クライアント取得。"""
    url = f"https://www.youtube.com/youtubei/v1/player?key={api_key}"
    body = json.dumps(
        {
            "context": {
                "client": {
                    "clientName": "ANDROID",
                    "clientVersion": "20.10.38",
                    "hl": "ja",
                    "gl": "JP",
                }
            },
            "videoId": video_id,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "com.google.android.youtube/20.10.38 (Linux; U; Android 14)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def pick_best_caption_track(tracks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """日本語手動 → 日本語自動 → 英語手動 → 英語自動 → 先頭 の順で選択。"""
    if not tracks:
        return None

    def _score(track: dict[str, Any]) -> tuple[int, int]:
        lang = str(track.get("languageCode", "")).lower()
        is_asr = track.get("kind") == "asr"
        if lang.startswith("ja"):
            lang_rank = 0
        elif lang.startswith("en"):
            lang_rank = 1
        else:
            lang_rank = 2
        return (lang_rank, 1 if is_asr else 0)

    return sorted(tracks, key=_score)[0]


def parse_caption_payload(raw: str) -> list[dict[str, Any]]:
    raw_s = raw.strip()
    if not raw_s:
        return []

    segments: list[dict[str, Any]] = []
    if raw_s.startswith("{"):
        data = json.loads(raw_s)
        for ev in data.get("events", []):
            segs = ev.get("segs")
            if not segs:
                continue
            text = "".join(str(s.get("utf8", "")) for s in segs)
            text = re.sub(r"\s+", " ", text).strip()
            if not text:
                continue
            start_sec = round(float(ev.get("tStartMs", 0)) / 1000.0, 1)
            segments.append({"start": start_sec, "text": text})
        return segments

    # XML (timedtext srv1 / srv3)
    root = ET.fromstring(raw_s)
    for elem in root.iter():
        if elem.tag in ("text", "p"):
            text = "".join(elem.itertext())
            text = html_lib.unescape(re.sub(r"\s+", " ", text)).strip()
            if not text:
                continue
            if "start" in elem.attrib:
                start_sec = round(float(elem.attrib["start"]), 1)
            elif "t" in elem.attrib:
                start_sec = round(float(elem.attrib["t"]) / 1000.0, 1)
            else:
                start_sec = 0.0
            segments.append({"start": start_sec, "text": text})
    return segments


def fetch_caption_segments(
    player_response: dict[str, Any],
    video_id: str,
    api_key: str | None,
    timeout: int = 15,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    def _try_tracks(resp: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
        tracks = (
            resp.get("captions", {})
            .get("playerCaptionsTracklistRenderer", {})
            .get("captionTracks", [])
        )
        best = pick_best_caption_track(tracks)
        if not best or not best.get("baseUrl"):
            return [], {}
        meta = {
            "language": str(best.get("languageCode", "")),
            "kind": str(best.get("kind", "manual")),
            "name": str(
                best.get("name", {}).get("simpleText")
                or (best.get("name", {}).get("runs") or [{}])[0].get("text", "")
            ),
        }
        base_url = str(best["baseUrl"])
        for fmt in ("&fmt=json3", ""):
            try:
                raw = http_get(base_url + fmt, timeout=timeout)
                segs = parse_caption_payload(raw)
                if segs:
                    return segs, meta
            except Exception:
                continue
        return [], meta

    # 1. watchページのplayerResponseから試行
    segs, meta = _try_tracks(player_response)
    if segs:
        return segs, meta

    # 2. InnerTube ANDROID クライアントで再試行（標準ライブラリのみ）
    if api_key:
        android_resp = fetch_player_response_via_innertube(
            video_id, api_key, timeout=timeout
        )
        if android_resp:
            segs, meta = _try_tracks(android_resp)
            if segs:
                return segs, meta

    # 3. 任意: youtube-transcript-api が環境にインストール済みならフォールバック
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore

        api = YouTubeTranscriptApi()
        fetched = api.fetch(video_id, languages=["ja", "en"])
        segs = [
            {"start": round(float(item.start), 1), "text": str(item.text).strip()}
            for item in fetched
            if str(item.text).strip()
        ]
        if segs:
            return segs, {
                "language": getattr(fetched, "language_code", "unknown"),
                "kind": "auto" if getattr(fetched, "is_generated", False) else "manual",
                "name": "youtube-transcript-api",
            }
    except Exception:
        pass

    return [], meta


def format_timestamp(seconds: float) -> str:
    total = int(seconds)
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def fetch_youtube_video(video_id: str, timeout: int = 15) -> dict[str, Any]:
    watch_url = f"https://www.youtube.com/watch?v={video_id}&hl=ja"
    page_html = http_get(watch_url, timeout=timeout)

    player_resp = extract_json_object_after(page_html, "var ytInitialPlayerResponse =")
    if not player_resp:
        player_resp = extract_json_object_after(page_html, "ytInitialPlayerResponse =")
    if not player_resp:
        raise RuntimeError("ytInitialPlayerResponse を取得できませんでした。")

    api_key_match = re.search(r'"INNERTUBE_API_KEY":"([^"]+)"', page_html)
    api_key = api_key_match.group(1) if api_key_match else None

    vd = player_resp.get("videoDetails", {})
    mf = player_resp.get("microformat", {}).get("playerMicroformatRenderer", {})

    segments, caption_meta = fetch_caption_segments(
        player_resp, video_id, api_key, timeout=timeout
    )
    transcript_lines = [
        f"[{format_timestamp(s['start'])}] {s['text']}" for s in segments
    ]

    return {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "title": str(vd.get("title", "")),
        "author": str(vd.get("author", "")),
        "publish_date": str(mf.get("publishDate", "")),
        "upload_date": str(mf.get("uploadDate", "")),
        "length_seconds": int(vd.get("lengthSeconds", 0) or 0),
        "view_count": str(vd.get("viewCount", "")),
        "description": str(vd.get("shortDescription", "")),
        "caption_meta": caption_meta,
        "transcript_segment_count": len(segments),
        "transcript_text": "\n".join(transcript_lines),
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description="YouTube動画のタイトル・投稿日・概要欄・字幕を取得する"
    )
    parser.add_argument("target", help="YouTubeのURLまたは11文字の動画ID")
    parser.add_argument("--json", action="store_true", help="JSON形式で出力する")
    parser.add_argument("--refresh", action="store_true", help="キャッシュを無視して再取得")
    parser.add_argument(
        "--max-transcript-chars",
        type=int,
        default=6000,
        help="テキスト表示時の字幕最大文字数（0で全量表示、デフォルト: 6000）",
    )
    parser.add_argument("--timeout", type=int, default=15)
    args = parser.parse_args()

    try:
        video_id = extract_video_id(args.target)
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    YT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = YT_CACHE_DIR / f"{video_id}.json"

    if not args.refresh and cache_path.exists():
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
        mode = "CACHE_HIT"
    else:
        try:
            payload = fetch_youtube_video(video_id, timeout=args.timeout)
        except Exception as exc:
            print(f"[ERROR] YouTube情報の取得に失敗しました: {exc}", file=sys.stderr)
            return 1
        cache_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        mode = "FETCHED"

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"[{mode}] {payload['url']}")
    print(f"タイトル: {payload['title']}")
    print(f"チャンネル: {payload['author']}")
    print(
        f"投稿日: {payload['publish_date'] or payload['upload_date']} "
        f"| 長さ: {format_timestamp(payload['length_seconds'])} "
        f"| キャッシュ: {cache_path}"
    )
    print("\n--- 概要欄 ---")
    print(payload["description"] or "（概要欄なし）")
    print("\n--- 字幕 ---")
    cm = payload.get("caption_meta") or {}
    if payload["transcript_text"]:
        print(
            f"(言語: {cm.get('language', '?')} / 種別: {cm.get('kind', '?')} / "
            f"セグメント数: {payload['transcript_segment_count']})"
        )
        t = payload["transcript_text"]
        if args.max_transcript_chars > 0 and len(t) > args.max_transcript_chars:
            print(t[: args.max_transcript_chars])
            print(f"\n... (全 {len(t)} 文字中 {args.max_transcript_chars} 文字を表示。全量はキャッシュJSON参照)")
        else:
            print(t)
    else:
        print("（字幕なし、または取得不可）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
