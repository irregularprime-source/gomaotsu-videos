# このリポジトリで作業するときの決まり

公開リポジトリ。`docs/` がそのまま GitHub Pages で公開される。

始めるときは `PROJECT_STATE.md` を読む。特に「5. ファイル境界と作業時の注意」を守る。操作手順は `README.md`、過去の判断は `CHANGELOG.md` にある。

- ファイルの変更とコミットは承認を得てから行う。main へのプッシュはユーザーが行う。
- 自動収集が1日に何度もコミットするので、作業前とプッシュ前に最新を取り込む。
- `docs/index.html` の BUILD:STATIC マーカーの間と `docs/sitemap.xml` は自動生成なので、手で編集しない。
- `_local/` と `docs/googlec5a426f06dcfde4b.html` には触らない。
- 手元のパス、PC名、メールアドレスを新しく書かない。
- 終わったら `CHANGELOG.md` に記録し、状態が変わったときは `PROJECT_STATE.md` も直す。
