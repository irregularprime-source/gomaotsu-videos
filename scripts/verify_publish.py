"""収集ワークフローが main へ push する直前の検証（2026-12-19〜）。

  python scripts/verify_publish.py --base HEAD         # コミット前（作業ツリーを HEAD と比べる）
  python scripts/verify_publish.py --base origin/main  # rebase 後（取り込んだ main と比べる）

自動の収集コミットは GITHUB_TOKEN で push するため、push をきっかけにする回帰CIが動かない
（GitHub の仕様）。その代わりに、公開されるデータをここで確かめ、問題があれば終了コード1で止める。
- 変わったファイルが docs/videos/ の年別ファイル・目次、docs/index.html、docs/sitemap.xml だけか
- 動画IDの形（11文字）と重複、公開年とファイル名、目次と実際のファイルの一致
- base にあった動画が消えていない・中身が変わっていない（自動収集は追加だけ）
- 静的索引（BUILD:STATIC の区間）の動画IDが動画データと一致するか
手動の保存（変更を保存する.bat）は削除や編集を含むので、この検証は使わない（check_staged.py を使う）。
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import videos_store
from build_static import END_MARKER, INDEX_HTML, START_MARKER

ROOT = Path(__file__).resolve().parent.parent
ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YEAR_FILE_RE = re.compile(r"^\d{4}\.json$")
ALLOWED_PATH = re.compile(r"^docs/(?:videos/(?:index|\d{4})\.json|index\.html|sitemap\.xml)$")
WATCH_RE = re.compile(r"youtube\.com/watch\?v=([A-Za-z0-9_-]{11})")
MAX_REPORT = 20


def check(base, files, index_files, static_ids, changed):
    """問題の一覧を返す（空なら公開してよい）。

    base: {videoId: 動画}（push 前の main）、files: {年ファイル名: 動画のリスト}（今の docs/videos/）、
    index_files: 目次の files、static_ids: 静的索引の動画IDの集合、changed: 変わったファイルのパス。
    """
    errors = [f"対象外のファイルが変わっています: {p}" for p in changed if not ALLOWED_PATH.match(p)]
    if sorted(index_files) != sorted(files):
        errors.append(f"目次の files {sorted(index_files)} と年別ファイル {sorted(files)} が一致しません")
    current = {}
    for name, videos in files.items():
        for v in videos:
            vid = v.get("videoId", "")
            if not isinstance(vid, str) or not ID_RE.match(vid):
                errors.append(f"動画IDの形が不正です: {vid!r}（{name}）")
            if vid in current:
                errors.append(f"動画IDが重複しています: {vid}")
            current[vid] = v
            try:
                year = videos_store.year_of(v)
            except ValueError as e:
                errors.append(str(e))
                continue
            if f"{year}.json" != name:
                errors.append(f"公開年 {year} の動画 {vid} が {name} に入っています")
    for vid, old in base.items():
        if vid not in current:
            errors.append(f"既存の動画が消えています: {vid}")
        elif current[vid] != old:
            errors.append(f"既存の動画の中身が変わっています: {vid}")
    missing = set(current) - static_ids
    extra = static_ids - set(current)
    if missing or extra:
        errors.append(f"静的索引と動画データが一致しません（索引に無い {len(missing)}件・データに無い {len(extra)}件）")
    return errors


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout


def load_base(ref):
    index = json.loads(git("show", f"{ref}:docs/videos/{videos_store.INDEX_NAME}"))
    base = {}
    for name in index.get("files", []):
        for v in json.loads(git("show", f"{ref}:docs/videos/{name}"))["videos"]:
            base[v["videoId"]] = v
    return base


def load_current():
    directory = videos_store.VIDEOS_DIR
    index = json.loads((directory / videos_store.INDEX_NAME).read_text(encoding="utf-8"))
    files = {p.name: json.loads(p.read_text(encoding="utf-8"))["videos"]
             for p in directory.glob("*.json") if YEAR_FILE_RE.match(p.name)}
    return index.get("files", []), files


def static_ids():
    src = INDEX_HTML.read_text(encoding="utf-8")
    start, end = src.find(START_MARKER), src.find(END_MARKER)
    if start < 0 or end < start:
        return set()
    return set(WATCH_RE.findall(src[start:end]))


def changed_paths(ref):
    paths = git("diff", "--name-only", ref).splitlines()
    paths += git("ls-files", "--others", "--exclude-standard").splitlines()
    return sorted(set(paths))


def main():
    parser = argparse.ArgumentParser(description="収集ワークフローの push 前の検証")
    parser.add_argument("--base", required=True, help="比べる基準のコミット（HEAD や origin/main）")
    args = parser.parse_args()
    index_files, files = load_current()
    errors = check(load_base(args.base), files, index_files, static_ids(), changed_paths(args.base))
    if errors:
        print(f"[error] 公開前の検証で {len(errors)}件の問題が見つかったため、push を中止します。", file=sys.stderr)
        for e in errors[:MAX_REPORT]:
            print(f"  - {e}", file=sys.stderr)
        if len(errors) > MAX_REPORT:
            print(f"  …ほか {len(errors) - MAX_REPORT}件", file=sys.stderr)
        return 1
    print(f"公開前の検証: 問題なし（動画 {sum(len(v) for v in files.values())}件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
