"""収集ワークフローが main へ push する直前の検証（2026-12-19〜）。

  python scripts/verify_publish.py --base HEAD   # ステージ後・コミット前（ステージ済みの内容を HEAD と比べる）

自動の収集コミットは GITHUB_TOKEN で push するため、push をきっかけにする回帰CIが動かない
（GitHub の仕様）。その代わりに、公開されるデータをここで確かめ、問題があれば終了コード1で止める。
- 変わったファイルが docs/videos/ の年別ファイル・目次、docs/index.html、docs/sitemap.xml だけか
- 動画IDの形（11文字）と重複、公開年とファイル名、目次と実際のファイルの一致
- base にあった動画が消えていない・中身が変わっていない（自動収集は追加だけ）
- 静的索引（BUILD:STATIC の区間）の一覧の行のリンクが、動画ごとにちょうど1本あるか
  （タイトル中の文字や JSON-LD の URL は数えない。正規の動画URL以外のリンクも問題にする）
- 変わったファイルはステージ済みの差分から取り（名前の変更は前後の両方を見る）、
  ステージしていない変更・未追跡のファイルがあれば問題にする（検証した内容とコミットする内容を一致させる）
手動の保存（変更を保存する.bat）は削除や編集を含むので、この検証は使わない（check_staged.py を使う）。
"""
import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

import videos_store
from build_static import END_MARKER, INDEX_HTML, START_MARKER

ROOT = Path(__file__).resolve().parent.parent
ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YEAR_FILE_RE = re.compile(r"^\d{4}\.json$")
ALLOWED_PATH = re.compile(r"^docs/(?:videos/(?:index|\d{4})\.json|index\.html|sitemap\.xml)$")
WATCH_URL_RE = re.compile(r"^https://www\.youtube\.com/watch\?v=([A-Za-z0-9_-]{11})$")
MAX_REPORT = 20


def check(base, files, index_files, static_links, changed, unstaged=()):
    """問題の一覧を返す（空なら公開してよい）。

    base: {videoId: 動画}（push 前の main）、files: {年ファイル名: 動画のリスト}（今の docs/videos/）、
    index_files: 目次の files、static_links: 静的索引の一覧の行のリンク（href）のリスト、
    changed: ステージ済みで変わったファイルのパス、unstaged: ステージしていない変更・未追跡のファイル。
    """
    errors = [f"対象外のファイルが変わっています: {p}" for p in changed if not ALLOWED_PATH.match(p)]
    errors += [f"ステージしていない変更があります（検証とコミットの内容がずれる）: {p}" for p in unstaged]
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
    counts = Counter()
    bad = []
    for href in static_links:
        m = WATCH_URL_RE.match(href)
        if m:
            counts[m.group(1)] += 1
        else:
            bad.append(href)
    if bad:
        errors.append(f"静的索引に動画URLでないリンクがあります（{len(bad)}件。例: {bad[0]!r}）")
    missing = [vid for vid in current if counts[vid] == 0]
    doubled = [vid for vid in current if counts[vid] > 1]
    extra = [vid for vid in counts if vid not in current]
    if missing or doubled or extra:
        errors.append(f"静的索引と動画データが一致しません（索引に無い {len(missing)}件・"
                      f"2回以上ある {len(doubled)}件・データに無い {len(extra)}件）")
    return errors


class ListLinks(HTMLParser):
    """一覧の行（<li> の直下の <a>）のリンク先を集める。<script> の中（JSON-LD）は HTML として読まれない。"""

    def __init__(self):
        super().__init__()
        self.links = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        if tag == "a" and self.stack and self.stack[-1] == "li":
            self.links.append(dict(attrs).get("href") or "")
        if tag not in ("br", "img", "meta", "link", "hr", "input"):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack.pop() != tag:
                pass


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


def static_links(html=None):
    src = INDEX_HTML.read_text(encoding="utf-8") if html is None else html
    start, end = src.find(START_MARKER), src.find(END_MARKER)
    if start < 0 or end < start:
        return []
    parser = ListLinks()
    parser.feed(src[start:end])
    parser.close()
    return parser.links


def changed_paths(ref):
    """ステージ済みの差分のパス（--no-renames で、名前の変更は前後の両方が出る）。"""
    return sorted(set(git("diff", "--cached", "--name-only", "--no-renames", ref).splitlines()))


def unstaged_paths():
    paths = git("diff", "--name-only", "--no-renames").splitlines()
    paths += git("ls-files", "--others", "--exclude-standard").splitlines()
    return sorted(set(paths))


def main():
    parser = argparse.ArgumentParser(description="収集ワークフローの push 前の検証")
    parser.add_argument("--base", required=True, help="比べる基準のコミット（HEAD や origin/main）")
    args = parser.parse_args()
    index_files, files = load_current()
    errors = check(load_base(args.base), files, index_files, static_links(), changed_paths(args.base),
                   unstaged_paths())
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
