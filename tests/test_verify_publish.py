"""Offline checks for the pre-publish verification (scripts/verify_publish.py)."""
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import verify_publish


def video(video_id, published="2026-12-01T00:00:00Z", title="t"):
    return {"videoId": video_id, "title": title, "publishedAt": published, "tags": []}


A, B, C = "aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"
OK_PATHS = ["docs/videos/2026.json", "docs/videos/index.json", "docs/index.html", "docs/sitemap.xml"]


class VerifyPublishTests(unittest.TestCase):
    def run_check(self, files, base=None, index_files=None, static=None, changed=None):
        base = {A: video(A), B: video(B, "2015-05-01T00:00:00Z")} if base is None else base
        ids = {v["videoId"] for vs in files.values() for v in vs}
        return verify_publish.check(base, files, sorted(files) if index_files is None else index_files,
                                    ids if static is None else static, OK_PATHS if changed is None else changed)

    def good_files(self):
        return {"2015.json": [video(B, "2015-05-01T00:00:00Z")], "2026.json": [video(A), video(C)]}

    def test_additions_only_pass(self):
        self.assertEqual(self.run_check(self.good_files()), [])

    def test_removed_or_modified_existing_video_is_rejected(self):
        files = {"2015.json": [video(B, "2015-05-01T00:00:00Z", title="changed")], "2026.json": [video(C)]}
        errors = self.run_check(files)
        self.assertTrue(any("消えています" in e and A in e for e in errors))
        self.assertTrue(any("中身が変わっています" in e and B in e for e in errors))

    def test_duplicate_bad_id_and_wrong_year_file_are_rejected(self):
        files = self.good_files()
        files["2026.json"] += [video(C), video("short"), video("ddddddddddd", "2019-01-01T00:00:00Z")]
        errors = self.run_check(files)
        self.assertTrue(any("重複" in e for e in errors))
        self.assertTrue(any("形が不正" in e for e in errors))
        self.assertTrue(any("2019" in e and "2026.json" in e for e in errors))

    def test_index_static_and_paths_mismatch_are_rejected(self):
        errors = self.run_check(self.good_files(), index_files=["2026.json"], static={A, B},
                                changed=OK_PATHS + ["scripts/collect.py", "data/channels.json"])
        self.assertTrue(any("目次" in e for e in errors))
        self.assertTrue(any("静的索引" in e for e in errors))
        self.assertTrue(any("scripts/collect.py" in e for e in errors))
        self.assertTrue(any("data/channels.json" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
