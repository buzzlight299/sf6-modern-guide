#!/usr/bin/env python3
"""
SF6 モダン攻略ポータル生成スクリプト（標準ライブラリのみ）

combos/*.md の全キャラファイルを読み込み、サブモニターでトレモ中に見返しやすい
ダークモード・優先度フィルタ付きポータル（プロジェクト直下 index.html）を自動生成する。

Usage:
    python app/tools/build_portal.py
"""

from __future__ import annotations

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


def render_combo_card(
    tier: str, title: str, tail: str, sub_lines: list[str]
) -> str:
    reason = tail.strip()
    reason_html = ""
    if reason:
        cleaned_reason = re.sub(r"^[—\-–\s]+", "", reason)
        reason_html = f'<div class="card-reason">{format_inline(cleaned_reason)}</div>'

    fields_html: list[str] = []
    extra_bullets: list[str] = []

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
                lbl_cls = "label-subroute" if label.startswith("簡易代用") else "label-route"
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

    return (
        f'<article class="combo-card card-tier-{tier.lower()}" data-tier="{tier}">'
        f'<div class="card-header">'
        f'<span class="tier-badge tier-{tier.lower()}">優先度{tier}</span>'
        f'<h4 class="card-title">{format_inline(title.strip())}</h4>'
        f"</div>"
        f"{reason_html}"
        f'<div class="card-body">{"".join(fields_html)}</div>'
        f"</article>"
    )


def convert_markdown_to_portal_html(
    md_text: str, slug: str
) -> tuple[str, list[dict[str, str]], str]:
    lines = md_text.splitlines()
    toc: list[dict[str, str]] = []
    out: list[str] = []
    doc_title = slug.upper()

    i = 0
    n = len(lines)
    in_tier_group = False
    sec_counter = 0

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
            out.append(render_combo_card(tier, title, tail, sub_lines))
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
    return "\n".join(out), toc, doc_title


def load_character_entries() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for md_path in sorted(COMBOS_DIR.glob("*.md")):
        slug = md_path.stem.lower()
        md_text = md_path.read_text(encoding="utf-8")
        body_html, toc, full_title = convert_markdown_to_portal_html(md_text, slug)

        # 表示用の短いキャラ名を抽出（例: "モダン A.K.I. 実戦攻略..." -> "モダン A.K.I."）
        short_name = full_title.split("実戦")[0].strip() or slug.upper()

        tier_counts = {
            "S": len(re.findall(r"【優先度S】", md_text)),
            "A": len(re.findall(r"【優先度A】", md_text)),
            "B": len(re.findall(r"【優先度B】", md_text)),
        }

        patch_label = ""
        cache_path = CACHE_DIR / f"{slug}_official.json"
        if cache_path.exists():
            try:
                cache = json.loads(cache_path.read_text(encoding="utf-8"))
                patch_label = cache.get("latest_patch", {}).get("title", "")
            except Exception:
                patch_label = ""

        entries.append(
            {
                "slug": slug,
                "short_name": short_name,
                "full_title": full_title,
                "patch_label": patch_label,
                "tier_counts": tier_counts,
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

    for idx, e in enumerate(entries):
        active_cls = " active" if idx == 0 else ""
        slug = e["slug"]
        tc = e["tier_counts"]
        patch_html = (
            f'<span class="char-patch">{html_lib.escape(e["patch_label"])}</span>'
            if e["patch_label"]
            else ""
        )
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
            f"</div>"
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
            f"</header>"
            f'<div class="doc-content">{e["body_html"]}</div>'
            f"</section>"
        )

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

      <div class="content-shell">
        {"".join(content_panels)}
        <footer class="portal-footer">
          Generated by app/tools/build_portal.py ({generated_at})
        </footer>
      </div>
    </main>
  </div>

  <script>
    (function () {{
      let activeChar = document.querySelector(".char-btn.active")?.dataset.char || "";
      let activeFilter = "ALL";
      let searchQuery = "";

      const charButtons = document.querySelectorAll(".char-btn");
      const tocLists = document.querySelectorAll(".toc-list");
      const tocLinks = document.querySelectorAll(".toc-link");
      const charPanels = document.querySelectorAll(".char-panel");
      const filterButtons = document.querySelectorAll(".filter-btn");
      const searchInput = document.getElementById("searchInput");
      const filterStatus = document.getElementById("filterStatus");
      const fontToggle = document.getElementById("fontToggle");

      const sidebarDrawer = document.getElementById("sidebarDrawer");
      const drawerBackdrop = document.getElementById("drawerBackdrop");
      const menuToggleBtn = document.getElementById("menuToggleBtn");
      const closeDrawerBtn = document.getElementById("closeDrawerBtn");
      const mobileCurrentChar = document.getElementById("mobileCurrentChar");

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

      function applyFilters() {{
        const panel = document.querySelector(`.char-panel[data-panel-for="${{activeChar}}"]`);
        if (!panel) return;

        const q = searchQuery.trim().toLowerCase();
        const tierEls = panel.querySelectorAll("[data-tier]");
        let visibleCards = 0;
        let totalCards = 0;

        tierEls.forEach((el) => {{
          const tier = el.dataset.tier;
          const isCard = el.classList.contains("combo-card");
          if (isCard) totalCards++;

          let ok = matchesTier(tier);
          if (ok && q) {{
            ok = el.textContent.toLowerCase().includes(q);
          }}
          el.classList.toggle("hidden-by-filter", !ok);
          if (isCard && ok) visibleCards++;
        }});

        if (activeFilter === "ALL" && !q) {{
          filterStatus.textContent = `コンボ/セットプレイ全 ${{totalCards}} 件`;
        }} else {{
          filterStatus.textContent = `${{visibleCards}} / ${{totalCards}} 件表示中`;
        }}
      }}

      function selectCharacter(slug) {{
        activeChar = slug;
        charButtons.forEach((btn) => btn.classList.toggle("active", btn.dataset.char === slug));
        tocLists.forEach((ul) => ul.classList.toggle("active", ul.dataset.tocFor === slug));
        charPanels.forEach((sec) => sec.classList.toggle("active", sec.dataset.panelFor === slug));
        updateMobileHeaderLabel();
        applyFilters();
        if (isMobileViewport()) closeDrawer();
        window.scrollTo({{ top: 0, behavior: "smooth" }});
        setupScrollSpy();
      }}

      charButtons.forEach((btn) => {{
        btn.addEventListener("click", () => selectCharacter(btn.dataset.char));
      }});

      tocLinks.forEach((link) => {{
        link.addEventListener("click", () => {{
          if (isMobileViewport()) closeDrawer();
        }});
      }});

      filterButtons.forEach((btn) => {{
        btn.addEventListener("click", () => {{
          activeFilter = btn.dataset.filter;
          filterButtons.forEach((b) => b.classList.toggle("active", b === btn));
          applyFilters();
        }});
      }});

      searchInput.addEventListener("input", (e) => {{
        searchQuery = e.target.value || "";
        applyFilters();
      }});

      fontToggle.addEventListener("click", () => {{
        const isLarge = document.body.classList.toggle("font-large");
        fontToggle.textContent = isLarge ? "文字サイズ: 大" : "文字サイズ: 標準";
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

      updateMobileHeaderLabel();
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
