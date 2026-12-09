# 安全ナビ 地域ごとの PBF に分けて全国を作る Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 絞った PBF を 1 次区画ごとの PBF に 1 回で分け、地域の工程が自分の分だけ読むようにして、全国のデータを作る。

**Architecture:** `tools/build/pbf.py` に分ける工程を足し、`build_data` の地域の子プロセスへ地域の PBF を渡す。出力の形は変えない。

**Tech Stack:** Python 3.9 ＋ pyosmium 4.3.2（osmium-tool は使わない）。

**Spec:** `docs/superpowers/specs/2026-12-08-anzennavi-national-design.md`（§12 が今回の決定）

## Global Constraints

- 作業の場所は `/Volumes/4TB/SafeRoute/`（`SAFEROUTE_WORK`）。地域の PBF は `<作業の場所>/split/<元の PBF の名前>/<地域>.osm.pbf`（元の絞った PBF より新しく、分け方の版が同じなら使い回す）。
- 地域の PBF から読んだ道路網は、全体の絞った PBF から読んだものと同じ（節点・辺・右左折禁止。統計 `restrictions_dropped` だけは違ってよい）。
- 広げ幅は `--margin`（既定 0.05、自主基準）。分けるときの範囲は、地域の工程が読む範囲と同じ式（`_expand(region_bbox(code), margin)`）。margin を変えたら分け直す。
- メモリ: 全国の絞った PBF の節点の座標を C++ 側の表に持つのはよい。Python の dict／set に全国の節点を入れない。
- 車の上限・結び付かない事故の上限 0.10 は変えない。npm の依存なし。

## Review Focus

1. 地域の境の way（広げた範囲を出入りする way）とその外側の節点が地域の PBF に入っている。
2. 右左折禁止で、使う way の一部だけが範囲に入るもの — 全体から読むときと同じく落ちる。
3. 分けている途中で止まった — 書きかけの地域の PBF を使わない（`.part` から差し替え）。

---

### Task 1: 地域ごとの PBF に分ける

**Files:** `tools/build/pbf.py`, `tools/build/build_data.py`, `tools/fetch_osm.sh`（`japan` は `asia/japan-latest.osm.pbf` から取る）, `CLAUDE.md`, `README.md`, tests

- [ ] テスト（先に失敗を確かめる）: 合成の小さな PBF（2〜3 地域、境をまたぐ way、範囲の外の節点、範囲の一部だけの右左折禁止）で、`read_pbf(地域の PBF, 範囲)` と `read_pbf(全体, 範囲)` の elements が同じ。書きかけ（`.part`）が残っても使わない。分け方の版や margin が違えば分け直す。
- [ ] 実装: `split_regions(src, codes, margin, out_dir)`。節点の座標は osmium の index、地域ごとの集合は `osmium.IdTracker`。書き出しは地域の数だけ writer を開くか、何回かに分けるかは作る人が決める（メモリと時間を記録）。
- [ ] `--all-in-pbf` / `--regions` で、地域の子プロセスに地域の PBF を渡す。固定費の内訳（PBF を読む・本票 CSV を読む）を測り、本票 CSV が 1 地域 10 秒を超えるなら、それも 1 回だけ読んで地域ごとに分ける。
- [ ] 関東で確かめる: 関東の絞った PBF を分け、5239・5339 ほか数地域の stage を作り直して、前の stage（全体から読んだもの）と区画ファイル・辺の一覧が同じか比べる。分ける時間・メモリ、地域ごとの時間を記録。
- [ ] `npm test` と Python のテストが通る。Commit。

### Task 2: 全国を作って測る

- [ ] `<作業の場所>/raw/osm/japan-latest.osm.pbf`（MD5 照合済み）を絞り、分け、全地域の stage、finish（既定の `--unattached-limit 0.10`）を `<作業の場所>/data-japan/` へ。各工程の時間・最大メモリ、区画数・合計（圧縮後）・最大、ファイル数（20,000 まで）、成分の数（255 まで）、境の突き合わせ、結び付かない事故の割合を記録。止まったら原因を記録して報告（上限や基準を勝手に緩めない）。
- [ ] `places.json` を全国の PBF から作れるか試す（時間・メモリ・大きさ。25 MiB 未満）。
- [ ] 経路: 関東の経路（藤沢→湘南台など）に加え、大阪・名古屋・札幌・福岡の市内と、県境をまたぐ経路の状態・読む量・時間。
- [ ] `docs/試し_全国.md` に記録。Commit。
