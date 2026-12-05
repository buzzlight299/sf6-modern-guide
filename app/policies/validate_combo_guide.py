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
