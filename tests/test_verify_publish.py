"""Offline checks for the pre-publish verification and the re-apply path of the collect workflows."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import verify_publish


def video(video_id, published="2026-12-01T00:00:00Z", title="t"):
    return {"videoId": video_id, "title": title, "publishedAt": published, "tags": []}


A, B, C = "aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"
OK_PATHS = ["docs/videos/2026.json", "docs/videos/index.json", "docs/index.html", "docs/sitemap.xml"]


def link(vid):
    return f"https://www.youtube.com/watch?v={vid}"


class VerifyPublishTests(unittest.TestCase):
    def run_check(self, files, base=None, index_files=None, links=None, changed=None, unstaged=()):
        base = {A: video(A), B: video(B, "2015-05-01T00:00:00Z")} if base is None else base
        ids = [v["videoId"] for vs in files.values() for v in vs]
        return verify_publish.check(base, files, sorted(files) if index_files is None else index_files,
                                    [link(i) for i in ids] if links is None else links,
                                    OK_PATHS if changed is None else changed, unstaged)

    def good_files(self):
        return {"2015.json": [video(B, "2015-05-01T00:00:00Z")], "2026.json": [video(A), video(C)]}

    def test_additions_only_pass(self):
        self.assertEqual(self.run_check(self.good_files()), [])

    def test_removed_or_modified_existing_video_is_rejected(self):
        files = {"2015.json": [video(B, "2015-05-01T00:00:00Z", title="changed")], "2026.json": [video(C)]}
        errors = self.run_check(files, links=[link(B), link(C)])
        self.assertTrue(any("消えています" in e and A in e for e in errors))
        self.assertTrue(any("中身が変わっています" in e and B in e for e in errors))

    def test_duplicate_bad_id_and_wrong_year_file_are_rejected(self):
        files = self.good_files()
        files["2026.json"] += [video(C), video("short"), video("ddddddddddd", "2019-01-01T00:00:00Z")]
        errors = self.run_check(files)
        self.assertTrue(any("重複" in e for e in errors))
        self.assertTrue(any("形が不正" in e for e in errors))
        self.assertTrue(any("2019" in e and "2026.json" in e for e in errors))

    def test_index_paths_and_unstaged_changes_are_rejected(self):
        errors = self.run_check(self.good_files(), index_files=["2026.json"],
                                changed=OK_PATHS + ["scripts/collect.py", "data/channels.json"],
                                unstaged=["docs/videos/2026.json"])
        self.assertTrue(any("目次" in e for e in errors))
        self.assertTrue(any("scripts/collect.py" in e for e in errors))
        self.assertTrue(any("data/channels.json" in e for e in errors))
        self.assertTrue(any("ステージしていない" in e for e in errors))

    def test_static_links_must_appear_exactly_once_per_video(self):
        files = self.good_files()
        doubled = self.run_check(files, links=[link(A), link(A), link(B), link(C)])
        self.assertTrue(any("2回以上ある 1件" in e for e in doubled))
        missing = self.run_check(files, links=[link(A), link(B)])
        self.assertTrue(any("索引に無い 1件" in e for e in missing))
        extra = self.run_check(files, links=[link(A), link(B), link(C), link("eeeeeeeeeee")])
        self.assertTrue(any("データに無い 1件" in e for e in extra))
        other = self.run_check(files, links=[link(A), link(B), link(C), "https://example.com/watch?v=aaaaaaaaaaa"])
        self.assertTrue(any("動画URLでないリンク" in e for e in other))

    def test_static_link_parser_ignores_titles_and_json_ld(self):
        html = (f"{verify_publish.START_MARKER} x -->\n<h2>h</h2>\n<ul>\n"
                f'<li><a href="{link(A)}" rel="noopener">見本 https://www.youtube.com/watch?v={C} の話</a>'
                f'<span class="si-meta">c</span></li>\n'
                f'<li><a href="{link(B)}" rel="noopener">t</a><span class="si-meta">c</span></li>\n</ul>\n'
                f'<script type="application/ld+json">{{"url": "{link(C)}"}}</script>\n'
                f"{verify_publish.END_MARKER}\n")
        self.assertEqual(verify_publish.static_links(html), [link(A), link(B)])


class ReapplyAdditionsTests(unittest.TestCase):
    """Run the push-retry steps of the collect workflows against a local bare origin (not the YAML itself)."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
                    "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
                    "PYTHONDONTWRITEBYTECODE": "1"}
        self.origin = self.root / "origin.git"
        self.sh(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], self.root)
        seed = self.root / "seed"
        self.sh(["git", "clone", "-q", str(self.origin), str(seed)], self.root)
        self.sh(["git", "checkout", "-q", "-b", "main"], seed)
        (seed / "scripts").mkdir()
        for name in ["build_static.py", "videos_store.py", "verify_publish.py", "reapply_additions.py"]:
            shutil.copy2(ROOT / "scripts" / name, seed / "scripts" / name)
        (seed / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
        (seed / "docs/videos").mkdir(parents=True)
        (seed / "docs/tags.json").write_text('{"tags":[]}', encoding="utf-8")
        (seed / "docs/index.html").write_text("<!-- BUILD:STATIC:START -->\n<!-- BUILD:STATIC:END -->\n", encoding="utf-8")
        self.write(seed, "2026-12-01T00:00:00+09:00", [dict(video(A), note="")])
        self.py(seed, "scripts/build_static.py")
        self.sh(["git", "add", "."], seed)
        self.sh(["git", "commit", "-q", "-m", "fixture"], seed)
        self.sh(["git", "push", "-q", "origin", "main"], seed)
        self.runner = self.root / "runner"
        self.user = self.root / "user"
        for repo in (self.runner, self.user):
            self.sh(["git", "clone", "-q", "-b", "main", str(self.origin), str(repo)], self.root)
        self.additions = self.root / "additions.json"

    def sh(self, args, cwd, check=True):
        return subprocess.run(args, cwd=cwd, env=self.env, capture_output=True, text=True, encoding="utf-8", check=check)

    def py(self, repo, *args, check=True):
        return self.sh([sys.executable, "-B", *args], repo, check=check)

    def write(self, repo, updated, videos):
        doc = {"updated": updated, "videos": videos}
        code = ("import sys, json; sys.path.insert(0, 'scripts'); import videos_store; "
                f"videos_store.save_videos(json.loads({json.dumps(json.dumps(doc))}))")
        self.py(repo, "-c", code)

    def read(self, repo):
        code = "import sys, json; sys.path.insert(0, 'scripts'); import videos_store; print(json.dumps(videos_store.load_videos()))"
        return json.loads(self.py(repo, "-c", code).stdout)

    def publish(self, repo, message):
        self.py(repo, "scripts/build_static.py")
        self.sh(["git", "add", "-A", "docs/videos", "docs/index.html", "docs/sitemap.xml"], repo)
        self.py(repo, "scripts/verify_publish.py", "--base", "HEAD")
        self.sh(["git", "commit", "-q", "-m", message], repo)

    def collect(self, new_videos, updated):
        """Same order as the workflow: collect → save the additions → publish (build, stage, verify, commit)."""
        current = self.read(self.runner)["videos"]
        self.write(self.runner, updated, current + new_videos)
        self.py(self.runner, "scripts/reapply_additions.py", "save", str(self.additions), "--base", "HEAD")
        self.publish(self.runner, "collect")

    def retry(self):
        self.sh(["git", "fetch", "-q", "origin", "main"], self.runner)
        self.sh(["git", "reset", "-q", "--hard", "origin/main"], self.runner)
        self.py(self.runner, "scripts/reapply_additions.py", "apply", str(self.additions))
        if self.sh(["git", "status", "--porcelain", "docs/videos"], self.runner).stdout.strip():
            self.publish(self.runner, "collect (retry)")
            self.sh(["git", "push", "-q", "origin", "main"], self.runner)

    def test_rejected_push_keeps_both_changes_after_reapply(self):
        self.collect([video(B), video(C, "2025-03-01T00:00:00Z")], "2026-12-19T10:00:00+09:00")
        # Meanwhile the user saves a manual edit of the existing video and pushes first.
        self.write(self.user, "2026-12-19T09:00:00+09:00", [dict(video(A), note="手動の編集", tags=["x"])])
        self.publish_manual(self.user)

        self.assertNotEqual(self.sh(["git", "push", "-q", "origin", "main"], self.runner, check=False).returncode, 0)
        self.retry()

        self.sh(["git", "pull", "-q", "--ff-only"], self.user)
        doc = self.read(self.user)
        ids = [v["videoId"] for v in doc["videos"]]
        self.assertEqual(sorted(ids), sorted([A, B, C]))
        self.assertEqual(len(ids), len(set(ids)))
        manual = next(v for v in doc["videos"] if v["videoId"] == A)
        self.assertEqual((manual["note"], manual["tags"]), ("手動の編集", ["x"]))
        self.assertEqual(doc["updated"], "2026-12-19T10:00:00+09:00")
        self.assertEqual(self.py(self.user, "scripts/verify_publish.py", "--base", "HEAD~1").returncode, 0)

    def publish_manual(self, repo):
        """The manual save edits existing videos, so it skips verify_publish (as the save BAT does)."""
        self.py(repo, "scripts/build_static.py")
        self.sh(["git", "add", "-A", "docs/videos", "docs/index.html", "docs/sitemap.xml"], repo)
        self.sh(["git", "commit", "-q", "-m", "manual save"], repo)
        self.sh(["git", "push", "-q", "origin", "main"], repo)

    def test_reapply_skips_additions_already_on_main(self):
        self.collect([video(B)], "2026-12-19T10:00:00+09:00")
        self.write(self.user, "2026-12-19T11:00:00+09:00", [video(A), video(B)])
        self.publish_manual(self.user)
        self.retry()
        self.assertEqual(self.sh(["git", "status", "--porcelain"], self.runner).stdout.strip(), "")
        self.assertEqual(self.sh(["git", "rev-parse", "HEAD"], self.runner).stdout,
                         self.sh(["git", "rev-parse", "origin/main"], self.runner).stdout)

    def test_summary_lists_the_pending_videos_and_how_to_retry(self):
        self.collect([video(B)], "2026-12-19T10:00:00+09:00")
        out = self.py(self.runner, "scripts/reapply_additions.py", "summary", str(self.additions),
                      "--kind", "検索収集", "--after", "2026-12-01", "--before", "2026-12-05").stdout
        self.assertIn(B, out)
        self.assertIn("2026-12-01 〜 2026-12-05", out)
        self.assertIn("search.yml", out)
        missing = self.py(self.runner, "scripts/reapply_additions.py", "summary", str(self.root / "none.json"),
                          "--kind", "自動収集").stdout
        self.assertIn("追加分を控える前に失敗", missing)


if __name__ == "__main__":
    unittest.main()
