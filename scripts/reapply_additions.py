"""収集ワークフローで push が先を越されたときに、今回の追加分を最新の main に足し直す（2026-12-19〜）。

  python scripts/reapply_additions.py save FILE --base HEAD   # コミット前: base に無い動画を FILE に書き出す
  python scripts/reapply_additions.py apply FILE              # 最新の main に揃えた後: まだ無い動画だけ足す
  python scripts/reapply_additions.py summary FILE --kind 検索収集 [--after … --before …]  # 失敗時の要約（Markdown）

Why: 収集のたびに目次（index.json）の更新日時と静的索引（index.html）が書き換わるため、
push の直前に手動の保存などが入ると pull --rebase はほぼ確実に競合する。競合で中断すると、
次回の収集範囲（検索は直近18時間、登録チャンネルは最新50件、手動の期間指定は戻らない）から外れた
追加分が失われる（Codex の改修後レビュー 1.1）。rebase をやめ、追加した動画だけを足し直す。
既存の動画は上書きしないので、手動の編集は消えない。
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import videos_store
from verify_publish import load_base


def save(path, base_ref):
    base = load_base(base_ref)
    doc = videos_store.load_videos()
    additions = [v for v in doc["videos"] if v["videoId"] not in base]
    Path(path).write_text(videos_store.dumps({"updated": doc.get("updated", ""), "videos": additions}),
                          encoding="utf-8")
    print(f"今回の追加分 {len(additions)}件を控えました。")


def later(a, b):
    """ISO 8601 の日時のうち新しいほう（片方が空ならもう片方）。"""
    if not a or not b:
        return a or b
    return a if datetime.fromisoformat(a) >= datetime.fromisoformat(b) else b


def apply(path):
    saved = json.loads(Path(path).read_text(encoding="utf-8"))
    doc = videos_store.load_videos()
    existing = {v["videoId"] for v in doc["videos"]}
    missing = [v for v in saved["videos"] if v["videoId"] not in existing]
    if not missing:
        print("今回の追加分はすべて main に入っていました。")
        return 0
    doc["videos"].extend(missing)
    doc["updated"] = later(doc.get("updated", ""), saved.get("updated", ""))
    videos_store.save_videos(doc)
    print(f"今回の追加分のうち {len(missing)}件を最新の main に足し直しました。")
    return 0


MAX_IDS = 50


def summary(path, kind, after="", before=""):
    """失敗したジョブの要約（$GITHUB_STEP_SUMMARY 向けの Markdown）を返す。"""
    lines = [f"## {kind}が失敗しました", ""]
    period = f"{after or '（なし）'} 〜 {before or '（なし）'}" if (after or before) else "なし（定時と同じ直近の範囲）"
    lines.append(f"- 期間の指定: {period}")
    file = Path(path)
    if not file.exists():
        lines += ["- 追加分を控える前に失敗しました（収集の段階の通信・認証エラーなど）。ログの `[error]` の行を見てください。",
                  "- 動画データは push していないので、原因を直してから同じ条件で手動実行し直せば取り直せます。"]
        return "\n".join(lines) + "\n"
    videos = json.loads(file.read_text(encoding="utf-8"))["videos"]
    lines.append(f"- 追加しようとした動画: {len(videos)}件（公開されていません）")
    for v in videos[:MAX_IDS]:
        lines.append(f"  - `{v['videoId']}` {v.get('publishedAt', '')[:10]} {v.get('channel', '')}")
    if len(videos) > MAX_IDS:
        lines.append(f"  - …ほか {len(videos) - MAX_IDS}件")
    lines += ["", "### 取り直し方",
              "- 公開前の検証で止まったときは、ログの問題を直してから取り直してください。"
              "push の競合が5回続いたときは、手動の保存などが終わってから取り直してください。",
              "- 取り直す前に、上の動画のうち手動で意図して削除したものが無いか確かめてください（再び入ります）。"]
    if kind == "検索収集":
        lines.append("- search.yml を手動実行します。期間の指定があればその値で、無ければ上の動画の公開日を含む after / before を指定します"
                     "（before はその日を含まないので、最後の公開日の翌日にします）。")
    else:
        lines.append("- collect.yml を手動実行します。各チャンネルの最新50件から外れた動画は、"
                     "`python scripts/collect.py --backfill --channel <チャンネルID>` を dry-run で確かめてから取り込みます。")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="収集の追加分を控える・足し直す")
    sub = parser.add_subparsers(dest="command", required=True)
    p_save = sub.add_parser("save")
    p_save.add_argument("file")
    p_save.add_argument("--base", required=True)
    p_apply = sub.add_parser("apply")
    p_apply.add_argument("file")
    p_summary = sub.add_parser("summary")
    p_summary.add_argument("file")
    p_summary.add_argument("--kind", required=True)
    p_summary.add_argument("--after", default="")
    p_summary.add_argument("--before", default="")
    args = parser.parse_args()
    if args.command == "summary":
        sys.stdout.write(summary(args.file, args.kind, args.after, args.before))
        return 0
    if args.command == "save":
        save(args.file, args.base)
        return 0
    return apply(args.file)


if __name__ == "__main__":
    sys.exit(main())
