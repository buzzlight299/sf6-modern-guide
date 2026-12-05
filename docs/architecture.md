# アーキテクチャ設計書：スト6 最新アプデ対応キャラコンボ調査エージェント

本設計書は [GEMINI.md](../GEMINI.md) の原則に基づき、**クラシック向け攻略情報も含めて網羅調査し、モダン操作へ正確に翻訳・検証・ポータル公開する** ための実戦向けエージェント構成を定義します。

---

## 1. ユースケース定義とアーキテクチャ選択

### 目的
指定されたキャラクターについて、**現在のスト6最新バランス調整パッチに対応した実戦向け攻略・コンボ・セットプレイ完全ガイド** をクラシック＆モダン双方から調査・モダン翻訳・検証し、`combos/[キャラ名].md` およびサブモニター閲覧用ポータル `index.html` として出力する。

### 構成選択
- **単一エージェント＋必須シーケンス（軽量ワークフロー：6ノード）** を採用。
- 決定論的に保証すべき処理（公式パッチ＆フレーム取得、品質検証ゲート `G01`〜`G06`、ポータル `index.html` 生成）はすべて標準ライブラリのみの Python スクリプトとして実装する。

---

## 2. 役割分担（コード vs Gemini Neon 4）

| 処理 | 担当 | 理由 |
| :--- | :--- | :--- |
| `profile.md` 読み込み・キャラ名正規化 | **決定論的コード** | パス生成・許可リスト検証を厳密に行う |
| 公式 Buckler `battle_change` JSON・公式フレーム表取得＆キャッシュ | **Readツール（`fetch_official_sf6.py`）** | 最新パッチ日・変更点・フレーム数値を一次ソースから無改変で取得 |
| クラシック＆モダン攻略ソースの横断解釈、キャラ特徴・練度別立ち回り作成、モダン翻訳、高難易度コンボ詳細解説 | **Gemini Neon 4** | 非構造の攻略知識・コンボ分岐・セットプレイの統合判断 |
| 出力検証（必須セクション、略語排除、優先度S/A/B、いつ狙うか+コツ、鮮度一致、モダン不可技混入） | **決定論的バリデーター（`validate_combo_guide.py`）** | 網羅漏れ・表記ブレ・未翻訳混入を機械的にブロック |
| 全キャラ閲覧ポータル `index.html` 生成 | **決定論的レンダラー（`build_portal.py`）** | `combos/*.md` から常に一貫したダークモードUI・優先度フィルタ付きHTMLを出力 |

---

## 3. ワークフロー設計（6ノード＋検証ゲート＋ポータル自動更新）

```text
User Input (character_name)
 │
 ▼
[Node 0: load_profile_and_validate]         # Code: profile.md 読込 + キャラ名正規化
 │
 ▼
[Node 1: fetch_official_facts]              # Script: fetch_official_sf6.py <slug>
 │  ├─ 公式 Buckler 最新パッチ日付・バージョン特定
 │  ├─ 対象キャラの直近バランス調整履歴取得
 │  └─ 公式フレーム表取得 & data/cache/<slug>_official.json へ保存
 ▼
[Node 2: research_combos_and_okizeme]       # Fan-out Read Tools (厳格ソース基準):
 │  ├─ 除外対象: 大手企業系攻略Wiki（GameWith/Game8/アルテマ/神ゲー攻略/AppMedia 等）
 │  ├─ 優先ソース: SuperCombo Wiki / 2025〜2026年 note・個人攻略・上位勢記事
 │  ├─ 動画根拠: 2025〜2026年 YouTube 解説動画を fetch_youtube_text.py で概要欄・字幕取得
 │  ├─ 字幕誤変換対策: 動画レシピは必ず公式フレーム表・モダン技制約と照合
 │  └─ キャラ固有システム・状態分岐・締め別有利フレーム・セットプレイを収集
 ▼
[Node 3: translate_to_modern_and_structure] # Gemini Neon 4:
 │  ├─ クラシックレシピを「モダン技制約マップ」と照合して再現可否を判定
 │  ├─ 妥協しすぎ防止: キャラの核となる固有システム・実戦標準ルートを優先度S〜Aへ組み込み、高難度主力は「本命ルート」＋「簡易代用」をセット併記
 │  ├─ 優先度Bの簡略化・概要逃げ禁止＆最大ポテンシャル完全記述: キャラの代名詞となる最大コンボ・象徴的セットプレイ（例：エドのドリーム／真ドリーム等）を「...」や概要だけで済ませず、モダン再現可能な全段コマンド・成立条件（位置/ゲージ/ディレイ/キャラ限）・失敗パターン別対策まで最新動画/一次情報から完全収録
 │  ├─ profile.md 全カテゴリ（キャラ特徴/ロードマップ/練度別立ち回り/主力技/始動別/中央・端/パニカン最大/状態分岐/起き攻め）を構造化
 │  ├─ 1文短く結論ファースト、統一フォーマット（ルート/いつ狙うか/繋ぐコツ）、高難易度・特殊コンボの詳細解説を記載
 │  └─ 未裏付け箇所に「要検証」と理由を付与 → combos/<slug>.md へ保存
 ▼
[Node 4: deterministic_guard_and_review]    # Script: validate_combo_guide.py combos/<slug>.md
 │  ├─ G01: 必須セクション網羅チェック
 │  ├─ G02: 未補足の略語・テンキー表記ゼロチェック
 │  ├─ G03: 優先度S/A/Bラベル＆冒頭ロードマップ整合チェック
 │  ├─ G04: 全項目の「いつ狙うか」＋「繋ぐコツ/コツ」必須チェック
 │  ├─ G05: 公式URL＆キャッシュ最新パッチ鮮度一致チェック
 │  ├─ G06: モダン不可技のルート行未翻訳混入チェック
 │  ├─ G07: コンボルート・カード内の中略（...）・ぼかし表現禁止チェック
 │  ├─ G08: 優先度Bの最低件数（3件以上）・具体ルート・成立条件・失敗対策・記述密度チェック
 │  └─ 不合格時: 有界ループ（max_iterations=2）で修正 or 人間へ明示報告
 ▼ (PASS直後に必ず自動実行)
[Node 5: build_portal_html]                 # Script: build_portal.py
 │  └─ combos/*.md 全キャラ分を読み込み、プロジェクト直下 index.html を最新化
 ▼ (更新完了後に自動実行)
[Node 6: auto_publish_github_pages]         # Git: data/cache 除外確認 → commit & push origin main
 │  └─ ガイド・ポータル・ツール等の変更を自動で GitHub / GitHub Pages へ公開反映
 ▼
完了報告（combos/<slug>.md, index.html, コミットハッシュ & Pages URL）
```

