#!/usr/bin/env python3
"""
combos/*.md 品質検証チェッカー（決定論的バリデーター / Node 4 ゲート）

profile.md および docs/architecture.md の出力契約に従い、以下を決定論的に検証する：
  - G01: 必須セクション網羅（凡例 / キャラ特徴4項目 / ロードマップ / 練度別立ち回り /
         最新アプデ / モダン技制約 / 主力技 / 始動別 / 画面端 / 最大リターン / 起き攻め / 参照ソース）
  - G02: 未補足の略語・テンキー表記が残っていないか（cDR, pDR, PC, DI, G+1F, 236, 214, 3中, 6強, A弱/中/強 等）
  - G03: 習得優先度ラベル（【優先度S / A / B】）と冒頭ロードマップが揃っているか
  - G04: 各コンボ・主力技・セットプレイに「いつ狙うか」と「繋ぐコツ / コツ」が抜けていないか
  - G05: 公式URLの記載および（キャッシュがある場合）最新パッチバージョンとの鮮度一致
  - G06: モダン不可技（表で ❌ 不可 と明記された技）がルート行に未翻訳混入していないか
  - G07: コンボルート・カード内に中略（`...` / `…`）や「〜等で伸ばす」「概要のみ」等のぼかし表現がないか
  - G08: 優先度Bカードの最低件数（3件以上）・具体的コマンドルート・詳しい成立条件・コツ／失敗対策・記述密度チェック

Usage:
    python app/policies/validate_combo_guide.py combos/aki.md
    python app/policies/validate_combo_guide.py --all
    python app/policies/validate_combo_guide.py combos/aki.md --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
COMBOS_DIR = REPO_ROOT / "combos"
CACHE_DIR = REPO_ROOT / "data" / "cache"


@dataclass
class Diagnostic:
    rule_id: str
    severity: str  # "ERROR" | "WARN"
    file: str
    line: int
    message: str


REQUIRED_SECTION_PATTERNS: list[tuple[str, str]] = [
    ("冒頭表記凡例", r"^##\s+.*(読み方|表記|凡例)"),
    ("キャラ特徴", r"^##\s+.*キャラ特徴"),
    ("キャラ特徴:勝ち筋・コンセプト", r"^###\s+.*勝ち筋"),
    ("キャラ特徴:強み・弱み", r"^###\s+.*強み・弱み"),
    ("キャラ特徴:モダン特有のメリット・デメリット", r"^###\s+.*モダン特有"),
    ("キャラ特徴:ゲージ依存度", r"^###\s+.*ゲージ依存度"),
    ("習得ロードマップ", r"^##\s+.*習得ロードマップ"),
    ("立ち回り（練度順）", r"^##\s+.*立ち回り"),
    ("立ち回り:初級（練度1）", r"^###\s+.*初級.*優先度S"),
    ("立ち回り:中級（練度2）", r"^###\s+.*中級.*優先度A"),
    ("立ち回り:上級（練度3）", r"^###\s+.*上級.*優先度B"),
    ("最新アップデート確認", r"^##\s+.*最新アップデート"),
    ("モダン技制約＆翻訳マップ", r"^##\s+.*モダン.*(技制約|翻訳)"),
    ("主力技の判定とコンボ", r"^##\s+.*主力技"),
    ("始動別コンボ", r"^##\s+.*始動別コンボ"),
    ("画面端コンボ", r"^##\s+.*画面端コンボ"),
    ("最大リターン（パニカン）", r"^##\s+.*最大リターン"),
    ("起き攻め・セットプレイ", r"^##\s+.*起き攻め"),
    ("参照ソース一覧", r"^##\s+.*参照ソース"),
]

FORBIDDEN_ABBR_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("cDR", re.compile(r"\bcDR\b")),
    ("pDR", re.compile(r"\bpDR\b")),
    ("PC", re.compile(r"\bPC\b")),
    ("DI", re.compile(r"\bDI\b")),
    ("G+数値", re.compile(r"(?<![A-Za-z])G[+-]\d+F?")),
    ("H+数値", re.compile(r"(?<![A-Za-z])H[+-]\d+F?")),
    ("テンキー236", re.compile(r"(?<!\d)236(?!\d)")),
    ("テンキー214", re.compile(r"(?<!\d)214(?!\d)")),
    ("テンキー3中", re.compile(r"(?<!\d)3中")),
    ("テンキー6強", re.compile(r"(?<!\d)6強")),
    ("略記A弱", re.compile(r"(?<![A-Za-z])A弱")),
    ("略記A中", re.compile(r"(?<![A-Za-z])A中")),
    ("略記A強", re.compile(r"(?<![A-Za-z])A強")),
]


def check_required_sections(lines: list[str], rel_path: str) -> list[Diagnostic]:
    diags: list[Diagnostic] = []
    full_text = "\n".join(lines)
    for label, pattern in REQUIRED_SECTION_PATTERNS:
        if not re.search(pattern, full_text, flags=re.MULTILINE):
            diags.append(
                Diagnostic(
                    rule_id="G01_REQUIRED_SECTIONS",
                    severity="ERROR",
                    file=rel_path,
                    line=1,
                    message=f"必須セクション/項目が見つかりません: {label}",
                )
            )
    return diags


def check_forbidden_abbreviations(lines: list[str], rel_path: str) -> list[Diagnostic]:
    diags: list[Diagnostic] = []
    for idx, line in enumerate(lines, start=1):
        line_no_url = re.sub(r"https?://\S+", "", line)
        for label, pat in FORBIDDEN_ABBR_PATTERNS:
            for m in pat.finditer(line_no_url):
                diags.append(
                    Diagnostic(
                        rule_id="G02_NO_RAW_ABBREVIATIONS",
                        severity="ERROR",
                        file=rel_path,
                        line=idx,
                        message=(
                            f"未補足の略語/テンキー表記 '{m.group(0)}' ({label}) が残っています。"
                            "直感的な日本語・モダン表記に置き換えてください。"
                        ),
                    )
                )
    return diags


def check_priority_labels_and_roadmap(
    lines: list[str], rel_path: str
) -> tuple[list[Diagnostic], dict[str, int]]:
    diags: list[Diagnostic] = []
    full_text = "\n".join(lines)
    counts = {
        "S": len(re.findall(r"【優先度S】", full_text)),
        "A": len(re.findall(r"【優先度A】", full_text)),
        "B": len(re.findall(r"【優先度B】", full_text)),
    }
    for tier, count in counts.items():
        if count == 0:
            diags.append(
                Diagnostic(
                    rule_id="G03_PRIORITY_LABELS",
                    severity="ERROR",
                    file=rel_path,
                    line=1,
                    message=f"【優先度{tier}】ラベルが1件も見つかりません。",
                )
            )

    roadmap_match = re.search(
        r"^##\s+.*習得ロードマップ(.*?)(?=^##\s+|\Z)",
        full_text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if roadmap_match:
        roadmap_body = roadmap_match.group(1)
        for tier in ("S", "A", "B"):
            if f"優先度{tier}" not in roadmap_body:
                diags.append(
                    Diagnostic(
                        rule_id="G03_PRIORITY_LABELS",
                        severity="ERROR",
                        file=rel_path,
                        line=1,
                        message=f"習得ロードマップ内に「優先度{tier}」の項目がありません。",
                    )
                )
    return diags, counts


def check_situation_and_tips(
    lines: list[str], rel_path: str
) -> tuple[list[Diagnostic], int]:
    diags: list[Diagnostic] = []
    in_checked_area = False
    checked_blocks = 0

    block_start_line: int | None = None
    block_header: str = ""
    block_indent: int = 0
    block_lines: list[str] = []

    def _flush_block() -> None:
        nonlocal checked_blocks
        if block_start_line is None:
            return
        checked_blocks += 1
        joined = "\n".join(block_lines)
        has_when = "いつ狙うか" in joined
        has_tip = ("繋ぐコツ" in joined) or ("コツ：" in joined) or ("コツ:" in joined)
        if not has_when:
            diags.append(
                Diagnostic(
                    rule_id="G04_SITUATION_AND_TIPS",
                    severity="ERROR",
                    file=rel_path,
                    line=block_start_line,
                    message=f"項目に「いつ狙うか（状況）」がありません: {block_header[:60]}",
                )
            )
        if not has_tip:
            diags.append(
                Diagnostic(
                    rule_id="G04_SITUATION_AND_TIPS",
                    severity="ERROR",
                    file=rel_path,
                    line=block_start_line,
                    message=f"項目に「繋ぐコツ / コツ」がありません: {block_header[:60]}",
                )
            )

    item_priority_re = re.compile(r"^(\s*)(?:-\s+|\d+\.\s+)\*\*【優先度[SAB]】")

    for idx, line in enumerate(lines, start=1):
        if re.match(r"^##\s+.*(主力技|始動別コンボ|画面端コンボ|最大リターン|起き攻め)", line):
            _flush_block()
            block_start_line = None
            in_checked_area = True
            continue
        if re.match(r"^##\s+.*参照ソース", line):
            _flush_block()
            block_start_line = None
            in_checked_area = False
            continue

        if not in_checked_area:
            continue

        if line.startswith("#") or line.startswith("|") or line.strip() == "---":
            _flush_block()
            block_start_line = None
            continue

        m = item_priority_re.match(line)
        if m:
            _flush_block()
            block_start_line = idx
            block_indent = len(m.group(1))
            block_header = line.strip()
            block_lines = [line]
        elif block_start_line is not None:
            bullet_m = re.match(r"^(\s*)(?:-\s+|\d+\.\s+)", line)
            if bullet_m and len(bullet_m.group(1)) <= block_indent:
                _flush_block()
                block_start_line = None
            else:
                block_lines.append(line)

    _flush_block()
    return diags, checked_blocks


def check_freshness_and_sources(
    lines: list[str], rel_path: str, slug: str
) -> list[Diagnostic]:
    diags: list[Diagnostic] = []
    full_text = "\n".join(lines)

    if "https://www.streetfighter.com/6/" not in full_text:
        diags.append(
            Diagnostic(
                rule_id="G05_SOURCE_URLS_AND_FRESHNESS",
                severity="ERROR",
                file=rel_path,
                line=1,
                message="カプコン公式URL（streetfighter.com/6/）の記載がありません。",
            )
        )

    # 企業系攻略Wiki（除外対象）の参照混入チェック
    blocked_wikis = [
        ("GameWith", r"gamewith"),
        ("Game8", r"game8"),
        ("アルテマ", r"altema|アルテマ"),
        ("神ゲー攻略", r"kamigame|神ゲー"),
        ("AppMedia", r"appmedia"),
    ]
    for idx, line in enumerate(lines, start=1):
        for name, pat in blocked_wikis:
            if re.search(pat, line, flags=re.IGNORECASE):
                diags.append(
                    Diagnostic(
                        rule_id="G05_SOURCE_URLS_AND_FRESHNESS",
                        severity="ERROR",
                        file=rel_path,
                        line=idx,
                        message=(
                            f"原則除外対象の大手企業系攻略Wiki（{name}）が記載されています。"
                            "公式・SuperCombo Wiki・個人攻略・上位勢YouTube動画に差し替えてください。"
                        ),
                    )
                )

    cache_path = CACHE_DIR / f"{slug}_official.json"
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
            latest_title = cache["latest_patch"]["title"]
            latest_id = cache["latest_patch"]["version_id"]
            if latest_title not in full_text and latest_id not in full_text:
                diags.append(
                    Diagnostic(
                        rule_id="G05_SOURCE_URLS_AND_FRESHNESS",
                        severity="ERROR",
                        file=rel_path,
                        line=1,
                        message=(
                            f"公式キャッシュの最新パッチ '{latest_title}' ({latest_id}) が"
                            "ガイド内に記載されていません。最新パッチ基準で再検証してください。"
                        ),
                    )
                )
        except Exception as exc:
            diags.append(
                Diagnostic(
                    rule_id="G05_SOURCE_URLS_AND_FRESHNESS",
                    severity="WARN",
                    file=rel_path,
                    line=1,
                    message=f"公式キャッシュの読み込みに失敗しました: {exc}",
                )
            )
    else:
        diags.append(
            Diagnostic(
                rule_id="G05_SOURCE_URLS_AND_FRESHNESS",
                severity="WARN",
                file=rel_path,
                line=1,
                message=(
                    f"公式キャッシュ {cache_path.relative_to(REPO_ROOT)} が未作成です。"
                    f"先に `python app/tools/read/fetch_official_sf6.py {slug}` を実行してください。"
                ),
            )
        )
    return diags


def check_omitted_moves_not_in_routes(lines: list[str], rel_path: str) -> list[Diagnostic]:
    diags: list[Diagnostic] = []
    omitted_moves: list[str] = []
    for line in lines:
        if "❌" in line and line.startswith("|"):
            cols = [c.strip() for c in line.strip("|").split("|")]
            if cols:
                raw_name = re.sub(r"\*\*", "", cols[0])
                base_name = re.split(r"[（(]", raw_name)[0].strip()
                if base_name and "一部" not in base_name:
                    omitted_moves.append(base_name)

    if not omitted_moves:
        return diags

    for idx, line in enumerate(lines, start=1):
        if "ルート" in line and "`" in line:
            code_spans = re.findall(r"`([^`]+)`", line)
            for span in code_spans:
                for move in omitted_moves:
                    if move in span:
                        diags.append(
                            Diagnostic(
                                rule_id="G06_NO_MODERN_OMITTED_MOVES_IN_ROUTES",
                                severity="ERROR",
                                file=rel_path,
                                line=idx,
                                message=(
                                    f"モダン不可技 '{move}' がコンボルート内に混入しています: `{span}`"
                                ),
                            )
                        )
    return diags


VAGUE_ROUTE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("中略記号 '...'", re.compile(r"\.\.\.")),
    ("中略記号 '…'", re.compile(r"…")),
    ("ぼかし表現（空中追撃のみ）", re.compile(r"＞\s*空中追撃(?:（[^＞]*等[^）]*）)?(?:\s|`|$)")),
    ("ぼかし表現（追撃のみ）", re.compile(r"＞\s*追撃(?:（[^）]*）)?(?:\s|`|$)")),
    ("ぼかし表現（再拾いのみ）", re.compile(r"＞\s*再拾い(?:\s|＞|`|$)")),
]

VAGUE_BODY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("概要逃げ（概要のみ/概要だけ）", re.compile(r"概要のみ|概要だけ")),
    ("ぼかし表現（等で伸ばす/などで伸ばす/〜で伸ばす）", re.compile(r"(?:等|など|〜)で伸ばす")),
    ("ぼかし表現（等から追撃/などから追撃）", re.compile(r"(?:等|など)から追撃")),
    ("省略逃げ（詳細は省略/手順は省略/割愛）", re.compile(r"詳細は省略|手順は省略|レシピは割愛|詳細は割愛")),
]

MIN_PRIORITY_B_CARDS = 3
MIN_PRIORITY_B_CHARS = 160


def _collect_priority_blocks(
    lines: list[str],
) -> list[dict[str, Any]]:
    """セクション6〜10の優先度ラベル付きカードブロックを構造化して収集する。"""
    blocks: list[dict[str, Any]] = []
    in_checked_area = False
    current_sec = ""

    block_start: int | None = None
    block_tier = ""
    block_header = ""
    block_indent = 0
    block_sec = ""
    block_lines: list[tuple[int, str]] = []

    item_priority_re = re.compile(r"^(\s*)(?:-\s+|\d+\.\s+)\*\*【優先度([SAB])】")

    def _flush() -> None:
        nonlocal block_start
        if block_start is None:
            return
        blocks.append(
            {
                "start_line": block_start,
                "tier": block_tier,
                "header": block_header,
                "section": block_sec,
                "lines": list(block_lines),
            }
        )
        block_start = None

    for idx, line in enumerate(lines, start=1):
        if re.match(r"^##\s+.*(主力技|始動別コンボ|画面端コンボ|最大リターン|起き攻め)", line):
            _flush()
            in_checked_area = True
            current_sec = line.strip()
            continue
        if re.match(r"^##\s+.*参照ソース", line):
            _flush()
            in_checked_area = False
            continue
        if not in_checked_area:
            continue

        if line.startswith("#") or line.startswith("|") or line.strip() == "---":
            _flush()
            continue

        m = item_priority_re.match(line)
        if m:
            _flush()
            block_start = idx
            block_indent = len(m.group(1))
            block_tier = m.group(2)
            block_header = line.strip()
            block_sec = current_sec
            block_lines = [(idx, line)]
        elif block_start is not None:
            bullet_m = re.match(r"^(\s*)(?:-\s+|\d+\.\s+)", line)
            if bullet_m and len(bullet_m.group(1)) <= block_indent:
                _flush()
            else:
                block_lines.append((idx, line))

    _flush()
    return blocks


def check_vague_omissions(lines: list[str], rel_path: str) -> list[Diagnostic]:
    """G07: コンボルート・カード内の中略（...）やぼかし表現を機械検出する。"""
    diags: list[Diagnostic] = []
    blocks = _collect_priority_blocks(lines)

    for blk in blocks:
        for line_no, line in blk["lines"]:
            # ルート行（本命ルート / 簡易代用 / ルート）の中略・ぼかしチェック
            if re.search(r"(?:本命ルート|簡易代用|ルート)(?:（[^）]+）)?[：:]", line):
                for label, pat in VAGUE_ROUTE_PATTERNS:
                    if pat.search(line):
                        diags.append(
                            Diagnostic(
                                rule_id="G07_NO_VAGUE_OMISSIONS",
                                severity="ERROR",
                                file=rel_path,
                                line=line_no,
                                message=(
                                    f"コンボルートに曖昧な省略（{label}）が含まれています。"
                                    "具体的な始動・全段コマンドを明記してください。"
                                ),
                            )
                        )
            # カード全体での概要逃げ・ぼかし表現チェック
            for label, pat in VAGUE_BODY_PATTERNS:
                if pat.search(line):
                    diags.append(
                        Diagnostic(
                            rule_id="G07_NO_VAGUE_OMISSIONS",
                            severity="ERROR",
                            file=rel_path,
                            line=line_no,
                            message=(
                                f"カード内に手抜き・ぼかし表現（{label}）が含まれています。"
                                "具体的な手順・条件・対策を書き切ってください。"
                            ),
                        )
                    )
    return diags


def check_priority_b_quality(
    lines: list[str], rel_path: str
) -> tuple[list[Diagnostic], int]:
    """G08: 優先度Bカードの最低件数・具体コマンド・成立条件・失敗対策・記述密度を検証する。"""
    diags: list[Diagnostic] = []
    blocks = _collect_priority_blocks(lines)
    b_blocks = [b for b in blocks if b["tier"] == "B"]

    if len(b_blocks) < MIN_PRIORITY_B_CARDS:
        diags.append(
            Diagnostic(
                rule_id="G08_PRIORITY_B_QUALITY",
                severity="ERROR",
                file=rel_path,
                line=1,
                message=(
                    f"優先度Bのコンボ／セットプレイカードが {len(b_blocks)} 件しかありません"
                    f"（最低 {MIN_PRIORITY_B_CARDS} 件以上必要）。"
                    "キャラの代名詞・最大ポテンシャルを補填してください。"
                ),
            )
        )

    for blk in b_blocks:
        start_line = blk["start_line"]
        header = blk["header"][:60]
        body_lines = [text for _, text in blk["lines"][1:]]
        body_text = "\n".join(body_lines)
        body_compact_len = len(re.sub(r"\s+", "", body_text))
        is_setplay = "起き攻め" in blk["section"] and "攻め方" in body_text

        # 1. 具体的なコマンドルート（または攻め方）とバッククォート表記
        has_route_field = bool(
            re.search(r"(?:本命ルート|ルート|攻め方)(?:（[^）]+）)?[：:]", body_text)
        )
        has_code_cmd = bool(re.search(r"`[^`]+`", body_text))
        if not has_route_field or not has_code_cmd:
            diags.append(
                Diagnostic(
                    rule_id="G08_PRIORITY_B_QUALITY",
                    severity="ERROR",
                    file=rel_path,
                    line=start_line,
                    message=(
                        f"優先度Bカードに具体的なコマンドルート（バッククォート表記）が不足しています: {header}"
                    ),
                )
            )

        # 2. 詳しい成立条件
        if "詳しい成立条件" not in body_text:
            diags.append(
                Diagnostic(
                    rule_id="G08_PRIORITY_B_QUALITY",
                    severity="ERROR",
                    file=rel_path,
                    line=start_line,
                    message=f"優先度Bカードに「詳しい成立条件」がありません: {header}",
                )
            )

        # 3. 成功させるコツと失敗対策（コンボカードは必須、起き攻めカードは詳細なコツも許容）
        has_fail_tips = "成功させるコツと失敗対策" in body_text
        has_basic_tips = ("繋ぐコツ" in body_text) or ("コツ：" in body_text) or ("コツ:" in body_text)
        if not is_setplay and not has_fail_tips:
            diags.append(
                Diagnostic(
                    rule_id="G08_PRIORITY_B_QUALITY",
                    severity="ERROR",
                    file=rel_path,
                    line=start_line,
                    message=(
                        f"優先度Bコンボカードに「成功させるコツと失敗対策」がありません: {header}"
                    ),
                )
            )
        elif is_setplay and not (has_fail_tips or has_basic_tips):
            diags.append(
                Diagnostic(
                    rule_id="G08_PRIORITY_B_QUALITY",
                    severity="ERROR",
                    file=rel_path,
                    line=start_line,
                    message=f"優先度Bセットプレイカードに具体的なコツ・対策がありません: {header}",
                )
            )

        # 4. 記述密度（極端に短い簡略化カードを防ぐ）
        if body_compact_len < MIN_PRIORITY_B_CHARS:
            diags.append(
                Diagnostic(
                    rule_id="G08_PRIORITY_B_QUALITY",
                    severity="ERROR",
                    file=rel_path,
                    line=start_line,
                    message=(
                        f"優先度Bカードの記述が短すぎます（{body_compact_len}文字 / 最低{MIN_PRIORITY_B_CHARS}文字）。"
                        f"簡略化せず手順・条件・失敗対策を具体的に書いてください: {header}"
                    ),
                )
            )

    return diags, len(b_blocks)


def validate_file(path: Path) -> dict[str, Any]:
    rel_path = str(path.relative_to(REPO_ROOT)) if path.is_relative_to(REPO_ROOT) else str(path)
    slug = path.stem.lower()
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()

    diagnostics: list[Diagnostic] = []
    diagnostics.extend(check_required_sections(lines, rel_path))
    diagnostics.extend(check_forbidden_abbreviations(lines, rel_path))
    p_diags, priority_counts = check_priority_labels_and_roadmap(lines, rel_path)
    diagnostics.extend(p_diags)
    s_diags, checked_blocks = check_situation_and_tips(lines, rel_path)
    diagnostics.extend(s_diags)
    diagnostics.extend(check_freshness_and_sources(lines, rel_path, slug))
    diagnostics.extend(check_omitted_moves_not_in_routes(lines, rel_path))
    diagnostics.extend(check_vague_omissions(lines, rel_path))
    b_diags, priority_b_card_count = check_priority_b_quality(lines, rel_path)
    diagnostics.extend(b_diags)

    errors = [d for d in diagnostics if d.severity == "ERROR"]
    warnings = [d for d in diagnostics if d.severity == "WARN"]

    return {
        "file": rel_path,
        "character_slug": slug,
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "metrics": {
            "priority_counts": priority_counts,
            "checked_combo_and_setplay_blocks": checked_blocks,
            "priority_b_card_count": priority_b_card_count,
        },
        "diagnostics": [asdict(d) for d in diagnostics],
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description="combos/*.md の品質検証チェッカー（決定論的バリデーター）"
    )
    parser.add_argument("files", nargs="*", help="検証対象のMarkdownファイルパス")
    parser.add_argument("--all", action="store_true", help="combos/*.md をすべて検証する")
    parser.add_argument("--json", action="store_true", help="検証レポートをJSON形式で出力する")
    args = parser.parse_args()

    targets: list[Path] = []
    if args.all:
        targets = sorted(COMBOS_DIR.glob("*.md"))
    elif args.files:
        for f in args.files:
            p = Path(f)
            if not p.is_absolute():
                p = (REPO_ROOT / p).resolve()
            targets.append(p)
    else:
        parser.error("対象ファイルを指定するか、--all を指定してください。")

    if not targets:
        print("[WARN] 検証対象の combos/*.md が見つかりませんでした。")
        return 0

    results = [validate_file(t) for t in targets]
    all_passed = all(r["passed"] for r in results)

    if args.json:
        print(
            json.dumps(
                {"all_passed": all_passed, "results": results},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        for r in results:
            status = "PASS" if r["passed"] else "FAIL"
            m = r["metrics"]
            pc = m["priority_counts"]
            print(f"[{status}] {r['file']}")
            print(
                f"  優先度ラベル: S={pc['S']} / A={pc['A']} / B={pc['B']} "
                f"| 検証ブロック数(いつ狙うか+コツ): {m['checked_combo_and_setplay_blocks']}"
            )
            print(f"  エラー: {r['error_count']}件 / 警告: {r['warning_count']}件")
            for d in r["diagnostics"]:
                print(
                    f"  - [{d['severity']}] {d['rule_id']} ({d['file']}:{d['line']}): {d['message']}"
                )

    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
