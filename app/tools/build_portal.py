#!/usr/bin/env python3
"""
SF6 モダン攻略ポータル生成スクリプト（標準ライブラリのみ）

combos/*.md の全キャラファイルを読み込み、サブモニターでトレモ中に見返しやすい
ダークモード・優先度フィルタ付きポータル（プロジェクト直下 index.html）を自動生成する。

Usage:
    python app/tools/build_portal.py
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
COMBOS_DIR = REPO_ROOT / "combos"
CACHE_DIR = REPO_ROOT / "data" / "cache"
OUTPUT_HTML = REPO_ROOT / "index.html"

PRIORITY_ITEM_RE = re.compile(
    r"^(\s*)(?:-\s+|\d+\.\s+)\*\*【優先度([SAB])】(.*?)\*\*(.*)$"
)
SUB_FIELD_RE = re.compile(
    r"^\s*-\s+(本命ルート(?:（[^）]+）)?|簡易代用(?:（[^）]+）)?|ルート(?:（[^）]+）)?|いつ狙うか|繋ぐコツ|コツ|攻め方|詳しい成立条件|成功させるコツと失敗対策|ゲージ|鮮度)[：:]\s*(.*)$"
)
URL_RE = re.compile(r"(https?://[^\s<>\)]+)")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def detect_tier_from_heading(text: str) -> str | None:
    if "優先度S" in text:
        return "S"
    if "優先度A" in text:
        return "A"
    if "優先度B" in text:
        return "B"
    return None


def format_route_code(code_text: str) -> str:
    escaped = html_lib.escape(code_text)
    escaped = escaped.replace("＞", '<span class="route-arrow">＞</span>')
    escaped = escaped.replace("→", '<span class="route-arrow">→</span>')
    return f'<span class="route-code">{escaped}</span>'


def format_inline(text: str, *, route_mode: bool = False) -> str:
    """インラインMarkdown（コード・太字・斜体・リンク・URL・優先度バッジ）をHTML変換。"""
    placeholders: list[str] = []

    def _stash(rendered: str) -> str:
        idx = len(placeholders)
        placeholders.append(rendered)
        return f"\x00PH{idx}\x00"

    # 1. バッククォート（コード/コマンド表記）を退避
    def _code_repl(m: re.Match[str]) -> str:
        raw = m.group(1)
        if route_mode or "＞" in raw:
            return _stash(format_route_code(raw))
        return _stash(f'<code class="cmd-chip">{html_lib.escape(raw)}</code>')

    text = re.sub(r"`([^`]+)`", _code_repl, text)

    # 2. Markdownリンクを退避
    def _link_repl(m: re.Match[str]) -> str:
        label = html_lib.escape(m.group(1))
        href = html_lib.escape(m.group(2), quote=True)
        if href.startswith("http://") or href.startswith("https://"):
            return _stash(
                f'<a href="{href}" target="_blank" rel="noopener noreferrer">{label}</a>'
            )
        return _stash(f'<span class="local-ref">{label}</span>')

    text = MD_LINK_RE.sub(_link_repl, text)

    # 3. 残りの生HTMLをエスケープ
    text = html_lib.escape(text)

    # 4. 生URLをリンク化
    def _url_repl(m: re.Match[str]) -> str:
        url = m.group(1)
        return f'<a href="{url}" target="_blank" rel="noopener noreferrer">{url}</a>'

    text = URL_RE.sub(_url_repl, text)

    # 5. 優先度バッジ
    text = text.replace(
        "【優先度S】", '<span class="tier-badge tier-s">優先度S</span>'
    )
    text = text.replace(
        "【優先度A】", '<span class="tier-badge tier-a">優先度A</span>'
    )
    text = text.replace(
        "【優先度B】", '<span class="tier-badge tier-b">優先度B</span>'
    )

    # 6. 鮮度・要検証バッジ
    text = text.replace(
        "要検証", '<span class="status-warn">要検証</span>'
    )

    # 7. 太字・斜体
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)

    # 8. 退避したHTMLを復元
    for idx, rendered in enumerate(placeholders):
        text = text.replace(f"\x00PH{idx}\x00", rendered)

    return text


def render_table(table_lines: list[str]) -> str:
    rows = [
        [c.strip() for c in line.strip().strip("|").split("|")]
        for line in table_lines
    ]
    if len(rows) < 2:
        return ""
    header = rows[0]
    body_rows = rows[2:]

    parts = ['<div class="table-wrap"><table><thead><tr>']
    for col in header:
        parts.append(f"<th>{format_inline(col)}</th>")
    parts.append("</tr></thead><tbody>")

    for row in body_rows:
        row_text = " ".join(row)
        tier_attr = ""
        if "【優先度S】" in row_text:
            tier_attr = ' data-tier="S"'
        elif "【優先度A】" in row_text:
            tier_attr = ' data-tier="A"'
        elif "【優先度B】" in row_text:
            tier_attr = ' data-tier="B"'
        parts.append(f"<tr{tier_attr}>")
        for col in row:
            parts.append(f"<td>{format_inline(col)}</td>")
        parts.append("</tr>")
    parts.append("</tbody></table></div>")
    return "".join(parts)


TAG_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("対空", re.compile(r"対空|空対空|ジャンプ.*落|前飛び")),
    ("画面端", re.compile(r"画面端|壁やられ|端限定|端到達|端付近|端脱出|端の")),
    ("起き攻め", re.compile(r"起き攻め|詐欺飛び|持続重ね|フレーム消費|セットプレイ|柔道|シミー")),
    ("確反・パニカン", re.compile(r"パニカン|確定反撃|確反|無敵技ガード|ドライブインパクト|スタン")),
    ("SA・リーサル", re.compile(r"\bSA[123]\b|\bCA\b|リーサル|倒し切|フルゲージ|ライトニングビースト|サイコキャノン")),
    ("要検証", re.compile(r"要検証")),
]


def make_card_id(slug: str, title: str, seen: dict[str, int]) -> str:
    norm = re.sub(r"\s+", " ", title).strip()
    digest = hashlib.md5(f"{slug}:{norm}".encode("utf-8")).hexdigest()[:8]
    base = f"{slug}-{digest}"
    cnt = seen.get(base, 0)
    seen[base] = cnt + 1
    return base if cnt == 0 else f"{base}-{cnt}"


def extract_card_tags(sec_title: str, title: str, sub_lines: list[str]) -> list[str]:
    joined = f"{sec_title}\n{title}\n" + "\n".join(sub_lines)
    tags: list[str] = []
    if "画面端" in sec_title:
        tags.append("画面端")
    if "起き攻め" in sec_title:
        tags.append("起き攻め")
    if "最大リターン" in sec_title:
        tags.append("確反・パニカン")
    for tag_name, pat in TAG_RULES:
        if tag_name not in tags and pat.search(joined):
            tags.append(tag_name)
    return tags[:4]


def strip_md_inline(text: str) -> str:
    s = re.sub(r"`([^`]+)`", r"\1", text)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", s)
    return s.strip()


def extract_modern_diffs(md_text: str) -> list[dict[str, str]]:
    m = re.search(r"^##\s+5\..*?(?=^##\s+6\.|\Z)", md_text, flags=re.M | re.S)
    if not m:
        return []
    diffs: list[dict[str, str]] = []
    for line in m.group(0).splitlines():
        s = line.strip()
        if not s.startswith("|") or re.match(r"^\|[\s:\-|]+\|$", s):
            continue
        cols = [c.strip() for c in s.strip("|").split("|")]
        if len(cols) < 3:
            continue
        status_col = cols[1]
        if "❌" in status_col:
            kind = "omitted"
            badge = "使用不可"
        elif "△" in status_col:
            kind = "conditional"
            badge = "条件付き"
        else:
            continue
        diffs.append(
            {
                "move": strip_md_inline(cols[0]),
                "kind": kind,
                "badge": badge,
                "alt": cols[2],
                "impact": cols[3] if len(cols) >= 4 else "",
            }
        )
    return diffs


def extract_oki_table_rows(md_text: str) -> list[dict[str, str]]:
    m = re.search(r"^##\s+10\..*?(?=^##\s+11\.|\Z)", md_text, flags=re.M | re.S)
    if not m:
        return []
    rows: list[dict[str, str]] = []
    header: list[str] = []
    in_table = False
    for line in m.group(0).splitlines():
        s = line.strip()
        if s.startswith("|"):
            if re.match(r"^\|[\s:\-|]+\|$", s):
                in_table = True
                continue
            cols = [c.strip() for c in s.strip("|").split("|")]
            if not in_table:
                header = cols
                continue
            if len(cols) >= 4:
                # 優先度列が先頭にある6列/5列テーブルと、4列テーブルの両対応
                if header and "優先度" in header[0]:
                    sit = cols[1]
                    has_adv_col = len(header) >= 3 and ("有利" in header[2] or "フレーム" in header[2])
                    if has_adv_col:
                        adv = cols[2]
                        setup = cols[3] if len(cols) > 3 else ""
                        mixup = cols[4] if len(cols) > 4 else ""
                    else:
                        adv = cols[2]
                        setup = ""
                        mixup = cols[3]
                else:
                    sit, adv, setup, mixup = cols[0], cols[1], cols[2], cols[3]
                rows.append(
                    {
                        "situation": sit,
                        "adv": adv,
                        "setup": setup,
                        "mixup": mixup,
                    }
                )
        elif in_table:
            break
    return rows


def extract_invincible_summary(
    cache_data: dict[str, Any] | None, cards_meta: list[dict[str, Any]]
) -> list[str]:
    items: list[str] = []
    od_full: list[str] = []
    sa_inv: list[str] = []

    if cache_data:
        moves = cache_data.get("frame_data", {}).get("moves", [])
        seen_names: set[str] = set()
        for mv in moves:
            name = str(mv.get("name", "")).strip()
            note = str(mv.get("notes", "")).strip()
            startup = str(mv.get("startup", "")).strip()
            if not name or not note:
                continue
            if "ドライブリバーサル" in name or "ジャストパリィ" in name or "CA " in name or "ホールド" in name:
                continue
            clean_name = re.sub(r"（[^）]*）", "", name).strip()
            clean_name = re.sub(r"\{[^}]+\}", "", clean_name).strip()
            clean_name = re.sub(r"^【[^】]+】\s*", "", clean_name).strip()
            if clean_name in seen_names:
                continue
            if "完全無敵" in note:
                inv_m = re.search(r"(\d+-\d+F\s*完全無敵)", note)
                inv_lbl = inv_m.group(1) if inv_m else "完全無敵"
                entry = f"`{clean_name}`（発生{startup}F・{inv_lbl}）"
                if clean_name.startswith("OD"):
                    od_full.append(entry)
                    seen_names.add(clean_name)
                elif clean_name.startswith("SA"):
                    sa_inv.append(entry)
                    seen_names.add(clean_name)
            elif "打撃・投げに対して無敵" in note and clean_name.startswith("SA"):
                inv_m = re.search(r"(\d+-\d+F\s*打撃・投げに対して無敵)", note)
                inv_lbl = inv_m.group(1) if inv_m else "打撃・投げ無敵"
                sa_inv.append(f"`{clean_name}`（発生{startup}F・{inv_lbl}）")
                seen_names.add(clean_name)

    if od_full:
        items.append("**OD完全無敵**：" + " / ".join(od_full[:2]))
    elif cache_data:
        items.append("**OD完全無敵なし**：切り返しは **SA** または **ドライブリバーサル** を使用")

    if sa_inv:
        items.append("**SA無敵**：" + " / ".join(sa_inv[:3]))

    if not items:
        for c in cards_meta:
            if re.search(r"完全無敵|無敵切り返し|切り返し", c["raw_text"]):
                route = c["main_route"] or c["title"]
                items.append(f"`{strip_md_inline(route)}`")
                break
    return items


def build_quick_reference_html(
    slug: str,
    cards_meta: list[dict[str, Any]],
    modern_diffs: list[dict[str, str]],
    oki_rows: list[dict[str, str]],
    cache_data: dict[str, Any] | None,
) -> str:
    used_ids: set[str] = set()

    def _pick(
        pattern: str,
        *,
        prefer_sec: tuple[int, ...] = (),
        prefer_s: bool = True,
        allow_used: bool = False,
    ) -> dict[str, Any] | None:
        rx = re.compile(pattern)
        candidates = []
        for c in cards_meta:
            if not allow_used and c["id"] in used_ids:
                continue
            if rx.search(c["title"] + "\n" + c["when"] + "\n" + c["main_route"]):
                score = 0
                if prefer_s and c["tier"] == "S":
                    score += 10
                elif c["tier"] == "A":
                    score += 4
                if c["sec_num"] in prefer_sec:
                    score += 6
                if rx.search(c["title"]):
                    score += 5
                candidates.append((score, c))
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0], reverse=True)
        chosen = candidates[0][1]
        used_ids.add(chosen["id"])
        return chosen

    card_4f = _pick(r"4F|最速|暴れ|弱攻撃|小技|アシスト.*弱", prefer_sec=(7, 6))
    card_aa = _pick(r"対空|空対空", prefer_sec=(6,))
    card_main = _pick(
        r"キャンセルラッシュ|主力|標準|フリッカー|中足|奮迅|ワイルドエッジ|行雲流水|悪鬼蛇行",
        prefer_sec=(6, 7),
    )
    if not card_main:
        card_main = _pick(r".", prefer_sec=(7, 6))
    card_punish = _pick(
        r"ドライブインパクト|パニカン|壁やられ|確定反撃|無敵技ガード",
        prefer_sec=(8, 9, 7),
    )
    card_oki = _pick(r"起き攻め|詐欺飛び|持続|柔道|サプライズ|前投げ|脱出", prefer_sec=(10,))

    def _render_card_ref(card: dict[str, Any] | None, fallback: str) -> str:
        if not card:
            return f'<p class="qr-text">{format_inline(fallback)}</p>'
        route_html = ""
        if card["main_route"]:
            route_html = (
                f'<div class="qr-route">{format_inline(card["main_route"], route_mode=True)}</div>'
            )
        sub_html = ""
        if card["sub_route"]:
            sub_html = (
                f'<div class="qr-sub"><span class="qr-sub-lbl">簡易</span> '
                f'{format_inline(card["sub_route"], route_mode=True)}</div>'
            )
        note = card["tip"] or card["when"]
        note_short = note if len(note) <= 115 else note[:112] + "…"
        note_html = (
            f'<p class="qr-note">{format_inline(note_short)}</p>' if note_short else ""
        )
        return (
            f'<div class="qr-card-name">{format_inline(card["title"])}</div>'
            f"{route_html}{sub_html}{note_html}"
        )

    inv_lines = extract_invincible_summary(cache_data, cards_meta)
    inv_html = "".join(
        f'<div class="qr-inv-line">{format_inline(line)}</div>' for line in inv_lines
    )

    if oki_rows:
        oki_items = "".join(
            f'<div class="qr-oki-row">'
            f'<div class="qr-oki-top"><strong>{format_inline(r["situation"])}</strong>'
            f'<span class="qr-adv">{format_inline(r["adv"])}</span></div>'
            f'<div class="qr-oki-body">{format_inline(r["setup"])} → {format_inline(r["mixup"])}</div>'
            f"</div>"
            for r in oki_rows[:2]
        )
        oki_html = oki_items
    else:
        oki_html = _render_card_ref(card_oki, "第10章「起き攻め・セットプレイ」を参照")

    # Modern diff badges
    if modern_diffs:
        diff_cards = []
        for d in modern_diffs:
            cls = "diff-omitted" if d["kind"] == "omitted" else "diff-cond"
            icon = "❌" if d["kind"] == "omitted" else "△"
            diff_cards.append(
                f'<div class="diff-card {cls}">'
                f'<div class="diff-head">'
                f'<span class="diff-badge {cls}">{icon} {html_lib.escape(d["badge"])}</span>'
                f'<strong class="diff-move">{html_lib.escape(d["move"])}</strong>'
                f"</div>"
                f'<div class="diff-alt">{format_inline(d["alt"])}</div>'
                f"</div>"
            )
        diffs_html = (
            f'<div class="qr-diff-section">'
            f'<div class="qr-diff-header">'
            f'<h3>モダン技差分バッジ（クラシックとの違い）</h3>'
            f'<span class="qr-diff-count">対象 {len(modern_diffs)} 件</span>'
            f"</div>"
            f'<div class="diff-grid">{"".join(diff_cards)}</div>'
            f"</div>"
        )
    else:
        diffs_html = ""

    return (
        f'<div class="quick-ref-view" data-view-panel="quick" data-slug="{slug}">'
        f'<div class="qr-intro">対戦前のロード中・スマホ1画面で確認できる<strong>要点5点＋モダン技差分</strong>です。</div>'
        f'<div class="qr-grid">'
        f'<article class="qr-box qr-accent-s"><div class="qr-box-label">1. 最速4F暴れ・小技確反</div>{_render_card_ref(card_4f, "第7章「弱攻撃始動」を参照")}</article>'
        f'<article class="qr-box qr-accent-a"><div class="qr-box-label">2. 安定対空</div>{_render_card_ref(card_aa, "第6章「対空」を参照")}</article>'
        f'<article class="qr-box qr-accent-warn"><div class="qr-box-label">3. 無敵切り返し（OD / SA）</div><div class="qr-inv-list">{inv_html}</div></article>'
        f'<article class="qr-box qr-accent-s"><div class="qr-box-label">4. 主力コンボ＆確定反撃</div>{_render_card_ref(card_main, "")}'
        + (
            f'<div class="qr-divider"></div>{_render_card_ref(card_punish, "")}'
            if card_punish
            else ""
        )
        + f"</article>"
        f'<article class="qr-box qr-accent-b qr-span-full"><div class="qr-box-label">5. 基本起き攻め・有利フレーム</div>{oki_html}</article>'
        f"</div>"
        f"{diffs_html}"
        f"</div>"
    )


def _norm_move_key(text: str) -> str:
    s = re.sub(r"（[^）]*）|\([^)]*\)", "", text)
    s = re.sub(r"【[^】]*】", "", s)
    s = re.sub(r"[\s・/]+", "", s)
    return s.strip()


def extract_modern_move_maps(
    md_text: str,
) -> tuple[list[str], dict[str, str]]:
    """第5章テーブルから (モダン不可技トークン一覧, モダン使用可能技の入力ヒント辞書) を抽出する。"""
    m = re.search(r"^##\s+5\..*?(?=^##\s+6\.|\Z)", md_text, flags=re.M | re.S)
    if not m:
        return [], {}
    omitted_tokens: list[str] = []
    input_hints: dict[str, str] = {}

    for line in m.group(0).splitlines():
        s = line.strip()
        if not s.startswith("|") or re.match(r"^\|[\s:\-|]+\|$", s):
            continue
        cols = [c.strip() for c in s.strip("|").split("|")]
        if len(cols) < 3:
            continue
        raw_name = strip_md_inline(cols[0])
        status = cols[1]
        inp = strip_md_inline(cols[2])
        base_name = re.sub(r"（[^）]*）|\([^)]*\)", "", raw_name).strip()

        if "❌" in status:
            # 「弱 / 中波動拳」「弱・強バックステップローリング」などを展開
            m_split = re.match(r"^([弱中強])\s*[/・]\s*([弱中強])\s*(.+)$", base_name)
            if m_split:
                omitted_tokens.append(_norm_move_key(m_split.group(1) + m_split.group(3)))
                omitted_tokens.append(_norm_move_key(m_split.group(2) + m_split.group(3)))
            else:
                tok = _norm_move_key(base_name)
                if tok and "ジャンプ" not in tok:
                    omitted_tokens.append(tok)
        elif "⭕" in status or "△" in status:
            # モダン入力ヒントを登録
            key = _norm_move_key(base_name)
            if key and inp:
                # 長すぎる場合は最初の入力候補を簡潔に
                short_inp = inp.split("（")[0].strip()
                input_hints[key] = short_inp[:32]

    return omitted_tokens, input_hints


def _is_move_omitted_in_modern(move_name: str, omitted_tokens: list[str]) -> bool:
    norm = _norm_move_key(move_name)
    if not norm:
        return False
    for tok in omitted_tokens:
        if not tok:
            continue
        if norm == tok:
            return True
        # 特殊技・固有技（立ち/しゃがみ通常技は完全一致のみ）
        if not tok.startswith(("立ち", "しゃがみ")):
            if tok in norm and not (norm.startswith("OD") and not tok.startswith("OD")):
                return True
    return False


def _parse_single_official_move(mv: dict[str, Any]) -> dict[str, Any]:
    raw = str(mv.get("name", ""))
    # Bucklerのアイコン＋強度文字（例: {icon_kick_l}弱）を除去
    cleaned = re.sub(r"\{icon_(?:punch|kick)_[lmh]\}[弱中強]?", "", raw)
    cleaned = re.sub(r"\{[^}]+\}", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    base = re.sub(r"（[^）]*）", "", cleaned).strip()

    st_s = str(mv.get("startup", "")).strip()
    act_s = str(mv.get("active", "")).strip()
    rec_s = str(mv.get("recovery", "")).strip()
    hit_s = str(mv.get("on_hit", "")).strip()
    blk_s = str(mv.get("on_block", "")).strip()
    notes = str(mv.get("notes", "")).strip()
    cancel = str(mv.get("cancel", "")).strip()
    damage = str(mv.get("damage", "")).strip()

    st_m = re.match(r"(\d+)", st_s)
    startup = int(st_m.group(1)) if st_m else None

    act_start: int | None = None
    act_end: int | None = None
    if "," in act_s:
        segs = re.findall(r"(\d+)\s*-\s*(\d+)", act_s)
        if startup is not None:
            for a_str, b_str in segs:
                a_i, b_i = int(a_str), int(b_str)
                if a_i == startup and a_i <= b_i <= 60:
                    act_start, act_end = a_i, b_i
                    break
            if act_start is None:
                m2 = re.search(rf"{startup}\s*-\s*(\d+)", act_s.split(",")[0])
                if m2:
                    act_start, act_end = startup, int(m2.group(1))
    else:
        am = re.match(r"(\d+)\s*-\s*(\d+)", act_s)
        if am:
            act_start, act_end = int(am.group(1)), int(am.group(2))
        elif re.match(r"^\d+$", act_s):
            act_start = act_end = int(act_s)

    total: int | None = None
    whiff_extra = 0
    we_m = re.search(r"空振り(?:時|で)?硬直\s*(\d+)F\s*増加", notes)
    if we_m:
        whiff_extra = int(we_m.group(1))

    tot_m = re.search(r"全体\s*(\d+)", rec_s)
    if tot_m:
        total = int(tot_m.group(1))
    else:
        rm = re.search(r"(\d+)", rec_s)
        if rm and act_end is not None and "着地" not in rec_s:
            total = act_end + int(rm.group(1))

    whiff_total = (total + whiff_extra) if total is not None else None

    def _signed(val: str) -> int | None:
        sm = re.match(r"([+-]?\d+)", val)
        return int(sm.group(1)) if sm else None

    dmg_m = re.match(r"(\d+)", damage)
    dmg_int = int(dmg_m.group(1)) if dmg_m else 0

    return {
        "name": base,
        "full_name": cleaned,
        "startup": startup,
        "act_start": act_start,
        "act_end": act_end,
        "total": total,
        "whiff_total": whiff_total,
        "whiff_extra": whiff_extra,
        "on_hit": _signed(hit_s),
        "on_hit_raw": hit_s,
        "on_block": _signed(blk_s),
        "on_block_raw": blk_s,
        "cancel": cancel,
        "damage": dmg_int,
        "damage_raw": damage,
        "notes": notes,
    }


def _match_combos_for_move(
    move_name: str,
    modern_input: str,
    startup: int,
    cards_meta: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """確定反撃候補の技から繋がる攻略ガイド内のコンボを自動紐付けする。"""
    tokens = [move_name]
    if modern_input:
        for part in re.split(r"[/・、]", modern_input):
            p = part.strip()
            if len(p) >= 2 and p not in ("弱", "中", "強"):
                tokens.append(p)
    # 4F/5F弱攻撃には4F暴れカードを紐付け
    is_light = startup <= 5 and ("弱" in move_name)
    scored: list[tuple[int, dict[str, str]]] = []
    for c in cards_meta:
        route = c.get("main_route") or ""
        if not route:
            continue
        hay = c["title"] + " " + route
        score = 0
        for tok in tokens:
            if tok and tok in route:
                score += 10
            elif tok and tok in c["title"]:
                score += 6
        if is_light and re.search(r"4F|弱攻撃|小技|アシスト\(A\)\+弱", hay):
            score += 4
        if score > 0:
            if c["tier"] == "S":
                score += 3
            elif c["tier"] == "A":
                score += 1
            scored.append(
                (
                    score,
                    {
                        "title": c["title"],
                        "tier": c["tier"],
                        "route": strip_md_inline(route),
                        "cardId": c["id"],
                    },
                )
            )
    scored.sort(key=lambda x: x[0], reverse=True)
    seen: set[str] = set()
    res: list[dict[str, str]] = []
    for _, item in scored:
        if item["cardId"] not in seen:
            seen.add(item["cardId"])
            res.append(item)
        if len(res) >= 2:
            break
    return res


def build_tools_dataset_for_char(
    slug: str,
    short_name: str,
    md_text: str,
    cache_data: dict[str, Any] | None,
    cards_meta: list[dict[str, Any]],
    oki_rows: list[dict[str, str]],
) -> dict[str, Any]:
    omitted_tokens, input_hints = extract_modern_move_maps(md_text)
    punish_moves: list[dict[str, Any]] = []
    excluded_moves: list[str] = []
    frame_kills: list[dict[str, Any]] = []
    meaty_moves: list[dict[str, Any]] = []
    opponent_unsafe: list[dict[str, Any]] = []

    if cache_data:
        raw_moves = cache_data.get("frame_data", {}).get("moves", [])
        seen_punish: set[str] = set()
        seen_fk: set[str] = set()
        seen_meaty: set[str] = set()
        seen_opp: set[str] = set()

        for raw_mv in raw_moves:
            mv = _parse_single_official_move(raw_mv)
            name = mv["name"]
            full = mv["full_name"]
            if not name:
                continue
            # 共通システム・空中技・CA重複・ホールド/派生限定を整理
            if any(
                k in full
                for k in (
                    "ジャンプ中",
                    "垂直ジャンプ",
                    "空中",
                    "ドライブパリィ",
                    "ジャストパリィ",
                    "ドライブラッシュ",
                    "CA ",
                    "【ライトニングビースト】",
                    "【猛毒牙】",
                    "ホールド",
                )
            ):
                continue
            if name.startswith("ジャンプ"):
                continue

            is_step = name in ("前方ステップ", "後方ステップ") or any(
                k in name for k in ("サプライズフォワード", "サプライズバック", "キルステップ", "悪鬼蛇行")
            )
            if is_step and mv["total"] is not None:
                fk_key = f"{name}-{mv['total']}"
                if fk_key not in seen_fk:
                    seen_fk.add(fk_key)
                    frame_kills.append(
                        {
                            "label": f"{name}（全体 {mv['total']}F）",
                            "name": name,
                            "total": mv["total"],
                            "kind": "step",
                        }
                    )
                continue

            # システム共通の投げ・DI・Dリバはフレーム消費・確反から分離（投げ/DIは別途扱える）
            if any(k in name for k in ("ドライブリバーサル", "ドライブインパクト")):
                if (
                    mv["on_block"] is not None
                    and mv["on_block"] <= -4
                    and "ガード時" in full
                    and "ドライブリバーサル" not in seen_opp
                ):
                    seen_opp.add("ドライブリバーサル")
                    opponent_unsafe.append(
                        {"label": f"ドライブリバーサル（ガード {mv['on_block']}F）", "block": mv["on_block"]}
                    )
                continue

            is_throw = "近距離で" in full and mv["damage"] in (1200, 2040)
            if is_throw:
                continue

            # モダン不可技チェック
            if _is_move_omitted_in_modern(name, omitted_tokens):
                if name not in excluded_moves:
                    excluded_moves.append(name)
                continue

            norm_key = _norm_move_key(name)
            modern_hint = input_hints.get(norm_key, "")

            # カテゴリ分類
            is_sa = name.startswith(("SA1", "SA2", "SA3"))
            is_normal = name.startswith(("立ち", "しゃがみ"))
            is_od = name.startswith("OD")
            is_special = is_od or (
                not is_normal
                and not is_sa
                and any(
                    k in raw_mv.get("name", "")
                    for k in ("{key-dl}", "{key-dr}", "{key-lc}", "{key-dc}")
                )
            )
            category = "sa" if is_sa else ("special" if is_special else "normal")

            # 相手キャラの「ガード時不利な主要技」収集（確反チェッカーの相手プリセット用）
            if (
                mv["on_block"] is not None
                and mv["on_block"] <= -5
                and mv["startup"] is not None
                and name not in seen_opp
                and (
                    is_od
                    or is_sa
                    or name in ("しゃがみ中K", "しゃがみ強K")
                    or (mv["on_block"] <= -10 and mv["damage"] >= 800)
                )
            ):
                seen_opp.add(name)
                opponent_unsafe.append(
                    {
                        "label": f"{name}（ガード {mv['on_block']}F）",
                        "block": mv["on_block"],
                    }
                )

            # 確定反撃候補（地上打撃・発生3F〜30F・ダメージあり）
            if (
                mv["startup"] is not None
                and 3 <= mv["startup"] <= 30
                and mv["damage"] > 0
                and "中に）" not in full
                and name not in seen_punish
            ):
                seen_punish.add(name)
                combos = _match_combos_for_move(name, modern_hint, mv["startup"], cards_meta)
                punish_moves.append(
                    {
                        "name": name,
                        "modernInput": modern_hint,
                        "category": category,
                        "startup": mv["startup"],
                        "active": f"{mv['act_start']}-{mv['act_end']}"
                        if mv["act_start"] and mv["act_end"]
                        else "",
                        "onHit": mv["on_hit"],
                        "onHitRaw": mv["on_hit_raw"],
                        "onBlock": mv["on_block"],
                        "onBlockRaw": mv["on_block_raw"],
                        "cancel": mv["cancel"],
                        "damage": mv["damage"],
                        "combos": combos,
                    }
                )

            # フレーム消費技（モダンで使用可能な通常技・特殊技、空振り全体F確定のもの）
            if (
                category == "normal"
                and mv["whiff_total"] is not None
                and 8 <= mv["whiff_total"] <= 55
                and "中に）" not in full
                and name not in seen_fk
            ):
                seen_fk.add(name)
                extra_txt = f"※空振り+{mv['whiff_extra']}F込" if mv["whiff_extra"] else ""
                inp_txt = f"[{modern_hint}] " if modern_hint else ""
                frame_kills.append(
                    {
                        "label": f"{inp_txt}{name}（空振り全体 {mv['whiff_total']}F{extra_txt}）",
                        "name": name,
                        "total": mv["whiff_total"],
                        "kind": "move",
                    }
                )

            # 持続重ね候補（モダンで使用可能な通常技・特殊技で持続とガード/ヒット差がある技）
            if (
                category == "normal"
                and mv["startup"] is not None
                and mv["act_end"] is not None
                and mv["on_block"] is not None
                and "中に）" not in full
                and name not in seen_meaty
            ):
                seen_meaty.add(name)
                meaty_moves.append(
                    {
                        "name": name,
                        "modernInput": modern_hint,
                        "startup": mv["startup"],
                        "actEnd": mv["act_end"],
                        "activeCount": mv["act_end"] - mv["startup"] + 1,
                        "onBlock": mv["on_block"],
                        "onHit": mv["on_hit"],
                        "onHitRaw": mv["on_hit_raw"],
                        "cancel": mv["cancel"],
                    }
                )

    # 起き攻め有利フレームプリセット（第10章テーブルから抽出＋基準プリセット）
    oki_presets: list[dict[str, Any]] = []
    seen_preset_adv: set[tuple[str, int]] = set()
    for row in oki_rows:
        sit = strip_md_inline(row["situation"])
        adv_m = re.search(r"\+(\d+)F", row["adv"])
        if adv_m:
            adv_val = int(adv_m.group(1))
            if 4 <= adv_val <= 80:
                key = (sit[:22], adv_val)
                if key not in seen_preset_adv:
                    seen_preset_adv.add(key)
                    oki_presets.append({"label": f"{sit[:22]}（+{adv_val}F）", "adv": adv_val})

    for label_bench, adv_bench in (
        ("詐欺飛び基準（+42F）", 42),
        ("強ダウン目安（+30F）", 30),
        ("端投げ目安（+22F）", 22),
        ("密着起き攻め（+5F）", 5),
    ):
        if len(oki_presets) >= 5:
            break
        if not any(p["adv"] == adv_bench for p in oki_presets):
            oki_presets.append({"label": label_bench, "adv": adv_bench})

    # ソート整理
    frame_kills.sort(key=lambda x: (0 if x["kind"] == "step" else 1, x["total"]))
    meaty_moves.sort(key=lambda x: (x["startup"], -x["activeCount"]))
    opponent_unsafe.sort(key=lambda x: -x["block"])  # -5F, -6F, -12F, -40F...

    return {
        "slug": slug,
        "shortName": short_name,
        "punishMoves": punish_moves,
        "excludedMoves": excluded_moves,
        "frameKills": frame_kills,
        "meatyMoves": meaty_moves,
        "okiPresets": oki_presets[:6],
        "opponentUnsafe": opponent_unsafe[:10],
    }


def build_tools_panel_html(slug: str, short_name: str) -> str:
    return (
        f'<div class="tools-view" data-view-panel="tools" data-tools-slug="{slug}">'
        f'<div class="tool-subtabs" role="tablist" aria-label="ツール切替">'
        f'<button class="tool-subtab active" type="button" data-tool-subtab="punish">🥊 モダン確反チェッカー</button>'
        f'<button class="tool-subtab" type="button" data-tool-subtab="oki">⏱ 起き攻め・詐欺飛び計算</button>'
        f"</div>"
        # --- Tool 1: Punish Checker ---
        f'<div class="tool-pane active" data-tool-pane="punish">'
        f'<div class="tool-card">'
        f'<div class="tool-card-head">'
        f'<h3>{html_lib.escape(short_name)}：モダン専用・確定反撃チェッカー</h3>'
        f'<p class="tool-desc">相手のガード硬直差（または相手の技）を選ぶと、<strong>モダン操作で実際に使える技だけ</strong>から確定反撃と対応コンボを自動抽出します。</p>'
        f"</div>"
        f'<div class="punish-controls">'
        f'<div class="control-block">'
        f'<div class="control-label">相手のガード硬直差（クイック選択）</div>'
        f'<div class="frame-btn-grid">'
        + "".join(
            f'<button class="frame-quick-btn{" active" if fval == -6 else ""}" type="button" data-punish-frame="{fval}">{fval}F</button>'
            for fval in (-4, -5, -6, -7, -8, -10, -12, -15, -20, -30)
        )
        + f"</div>"
        f"</div>"
        f'<div class="control-row">'
        f'<div class="control-block">'
        f'<label class="control-label" for="punishRange-{slug}">微調整（-3F 〜 -45F）</label>'
        f'<div class="stepper-row">'
        f'<button class="step-btn" type="button" data-punish-delta="1" aria-label="1F減らす">-1</button>'
        f'<span class="big-frame-readout" data-punish-readout="{slug}">-6F</span>'
        f'<button class="step-btn" type="button" data-punish-delta="-1" aria-label="1F増やす">+1</button>'
        f"</div>"
        f"</div>"
        f'<div class="control-block control-grow">'
        f'<label class="control-label" for="oppPreset-{slug}">相手の主要技から選ぶ（6キャラ公式フレーム連動）</label>'
        f'<select class="tool-select" id="oppPreset-{slug}" data-opp-preset="{slug}"></select>'
        f"</div>"
        f"</div>"
        f'<div class="tool-toggle-row">'
        f'<label class="tool-check"><input type="checkbox" data-punish-cancel-only="{slug}" /> <span>キャンセル可（【C】）のみ</span></label>'
        f'<label class="tool-check"><input type="checkbox" data-punish-include-sa="{slug}" checked /> <span>必殺技・SAを含める</span></label>'
        f"</div>"
        f"</div>"
        f'<div class="punish-excluded-note" data-punish-excluded="{slug}"></div>'
        f'<div class="punish-results" data-punish-results="{slug}"></div>'
        f"</div>"
        f"</div>"
        # --- Tool 2: Oki & Safe Jump Simulator ---
        f'<div class="tool-pane" data-tool-pane="oki">'
        f'<div class="tool-card">'
        f'<div class="tool-card-head">'
        f'<h3>{html_lib.escape(short_name)}：起き攻めフレーム消費・詐欺飛びシミュレーター</h3>'
        f'<p class="tool-desc">ダウン有利フレームと消費行動（前ステ・通常技空振り）から、<strong>残り有利F・+42F詐欺飛び可否・持続重ね＆4F暴れ潰し</strong>を自動計算します。</p>'
        f"</div>"
        f'<div class="oki-controls">'
        f'<div class="control-block">'
        f'<div class="control-label">ダウン有利フレーム（プリセット）</div>'
        f'<div class="oki-preset-row" data-oki-presets="{slug}"></div>'
        f"</div>"
        f'<div class="control-row">'
        f'<div class="control-block">'
        f'<div class="control-label">ダウン有利F（調整）</div>'
        f'<div class="stepper-row">'
        f'<button class="step-btn" type="button" data-oki-delta="-1">-1F</button>'
        f'<span class="big-frame-readout" data-oki-kd-readout="{slug}">+42F</span>'
        f'<button class="step-btn" type="button" data-oki-delta="1">+1F</button>'
        f"</div>"
        f"</div>"
        f'<div class="control-block control-grow">'
        f'<label class="control-label" for="fk1-{slug}">フレーム消費 ①</label>'
        f'<select class="tool-select" id="fk1-{slug}" data-oki-fk1="{slug}"></select>'
        f"</div>"
        f'<div class="control-block control-grow">'
        f'<label class="control-label" for="fk2-{slug}">フレーム消費 ②（任意）</label>'
        f'<select class="tool-select" id="fk2-{slug}" data-oki-fk2="{slug}"></select>'
        f"</div>"
        f"</div>"
        f"</div>"
        f'<div class="oki-summary-box" data-oki-summary="{slug}"></div>'
        f'<div class="oki-meaty-list" data-oki-meaty="{slug}"></div>'
        f"</div>"
        f"</div>"
        f"</div>"
    )


def render_combo_card(
    tier: str,
    title: str,
    tail: str,
    sub_lines: list[str],
    *,
    card_id: str,
    tags: list[str],
) -> tuple[str, dict[str, Any]]:
    reason = tail.strip()
    reason_html = ""
    if reason:
        cleaned_reason = re.sub(r"^[—\-–\s]+", "", reason)
        reason_html = f'<div class="card-reason">{format_inline(cleaned_reason)}</div>'

    fields_html: list[str] = []
    extra_bullets: list[str] = []
    main_route = ""
    sub_route = ""
    when_text = ""
    tip_text = ""

    def _flush_extra() -> None:
        if extra_bullets:
            items = "".join(f"<li>{format_inline(b)}</li>" for b in extra_bullets)
            fields_html.append(f'<ul class="card-sublist">{items}</ul>')
            extra_bullets.clear()

    for raw_line in sub_lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        m = SUB_FIELD_RE.match(raw_line)
        if m:
            _flush_extra()
            label = m.group(1)
            val = m.group(2).strip()
            if label.startswith("ルート") or label.startswith("本命ルート") or label.startswith("簡易代用"):
                is_sub = label.startswith("簡易代用")
                if is_sub and not sub_route:
                    sub_route = val
                elif not is_sub and not main_route:
                    main_route = val
                lbl_cls = "label-subroute" if is_sub else "label-route"
                fields_html.append(
                    f'<div class="field-row field-route">'
                    f'<span class="field-label {lbl_cls}">{format_inline(label)}</span>'
                    f'<div class="field-value">{format_inline(val, route_mode=True)}</div>'
                    f"</div>"
                )
            elif label in ("詳しい成立条件", "成功させるコツと失敗対策"):
                box_cls = (
                    "detail-cond" if label == "詳しい成立条件" else "detail-tips"
                )
                fields_html.append(
                    f'<div class="detail-box {box_cls}">'
                    f'<div class="detail-title">{html_lib.escape(label)}</div>'
                    f'<div class="detail-body">{format_inline(val)}</div>'
                    f"</div>"
                )
            elif label in ("ゲージ", "鮮度"):
                fields_html.append(
                    f'<div class="field-row field-meta">'
                    f'<span class="field-label label-meta">{html_lib.escape(label)}</span>'
                    f'<div class="field-value">{format_inline(val)}</div>'
                    f"</div>"
                )
            else:
                if label == "いつ狙うか" and not when_text:
                    when_text = val
                elif label in ("繋ぐコツ", "コツ") and not tip_text:
                    tip_text = val
                fields_html.append(
                    f'<div class="field-row">'
                    f'<span class="field-label">{html_lib.escape(label)}</span>'
                    f'<div class="field-value">{format_inline(val)}</div>'
                    f"</div>"
                )
        elif stripped.startswith("- "):
            extra_bullets.append(stripped[2:].strip())
        else:
            _flush_extra()
            fields_html.append(f'<p class="card-note">{format_inline(stripped)}</p>')

    _flush_extra()

    tags_attr = html_lib.escape(",".join(tags), quote=True)
    tags_html = ""
    if tags:
        pills = "".join(
            f'<span class="sit-tag">{html_lib.escape(t)}</span>' for t in tags
        )
        tags_html = f'<div class="card-tags">{pills}</div>'

    html_str = (
        f'<article class="combo-card card-tier-{tier.lower()}" '
        f'data-tier="{tier}" data-card-id="{html_lib.escape(card_id, quote=True)}" '
        f'data-tags="{tags_attr}" data-mastery="todo">'
        f'<div class="card-header">'
        f'<div class="card-header-left">'
        f'<span class="tier-badge tier-{tier.lower()}">優先度{tier}</span>'
        f'<h4 class="card-title">{format_inline(title.strip())}</h4>'
        f"</div>"
        f'<button class="mastery-btn status-todo" type="button" '
        f'data-mastery-btn="{html_lib.escape(card_id, quote=True)}" '
        f'aria-label="習得ステータスを切り替え">☐ 未着手</button>'
        f"</div>"
        f"{tags_html}"
        f"{reason_html}"
        f'<div class="card-body">{"".join(fields_html)}</div>'
        f"</article>"
    )
    meta = {
        "id": card_id,
        "tier": tier,
        "title": title.strip(),
        "main_route": main_route,
        "sub_route": sub_route,
        "when": when_text,
        "tip": tip_text,
        "tags": tags,
        "raw_text": f"{title}\n" + "\n".join(sub_lines),
    }
    return html_str, meta


def convert_markdown_to_portal_html(
    md_text: str, slug: str
) -> tuple[str, list[dict[str, str]], str, list[dict[str, Any]]]:
    lines = md_text.splitlines()
    toc: list[dict[str, str]] = []
    out: list[str] = []
    doc_title = slug.upper()
    cards_meta: list[dict[str, Any]] = []
    seen_card_ids: dict[str, int] = {}

    i = 0
    n = len(lines)
    in_tier_group = False
    sec_counter = 0
    current_sec_num = 0
    current_sec_title = ""

    def _close_tier_group() -> None:
        nonlocal in_tier_group
        if in_tier_group:
            out.append("</div>")
            in_tier_group = False

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if stripped == "---":
            _close_tier_group()
            out.append('<hr class="section-divider" />')
            i += 1
            continue

        # H1
        if line.startswith("# "):
            doc_title = line[2:].strip()
            i += 1
            continue

        # H2
        if line.startswith("## "):
            _close_tier_group()
            sec_counter += 1
            heading_text = line[3:].strip()
            current_sec_title = heading_text
            num_m = re.match(r"^(\d+)\.", heading_text)
            current_sec_num = int(num_m.group(1)) if num_m else sec_counter
            sec_id = f"{slug}-sec-{sec_counter}"
            toc.append({"id": sec_id, "title": heading_text})
            out.append(
                f'<h2 id="{sec_id}" class="doc-h2">{format_inline(heading_text)}</h2>'
            )
            i += 1
            continue

        # H3 (ロードマップ・立ち回りの優先度S/A/B連動ブロック対応)
        if line.startswith("### "):
            _close_tier_group()
            heading_text = line[4:].strip()
            tier = detect_tier_from_heading(heading_text)
            if tier:
                out.append(
                    f'<div class="tier-section-block tier-block-{tier.lower()}" data-tier="{tier}">'
                )
                in_tier_group = True
            out.append(f'<h3 class="doc-h3">{format_inline(heading_text)}</h3>')
            i += 1
            continue

        # H4
        if line.startswith("#### "):
            heading_text = line[5:].strip()
            out.append(f'<h4 class="doc-h4">{format_inline(heading_text)}</h4>')
            i += 1
            continue

        # Table
        if stripped.startswith("|") and i + 1 < n and re.match(
            r"^\|[\s:\-|]+\|$", lines[i + 1].strip()
        ):
            table_lines = [line]
            i += 1
            while i < n and lines[i].strip().startswith("|"):
                table_lines.append(lines[i])
                i += 1
            out.append(render_table(table_lines))
            continue

        # 優先度ラベル付きコンボ・セットプレイカード
        pm = PRIORITY_ITEM_RE.match(line)
        if pm:
            base_indent = len(pm.group(1))
            tier = pm.group(2)
            title = pm.group(3)
            tail = pm.group(4)
            sub_lines: list[str] = []
            i += 1
            while i < n:
                nxt = lines[i]
                nxt_s = nxt.strip()
                if not nxt_s:
                    # 次がインデントされた子要素なら継続、それ以外はカード終了
                    if i + 1 < n and lines[i + 1].startswith(" " * (base_indent + 2)):
                        i += 1
                        continue
                    break
                if (
                    nxt.startswith("#")
                    or nxt_s == "---"
                    or nxt_s.startswith("|")
                    or PRIORITY_ITEM_RE.match(nxt)
                ):
                    break
                # 同レベル以上の箇条書きが来たら終了
                bm = re.match(r"^(\s*)(?:-\s+|\d+\.\s+)", nxt)
                if bm and len(bm.group(1)) <= base_indent:
                    break
                sub_lines.append(nxt)
                i += 1
            cid = make_card_id(slug, title, seen_card_ids)
            tags = extract_card_tags(current_sec_title, title, sub_lines)
            card_html, card_meta = render_combo_card(
                tier, title, tail, sub_lines, card_id=cid, tags=tags
            )
            card_meta["sec_num"] = current_sec_num
            card_meta["sec_title"] = current_sec_title
            cards_meta.append(card_meta)
            out.append(card_html)
            continue

        # 通常の箇条書き（ul / ol + 1段ネスト対応）
        if re.match(r"^(\s*)(?:-\s+|\d+\.\s+)", line):
            is_ordered = bool(re.match(r"^\s*\d+\.\s+", line))
            tag = "ol" if is_ordered else "ul"
            list_items: list[str] = []
            while i < n:
                cur = lines[i]
                cur_s = cur.strip()
                if not cur_s:
                    i += 1
                    break
                if PRIORITY_ITEM_RE.match(cur):
                    break
                m_top = (
                    re.match(r"^\d+\.\s+(.*)$", cur)
                    if is_ordered
                    else re.match(r"^-\s+(.*)$", cur)
                )
                if not m_top:
                    break
                item_content = format_inline(m_top.group(1).strip())
                nested: list[str] = []
                i += 1
                while i < n and re.match(r"^\s{2,}-\s+(.*)$", lines[i]):
                    nm = re.match(r"^\s{2,}-\s+(.*)$", lines[i])
                    if nm:
                        nested.append(f"<li>{format_inline(nm.group(1).strip())}</li>")
                    i += 1
                if nested:
                    item_content += f'<ul class="nested-list">{"".join(nested)}</ul>'
                list_items.append(f"<li>{item_content}</li>")
            if list_items:
                out.append(f'<{tag} class="doc-list">{"".join(list_items)}</{tag}>')
            continue

        # 段落
        para_lines = [stripped]
        i += 1
        while (
            i < n
            and lines[i].strip()
            and not lines[i].startswith("#")
            and not lines[i].strip().startswith("|")
            and lines[i].strip() != "---"
            and not re.match(r"^(\s*)(?:-\s+|\d+\.\s+)", lines[i])
        ):
            para_lines.append(lines[i].strip())
            i += 1
        out.append(
            f'<p class="doc-p">{format_inline(" ".join(para_lines))}</p>'
        )

    _close_tier_group()
    return "\n".join(out), toc, doc_title, cards_meta


def load_character_entries() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for md_path in sorted(COMBOS_DIR.glob("*.md")):
        slug = md_path.stem.lower()
        md_text = md_path.read_text(encoding="utf-8")
        body_html, toc, full_title, cards_meta = convert_markdown_to_portal_html(
            md_text, slug
        )

        # 表示用の短いキャラ名を抽出（例: "モダン A.K.I. 実戦攻略..." -> "モダン A.K.I."）
        short_name = full_title.split("実戦")[0].strip() or slug.upper()

        tier_counts = {
            "S": len(re.findall(r"【優先度S】", md_text)),
            "A": len(re.findall(r"【優先度A】", md_text)),
            "B": len(re.findall(r"【優先度B】", md_text)),
        }

        patch_label = ""
        cache_data: dict[str, Any] | None = None
        cache_path = CACHE_DIR / f"{slug}_official.json"
        if cache_path.exists():
            try:
                cache_data = json.loads(cache_path.read_text(encoding="utf-8"))
                patch_label = cache_data.get("latest_patch", {}).get("title", "")
            except Exception:
                cache_data = None
                patch_label = ""

        modern_diffs = extract_modern_diffs(md_text)
        oki_rows = extract_oki_table_rows(md_text)
        quick_ref_html = build_quick_reference_html(
            slug, cards_meta, modern_diffs, oki_rows, cache_data
        )
        tools_data = build_tools_dataset_for_char(
            slug, short_name, md_text, cache_data, cards_meta, oki_rows
        )
        tools_html = build_tools_panel_html(slug, short_name)

        entries.append(
            {
                "slug": slug,
                "short_name": short_name,
                "full_title": full_title,
                "patch_label": patch_label,
                "tier_counts": tier_counts,
                "card_counts": {
                    "S": sum(1 for c in cards_meta if c["tier"] == "S"),
                    "A": sum(1 for c in cards_meta if c["tier"] == "A"),
                    "B": sum(1 for c in cards_meta if c["tier"] == "B"),
                    "total": len(cards_meta),
                },
                "modern_diffs": modern_diffs,
                "quick_ref_html": quick_ref_html,
                "tools_data": tools_data,
                "tools_html": tools_html,
                "toc": toc,
                "body_html": body_html,
                "source_file": f"combos/{md_path.name}",
            }
        )
    return entries


def build_html(entries: list[dict[str, Any]]) -> str:
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")

    char_buttons: list[str] = []
    toc_panels: list[str] = []
    content_panels: list[str] = []
    all_tools_payload: dict[str, Any] = {}

    for idx, e in enumerate(entries):
        active_cls = " active" if idx == 0 else ""
        slug = e["slug"]
        all_tools_payload[slug] = e["tools_data"]
        tc = e["tier_counts"]
        patch_html = (
            f'<span class="char-patch">{html_lib.escape(e["patch_label"])}</span>'
            if e["patch_label"]
            else ""
        )
        cc = e["card_counts"]
        char_buttons.append(
            f'<button class="char-btn{active_cls}" data-char="{slug}" type="button">'
            f'<div class="char-btn-top">'
            f'<span class="char-name">{html_lib.escape(e["short_name"])}</span>'
            f"{patch_html}"
            f"</div>"
            f'<div class="char-counts">'
            f'<span class="mini-pill s">S:{tc["S"]}</span>'
            f'<span class="mini-pill a">A:{tc["A"]}</span>'
            f'<span class="mini-pill b">B:{tc["B"]}</span>'
            f'<span class="char-prog-label" data-side-prog-text="{slug}">S習得 0/{cc["S"]}</span>'
            f"</div>"
            f'<div class="char-prog-track"><div class="char-prog-fill" data-side-prog-bar="{slug}" style="width:0%"></div></div>'
            f"</button>"
        )

        toc_links = "".join(
            f'<li><a class="toc-link" href="#{item["id"]}" data-target="{item["id"]}">'
            f'{html_lib.escape(item["title"])}</a></li>'
            for item in e["toc"]
        )
        toc_panels.append(
            f'<ul class="toc-list{active_cls}" data-toc-for="{slug}">{toc_links}</ul>'
        )

        omitted_pills = "".join(
            f'<span class="hero-diff-pill">❌ {html_lib.escape(d["move"].split("（")[0])}</span>'
            for d in e["modern_diffs"]
            if d["kind"] == "omitted"
        )
        hero_diff_html = (
            f'<div class="hero-diff-strip">'
            f'<span class="hero-diff-lbl">モダン不可技</span>'
            f'<div class="hero-diff-pills">{omitted_pills}</div>'
            f'<button class="hero-diff-link" type="button" data-open-quick="{slug}">代替技を見る →</button>'
            f"</div>"
            if omitted_pills
            else ""
        )

        content_panels.append(
            f'<section class="char-panel{active_cls}" data-panel-for="{slug}">'
            f'<header class="hero-header">'
            f'<div class="hero-meta">'
            f'<span class="meta-chip">{html_lib.escape(e["source_file"])}</span>'
            + (
                f'<span class="meta-chip meta-patch">最新パッチ: {html_lib.escape(e["patch_label"])}</span>'
                if e["patch_label"]
                else ""
            )
            + f"</div>"
            f'<h1 class="hero-title">{html_lib.escape(e["full_title"])}</h1>'
            f"{hero_diff_html}"
            f'<div class="view-tabs" role="tablist" aria-label="表示モード切替">'
            f'<button class="view-tab active" type="button" role="tab" aria-selected="true" data-view-tab="full">📖 フル攻略</button>'
            f'<button class="view-tab" type="button" role="tab" aria-selected="false" data-view-tab="quick">⚡ 1画面要点</button>'
            f'<button class="view-tab" type="button" role="tab" aria-selected="false" data-view-tab="tools">🧮 確反・起き攻め</button>'
            f"</div>"
            f'<div class="progress-panel" data-progress-panel="{slug}">'
            f'<div class="prog-row">'
            f'<div class="prog-metric">'
            f'<div class="prog-metric-head"><span>優先度S 習得率</span><strong data-prog-s-text="{slug}">0 / {cc["S"]} (0%)</strong></div>'
            f'<div class="prog-bar"><div class="prog-fill prog-fill-s" data-prog-s-bar="{slug}" style="width:0%"></div></div>'
            f"</div>"
            f'<div class="prog-metric">'
            f'<div class="prog-metric-head"><span>全体 習得率</span><strong data-prog-all-text="{slug}">0 / {cc["total"]} (0%)</strong></div>'
            f'<div class="prog-bar"><div class="prog-fill prog-fill-all" data-prog-all-bar="{slug}" style="width:0%"></div></div>'
            f"</div>"
            f"</div>"
            f'<div class="prog-actions">'
            f'<span class="prog-practicing" data-prog-prac-text="{slug}">🔥 練習中: 0件</span>'
            f'<button class="prog-shortcut-btn" type="button" data-drill-unmastered-s="true">🎯 未習得の優先度Sを練習</button>'
            f"</div>"
            f"</div>"
            f"</header>"
            f'{e["quick_ref_html"]}'
            f'{e["tools_html"]}'
            f'<div class="doc-content" data-view-panel="full">'
            f'<div class="filter-focus-banner" data-filter-banner="{slug}"></div>'
            f'{e["body_html"]}'
            f'<div class="filter-empty-state" data-filter-empty="{slug}">'
            f'<p>現在の絞り込み条件に一致するコンボ／セットプレイはありません。</p>'
            f'<button class="reset-filter-btn" type="button" data-reset-filters="true">✕ 絞り込みをすべて解除</button>'
            f"</div>"
            f"</div>"
            f"</section>"
        )

    tools_json_safe = json.dumps(all_tools_payload, ensure_ascii=False).replace("</", "<\\/")

    if not entries:
        content_panels.append(
            '<section class="char-panel active"><p class="doc-p">combos/*.md にキャラガイドが見つかりません。</p></section>'
        )

    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>SF6 モダン攻略＆コンボポータル</title>
  <style>
    :root {{
      --bg: #0e1117;
      --bg-sidebar: #131822;
      --bg-surface: #181f2c;
      --bg-card: #1b2333;
      --bg-elevated: #222c40;
      --border: #2a3447;
      --border-soft: #222a3a;
      --text: #e6ecf5;
      --text-muted: #9aa7bd;
      --text-dim: #73829c;
      --accent: #60a5fa;
      --tier-s: #f59e0b;
      --tier-s-bg: rgba(245, 158, 11, 0.14);
      --tier-s-border: rgba(245, 158, 11, 0.45);
      --tier-a: #38bdf8;
      --tier-a-bg: rgba(56, 189, 248, 0.13);
      --tier-a-border: rgba(56, 189, 248, 0.4);
      --tier-b: #c084fc;
      --tier-b-bg: rgba(192, 132, 252, 0.13);
      --tier-b-border: rgba(192, 132, 252, 0.4);
      --warn: #fbbf24;
      --route-bg: #101622;
      --route-border: #334361;
      --font-size-base: 15.5px;
    }}

    body.font-large {{
      --font-size-base: 17.5px;
    }}

    * {{ box-sizing: border-box; }}

    html {{
      scroll-behavior: smooth;
      overflow-x: clip;
    }}

    body {{
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: "Segoe UI", "Yu Gothic UI", "Meiryo", system-ui, -apple-system, sans-serif;
      font-size: var(--font-size-base);
      line-height: 1.8;
      -webkit-font-smoothing: antialiased;
      overflow-x: clip;
    }}

    body.drawer-open {{
      overflow: hidden;
    }}

    /* Mobile Header & Drawer Backdrop (hidden on desktop) */
    .mobile-topbar {{
      display: none;
    }}
    .drawer-backdrop {{
      display: none;
    }}
    .sidebar-close-btn {{
      display: none;
    }}

    a {{
      color: #7dd3fc;
      text-decoration: none;
      overflow-wrap: anywhere;
    }}
    a:hover {{
      text-decoration: underline;
    }}

    .layout {{
      display: grid;
      grid-template-columns: 290px minmax(0, 1fr);
      min-height: 100vh;
    }}

    /* Sidebar */
    .sidebar {{
      position: sticky;
      top: 0;
      height: 100vh;
      overflow-y: auto;
      background: var(--bg-sidebar);
      border-right: 1px solid var(--border);
      padding: 20px 16px 28px;
      display: flex;
      flex-direction: column;
      gap: 20px;
    }}

    .brand {{
      padding-bottom: 14px;
      border-bottom: 1px solid var(--border-soft);
    }}
    .brand-title {{
      font-size: 1.05rem;
      font-weight: 700;
      letter-spacing: 0.02em;
      color: #f8fafc;
    }}
    .brand-sub {{
      font-size: 0.78rem;
      color: var(--text-dim);
      margin-top: 4px;
    }}

    .side-label {{
      font-size: 0.74rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--text-dim);
      margin-bottom: 8px;
    }}

    .char-list {{
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}

    .char-btn {{
      width: 100%;
      text-align: left;
      background: var(--bg-surface);
      border: 1px solid var(--border-soft);
      border-radius: 10px;
      padding: 10px 12px;
      color: var(--text);
      cursor: pointer;
      transition: border-color 0.15s, background 0.15s;
    }}
    .char-btn:hover {{
      background: var(--bg-elevated);
      border-color: var(--border);
    }}
    .char-btn.active {{
      background: rgba(96, 165, 250, 0.12);
      border-color: var(--accent);
    }}
    .char-btn-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 6px;
    }}
    .char-name {{
      font-weight: 700;
      font-size: 0.96rem;
    }}
    .char-patch {{
      font-size: 0.72rem;
      color: var(--text-muted);
      background: rgba(255, 255, 255, 0.05);
      padding: 2px 6px;
      border-radius: 5px;
    }}
    .char-counts {{
      display: flex;
      gap: 6px;
      margin-top: 6px;
    }}
    .mini-pill {{
      font-size: 0.72rem;
      font-weight: 600;
      padding: 1px 7px;
      border-radius: 999px;
    }}
    .mini-pill.s {{ color: var(--tier-s); background: var(--tier-s-bg); }}
    .mini-pill.a {{ color: var(--tier-a); background: var(--tier-a-bg); }}
    .mini-pill.b {{ color: var(--tier-b); background: var(--tier-b-bg); }}

    .toc-wrap {{
      flex: 1;
      min-height: 0;
    }}
    .toc-list {{
      display: none;
      list-style: none;
      margin: 0;
      padding: 0;
    }}
    .toc-list.active {{
      display: block;
    }}
    .toc-link {{
      display: block;
      padding: 6px 10px;
      margin-bottom: 2px;
      border-radius: 7px;
      font-size: 0.86rem;
      color: var(--text-muted);
      border-left: 2px solid transparent;
      line-height: 1.45;
    }}
    .toc-link:hover {{
      background: rgba(255, 255, 255, 0.04);
      color: var(--text);
      text-decoration: none;
    }}
    .toc-link.current {{
      color: #f8fafc;
      background: rgba(96, 165, 250, 0.12);
      border-left-color: var(--accent);
      font-weight: 600;
    }}

    /* Main Area */
    .main {{
      min-width: 0;
      display: flex;
      flex-direction: column;
    }}

    .toolbar {{
      position: sticky;
      top: 0;
      z-index: 20;
      background: rgba(14, 17, 23, 0.92);
      backdrop-filter: blur(10px);
      border-bottom: 1px solid var(--border);
      padding: 12px 32px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }}

    .filter-group {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }}

    .filter-btn {{
      border: 1px solid var(--border);
      background: var(--bg-surface);
      color: var(--text-muted);
      padding: 6px 14px;
      border-radius: 999px;
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.15s;
    }}
    .filter-btn:hover {{
      color: var(--text);
      border-color: #465573;
    }}
    .filter-btn.active[data-filter="ALL"] {{
      background: #2563eb;
      border-color: #3b82f6;
      color: #fff;
    }}
    .filter-btn.active[data-filter="S"] {{
      background: var(--tier-s);
      border-color: var(--tier-s);
      color: #111827;
    }}
    .filter-btn.active[data-filter="SA"] {{
      background: #0284c7;
      border-color: var(--tier-a);
      color: #fff;
    }}
    .filter-btn.active[data-filter="B"] {{
      background: #9333ea;
      border-color: var(--tier-b);
      color: #fff;
    }}

    .toolbar-right {{
      display: flex;
      align-items: center;
      gap: 10px;
    }}

    .search-input {{
      background: var(--bg-surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      color: var(--text);
      padding: 6px 12px;
      font-size: 0.86rem;
      width: 210px;
      outline: none;
    }}
    .search-input:focus {{
      border-color: var(--accent);
    }}

    .font-toggle {{
      border: 1px solid var(--border);
      background: var(--bg-surface);
      color: var(--text-muted);
      border-radius: 8px;
      padding: 6px 10px;
      font-size: 0.82rem;
      cursor: pointer;
    }}
    .font-toggle:hover {{
      color: var(--text);
    }}

    .filter-status {{
      font-size: 0.8rem;
      color: var(--text-dim);
      padding: 0 4px;
    }}

    /* Content Container */
    .content-shell {{
      width: 100%;
      max-width: 980px;
      margin: 0 auto;
      padding: 28px 36px 80px;
    }}

    .char-panel {{
      display: none;
    }}
    .char-panel.active {{
      display: block;
    }}

    .hero-header {{
      margin-bottom: 28px;
      padding-bottom: 18px;
      border-bottom: 1px solid var(--border);
    }}
    .hero-meta {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 10px;
    }}
    .meta-chip {{
      font-size: 0.78rem;
      color: var(--text-muted);
      background: var(--bg-surface);
      border: 1px solid var(--border);
      padding: 3px 10px;
      border-radius: 999px;
    }}
    .meta-patch {{
      color: #93c5fd;
      border-color: rgba(96, 165, 250, 0.35);
      background: rgba(96, 165, 250, 0.1);
    }}
    .hero-title {{
      margin: 0;
      font-size: 1.65rem;
      line-height: 1.35;
      color: #f8fafc;
    }}

    .doc-h2 {{
      margin: 42px 0 18px;
      padding: 0 0 10px 14px;
      border-left: 4px solid var(--accent);
      border-bottom: 1px solid var(--border-soft);
      font-size: 1.32rem;
      color: #f8fafc;
      scroll-margin-top: 76px;
    }}
    .doc-h3 {{
      margin: 26px 0 12px;
      font-size: 1.08rem;
      color: #cbd5e1;
    }}
    .doc-h4 {{
      margin: 18px 0 10px;
      font-size: 0.98rem;
      color: var(--text-muted);
    }}
    .doc-p {{
      margin: 10px 0 14px;
      color: var(--text);
    }}
    .section-divider {{
      border: none;
      border-top: 1px solid var(--border-soft);
      margin: 30px 0;
    }}

    .doc-list {{
      margin: 8px 0 18px;
      padding-left: 22px;
    }}
    .doc-list > li {{
      margin-bottom: 8px;
    }}
    .nested-list {{
      margin-top: 6px;
      padding-left: 20px;
      color: var(--text-muted);
    }}
    .nested-list > li {{
      margin-bottom: 5px;
    }}

    /* Tier Section Block (Roadmap / Neutral game) */
    .tier-section-block {{
      background: var(--bg-surface);
      border: 1px solid var(--border-soft);
      border-radius: 12px;
      padding: 14px 20px 10px;
      margin: 14px 0 18px;
    }}
    .tier-section-block .doc-h3 {{
      margin-top: 2px;
    }}
    .tier-block-s {{ border-left: 4px solid var(--tier-s); }}
    .tier-block-a {{ border-left: 4px solid var(--tier-a); }}
    .tier-block-b {{ border-left: 4px solid var(--tier-b); }}

    /* Priority Badges */
    .tier-badge {{
      display: inline-flex;
      align-items: center;
      font-size: 0.78rem;
      font-weight: 700;
      padding: 2px 10px;
      border-radius: 999px;
      letter-spacing: 0.03em;
      white-space: nowrap;
      vertical-align: middle;
    }}
    .tier-s {{
      color: #fcd34d;
      background: var(--tier-s-bg);
      border: 1px solid var(--tier-s-border);
    }}
    .tier-a {{
      color: #7dd3fc;
      background: var(--tier-a-bg);
      border: 1px solid var(--tier-a-border);
    }}
    .tier-b {{
      color: #d8b4fe;
      background: var(--tier-b-bg);
      border: 1px solid var(--tier-b-border);
    }}

    .status-warn {{
      display: inline-block;
      font-size: 0.78rem;
      font-weight: 700;
      color: var(--warn);
      background: rgba(251, 191, 36, 0.12);
      border: 1px solid rgba(251, 191, 36, 0.35);
      padding: 0 7px;
      border-radius: 6px;
    }}

    /* Combo Cards */
    .combo-card {{
      background: var(--bg-card);
      border: 1px solid var(--border);
      border-left-width: 4px;
      border-radius: 12px;
      padding: 16px 20px;
      margin: 14px 0 18px;
      box-shadow: 0 2px 10px rgba(0, 0, 0, 0.18);
    }}
    .card-tier-s {{ border-left-color: var(--tier-s); }}
    .card-tier-a {{ border-left-color: var(--tier-a); }}
    .card-tier-b {{ border-left-color: var(--tier-b); }}

    .card-header {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
      margin-bottom: 6px;
    }}
    .card-title {{
      margin: 0;
      font-size: 1.03rem;
      color: #f8fafc;
      font-weight: 700;
    }}
    .card-reason {{
      font-size: 0.86rem;
      color: var(--text-muted);
      margin-bottom: 12px;
    }}

    .card-body {{
      display: flex;
      flex-direction: column;
      gap: 9px;
    }}

    .field-row {{
      display: grid;
      grid-template-columns: 112px minmax(0, 1fr);
      gap: 10px;
      align-items: baseline;
    }}
    .field-label {{
      font-size: 0.8rem;
      font-weight: 700;
      color: var(--text-muted);
      background: rgba(255, 255, 255, 0.04);
      border: 1px solid var(--border-soft);
      border-radius: 6px;
      padding: 2px 8px;
      text-align: center;
    }}
    .label-route {{
      color: #fde68a;
      background: rgba(245, 158, 11, 0.12);
      border-color: rgba(245, 158, 11, 0.35);
    }}
    .label-subroute {{
      color: #bae6fd;
      background: rgba(56, 189, 248, 0.1);
      border-color: rgba(56, 189, 248, 0.35);
    }}
    .label-meta {{
      color: var(--text-dim);
    }}
    .field-value {{
      min-width: 0;
      color: var(--text);
    }}
    .field-meta .field-value {{
      font-size: 0.9rem;
      color: var(--text-muted);
    }}

    /* Route & Command Highlighting */
    .route-code {{
      display: inline-block;
      max-width: 100%;
      background: var(--route-bg);
      border: 1px solid var(--route-border);
      border-radius: 8px;
      padding: 7px 12px;
      font-family: "Cascadia Code", "Consolas", "Meiryo", monospace;
      font-weight: 700;
      font-size: 0.95rem;
      color: #f8fafc;
      line-height: 1.65;
      letter-spacing: 0.01em;
      overflow-wrap: anywhere;
      word-break: break-word;
    }}
    .route-arrow {{
      color: #fbbf24;
      font-weight: 800;
      margin: 0 3px;
    }}
    .cmd-chip {{
      display: inline-block;
      max-width: 100%;
      background: #111827;
      border: 1px solid #32415c;
      color: #e2e8f0;
      font-family: "Cascadia Code", "Consolas", "Meiryo", monospace;
      font-weight: 600;
      font-size: 0.88em;
      padding: 1px 7px;
      border-radius: 6px;
      margin: 0 1px;
      overflow-wrap: anywhere;
      word-break: break-word;
    }}

    /* Detailed High-Difficulty Callouts */
    .detail-box {{
      margin-top: 4px;
      padding: 11px 14px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: rgba(15, 23, 42, 0.65);
    }}
    .detail-cond {{
      border-left: 3px solid var(--tier-a);
    }}
    .detail-tips {{
      border-left: 3px solid var(--tier-b);
    }}
    .detail-title {{
      font-size: 0.82rem;
      font-weight: 700;
      color: #cbd5e1;
      margin-bottom: 4px;
    }}
    .detail-body {{
      font-size: 0.92rem;
      color: #d6e0f0;
      line-height: 1.75;
      overflow-wrap: anywhere;
    }}

    .card-sublist {{
      margin: 2px 0 4px 122px;
      padding-left: 18px;
      color: var(--text);
    }}
    .card-sublist li {{
      margin-bottom: 4px;
    }}

    /* Tables */
    .table-wrap {{
      max-width: 100%;
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      margin: 14px 0 22px;
      border: 1px solid var(--border);
      border-radius: 10px;
      background: var(--bg-surface);
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.91rem;
    }}
    th, td {{
      text-align: left;
      padding: 11px 14px;
      border-bottom: 1px solid var(--border-soft);
      vertical-align: top;
    }}
    th {{
      background: var(--bg-elevated);
      color: #f1f5f9;
      font-weight: 700;
      white-space: nowrap;
    }}
    tr:last-child td {{
      border-bottom: none;
    }}

    .hidden-by-filter {{
      display: none !important;
    }}
    .hidden-empty-heading {{
      display: none !important;
    }}

    /* Filter Focus Mode: show only matching combo/setplay cards + their parent headings */
    .filter-focus-banner {{
      display: none;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 8px 12px;
      margin: 0 0 18px;
      padding: 11px 14px;
      border-radius: 11px;
      background: rgba(37, 99, 235, 0.14);
      border: 1px solid rgba(96, 165, 250, 0.45);
      color: #e0f2fe;
      font-size: 0.88rem;
    }}
    .doc-content.filter-focus-mode .filter-focus-banner {{
      display: flex;
    }}
    .filter-focus-left {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px 8px;
    }}
    .filter-focus-count {{
      font-weight: 800;
      font-size: 0.96rem;
      color: #f8fafc;
    }}
    .filter-focus-chip {{
      font-size: 0.75rem;
      font-weight: 700;
      padding: 2px 8px;
      border-radius: 999px;
      background: rgba(15, 23, 42, 0.65);
      border: 1px solid rgba(96, 165, 250, 0.38);
      color: #bae6fd;
    }}
    .reset-filter-btn {{
      min-height: 36px;
      padding: 5px 12px;
      border-radius: 999px;
      border: 1px solid rgba(248, 113, 113, 0.45);
      background: rgba(239, 68, 68, 0.14);
      color: #fecaca;
      font-size: 0.8rem;
      font-weight: 700;
      cursor: pointer;
      white-space: nowrap;
      touch-action: manipulation;
    }}
    .reset-filter-btn:hover {{
      background: rgba(239, 68, 68, 0.25);
    }}
    .filter-empty-state {{
      display: none;
      text-align: center;
      padding: 28px 16px;
      border-radius: 12px;
      background: var(--bg-surface);
      border: 1px dashed var(--border);
      color: var(--text-muted);
    }}
    .filter-empty-state.show {{
      display: block;
    }}
    .filter-empty-state p {{
      margin: 0 0 12px;
      font-size: 0.92rem;
    }}
    .doc-content.filter-focus-mode > .doc-p,
    .doc-content.filter-focus-mode > .doc-list,
    .doc-content.filter-focus-mode > .table-wrap,
    .doc-content.filter-focus-mode > .section-divider,
    .doc-content.filter-focus-mode > .tier-section-block,
    .doc-content.filter-focus-mode > .doc-h4 {{
      display: none !important;
    }}
    .doc-content.filter-focus-mode > .doc-h2 {{
      margin-top: 22px;
    }}
    .doc-content.filter-focus-mode > .doc-h2:first-of-type {{
      margin-top: 4px;
    }}

    .portal-footer {{
      margin-top: 48px;
      padding-top: 16px;
      border-top: 1px solid var(--border-soft);
      font-size: 0.8rem;
      color: var(--text-dim);
      text-align: right;
    }}

    @media (max-width: 900px) {{
      .layout {{
        grid-template-columns: 1fr;
      }}

      /* Mobile Sticky Topbar */
      .mobile-topbar {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        position: sticky;
        top: 0;
        z-index: 35;
        background: rgba(14, 17, 23, 0.96);
        backdrop-filter: blur(10px);
        border-bottom: 1px solid var(--border);
        padding: 10px 14px;
      }}
      .menu-toggle-btn {{
        display: inline-flex;
        align-items: center;
        gap: 7px;
        min-height: 42px;
        padding: 8px 14px;
        border-radius: 10px;
        border: 1px solid var(--border);
        background: var(--bg-surface);
        color: #f8fafc;
        font-size: 0.92rem;
        font-weight: 700;
        cursor: pointer;
        white-space: nowrap;
        touch-action: manipulation;
      }}
      .menu-toggle-btn:active {{
        background: var(--bg-elevated);
      }}
      .mobile-current-char {{
        flex: 1;
        min-width: 0;
        text-align: right;
        font-size: 0.92rem;
        font-weight: 700;
        color: #93c5fd;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        background: transparent;
        border: none;
        padding: 6px 4px;
        cursor: pointer;
      }}

      /* Off-Canvas Slide-in Drawer Sidebar */
      .drawer-backdrop {{
        display: block;
        position: fixed;
        inset: 0;
        z-index: 50;
        background: rgba(0, 0, 0, 0.62);
        opacity: 0;
        pointer-events: none;
        transition: opacity 0.22s ease;
      }}
      .drawer-backdrop.open {{
        opacity: 1;
        pointer-events: auto;
      }}

      .sidebar {{
        position: fixed;
        top: 0;
        left: 0;
        bottom: 0;
        width: min(86vw, 320px);
        height: 100dvh;
        z-index: 60;
        border-right: 1px solid var(--border);
        border-bottom: none;
        padding: 16px 14px 28px;
        transform: translateX(-104%);
        transition: transform 0.24s cubic-bezier(0.22, 1, 0.36, 1);
        -webkit-overflow-scrolling: touch;
      }}
      .sidebar.open {{
        transform: translateX(0);
        box-shadow: 10px 0 32px rgba(0, 0, 0, 0.55);
      }}
      .brand {{
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        gap: 10px;
      }}
      .sidebar-close-btn {{
        display: inline-flex;
        align-items: center;
        justify-content: center;
        min-width: 40px;
        min-height: 40px;
        border-radius: 9px;
        border: 1px solid var(--border);
        background: var(--bg-surface);
        color: var(--text);
        font-size: 1.15rem;
        line-height: 1;
        cursor: pointer;
        flex-shrink: 0;
        touch-action: manipulation;
      }}
      .char-btn {{
        padding: 12px 13px;
        min-height: 48px;
      }}
      .toc-link {{
        padding: 9px 10px;
        font-size: 0.9rem;
      }}

      /* Mobile Filter Toolbar (finger-friendly, non-sticky so viewport stays open) */
      .toolbar {{
        position: static;
        padding: 12px 14px;
        gap: 10px;
        background: var(--bg-sidebar);
      }}
      .filter-group {{
        width: 100%;
        gap: 8px;
      }}
      .filter-btn {{
        flex: 1 1 calc(50% - 8px);
        min-height: 42px;
        padding: 8px 10px;
        font-size: 0.88rem;
        text-align: center;
        touch-action: manipulation;
      }}
      .filter-status {{
        width: 100%;
        padding: 2px 2px 0;
        font-size: 0.82rem;
      }}
      .toolbar-right {{
        width: 100%;
        flex-wrap: wrap;
        gap: 8px;
      }}
      .search-input {{
        flex: 1 1 180px;
        width: auto;
        min-height: 42px;
        font-size: 16px;
        padding: 8px 12px;
      }}
      .font-toggle {{
        min-height: 42px;
        padding: 8px 14px;
        font-size: 0.88rem;
        white-space: nowrap;
        touch-action: manipulation;
      }}

      /* Mobile Content Spacing & Overflow Protection */
      .content-shell {{
        padding: 18px 14px 64px;
      }}
      .hero-title {{
        font-size: 1.32rem;
        overflow-wrap: anywhere;
      }}
      .doc-h2 {{
        font-size: 1.18rem;
        margin: 32px 0 14px;
        scroll-margin-top: 72px;
        overflow-wrap: anywhere;
      }}
      .doc-h3 {{
        font-size: 1.02rem;
        overflow-wrap: anywhere;
      }}
      .doc-p,
      .doc-list,
      .field-value,
      .card-title {{
        overflow-wrap: anywhere;
      }}
      .combo-card {{
        padding: 14px 14px;
      }}
      .tier-section-block {{
        padding: 12px 14px 8px;
      }}
      .field-row {{
        grid-template-columns: 1fr;
        gap: 5px;
      }}
      .field-label {{
        width: fit-content;
      }}
      .route-code {{
        display: block;
        width: 100%;
        padding: 8px 10px;
        font-size: 0.9rem;
        line-height: 1.6;
      }}
      .card-sublist {{
        margin-left: 0;
      }}
      .table-wrap table {{
        min-width: 520px;
        font-size: 0.86rem;
      }}
      .table-wrap th,
      .table-wrap td {{
        padding: 9px 11px;
      }}
    }}

    /* === Phase 1: Mastery Checklist, Progress Bars & Quick Reference === */
    .char-prog-label {{
      margin-left: auto;
      font-size: 0.72rem;
      color: #a7f3d0;
      font-weight: 600;
    }}
    .char-prog-track {{
      margin-top: 6px;
      height: 4px;
      border-radius: 999px;
      background: rgba(255, 255, 255, 0.08);
      overflow: hidden;
    }}
    .char-prog-fill {{
      height: 100%;
      background: linear-gradient(90deg, #f59e0b, #10b981);
      border-radius: 999px;
      transition: width 0.2s ease;
    }}

    /* Sidebar Backup Box */
    .backup-box {{
      margin-top: auto;
      padding-top: 14px;
      border-top: 1px solid var(--border-soft);
    }}
    .backup-actions {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 6px;
    }}
    .backup-btn {{
      min-height: 36px;
      padding: 6px 8px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--bg-surface);
      color: var(--text);
      font-size: 0.78rem;
      font-weight: 600;
      cursor: pointer;
      touch-action: manipulation;
    }}
    .backup-btn:hover {{
      background: var(--bg-elevated);
    }}
    .backup-btn-danger {{
      grid-column: span 2;
      color: #fca5a5;
      border-color: rgba(248, 113, 113, 0.3);
      background: rgba(248, 113, 113, 0.07);
    }}
    .backup-status {{
      margin-top: 6px;
      font-size: 0.75rem;
      color: #86efac;
      min-height: 1.2em;
    }}

    /* Sub-toolbar (Mastery & Situation Tag Filters) */
    .sub-toolbar {{
      background: rgba(19, 24, 34, 0.92);
      border-bottom: 1px solid var(--border-soft);
      padding: 8px 32px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px 16px;
    }}
    .sub-toolbar.hidden-in-quick {{
      display: none;
    }}
    .sub-group {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
    }}
    .sub-label {{
      font-size: 0.75rem;
      font-weight: 700;
      color: var(--text-dim);
      margin-right: 2px;
      white-space: nowrap;
    }}
    .mini-filter-btn {{
      border: 1px solid var(--border);
      background: var(--bg-surface);
      color: var(--text-muted);
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.14s;
      white-space: nowrap;
      touch-action: manipulation;
    }}
    .mini-filter-btn:hover {{
      color: var(--text);
      border-color: #4b5d7e;
    }}
    .mini-filter-btn.active {{
      background: rgba(56, 189, 248, 0.18);
      border-color: var(--tier-a);
      color: #e0f2fe;
    }}
    .mini-filter-btn.active[data-mastery-filter="mastered"] {{
      background: rgba(16, 185, 129, 0.2);
      border-color: #10b981;
      color: #d1fae5;
    }}
    .mini-filter-btn.active[data-mastery-filter="practicing"] {{
      background: rgba(245, 158, 11, 0.2);
      border-color: #f59e0b;
      color: #fef3c7;
    }}

    /* Hero Modern Diff Strip & View Tabs */
    .hero-diff-strip {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px 8px;
      margin-top: 12px;
      padding: 9px 12px;
      border-radius: 10px;
      background: rgba(248, 113, 113, 0.06);
      border: 1px solid rgba(248, 113, 113, 0.22);
    }}
    .hero-diff-lbl {{
      font-size: 0.75rem;
      font-weight: 700;
      color: #fca5a5;
      white-space: nowrap;
    }}
    .hero-diff-pills {{
      display: flex;
      flex-wrap: wrap;
      gap: 5px;
      flex: 1;
      min-width: 0;
    }}
    .hero-diff-pill {{
      font-size: 0.76rem;
      font-weight: 600;
      color: #fecaca;
      background: rgba(239, 68, 68, 0.14);
      border: 1px solid rgba(239, 68, 68, 0.3);
      padding: 1px 8px;
      border-radius: 999px;
    }}
    .hero-diff-link {{
      background: transparent;
      border: none;
      color: #7dd3fc;
      font-size: 0.78rem;
      font-weight: 700;
      cursor: pointer;
      padding: 4px 6px;
      white-space: nowrap;
      touch-action: manipulation;
    }}
    .hero-diff-link:hover {{
      text-decoration: underline;
    }}

    .view-tabs {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 6px;
      margin-top: 16px;
      background: var(--bg-surface);
      padding: 5px;
      border-radius: 12px;
      border: 1px solid var(--border);
    }}
    .view-tab {{
      min-height: 40px;
      border: 1px solid transparent;
      border-radius: 9px;
      background: transparent;
      color: var(--text-muted);
      font-size: 0.9rem;
      font-weight: 700;
      cursor: pointer;
      transition: all 0.15s;
      touch-action: manipulation;
    }}
    .view-tab:hover {{
      color: var(--text);
    }}
    .view-tab.active {{
      background: #1d4ed8;
      border-color: #3b82f6;
      color: #fff;
      box-shadow: 0 2px 8px rgba(37, 99, 235, 0.3);
    }}

    /* Character Progress Dashboard */
    .progress-panel {{
      margin-top: 14px;
      padding: 12px 14px;
      border-radius: 11px;
      background: var(--bg-surface);
      border: 1px solid var(--border);
    }}
    .prog-row {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 14px;
    }}
    .prog-metric-head {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      font-size: 0.8rem;
      color: var(--text-muted);
      margin-bottom: 5px;
    }}
    .prog-metric-head strong {{
      color: #f8fafc;
      font-size: 0.84rem;
    }}
    .prog-bar {{
      height: 8px;
      border-radius: 999px;
      background: rgba(255, 255, 255, 0.08);
      overflow: hidden;
    }}
    .prog-fill {{
      height: 100%;
      border-radius: 999px;
      transition: width 0.22s ease;
    }}
    .prog-fill-s {{
      background: linear-gradient(90deg, #f59e0b, #fbbf24);
    }}
    .prog-fill-all {{
      background: linear-gradient(90deg, #059669, #34d399);
    }}
    .prog-actions {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-top: 10px;
      padding-top: 9px;
      border-top: 1px solid var(--border-soft);
    }}
    .prog-practicing {{
      font-size: 0.8rem;
      color: #fcd34d;
      font-weight: 600;
    }}
    .prog-shortcut-btn {{
      min-height: 34px;
      padding: 5px 12px;
      border-radius: 999px;
      border: 1px solid rgba(245, 158, 11, 0.45);
      background: rgba(245, 158, 11, 0.14);
      color: #fde68a;
      font-size: 0.8rem;
      font-weight: 700;
      cursor: pointer;
      touch-action: manipulation;
    }}
    .prog-shortcut-btn:hover {{
      background: rgba(245, 158, 11, 0.24);
    }}

    /* Card Mastery Toggle & Situation Tags */
    .card-header {{
      justify-content: space-between;
    }}
    .card-header-left {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px 10px;
      min-width: 0;
      flex: 1;
    }}
    .mastery-btn {{
      flex-shrink: 0;
      min-height: 34px;
      padding: 4px 12px;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: 700;
      cursor: pointer;
      transition: all 0.15s;
      white-space: nowrap;
      touch-action: manipulation;
    }}
    .mastery-btn.status-todo {{
      background: rgba(255, 255, 255, 0.04);
      border: 1px solid var(--border);
      color: var(--text-muted);
    }}
    .mastery-btn.status-todo:hover {{
      border-color: #64748b;
      color: var(--text);
    }}
    .mastery-btn.status-practicing {{
      background: rgba(245, 158, 11, 0.18);
      border: 1px solid rgba(245, 158, 11, 0.55);
      color: #fde68a;
    }}
    .mastery-btn.status-mastered {{
      background: rgba(16, 185, 129, 0.2);
      border: 1px solid rgba(16, 185, 129, 0.6);
      color: #a7f3d0;
    }}
    .combo-card[data-mastery="mastered"] {{
      border-color: rgba(16, 185, 129, 0.35);
      background: linear-gradient(180deg, rgba(16, 185, 129, 0.05), var(--bg-card) 70px);
    }}
    .combo-card[data-mastery="practicing"] {{
      border-color: rgba(245, 158, 11, 0.35);
    }}
    .card-tags {{
      display: flex;
      flex-wrap: wrap;
      gap: 5px;
      margin: 4px 0 8px;
    }}
    .sit-tag {{
      font-size: 0.72rem;
      font-weight: 600;
      color: #93c5fd;
      background: rgba(59, 130, 246, 0.12);
      border: 1px solid rgba(59, 130, 246, 0.28);
      padding: 1px 8px;
      border-radius: 999px;
    }}

    /* Quick Reference View */
    .quick-ref-view {{
      display: none;
    }}
    .char-panel.mode-quick .quick-ref-view {{
      display: block;
    }}
    .char-panel.mode-quick .doc-content {{
      display: none;
    }}
    .qr-intro {{
      font-size: 0.88rem;
      color: var(--text-muted);
      margin-bottom: 14px;
    }}
    .qr-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 12px;
    }}
    .qr-box {{
      background: var(--bg-card);
      border: 1px solid var(--border);
      border-top: 3px solid var(--accent);
      border-radius: 12px;
      padding: 13px 15px;
      min-width: 0;
    }}
    .qr-accent-s {{ border-top-color: var(--tier-s); }}
    .qr-accent-a {{ border-top-color: var(--tier-a); }}
    .qr-accent-b {{ border-top-color: var(--tier-b); }}
    .qr-accent-warn {{ border-top-color: #f87171; }}
    .qr-span-full {{
      grid-column: span 2;
    }}
    .qr-box-label {{
      font-size: 0.78rem;
      font-weight: 800;
      color: var(--text-muted);
      letter-spacing: 0.03em;
      margin-bottom: 8px;
    }}
    .qr-card-name {{
      font-size: 0.94rem;
      font-weight: 700;
      color: #f8fafc;
      margin-bottom: 6px;
    }}
    .qr-route {{
      margin-bottom: 6px;
    }}
    .qr-route .route-code {{
      display: block;
      width: 100%;
      font-size: 0.88rem;
      padding: 6px 10px;
    }}
    .qr-sub {{
      font-size: 0.83rem;
      color: var(--text-muted);
      margin-bottom: 6px;
    }}
    .qr-sub-lbl {{
      display: inline-block;
      font-size: 0.72rem;
      font-weight: 700;
      color: #bae6fd;
      background: rgba(56, 189, 248, 0.14);
      border-radius: 5px;
      padding: 0 6px;
      margin-right: 4px;
    }}
    .qr-note {{
      margin: 4px 0 0;
      font-size: 0.84rem;
      color: var(--text-muted);
      line-height: 1.55;
    }}
    .qr-divider {{
      border-top: 1px dashed var(--border);
      margin: 10px 0;
    }}
    .qr-inv-list {{
      display: flex;
      flex-direction: column;
      gap: 7px;
      font-size: 0.88rem;
    }}
    .qr-oki-row {{
      padding: 8px 10px;
      border-radius: 8px;
      background: var(--bg-surface);
      border: 1px solid var(--border-soft);
      margin-bottom: 8px;
    }}
    .qr-oki-row:last-child {{
      margin-bottom: 0;
    }}
    .qr-oki-top {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      font-size: 0.88rem;
      margin-bottom: 4px;
    }}
    .qr-adv {{
      font-size: 0.8rem;
      font-weight: 700;
      color: #fde68a;
      background: var(--tier-s-bg);
      padding: 1px 8px;
      border-radius: 999px;
    }}
    .qr-oki-body {{
      font-size: 0.85rem;
      color: var(--text);
      line-height: 1.6;
    }}

    /* Modern Diff Section inside Quick Reference */
    .qr-diff-section {{
      margin-top: 18px;
      padding-top: 16px;
      border-top: 1px solid var(--border);
    }}
    .qr-diff-header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 10px;
    }}
    .qr-diff-header h3 {{
      margin: 0;
      font-size: 1rem;
      color: #f8fafc;
    }}
    .qr-diff-count {{
      font-size: 0.78rem;
      color: var(--text-muted);
    }}
    .diff-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
    }}
    .diff-card {{
      background: var(--bg-surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px 12px;
      min-width: 0;
    }}
    .diff-card.diff-omitted {{
      border-left: 3px solid #ef4444;
    }}
    .diff-card.diff-cond {{
      border-left: 3px solid #f59e0b;
    }}
    .diff-head {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
      margin-bottom: 5px;
    }}
    .diff-badge {{
      font-size: 0.72rem;
      font-weight: 700;
      padding: 1px 7px;
      border-radius: 999px;
      white-space: nowrap;
    }}
    .diff-badge.diff-omitted {{
      color: #fecaca;
      background: rgba(239, 68, 68, 0.18);
    }}
    .diff-badge.diff-cond {{
      color: #fde68a;
      background: rgba(245, 158, 11, 0.18);
    }}
    .diff-move {{
      font-size: 0.9rem;
      color: #f8fafc;
    }}
    .diff-alt {{
      font-size: 0.83rem;
      color: var(--text-muted);
      line-height: 1.55;
      overflow-wrap: anywhere;
    }}

    @media (max-width: 900px) {{
      .sub-toolbar {{
        padding: 10px 14px;
        gap: 8px;
      }}
      .sub-group {{
        width: 100%;
        flex-wrap: nowrap;
        overflow-x: auto;
        -webkit-overflow-scrolling: touch;
        padding-bottom: 2px;
      }}
      .mini-filter-btn {{
        min-height: 36px;
        padding: 6px 12px;
        font-size: 0.82rem;
      }}
      .prog-row {{
        grid-template-columns: 1fr;
        gap: 10px;
      }}
      .view-tab {{
        min-height: 44px;
        font-size: 0.86rem;
        padding: 6px 8px;
      }}
      .qr-grid,
      .diff-grid {{
        grid-template-columns: 1fr;
      }}
      .qr-span-full {{
        grid-column: span 1;
      }}
      .mastery-btn {{
        min-height: 38px;
        padding: 6px 13px;
        font-size: 0.82rem;
      }}
      .backup-btn {{
        min-height: 42px;
        font-size: 0.84rem;
      }}
    }}

    /* === Phase 2: Punish Checker & Oki / Safe-Jump Simulator === */
    .tools-view {{
      display: none;
    }}
    .char-panel.mode-tools .tools-view {{
      display: block;
    }}
    .char-panel.mode-tools .doc-content,
    .char-panel.mode-tools .quick-ref-view,
    .char-panel.mode-quick .progress-panel,
    .char-panel.mode-tools .progress-panel {{
      display: none;
    }}

    .tool-subtabs {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8px;
      margin-bottom: 14px;
    }}
    .tool-subtab {{
      min-height: 42px;
      padding: 8px 12px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--bg-surface);
      color: var(--text-muted);
      font-size: 0.9rem;
      font-weight: 700;
      cursor: pointer;
      transition: all 0.15s;
      touch-action: manipulation;
    }}
    .tool-subtab:hover {{
      color: var(--text);
      border-color: #4b5d7e;
    }}
    .tool-subtab.active {{
      background: rgba(56, 189, 248, 0.16);
      border-color: var(--tier-a);
      color: #e0f2fe;
    }}

    .tool-pane {{
      display: none;
    }}
    .tool-pane.active {{
      display: block;
    }}

    .tool-card {{
      background: var(--bg-card);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 18px 20px;
    }}
    .tool-card-head h3 {{
      margin: 0 0 6px;
      font-size: 1.08rem;
      color: #f8fafc;
    }}
    .tool-desc {{
      margin: 0 0 16px;
      font-size: 0.86rem;
      color: var(--text-muted);
      line-height: 1.6;
    }}

    .control-block {{
      margin-bottom: 12px;
    }}
    .control-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: flex-end;
    }}
    .control-grow {{
      flex: 1 1 220px;
      min-width: 0;
    }}
    .control-label {{
      display: block;
      font-size: 0.78rem;
      font-weight: 700;
      color: var(--text-muted);
      margin-bottom: 6px;
    }}

    .frame-btn-grid {{
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      gap: 6px;
    }}
    .frame-quick-btn {{
      min-height: 40px;
      border-radius: 9px;
      border: 1px solid var(--border);
      background: var(--bg-surface);
      color: var(--text);
      font-family: "Cascadia Code", "Consolas", monospace;
      font-size: 0.88rem;
      font-weight: 700;
      cursor: pointer;
      touch-action: manipulation;
    }}
    .frame-quick-btn:hover {{
      border-color: #60a5fa;
    }}
    .frame-quick-btn.active {{
      background: #2563eb;
      border-color: #60a5fa;
      color: #fff;
    }}

    .stepper-row {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      background: var(--bg-surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 4px 6px;
    }}
    .step-btn {{
      min-width: 40px;
      min-height: 36px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--bg-elevated);
      color: #f8fafc;
      font-weight: 700;
      font-size: 0.88rem;
      cursor: pointer;
      touch-action: manipulation;
    }}
    .step-btn:active {{
      background: #334155;
    }}
    .big-frame-readout {{
      min-width: 64px;
      text-align: center;
      font-family: "Cascadia Code", "Consolas", monospace;
      font-size: 1.12rem;
      font-weight: 800;
      color: #fde68a;
    }}

    .tool-select {{
      width: 100%;
      min-height: 42px;
      border-radius: 9px;
      border: 1px solid var(--border);
      background: var(--bg-surface);
      color: var(--text);
      padding: 6px 10px;
      font-size: 0.9rem;
      outline: none;
    }}
    .tool-select:focus {{
      border-color: var(--accent);
    }}

    .tool-toggle-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 14px;
      margin: 4px 0 12px;
    }}
    .tool-check {{
      display: inline-flex;
      align-items: center;
      gap: 7px;
      font-size: 0.86rem;
      color: var(--text);
      cursor: pointer;
      min-height: 36px;
    }}
    .tool-check input {{
      width: 18px;
      height: 18px;
      accent-color: #38bdf8;
    }}

    .punish-excluded-note {{
      font-size: 0.8rem;
      color: #fca5a5;
      background: rgba(239, 68, 68, 0.08);
      border: 1px solid rgba(239, 68, 68, 0.24);
      border-radius: 9px;
      padding: 8px 11px;
      margin-bottom: 12px;
      line-height: 1.55;
    }}

    .punish-results {{
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .punish-empty {{
      padding: 18px;
      text-align: center;
      color: var(--text-muted);
      background: var(--bg-surface);
      border: 1px dashed var(--border);
      border-radius: 10px;
      font-size: 0.9rem;
    }}
    .punish-item {{
      background: var(--bg-surface);
      border: 1px solid var(--border);
      border-left: 4px solid var(--tier-a);
      border-radius: 11px;
      padding: 12px 14px;
    }}
    .punish-item.is-best {{
      border-left-color: var(--tier-s);
      background: linear-gradient(90deg, rgba(245, 158, 11, 0.08), var(--bg-surface) 140px);
    }}
    .punish-item.is-sa {{
      border-left-color: var(--tier-b);
    }}
    .punish-item-top {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 7px 9px;
      margin-bottom: 6px;
    }}
    .punish-move-name {{
      font-size: 0.98rem;
      font-weight: 800;
      color: #f8fafc;
    }}
    .punish-badge {{
      font-size: 0.72rem;
      font-weight: 700;
      padding: 2px 8px;
      border-radius: 999px;
      white-space: nowrap;
    }}
    .pb-best {{ color: #fde68a; background: rgba(245, 158, 11, 0.2); border: 1px solid rgba(245, 158, 11, 0.45); }}
    .pb-fast {{ color: #a7f3d0; background: rgba(16, 185, 129, 0.16); border: 1px solid rgba(16, 185, 129, 0.4); }}
    .pb-sa {{ color: #e9d5ff; background: rgba(168, 85, 247, 0.2); border: 1px solid rgba(168, 85, 247, 0.45); }}
    .pb-mod {{ color: #bae6fd; background: rgba(56, 189, 248, 0.14); border: 1px solid rgba(56, 189, 248, 0.35); }}

    .punish-stats {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px 12px;
      font-size: 0.82rem;
      color: var(--text-muted);
      margin-bottom: 6px;
    }}
    .punish-stats strong {{
      color: var(--text);
    }}
    .punish-combos {{
      display: flex;
      flex-direction: column;
      gap: 6px;
      margin-top: 8px;
      padding-top: 8px;
      border-top: 1px solid var(--border-soft);
    }}
    .punish-combo-row {{
      display: flex;
      flex-direction: column;
      gap: 4px;
    }}
    .punish-combo-head {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      font-size: 0.8rem;
      color: var(--text-muted);
    }}
    .jump-card-btn {{
      border: 1px solid var(--border);
      background: rgba(96, 165, 250, 0.12);
      color: #93c5fd;
      border-radius: 999px;
      padding: 2px 9px;
      font-size: 0.74rem;
      font-weight: 700;
      cursor: pointer;
      touch-action: manipulation;
    }}

    /* Oki & Safe-Jump Simulator */
    .oki-preset-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }}
    .oki-preset-btn {{
      min-height: 36px;
      padding: 5px 11px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--bg-surface);
      color: var(--text-muted);
      font-size: 0.8rem;
      font-weight: 600;
      cursor: pointer;
      touch-action: manipulation;
    }}
    .oki-preset-btn:hover,
    .oki-preset-btn.active {{
      background: rgba(56, 189, 248, 0.18);
      border-color: var(--tier-a);
      color: #e0f2fe;
    }}

    .oki-summary-box {{
      margin: 14px 0;
      padding: 14px 16px;
      border-radius: 12px;
      background: var(--bg-surface);
      border: 1px solid var(--border);
    }}
    .oki-rem-row {{
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 10px;
    }}
    .oki-rem-val {{
      font-family: "Cascadia Code", "Consolas", monospace;
      font-size: 1.45rem;
      font-weight: 800;
      color: #f8fafc;
    }}
    .oki-rem-formula {{
      font-size: 0.8rem;
      color: var(--text-muted);
    }}
    .safejump-banner {{
      padding: 10px 12px;
      border-radius: 9px;
      font-size: 0.86rem;
      font-weight: 700;
      line-height: 1.55;
    }}
    .sj-ok {{
      background: rgba(16, 185, 129, 0.16);
      border: 1px solid rgba(16, 185, 129, 0.45);
      color: #a7f3d0;
    }}
    .sj-near {{
      background: rgba(245, 158, 11, 0.16);
      border: 1px solid rgba(245, 158, 11, 0.45);
      color: #fde68a;
    }}
    .sj-info {{
      background: rgba(56, 189, 248, 0.12);
      border: 1px solid rgba(56, 189, 248, 0.35);
      color: #bae6fd;
    }}
    .sj-suggest-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 8px;
    }}
    .sj-suggest-btn {{
      min-height: 34px;
      padding: 4px 10px;
      border-radius: 999px;
      border: 1px solid rgba(16, 185, 129, 0.45);
      background: rgba(16, 185, 129, 0.14);
      color: #a7f3d0;
      font-size: 0.78rem;
      font-weight: 700;
      cursor: pointer;
      touch-action: manipulation;
    }}

    .oki-meaty-list {{
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .oki-meaty-heading {{
      font-size: 0.84rem;
      font-weight: 700;
      color: var(--text-muted);
      margin: 4px 0 2px;
    }}
    .meaty-card {{
      background: var(--bg-surface);
      border: 1px solid var(--border);
      border-left: 4px solid var(--border);
      border-radius: 10px;
      padding: 10px 13px;
    }}
    .meaty-card.mc-sustained {{ border-left-color: #f59e0b; }}
    .meaty-card.mc-exact {{ border-left-color: #10b981; }}
    .meaty-card.mc-trap {{ border-left-color: #38bdf8; }}
    .meaty-card.mc-trade {{ border-left-color: #c084fc; }}
    .meaty-top {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px 8px;
      margin-bottom: 4px;
    }}
    .meaty-stats {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px 12px;
      font-size: 0.82rem;
      color: var(--text-muted);
    }}
    .meaty-stats strong {{
      color: #f8fafc;
    }}
    .meaty-plus {{
      color: #86efac !important;
      font-weight: 800;
    }}

    @media (max-width: 900px) {{
      .view-tabs {{
        gap: 4px;
        padding: 4px;
      }}
      .view-tab {{
        font-size: 0.8rem;
        padding: 6px 4px;
      }}
      .tool-card {{
        padding: 14px 13px;
      }}
      .frame-btn-grid {{
        grid-template-columns: repeat(5, minmax(0, 1fr));
      }}
      .tool-select {{
        font-size: 16px;
      }}
    }}
  </style>
</head>
<body>
  <div class="drawer-backdrop" id="drawerBackdrop" aria-hidden="true"></div>
  <div class="layout">
    <aside class="sidebar" id="sidebarDrawer" aria-label="キャラクター切替と目次">
      <div class="brand">
        <div>
          <div class="brand-title">SF6 モダン攻略ポータル</div>
          <div class="brand-sub">トレモ・サブモニター・スマホ閲覧用</div>
        </div>
        <button class="sidebar-close-btn" id="closeDrawerBtn" type="button" aria-label="メニューを閉じる">✕</button>
      </div>

      <div>
        <div class="side-label">キャラクター一覧</div>
        <div class="char-list">
          {"".join(char_buttons)}
        </div>
      </div>

      <nav class="toc-wrap" aria-label="セクション目次">
        <div class="side-label">セクション目次</div>
        {"".join(toc_panels)}
      </nav>

      <div class="backup-box">
        <div class="side-label">練習データ管理（オフライン保存）</div>
        <div class="backup-actions">
          <button class="backup-btn" id="exportJsonBtn" type="button">📤 JSON書き出し</button>
          <button class="backup-btn" id="importJsonBtn" type="button">📥 JSON読み込み</button>
          <button class="backup-btn backup-btn-danger" id="resetProgressBtn" type="button">🗑 進捗をリセット</button>
        </div>
        <input type="file" id="importJsonFile" accept=".json,application/json" style="display:none" />
        <div class="backup-status" id="backupStatus" aria-live="polite"></div>
      </div>
    </aside>

    <main class="main">
      <div class="mobile-topbar">
        <button class="menu-toggle-btn" id="menuToggleBtn" type="button" aria-expanded="false" aria-controls="sidebarDrawer">
          <span aria-hidden="true">☰</span>
          <span>キャラ・目次</span>
        </button>
        <button class="mobile-current-char" id="mobileCurrentChar" type="button" title="ページ上部へ戻る"></button>
      </div>

      <div class="toolbar">
        <div class="filter-group" role="group" aria-label="優先度絞り込み">
          <button class="filter-btn active" data-filter="ALL" type="button">すべて表示</button>
          <button class="filter-btn" data-filter="S" type="button">優先度Sだけ表示</button>
          <button class="filter-btn" data-filter="SA" type="button">優先度S＋A</button>
          <button class="filter-btn" data-filter="B" type="button">優先度Bのみ</button>
          <span class="filter-status" id="filterStatus"></span>
        </div>
        <div class="toolbar-right">
          <input
            type="search"
            id="searchInput"
            class="search-input"
            placeholder="キーワード絞り込み（例: 対空, 毒沼）"
            aria-label="キーワード絞り込み"
          />
          <button class="font-toggle" id="fontToggle" type="button">文字サイズ: 標準</button>
        </div>
      </div>

      <div class="sub-toolbar" id="subToolbar">
        <div class="sub-group" role="group" aria-label="習得ステータス絞り込み">
          <span class="sub-label">進捗:</span>
          <button class="mini-filter-btn active" data-mastery-filter="ALL" type="button">すべて</button>
          <button class="mini-filter-btn" data-mastery-filter="unmastered" type="button">未習得のみ</button>
          <button class="mini-filter-btn" data-mastery-filter="practicing" type="button">🔥 練習中</button>
          <button class="mini-filter-btn" data-mastery-filter="mastered" type="button">✅ 実戦OK</button>
        </div>
        <div class="sub-group" role="group" aria-label="状況タグ絞り込み">
          <span class="sub-label">状況:</span>
          <button class="mini-filter-btn active" data-tag-filter="ALL" type="button">全タグ</button>
          <button class="mini-filter-btn" data-tag-filter="対空" type="button">対空</button>
          <button class="mini-filter-btn" data-tag-filter="画面端" type="button">画面端</button>
          <button class="mini-filter-btn" data-tag-filter="起き攻め" type="button">起き攻め</button>
          <button class="mini-filter-btn" data-tag-filter="確反・パニカン" type="button">確反・パニカン</button>
          <button class="mini-filter-btn" data-tag-filter="SA・リーサル" type="button">SA・リーサル</button>
        </div>
      </div>

      <div class="content-shell">
        {"".join(content_panels)}
        <footer class="portal-footer">
          Generated by app/tools/build_portal.py ({generated_at})
        </footer>
      </div>
    </main>
  </div>

  <script id="sf6ToolsData" type="application/json">{tools_json_safe}</script>

  <script>
    (function () {{
      const STORAGE_KEY = "sf6_modern_portal_progress_v1";
      const VALID_STATUSES = new Set(["todo", "practicing", "mastered"]);
      const STATUS_CYCLE = {{ todo: "practicing", practicing: "mastered", mastered: "todo" }};
      const STATUS_LABELS = {{
        todo: "☐ 未着手",
        practicing: "🔥 練習中",
        mastered: "✅ 実戦OK",
      }};

      let activeChar = document.querySelector(".char-btn.active")?.dataset.char || "";
      let activeFilter = "ALL";
      let activeMasteryFilter = "ALL";
      let activeTagFilter = "ALL";
      let activeViewMode = "full";
      let searchQuery = "";
      let progressMap = loadProgress();

      const charButtons = document.querySelectorAll(".char-btn");
      const tocLists = document.querySelectorAll(".toc-list");
      const tocLinks = document.querySelectorAll(".toc-link");
      const charPanels = document.querySelectorAll(".char-panel");
      const filterButtons = document.querySelectorAll(".filter-btn");
      const masteryFilterButtons = document.querySelectorAll("[data-mastery-filter]");
      const tagFilterButtons = document.querySelectorAll("[data-tag-filter]");
      const searchInput = document.getElementById("searchInput");
      const filterStatus = document.getElementById("filterStatus");
      const fontToggle = document.getElementById("fontToggle");
      const subToolbar = document.getElementById("subToolbar");

      const sidebarDrawer = document.getElementById("sidebarDrawer");
      const drawerBackdrop = document.getElementById("drawerBackdrop");
      const menuToggleBtn = document.getElementById("menuToggleBtn");
      const closeDrawerBtn = document.getElementById("closeDrawerBtn");
      const mobileCurrentChar = document.getElementById("mobileCurrentChar");

      const exportJsonBtn = document.getElementById("exportJsonBtn");
      const importJsonBtn = document.getElementById("importJsonBtn");
      const importJsonFile = document.getElementById("importJsonFile");
      const resetProgressBtn = document.getElementById("resetProgressBtn");
      const backupStatus = document.getElementById("backupStatus");

      function loadProgress() {{
        try {{
          const raw = localStorage.getItem(STORAGE_KEY);
          if (!raw) return {{}};
          const parsed = JSON.parse(raw);
          const src = parsed && typeof parsed.statuses === "object" ? parsed.statuses : parsed;
          const clean = {{}};
          if (src && typeof src === "object") {{
            Object.entries(src).forEach(([k, v]) => {{
              if (VALID_STATUSES.has(v) && v !== "todo") clean[k] = v;
            }});
          }}
          return clean;
        }} catch (_) {{
          return {{}};
        }}
      }}

      function saveProgress() {{
        try {{
          localStorage.setItem(
            STORAGE_KEY,
            JSON.stringify({{
              version: 1,
              updatedAt: new Date().toISOString(),
              statuses: progressMap,
            }})
          );
        }} catch (_) {{
          // Ignore storage quota errors in restricted browsing modes
        }}
      }}

      function showBackupNotice(msg, isError = false) {{
        if (!backupStatus) return;
        backupStatus.textContent = msg;
        backupStatus.style.color = isError ? "#fca5a5" : "#86efac";
        window.clearTimeout(showBackupNotice._t);
        showBackupNotice._t = window.setTimeout(() => {{
          backupStatus.textContent = "";
        }}, 4000);
      }}

      function getCardStatus(cardId) {{
        return progressMap[cardId] || "todo";
      }}

      function renderCardMasteryUI(card) {{
        const cid = card.dataset.cardId;
        if (!cid) return;
        const st = getCardStatus(cid);
        card.dataset.mastery = st;
        const btn = card.querySelector("[data-mastery-btn]");
        if (btn) {{
          btn.classList.remove("status-todo", "status-practicing", "status-mastered");
          btn.classList.add(`status-${{st}}`);
          btn.textContent = STATUS_LABELS[st];
        }}
      }}

      function updateAllProgressUI() {{
        charPanels.forEach((panel) => {{
          const slug = panel.dataset.panelFor;
          const cards = panel.querySelectorAll(".combo-card");
          let totalAll = 0;
          let masteredAll = 0;
          let totalS = 0;
          let masteredS = 0;
          let practicingAll = 0;

          cards.forEach((card) => {{
            renderCardMasteryUI(card);
            const tier = card.dataset.tier;
            const st = getCardStatus(card.dataset.cardId);
            totalAll++;
            if (st === "mastered") masteredAll++;
            if (st === "practicing") practicingAll++;
            if (tier === "S") {{
              totalS++;
              if (st === "mastered") masteredS++;
            }}
          }});

          const pctS = totalS ? Math.round((masteredS / totalS) * 100) : 0;
          const pctAll = totalAll ? Math.round((masteredAll / totalAll) * 100) : 0;

          const sText = document.querySelector(`[data-prog-s-text="${{slug}}"]`);
          const sBar = document.querySelector(`[data-prog-s-bar="${{slug}}"]`);
          const allText = document.querySelector(`[data-prog-all-text="${{slug}}"]`);
          const allBar = document.querySelector(`[data-prog-all-bar="${{slug}}"]`);
          const pracText = document.querySelector(`[data-prog-prac-text="${{slug}}"]`);
          const sideText = document.querySelector(`[data-side-prog-text="${{slug}}"]`);
          const sideBar = document.querySelector(`[data-side-prog-bar="${{slug}}"]`);

          if (sText) sText.textContent = `${{masteredS}} / ${{totalS}} (${{pctS}}%)`;
          if (sBar) sBar.style.width = `${{pctS}}%`;
          if (allText) allText.textContent = `${{masteredAll}} / ${{totalAll}} (${{pctAll}}%)`;
          if (allBar) allBar.style.width = `${{pctAll}}%`;
          if (pracText) pracText.textContent = `🔥 練習中: ${{practicingAll}}件`;
          if (sideText) sideText.textContent = `S習得 ${{masteredS}}/${{totalS}}`;
          if (sideBar) sideBar.style.width = `${{pctS}}%`;
        }});
      }}

      function isMobileViewport() {{
        return window.innerWidth <= 900;
      }}

      function openDrawer() {{
        if (!sidebarDrawer) return;
        sidebarDrawer.classList.add("open");
        drawerBackdrop?.classList.add("open");
        document.body.classList.add("drawer-open");
        menuToggleBtn?.setAttribute("aria-expanded", "true");
      }}

      function closeDrawer() {{
        if (!sidebarDrawer) return;
        sidebarDrawer.classList.remove("open");
        drawerBackdrop?.classList.remove("open");
        document.body.classList.remove("drawer-open");
        menuToggleBtn?.setAttribute("aria-expanded", "false");
      }}

      function updateMobileHeaderLabel() {{
        if (!mobileCurrentChar) return;
        const activeBtn = document.querySelector(`.char-btn[data-char="${{activeChar}}"] .char-name`);
        mobileCurrentChar.textContent = activeBtn ? activeBtn.textContent : "SF6 モダン攻略";
      }}

      function setViewMode(mode) {{
        activeViewMode = mode === "quick" || mode === "tools" ? mode : "full";
        charPanels.forEach((panel) => {{
          panel.classList.toggle("mode-quick", activeViewMode === "quick");
          panel.classList.toggle("mode-tools", activeViewMode === "tools");
          panel.querySelectorAll("[data-view-tab]").forEach((tab) => {{
            const isActive = tab.dataset.viewTab === activeViewMode;
            tab.classList.toggle("active", isActive);
            tab.setAttribute("aria-selected", isActive ? "true" : "false");
          }});
        }});
        subToolbar?.classList.toggle("hidden-in-quick", activeViewMode !== "full");
        if (activeViewMode === "tools") {{
          renderToolsForChar(activeChar);
        }}
      }}

      menuToggleBtn?.addEventListener("click", () => {{
        if (sidebarDrawer?.classList.contains("open")) {{
          closeDrawer();
        }} else {{
          openDrawer();
        }}
      }});
      closeDrawerBtn?.addEventListener("click", closeDrawer);
      drawerBackdrop?.addEventListener("click", closeDrawer);
      mobileCurrentChar?.addEventListener("click", () => {{
        window.scrollTo({{ top: 0, behavior: "smooth" }});
      }});
      document.addEventListener("keydown", (e) => {{
        if (e.key === "Escape") closeDrawer();
      }});
      window.addEventListener("resize", () => {{
        if (!isMobileViewport()) closeDrawer();
      }});

      function matchesTier(tier) {{
        if (!tier || activeFilter === "ALL") return true;
        if (activeFilter === "S") return tier === "S";
        if (activeFilter === "SA") return tier === "S" || tier === "A";
        if (activeFilter === "B") return tier === "B";
        return true;
      }}

      function matchesMastery(status) {{
        if (activeMasteryFilter === "ALL") return true;
        if (activeMasteryFilter === "unmastered") return status !== "mastered";
        return status === activeMasteryFilter;
      }}

      function matchesTag(tagsStr) {{
        if (activeTagFilter === "ALL") return true;
        const list = (tagsStr || "").split(",").filter(Boolean);
        return list.includes(activeTagFilter);
      }}

      function resetAllFilters() {{
        activeFilter = "ALL";
        activeMasteryFilter = "ALL";
        activeTagFilter = "ALL";
        searchQuery = "";
        if (searchInput) searchInput.value = "";
        filterButtons.forEach((b) => b.classList.toggle("active", b.dataset.filter === "ALL"));
        masteryFilterButtons.forEach((b) =>
          b.classList.toggle("active", b.dataset.masteryFilter === "ALL")
        );
        tagFilterButtons.forEach((b) =>
          b.classList.toggle("active", b.dataset.tagFilter === "ALL")
        );
        applyFilters();
      }}

      function applyFilters() {{
        const panel = document.querySelector(`.char-panel[data-panel-for="${{activeChar}}"]`);
        if (!panel) return;
        const docContent = panel.querySelector(".doc-content");

        const q = searchQuery.trim().toLowerCase();
        const isDefault =
          activeFilter === "ALL" &&
          activeMasteryFilter === "ALL" &&
          activeTagFilter === "ALL" &&
          !q;

        const tierEls = panel.querySelectorAll("[data-tier]");
        let visibleCards = 0;
        let totalCards = 0;

        tierEls.forEach((el) => {{
          const tier = el.dataset.tier;
          const isCard = el.classList.contains("combo-card");
          if (isCard) totalCards++;

          let ok = matchesTier(tier);
          if (ok && isCard) {{
            ok = matchesMastery(getCardStatus(el.dataset.cardId));
          }}
          if (ok && isCard) {{
            ok = matchesTag(el.dataset.tags);
          }}
          if (ok && q) {{
            ok = el.textContent.toLowerCase().includes(q);
          }}
          el.classList.toggle("hidden-by-filter", !ok);
          if (isCard && ok) visibleCards++;
        }});

        if (docContent) {{
          docContent.classList.toggle("filter-focus-mode", !isDefault);
          const children = Array.from(docContent.children);
          if (isDefault) {{
            children.forEach((ch) => ch.classList.remove("hidden-empty-heading"));
          }} else {{
            // 該当カードが1件以上ある H2 / H3 見出しだけを表示し、非対象セクションの見出しを自動で隠す
            let lastH2 = null;
            let lastH3 = null;
            let h2HasCard = false;
            let h3HasCard = false;

            const flushH3 = () => {{
              if (lastH3) lastH3.classList.toggle("hidden-empty-heading", !h3HasCard);
              lastH3 = null;
              h3HasCard = false;
            }};
            const flushH2 = () => {{
              flushH3();
              if (lastH2) lastH2.classList.toggle("hidden-empty-heading", !h2HasCard);
              lastH2 = null;
              h2HasCard = false;
            }};

            children.forEach((ch) => {{
              if (ch.classList.contains("doc-h2")) {{
                flushH2();
                lastH2 = ch;
              }} else if (ch.classList.contains("doc-h3")) {{
                flushH3();
                lastH3 = ch;
              }} else if (
                ch.classList.contains("combo-card") &&
                !ch.classList.contains("hidden-by-filter")
              ) {{
                h2HasCard = true;
                h3HasCard = true;
              }}
            }});
            flushH2();
          }}

          const banner = docContent.querySelector(`[data-filter-banner="${{activeChar}}"]`);
          const emptyBox = docContent.querySelector(`[data-filter-empty="${{activeChar}}"]`);
          if (banner && !isDefault) {{
            const chips = [];
            if (activeFilter === "S") chips.push("優先度Sのみ");
            else if (activeFilter === "SA") chips.push("優先度S＋A");
            else if (activeFilter === "B") chips.push("優先度Bのみ");
            if (activeMasteryFilter === "unmastered") chips.push("未習得のみ");
            else if (activeMasteryFilter === "practicing") chips.push("🔥 練習中");
            else if (activeMasteryFilter === "mastered") chips.push("✅ 実戦OK");
            if (activeTagFilter !== "ALL") chips.push(`状況: ${{activeTagFilter}}`);
            if (q) chips.push(`検索: "${{searchQuery.trim()}}"`);

            banner.innerHTML =
              `<div class="filter-focus-left">` +
              `<span class="filter-focus-count">🔍 絞り込み中：${{visibleCards}}件（全${{totalCards}}件中）</span>` +
              chips.map((c) => `<span class="filter-focus-chip">${{escHtml(c)}}</span>`).join("") +
              `</div>` +
              `<button class="reset-filter-btn" type="button" data-reset-filters="true">✕ すべて表示に戻す</button>`;
          }}
          if (emptyBox) {{
            emptyBox.classList.toggle("show", !isDefault && visibleCards === 0);
          }}
        }}

        if (isDefault) {{
          filterStatus.textContent = `コンボ/セットプレイ全 ${{totalCards}} 件`;
        }} else {{
          filterStatus.textContent = `絞り込み中：${{visibleCards}}件`;
        }}
      }}

      function selectCharacter(slug) {{
        activeChar = slug;
        charButtons.forEach((btn) => btn.classList.toggle("active", btn.dataset.char === slug));
        tocLists.forEach((ul) => ul.classList.toggle("active", ul.dataset.tocFor === slug));
        charPanels.forEach((sec) => sec.classList.toggle("active", sec.dataset.panelFor === slug));
        updateMobileHeaderLabel();
        applyFilters();
        if (activeViewMode === "tools") renderToolsForChar(slug);
        if (isMobileViewport()) closeDrawer();
        window.scrollTo({{ top: 0, behavior: "smooth" }});
        setupScrollSpy();
      }}

      charButtons.forEach((btn) => {{
        btn.addEventListener("click", () => selectCharacter(btn.dataset.char));
      }});

      tocLinks.forEach((link) => {{
        link.addEventListener("click", () => {{
          if (activeViewMode !== "full") setViewMode("full");
          if (
            activeFilter !== "ALL" ||
            activeMasteryFilter !== "ALL" ||
            activeTagFilter !== "ALL" ||
            searchQuery.trim()
          ) {{
            resetAllFilters();
          }}
          if (isMobileViewport()) closeDrawer();
        }});
      }});

      document.addEventListener("click", (e) => {{
        const resetBtn = e.target.closest("[data-reset-filters]");
        if (resetBtn) {{
          resetAllFilters();
          return;
        }}

        const masteryBtn = e.target.closest("[data-mastery-btn]");
        if (masteryBtn) {{
          const cid = masteryBtn.dataset.masteryBtn;
          const cur = getCardStatus(cid);
          const nxt = STATUS_CYCLE[cur] || "todo";
          if (nxt === "todo") {{
            delete progressMap[cid];
          }} else {{
            progressMap[cid] = nxt;
          }}
          saveProgress();
          updateAllProgressUI();
          applyFilters();
          return;
        }}

        const viewTab = e.target.closest("[data-view-tab]");
        if (viewTab) {{
          setViewMode(viewTab.dataset.viewTab);
          return;
        }}

        const openQuick = e.target.closest("[data-open-quick]");
        if (openQuick) {{
          setViewMode("quick");
          return;
        }}

        const drillBtn = e.target.closest("[data-drill-unmastered-s]");
        if (drillBtn) {{
          setViewMode("full");
          activeFilter = "S";
          activeMasteryFilter = "unmastered";
          activeTagFilter = "ALL";
          filterButtons.forEach((b) => b.classList.toggle("active", b.dataset.filter === "S"));
          masteryFilterButtons.forEach((b) =>
            b.classList.toggle("active", b.dataset.masteryFilter === "unmastered")
          );
          tagFilterButtons.forEach((b) =>
            b.classList.toggle("active", b.dataset.tagFilter === "ALL")
          );
          applyFilters();
          return;
        }}
      }});

      filterButtons.forEach((btn) => {{
        btn.addEventListener("click", () => {{
          activeFilter = btn.dataset.filter;
          filterButtons.forEach((b) => b.classList.toggle("active", b === btn));
          if (activeViewMode !== "full") setViewMode("full");
          applyFilters();
        }});
      }});

      masteryFilterButtons.forEach((btn) => {{
        btn.addEventListener("click", () => {{
          activeMasteryFilter = btn.dataset.masteryFilter;
          masteryFilterButtons.forEach((b) => b.classList.toggle("active", b === btn));
          applyFilters();
        }});
      }});

      tagFilterButtons.forEach((btn) => {{
        btn.addEventListener("click", () => {{
          activeTagFilter = btn.dataset.tagFilter;
          tagFilterButtons.forEach((b) => b.classList.toggle("active", b === btn));
          applyFilters();
        }});
      }});

      searchInput.addEventListener("input", (e) => {{
        searchQuery = e.target.value || "";
        if (searchQuery && activeViewMode !== "full") setViewMode("full");
        applyFilters();
      }});

      fontToggle.addEventListener("click", () => {{
        const isLarge = document.body.classList.toggle("font-large");
        fontToggle.textContent = isLarge ? "文字サイズ: 大" : "文字サイズ: 標準";
      }});

      // JSON Backup Export / Import / Reset
      exportJsonBtn?.addEventListener("click", () => {{
        const payload = {{
          version: 1,
          exportedAt: new Date().toISOString(),
          statuses: progressMap,
        }};
        const blob = new Blob([JSON.stringify(payload, null, 2)], {{ type: "application/json" }});
        const url = URL.createObjectURL(blob);
        const d = new Date();
        const stamp = `${{d.getFullYear()}}${{String(d.getMonth() + 1).padStart(2, "0")}}${{String(d.getDate()).padStart(2, "0")}}`;
        const a = document.createElement("a");
        a.href = url;
        a.download = `sf6-modern-progress-${{stamp}}.json`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        showBackupNotice(`書き出し完了（${{Object.keys(progressMap).length}}件）`);
      }});

      importJsonBtn?.addEventListener("click", () => {{
        importJsonFile?.click();
      }});

      importJsonFile?.addEventListener("change", (e) => {{
        const file = e.target.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = () => {{
          try {{
            const parsed = JSON.parse(String(reader.result || ""));
            const src = parsed && typeof parsed.statuses === "object" ? parsed.statuses : parsed;
            if (!src || typeof src !== "object") throw new Error("invalid");
            const next = {{}};
            Object.entries(src).forEach(([k, v]) => {{
              if (VALID_STATUSES.has(v) && v !== "todo") next[k] = v;
            }});
            progressMap = next;
            saveProgress();
            updateAllProgressUI();
            applyFilters();
            showBackupNotice(`読み込み完了（${{Object.keys(progressMap).length}}件反映）`);
          }} catch (_) {{
            showBackupNotice("JSON形式が正しくありません", true);
          }} finally {{
            importJsonFile.value = "";
          }}
        }};
        reader.readAsText(file);
      }});

      resetProgressBtn?.addEventListener("click", () => {{
        if (!window.confirm("すべてのキャラの練習進捗をリセットしますか？")) return;
        progressMap = {{}};
        saveProgress();
        updateAllProgressUI();
        applyFilters();
        showBackupNotice("進捗をリセットしました");
      }});

      let observer = null;
      function setupScrollSpy() {{
        if (observer) observer.disconnect();
        const panel = document.querySelector(`.char-panel[data-panel-for="${{activeChar}}"]`);
        const toc = document.querySelector(`.toc-list[data-toc-for="${{activeChar}}"]`);
        if (!panel || !toc) return;

        const headings = panel.querySelectorAll(".doc-h2");
        const links = toc.querySelectorAll(".toc-link");

        observer = new IntersectionObserver(
          (entries) => {{
            entries.forEach((entry) => {{
              if (entry.isIntersecting) {{
                const id = entry.target.id;
                links.forEach((a) => a.classList.toggle("current", a.dataset.target === id));
              }}
            }});
          }},
          {{ rootMargin: "-70px 0px -70% 0px", threshold: 0.01 }}
        );
        headings.forEach((h) => observer.observe(h));
      }}

      /* === Phase 2 Tools: Modern Punish Checker & Oki / Safe-Jump Simulator === */
      let toolsDataAll = {{}};
      try {{
        const rawTools = document.getElementById("sf6ToolsData")?.textContent || "{{}}";
        toolsDataAll = JSON.parse(rawTools);
      }} catch (_) {{
        toolsDataAll = {{}};
      }}

      const toolStateByChar = {{}};

      function escHtml(str) {{
        return String(str ?? "")
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;");
      }}

      function getToolState(slug) {{
        if (!toolStateByChar[slug]) {{
          const data = toolsDataAll[slug];
          const firstPreset = data?.okiPresets?.[0]?.adv ?? 42;
          toolStateByChar[slug] = {{
            subtab: "punish",
            punishBlock: -6,
            cancelOnly: false,
            includeSA: true,
            okiKd: firstPreset,
            fk1: 0,
            fk2: 0,
            fk1Label: "なし",
            fk2Label: "なし",
          }};
        }}
        return toolStateByChar[slug];
      }}

      function populateToolControlsOnce() {{
        const allSlugs = Object.keys(toolsDataAll);
        const oppGroupsHtml = [
          '<option value="">-- 相手の主要技を選択（任意） --</option>',
          '<optgroup label="共通システム・よくある場面">' +
            '<option value="-4">小技・弱必殺技ガード（-4F）</option>' +
            '<option value="-6">ドライブリバーサル / 中足ガード（-6F）</option>' +
            '<option value="-8">中〜強必殺技ガード（-8F）</option>' +
            '<option value="-12">しゃがみ強K（大足）ガード（-12F）</option>' +
            '<option value="-15">大隙突進技ガード（-15F）</option>' +
            '<option value="-30">OD無敵技・SAガード（-30F）</option>' +
          "</optgroup>",
        ];
        allSlugs.forEach((s) => {{
          const cd = toolsDataAll[s];
          if (!cd?.opponentUnsafe?.length) return;
          const opts = cd.opponentUnsafe
            .map((m) => `<option value="${{m.block}}">${{escHtml(m.label)}}</option>`)
            .join("");
          oppGroupsHtml.push(`<optgroup label="${{escHtml(cd.shortName)}}">${{opts}}</optgroup>`);
        }});
        const oppSelectMarkup = oppGroupsHtml.join("");

        allSlugs.forEach((slug) => {{
          const data = toolsDataAll[slug];
          if (!data) return;
          const oppSel = document.querySelector(`[data-opp-preset="${{slug}}"]`);
          if (oppSel) oppSel.innerHTML = oppSelectMarkup;

          const fkOpts = [
            '<option value="0|なし">なし（0F）</option>',
            ...(data.frameKills || []).map(
              (fk) => `<option value="${{fk.total}}|${{escHtml(fk.name)}}">${{escHtml(fk.label)}}</option>`
            ),
          ].join("");
          const fk1Sel = document.querySelector(`[data-oki-fk1="${{slug}}"]`);
          const fk2Sel = document.querySelector(`[data-oki-fk2="${{slug}}"]`);
          if (fk1Sel) fk1Sel.innerHTML = fkOpts;
          if (fk2Sel) fk2Sel.innerHTML = fkOpts;

          const presetWrap = document.querySelector(`[data-oki-presets="${{slug}}"]`);
          if (presetWrap) {{
            const presets = data.okiPresets || [];
            presetWrap.innerHTML = presets
              .map(
                (p, i) =>
                  `<button class="oki-preset-btn${{i === 0 ? " active" : ""}}" type="button" data-oki-preset-val="${{p.adv}}">${{escHtml(p.label)}}</button>`
              )
              .join("");
          }}
        }});
      }}

      function renderPunishChecker(slug) {{
        const data = toolsDataAll[slug];
        const state = getToolState(slug);
        const panel = document.querySelector(`.tools-view[data-tools-slug="${{slug}}"]`);
        if (!data || !panel) return;

        const absBlock = Math.abs(state.punishBlock);
        const readout = panel.querySelector(`[data-punish-readout="${{slug}}"]`);
        if (readout) readout.textContent = `${{state.punishBlock}}F`;

        panel.querySelectorAll("[data-punish-frame]").forEach((btn) => {{
          btn.classList.toggle("active", Number(btn.dataset.punishFrame) === state.punishBlock);
        }});

        const exclBox = panel.querySelector(`[data-punish-excluded="${{slug}}"]`);
        if (exclBox) {{
          if (data.excludedMoves && data.excludedMoves.length) {{
            exclBox.style.display = "block";
            exclBox.innerHTML = `<strong>モダン非対応のため自動除外中：</strong>${{data.excludedMoves
              .map((n) => escHtml(n))
              .join(" / ")}}`;
          }} else {{
            exclBox.style.display = "none";
          }}
        }}

        const resultsEl = panel.querySelector(`[data-punish-results="${{slug}}"]`);
        if (!resultsEl) return;

        let cands = (data.punishMoves || []).filter((m) => m.startup <= absBlock);
        if (state.cancelOnly) {{
          cands = cands.filter((m) => m.cancel && m.cancel.includes("C"));
        }}
        if (!state.includeSA) {{
          cands = cands.filter((m) => m.category === "normal");
        }}

        if (!cands.length) {{
          resultsEl.innerHTML = `<div class="punish-empty">${{state.punishBlock}}F に対して確定するモダン技が見つかりません（条件を緩めるか硬直差を調整してください）。</div>`;
          return;
        }}

        // 実用順：リターン重視（ダメージ＋キャンセル可能＋発生ギリギリを上位に、SAは別途整理）
        const normalSpecial = cands
          .filter((m) => m.category !== "sa")
          .sort((a, b) => {{
            const scoreA =
              a.damage +
              (a.cancel && a.cancel.includes("C") ? 450 : 0) +
              (a.combos?.length ? 200 : 0) +
              a.startup * 12;
            const scoreB =
              b.damage +
              (b.cancel && b.cancel.includes("C") ? 450 : 0) +
              (b.combos?.length ? 200 : 0) +
              b.startup * 12;
            return scoreB - scoreA;
          }});
        const saList = cands
          .filter((m) => m.category === "sa")
          .sort((a, b) => b.damage - a.damage);
        const fastestStartup = Math.min(...cands.map((m) => m.startup));
        const ordered = [...normalSpecial.slice(0, 8), ...saList.slice(0, 3)];

        resultsEl.innerHTML = ordered
          .map((m, idx) => {{
            const margin = absBlock - m.startup;
            const isBest = idx === 0 && m.category !== "sa";
            const isFast = m.startup === fastestStartup && m.category === "normal";
            const isSA = m.category === "sa";
            const badges = [];
            if (isBest) badges.push('<span class="punish-badge pb-best">⭐ 主力候補</span>');
            if (isFast) badges.push('<span class="punish-badge pb-fast">⚡ 最速安定</span>');
            if (isSA) badges.push('<span class="punish-badge pb-sa">💥 SA確定</span>');
            if (m.modernInput) {{
              badges.push(`<span class="punish-badge pb-mod">${{escHtml(m.modernInput)}}</span>`);
            }}
            const cancelTxt = m.cancel ? `キャンセル: <strong>${{escHtml(m.cancel)}}</strong>` : "キャンセル不可";
            const hitTxt = m.onHitRaw ? `ヒット: <strong>${{escHtml(m.onHitRaw)}}</strong>` : "";
            const combosHtml =
              m.combos && m.combos.length
                ? '<div class="punish-combos">' +
                  m.combos
                    .map(
                      (cb) =>
                        `<div class="punish-combo-row">` +
                        `<div class="punish-combo-head">` +
                        `<span><span class="tier-badge tier-${{cb.tier.toLowerCase()}}">優先度${{cb.tier}}</span> ${{escHtml(cb.title)}}</span>` +
                        `<button class="jump-card-btn" type="button" data-jump-card="${{escHtml(cb.cardId)}}">ガイドで開く →</button>` +
                        `</div>` +
                        `<span class="route-code">${{escHtml(cb.route).replace(/＞/g, '<span class="route-arrow">＞</span>')}}</span>` +
                        `</div>`
                    )
                    .join("") +
                  "</div>"
                : "";
            return (
              `<div class="punish-item${{isBest ? " is-best" : ""}}${{isSA ? " is-sa" : ""}}">` +
              `<div class="punish-item-top">` +
              `<span class="punish-move-name">${{escHtml(m.name)}}</span>` +
              `${{badges.join("")}}` +
              `</div>` +
              `<div class="punish-stats">` +
              `<span>発生: <strong>${{m.startup}}F</strong>（猶予 +${{margin}}F）</span>` +
              `<span>単発: <strong>${{m.damage}}</strong></span>` +
              `<span>${{cancelTxt}}</span>` +
              `${{hitTxt ? `<span>${{hitTxt}}</span>` : ""}}` +
              `</div>` +
              `${{combosHtml}}` +
              `</div>`
            );
          }})
          .join("");
      }}

      function renderOkiSimulator(slug) {{
        const data = toolsDataAll[slug];
        const state = getToolState(slug);
        const panel = document.querySelector(`.tools-view[data-tools-slug="${{slug}}"]`);
        if (!data || !panel) return;

        const kdReadout = panel.querySelector(`[data-oki-kd-readout="${{slug}}"]`);
        if (kdReadout) kdReadout.textContent = `+${{state.okiKd}}F`;

        panel.querySelectorAll("[data-oki-preset-val]").forEach((btn) => {{
          btn.classList.toggle("active", Number(btn.dataset.okiPresetVal) === state.okiKd);
        }});

        const spent = state.fk1 + state.fk2;
        const rem = state.okiKd - spent;
        const summaryEl = panel.querySelector(`[data-oki-summary="${{slug}}"]`);
        const meatyEl = panel.querySelector(`[data-oki-meaty="${{slug}}"]`);

        if (summaryEl) {{
          let sjHtml = "";
          if (rem === 42) {{
            sjHtml =
              '<div class="safejump-banner sj-ok">✅ 詐欺飛び成立（+42F 基準ドンピシャ！）<br />最速の前ジャンプ攻撃を重ねると、相手の発生5〜6F無敵技をガードしながら打撃が重なります。</div>';
          }} else if (rem === 41 || rem === 43) {{
            sjHtml = `<div class="safejump-banner sj-near">△ 詐欺飛び圏内（+${{rem}}F）<br />標準+42Fとの差が1Fのため、相手キャラの無敵技発生やジャンプ軌道によりトレモでの実戦確認を推奨します。</div>`;
          }} else if (rem > 43) {{
            const need = rem - 42;
            const matches = (data.frameKills || []).filter(
              (fk) => Math.abs(fk.total - need) <= 1
            );
            const suggBtns = matches
              .slice(0, 4)
              .map(
                (fk) =>
                  `<button class="sj-suggest-btn" type="button" data-apply-fk="${{fk.total}}|${{escHtml(fk.name)}}">消費に追加: ${{escHtml(fk.name)}} (${{fk.total}}F)</button>`
              )
              .join("");
            sjHtml =
              `<div class="safejump-banner sj-info">💡 あと <strong>${{need}}F</strong> 消費すると <strong>+42F 詐欺飛び</strong> に到達します。` +
              (suggBtns
                ? `<div class="sj-suggest-row">${{suggBtns}}</div>`
                : "<br />フレーム消費①・②を組み合わせて調整してみてください。") +
              "</div>";
          }} else if (rem >= 1) {{
            sjHtml = `<div class="safejump-banner sj-info">⚔️ 地上起き攻めゾーン（残り <strong>+${{rem}}F</strong>）<br />起き上がり1F目は、こちらの技開始から <strong>${{rem + 1}}F目</strong> に重なります。下の持続重ね・4F暴れ潰し一覧を確認してください。</div>`;
          }} else {{
            sjHtml = `<div class="safejump-banner sj-near">⚠️ フレーム消費しすぎ（残り ${{rem}}F）<br />相手の方が先に動ける状態です。消費行動を減らしてください。</div>`;
          }}

          const parts = [`+${{state.okiKd}}F`];
          if (state.fk1 > 0) parts.push(`- ${{state.fk1Label}}(${{state.fk1}}F)`);
          if (state.fk2 > 0) parts.push(`- ${{state.fk2Label}}(${{state.fk2}}F)`);
          summaryEl.innerHTML =
            `<div class="oki-rem-row">` +
            `<span class="oki-rem-val">残り有利: ${{rem >= 0 ? "+" : ""}}${{rem}}F</span>` +
            `<span class="oki-rem-formula">計算式: ${{escHtml(parts.join(" "))}}</span>` +
            `</div>` +
            sjHtml;
        }}

        if (!meatyEl) return;
        if (rem < 1 || rem > 30) {{
          meatyEl.innerHTML =
            rem > 30
              ? '<div class="oki-meaty-heading">残り有利が +31F 以上あります。フレーム消費①・②を選んで地上の持続重ね帯（+3F〜+20F）へ調整するか、+42F詐欺飛びを狙ってください。</div>'
              : "";
          return;
        }}

        const wakeupFrame = rem + 1; // 相手の起き上がり1F目がこちらの技の何F目か
        const sustained = [];
        const exact = [];
        const trap4f = [];
        const trade4f = [];

        (data.meatyMoves || []).forEach((m) => {{
          if (wakeupFrame > m.startup && wakeupFrame <= m.actEnd) {{
            const extra = wakeupFrame - m.startup;
            sustained.push({{ ...m, extra, activeHitIdx: extra + 1 }});
          }} else if (wakeupFrame === m.startup) {{
            exact.push({{ ...m, extra: 0, activeHitIdx: 1 }});
          }} else if (m.startup > wakeupFrame && m.startup < rem + 4) {{
            trap4f.push(m);
          }} else if (m.startup === rem + 4) {{
            trade4f.push(m);
          }}
        }});

        sustained.sort((a, b) => (b.onBlock + b.extra) - (a.onBlock + a.extra));

        const sections = [];
        if (sustained.length) {{
          sections.push(
            `<div class="oki-meaty-heading">⭐ 持続重ね成立（ガード＆ヒット有利が強化される技：${{sustained.length}}件）</div>` +
              sustained
                .map((m) => {{
                  const newBlk = m.onBlock + m.extra;
                  const newHit = m.onHit !== null ? m.onHit + m.extra : null;
                  const blkSign = newBlk >= 0 ? `+${{newBlk}}F` : `${{newBlk}}F`;
                  const baseBlkSign = m.onBlock >= 0 ? `+${{m.onBlock}}F` : `${{m.onBlock}}F`;
                  const hitTxt =
                    newHit !== null
                      ? `ヒット: <strong class="meaty-plus">${{newHit >= 0 ? "+" : ""}}${{newHit}}F</strong>`
                      : `ヒット: <strong>${{escHtml(m.onHitRaw || "-")}}</strong>`;
                  return (
                    `<div class="meaty-card mc-sustained">` +
                    `<div class="meaty-top">` +
                    `<span class="punish-move-name">${{escHtml(m.name)}}</span>` +
                    `${{m.modernInput ? `<span class="punish-badge pb-mod">${{escHtml(m.modernInput)}}</span>` : ""}}` +
                    `<span class="punish-badge pb-best">持続${{m.activeHitIdx}}F目重なり (+${{m.extra}}F強化)</span>` +
                    `</div>` +
                    `<div class="meaty-stats">` +
                    `<span>ガード: <strong class="${{newBlk >= 0 ? "meaty-plus" : ""}}">${{blkSign}}</strong>（通常 ${{baseBlkSign}}）</span>` +
                    `<span>${{hitTxt}}</span>` +
                    `<span>発生 ${{m.startup}}F / 持続 ${{m.startup}}-${{m.actEnd}}F</span>` +
                    `${{m.cancel ? `<span>キャンセル: <strong>${{escHtml(m.cancel)}}</strong></span>` : ""}}` +
                    `</div>` +
                    `</div>`
                  );
                }})
                .join("")
          );
        }}

        if (exact.length) {{
          sections.push(
            `<div class="oki-meaty-heading">✅ 1F目ジャスト重ね（最速入力で起き上がり1F目に重なる技：${{exact.length}}件）</div>` +
              exact
                .map((m) => {{
                  const blkSign = m.onBlock >= 0 ? `+${{m.onBlock}}F` : `${{m.onBlock}}F`;
                  return (
                    `<div class="meaty-card mc-exact">` +
                    `<div class="meaty-top">` +
                    `<span class="punish-move-name">${{escHtml(m.name)}}</span>` +
                    `${{m.modernInput ? `<span class="punish-badge pb-mod">${{escHtml(m.modernInput)}}</span>` : ""}}` +
                    `<span class="punish-badge pb-fast">1F目重なり</span>` +
                    `</div>` +
                    `<div class="meaty-stats">` +
                    `<span>ガード: <strong>${{blkSign}}</strong></span>` +
                    `<span>ヒット: <strong>${{escHtml(m.onHitRaw || "-")}}</strong></span>` +
                    `<span>発生 ${{m.startup}}F</span>` +
                    `</div>` +
                    `</div>`
                  );
                }})
                .join("")
          );
        }}

        if (trap4f.length) {{
          sections.push(
            `<div class="oki-meaty-heading">⚔️ 4F暴れ潰し成立（相手の最速4F暴れに一方的に勝つ技：${{trap4f.length}}件）</div>` +
              trap4f
                .map((m) => {{
                  const blkSign = m.onBlock >= 0 ? `+${{m.onBlock}}F` : `${{m.onBlock}}F`;
                  return (
                    `<div class="meaty-card mc-trap">` +
                    `<div class="meaty-top">` +
                    `<span class="punish-move-name">${{escHtml(m.name)}}</span>` +
                    `${{m.modernInput ? `<span class="punish-badge pb-mod">${{escHtml(m.modernInput)}}</span>` : ""}}` +
                    `</div>` +
                    `<div class="meaty-stats">` +
                    `<span>発生 ${{m.startup}}F（4F暴れに ${{rem + 4 - m.startup}}F 勝ち）</span>` +
                    `<span>ガード: <strong>${{blkSign}}</strong></span>` +
                    `</div>` +
                    `</div>`
                  );
                }})
                .join("")
          );
        }}

        if (trade4f.length) {{
          sections.push(
            `<div class="oki-meaty-heading">⚡ 4F暴れと相打ち（高火力リターンが狙える相打ち候補）</div>` +
              trade4f
                .map(
                  (m) =>
                    `<div class="meaty-card mc-trade">` +
                    `<div class="meaty-top">` +
                    `<span class="punish-move-name">${{escHtml(m.name)}}</span>` +
                    `${{m.modernInput ? `<span class="punish-badge pb-mod">${{escHtml(m.modernInput)}}</span>` : ""}}` +
                    `<span class="punish-badge pb-sa">発生 ${{m.startup}}F ＝ 4F相打ち</span>` +
                    `</div>` +
                    `</div>`
                )
                .join("")
          );
        }}

        if (!sections.length) {{
          meatyEl.innerHTML = `<div class="punish-empty">残り +${{rem}}F でそのまま重なる技が見つかりません。消費技やダウン有利Fを調整してください。</div>`;
        }} else {{
          meatyEl.innerHTML = sections.join("");
        }}
      }}

      function renderToolsForChar(slug) {{
        const state = getToolState(slug);
        const panel = document.querySelector(`.tools-view[data-tools-slug="${{slug}}"]`);
        if (!panel) return;
        panel.querySelectorAll("[data-tool-subtab]").forEach((t) => {{
          t.classList.toggle("active", t.dataset.toolSubtab === state.subtab);
        }});
        panel.querySelectorAll("[data-tool-pane]").forEach((p) => {{
          p.classList.toggle("active", p.dataset.toolPane === state.subtab);
        }});
        renderPunishChecker(slug);
        renderOkiSimulator(slug);
      }}

      document.addEventListener("click", (e) => {{
        const subTab = e.target.closest("[data-tool-subtab]");
        if (subTab) {{
          const state = getToolState(activeChar);
          state.subtab = subTab.dataset.toolSubtab;
          renderToolsForChar(activeChar);
          return;
        }}

        const pfBtn = e.target.closest("[data-punish-frame]");
        if (pfBtn) {{
          const state = getToolState(activeChar);
          state.punishBlock = Number(pfBtn.dataset.punishFrame);
          const oppSel = document.querySelector(`[data-opp-preset="${{activeChar}}"]`);
          if (oppSel) oppSel.value = "";
          renderPunishChecker(activeChar);
          return;
        }}

        const pDelta = e.target.closest("[data-punish-delta]");
        if (pDelta) {{
          const state = getToolState(activeChar);
          const next = state.punishBlock + Number(pDelta.dataset.punishDelta);
          state.punishBlock = Math.max(-45, Math.min(-3, next));
          renderPunishChecker(activeChar);
          return;
        }}

        const oPreset = e.target.closest("[data-oki-preset-val]");
        if (oPreset) {{
          const state = getToolState(activeChar);
          state.okiKd = Number(oPreset.dataset.okiPresetVal);
          renderOkiSimulator(activeChar);
          return;
        }}

        const oDelta = e.target.closest("[data-oki-delta]");
        if (oDelta) {{
          const state = getToolState(activeChar);
          state.okiKd = Math.max(4, Math.min(90, state.okiKd + Number(oDelta.dataset.okiDelta)));
          renderOkiSimulator(activeChar);
          return;
        }}

        const applyFk = e.target.closest("[data-apply-fk]");
        if (applyFk) {{
          const val = applyFk.dataset.applyFk;
          const [totStr, lbl] = val.split("|");
          const state = getToolState(activeChar);
          const fk1Sel = document.querySelector(`[data-oki-fk1="${{activeChar}}"]`);
          const fk2Sel = document.querySelector(`[data-oki-fk2="${{activeChar}}"]`);
          if (state.fk1 === 0 && fk1Sel) {{
            fk1Sel.value = val;
            state.fk1 = Number(totStr) || 0;
            state.fk1Label = lbl || "消費1";
          }} else if (fk2Sel) {{
            fk2Sel.value = val;
            state.fk2 = Number(totStr) || 0;
            state.fk2Label = lbl || "消費2";
          }}
          renderOkiSimulator(activeChar);
          return;
        }}

        const jumpBtn = e.target.closest("[data-jump-card]");
        if (jumpBtn) {{
          const cid = jumpBtn.dataset.jumpCard;
          setViewMode("full");
          activeFilter = "ALL";
          activeMasteryFilter = "ALL";
          activeTagFilter = "ALL";
          searchQuery = "";
          if (searchInput) searchInput.value = "";
          filterButtons.forEach((b) => b.classList.toggle("active", b.dataset.filter === "ALL"));
          masteryFilterButtons.forEach((b) =>
            b.classList.toggle("active", b.dataset.masteryFilter === "ALL")
          );
          tagFilterButtons.forEach((b) =>
            b.classList.toggle("active", b.dataset.tagFilter === "ALL")
          );
          applyFilters();
          const targetCard = document.querySelector(`[data-card-id="${{cid}}"]`);
          if (targetCard) {{
            targetCard.scrollIntoView({{ behavior: "smooth", block: "center" }});
          }}
          return;
        }}
      }});

      document.addEventListener("change", (e) => {{
        const oppSel = e.target.closest("[data-opp-preset]");
        if (oppSel && oppSel.value) {{
          const slug = oppSel.dataset.oppPreset;
          const state = getToolState(slug);
          state.punishBlock = Number(oppSel.value);
          renderPunishChecker(slug);
          return;
        }}

        const cancelChk = e.target.closest("[data-punish-cancel-only]");
        if (cancelChk) {{
          const slug = cancelChk.dataset.punishCancelOnly;
          getToolState(slug).cancelOnly = cancelChk.checked;
          renderPunishChecker(slug);
          return;
        }}

        const saChk = e.target.closest("[data-punish-include-sa]");
        if (saChk) {{
          const slug = saChk.dataset.punishIncludeSa;
          getToolState(slug).includeSA = saChk.checked;
          renderPunishChecker(slug);
          return;
        }}

        const fk1Sel = e.target.closest("[data-oki-fk1]");
        if (fk1Sel) {{
          const slug = fk1Sel.dataset.okiFk1;
          const [t, l] = fk1Sel.value.split("|");
          const st = getToolState(slug);
          st.fk1 = Number(t) || 0;
          st.fk1Label = l || "なし";
          renderOkiSimulator(slug);
          return;
        }}

        const fk2Sel = e.target.closest("[data-oki-fk2]");
        if (fk2Sel) {{
          const slug = fk2Sel.dataset.okiFk2;
          const [t, l] = fk2Sel.value.split("|");
          const st = getToolState(slug);
          st.fk2 = Number(t) || 0;
          st.fk2Label = l || "なし";
          renderOkiSimulator(slug);
          return;
        }}
      }});

      populateToolControlsOnce();
      updateAllProgressUI();
      updateMobileHeaderLabel();
      setViewMode("full");
      applyFilters();
      setupScrollSpy();
    }})();
  </script>
</body>
</html>
"""


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    entries = load_character_entries()
    html_output = build_html(entries)
    OUTPUT_HTML.write_text(html_output, encoding="utf-8")

    print(f"[BUILT] {OUTPUT_HTML}")
    print(f"  収録キャラ数: {len(entries)}")
    for e in entries:
        tc = e["tier_counts"]
        print(
            f"  - {e['short_name']} ({e['source_file']}): "
            f"S={tc['S']} / A={tc['A']} / B={tc['B']} | セクション={len(e['toc'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