---

## 4. ツール設計（Read / Write 分離と狭い責務）

| ツール名 / 実装ファイル | 種別 | 責務 | 制約 / ガード |
| :--- | :--- | :--- | :--- |
| `read_profile()` (`profile.md`) | Read | プレイヤー前提・選定・表記・詳細解説ルールを読み込む | 読み取り専用、固定パス |
| `app/tools/read/fetch_official_sf6.py` | Read (+Cache) | 公式 Buckler `battle_change` JSON と公式フレーム表を取得し `data/cache/<slug>_official.json` へキャッシュ | タイムアウト15秒、キャラ名許可正規化、24hキャッシュ（`--refresh`で強制更新） |
| `app/tools/read/fetch_youtube_text.py` | Read (+Cache) | YouTube URL / 動画ID からタイトル・投稿日・概要欄・字幕（日本語/英語）を取得して構造化返却 | タイムアウト15秒、`data/cache/youtube/` へキャッシュ、字幕誤変換は必ず公式フレーム照合 |
| `app/policies/validate_combo_guide.py` | Pure Code（決定論的ゲート） | `combos/*.md` に対し `G01`〜`G06`（企業Wiki除外チェック含む）を検証 | 副作用なし、ルールID・行番号・終了コード（0/1）・`--json` 出力対応 |
| `app/tools/build_portal.py` | Write（HTMLレンダラー） | `combos/*.md` 全キャラ分と `data/cache/` を読み込み、プロジェクト直下 `index.html` を自動生成 | 出力先はルート `index.html` 固定、外部CDN依存なし・標準ライブラリのみ |

### 必須実行コマンド（調査・更新時の標準運用）

キャラの追加・更新時は、以下スクリプトを必ず順に自動実行する。

```powershell
# 1. Node 1: 公式最新パッチ・キャラ変更点・フレーム表を取得＆キャッシュ
python app/tools/read/fetch_official_sf6.py <character_slug>

# 2. Node 2（動画参照時・ユーザーURL指定時）: YouTube解説動画のタイトル・投稿日・概要欄・字幕を取得
python app/tools/read/fetch_youtube_text.py "<youtube_url_or_id>"

# 3. Node 4: 生成・更新した combos/<character_slug>.md の品質ゲート検証（PASS必須）
python app/policies/validate_combo_guide.py combos/<character_slug>.md

# 4. Node 5: 品質チェッカー PASS 直後にポータル index.html を自動最新化
python app/tools/build_portal.py

# （任意）全キャラ一括検証 / JSONレポート出力
python app/policies/validate_combo_guide.py --all
python app/policies/validate_combo_guide.py combos/<character_slug>.md --json
```

### YouTube 動画取り込み時の「要点喚起」出力契約

ユーザーから YouTube URL を受け取って既存ガイドへ取り込むワークフロー（`fetch_youtube_text.py` → 照合・反映 → `validate_combo_guide.py` → `build_portal.py`）では、最終応答に必ず以下4点の箇条書きサマリーを含める。

1. **この動画の一番の要点（3行以内）**: 動画全体で最も重要な主張・コンセプト
2. **既存ガイドとの差分・新しい発見**: 既存 `combos/[キャラ名].md` に無かった新ルート・新知識、または既存より優れている点
3. **モダン操作・スティックでの注意点**: クラシック前提箇所のモダン翻訳結果や、アナログスティック入力・運用上の注意点
4. **今すぐトレモで試すべき最優先1〜2点**: 動画から真っ先に実戦投入すべき動き

---

## 5. 段階的実装ロードマップ

- **Phase 1（完了）**: `profile.md` / `docs/architecture.md` 確定＋「モダン A.K.I.」実戦完全版（`combos/aki.md`）で品質・網羅性・翻訳精度を検証
- **Phase 2（完了）**: 公式取得ツール（`fetch_official_sf6.py`）、決定論的品質検証チェッカー（`validate_combo_guide.py`）、およびサブモニター閲覧用ポータル生成スクリプト（`build_portal.py` → `index.html`）を標準ライブラリのみの Python で実装・自動化
- **Phase 3（次フェーズ）**: 複数キャラ展開および評価スイート（`evals/`）を整備し、新パッチ配信時に全キャラのコンボガイドを自動再検証・差分抽出できるように拡張
