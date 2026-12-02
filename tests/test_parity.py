import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import parity
from scripts.parity import EVIL, ZUG, Side


class ParityTests(unittest.TestCase):
    """Two histories in one repository: branch `evil` and branch `zug`, as main() fetches them."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp.name)
        for args in (("init", "-q"), ("config", "core.autocrlf", "false"),
                     ("config", "user.name", "Test"), ("config", "user.email", "t@example.com"),
                     ("checkout", "-q", "--orphan", "evil")):
            parity.git(*args)
        base = {EVIL: self.save("chore: base", {
            "EVILRises/EVILRises.toc":
                "## Title: EVIL Rises\n## Author: EVIL\n## Version: 1.0.0\n",
            "EVILRises/A.lua":
                'local guild = "EVIL"\n\n\n\nprint("EVIL Rises")\n\n\n\n-- /evil\n'})}
        parity.git("checkout", "-q", "--orphan", "zug")
        parity.git("rm", "-rqf", ".")
        base[ZUG] = self.save("chore: base", {
            "ZugAndTheZugs/ZugAndTheZugs.toc":
                "## Title: Zug and The Zugs\n## Author: Zug and The Zugs\n## Version: 2.0.0\n",
            "ZugAndTheZugs/A.lua":
                'local guild = "Zug and The Zugs"\n\n\n\nprint("Zug and The Zugs")\n\n\n\n-- /zug\n'})
        mock = patch.object(parity, "BASELINE", base)
        mock.start()
        self.addCleanup(mock.stop)
        self.evil, self.zug = Side(EVIL), Side(ZUG)

    def save(self, message, files):
        for name, text in files.items():
            path = Path(name)
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(text.encode())
        parity.git("add", "-A")
        parity.git("commit", "-q", "-m", message)
        return parity.git("rev-parse", "HEAD")

    def on(self, branch):
        parity.git("checkout", "-q", branch)

    def to_zug(self):
        self.on("zug")
        return parity.sync("evil", self.evil, self.zug)

    def to_evil(self):
        self.on("evil")
        return parity.sync("zug", self.zug, self.evil)

    def drift(self):
        return parity.drift("evil", self.evil, "zug", self.zug)

    def test_baseline_matches_despite_versions(self):
        self.assertEqual(self.drift(), [])

    def test_change_is_translated_once_and_does_not_bounce(self):
        self.on("evil")
        self.save("feat: greet EVIL Rises (#7)",
                  {"EVILRises/B.lua": "print('EVIL Rises', EVRSync2)\n"})
        applied, conflict, held = self.to_zug()
        self.assertEqual([a[1] for a in applied], ["feat: greet Zug and The Zugs"])
        self.assertEqual(Path("ZugAndTheZugs/B.lua").read_text(),
                         "print('Zug and The Zugs', ZUGSync2)\n")
        self.assertEqual((conflict, held, self.drift()), (None, [], []))
        self.assertEqual(self.to_zug()[0], [])
        self.assertEqual(self.to_evil()[0], [])

    def test_reverse_keeps_unchanged_evil_spelling(self):
        self.on("zug")
        name = "ZugAndTheZugs/A.lua"
        self.save("fix: more", {name: Path(name).read_text() + 'print("Zug and The Zugs: /zug")\n'})
        applied, conflict, _ = self.to_evil()
        self.assertEqual((len(applied), conflict), (1, None))
        self.assertEqual(Path("EVILRises/A.lua").read_text(),
                         'local guild = "EVIL"\n\n\n\nprint("EVIL Rises")\n\n\n\n-- /evil\n'
                         'print("EVIL Rises: /evil")\n')
        self.assertEqual(self.drift(), [])

    def test_versions_stay_independent(self):
        self.on("evil")
        toc = Path("EVILRises/EVILRises.toc")
        self.save("chore(release): sync TOC to v1.1.0",
                  {str(toc): toc.read_text().replace("1.0.0", "1.1.0")})
        self.save("feat: file", {str(toc): toc.read_text() + "B.lua\n"})
        applied, conflict, _ = self.to_zug()
        self.assertEqual((len(applied), conflict), (1, None))
        text = Path("ZugAndTheZugs/ZugAndTheZugs.toc").read_text()
        self.assertIn("2.0.0", text)
        self.assertIn("B.lua", text)

    def test_conflict_stops_without_writing(self):
        self.on("evil")
        self.save("feat: one", {"EVILRises/B.lua": "1\n"})
        old = Path("EVILRises/A.lua").read_text()
        bad = self.save("fix: two", {"EVILRises/A.lua": old.replace("print", "warn")})
        self.save("fix: three", {"EVILRises/C.lua": "3\n"})
        self.on("zug")
        name = "ZugAndTheZugs/A.lua"
        self.save("fix: other", {name: Path(name).read_text().replace("print", "error")})
        applied, conflict, _ = self.to_zug()
        self.assertEqual([a[1] for a in applied], ["feat: one"])
        self.assertEqual((conflict[0], conflict[2]), (bad, [name]))
        self.assertEqual(parity.git("status", "--porcelain"), "")
        # A hand port carrying the trailer unblocks the rest.
        self.save(f"fix: port\n\nParity-Source: {EVIL}@{bad}", {"ZugAndTheZugs/P.lua": "p\n"})
        applied, conflict, _ = self.to_zug()
        self.assertEqual(([a[1] for a in applied], conflict), (["fix: three"], None))

    def test_deletes_skips_and_workflows(self):
        self.on("evil")
        self.save("fix: remove", {"EVILRises/A.lua": None})
        unwanted = self.save("feat: unwanted", {"EVILRises/U.lua": "u\n"})
        self.save("ci: change", {".github/workflows/ci.yml": "x\n"})
        self.on("zug")
        self.save("chore: skip", {parity.SKIP_FILE: unwanted + "\n"})
        applied, conflict, held = self.to_zug()
        self.assertEqual(([a[1] for a in applied], conflict), (["fix: remove"], None))
        self.assertFalse(Path("ZugAndTheZugs/A.lua").exists())
        self.assertFalse(Path("ZugAndTheZugs/U.lua").exists())
        self.assertEqual(held[0][2], [".github/workflows/ci.yml"])

    def test_merge_and_squash_shapes_are_recognized(self):
        for squash in (True, False):
            with self.subTest(squash=squash):
                self.on("evil")
                self.save("feat: shape", {f"EVILRises/S{squash}.lua": "s\n"})
                self.on("zug")
                parity.git("checkout", "-q", "-B", "pr")
                self.assertEqual(len(parity.sync("evil", self.evil, self.zug)[0]), 1)
                body = parity.git("log", "-1", "--format=%B")
                self.on("zug")
                if squash:
                    parity.git("merge", "-q", "--squash", "pr")
                    parity.git("commit", "-q", "-m", "feat: sync\n\n* " + body)
                else:
                    parity.git("merge", "-q", "--no-ff", "-m",
                               "Merge pull request #1 from a/b\n\nfeat: shape", "pr")
                self.assertEqual(self.to_zug()[0], [])
                self.assertEqual(self.to_evil()[0], [])

    def test_titles_pick_the_release_level(self):
        a, b, c = ("1", "fix: a", False), ("2", "feat(x): b", False), ("3", "fix: c", True)
        self.assertEqual(parity.title_for([a]), "fix: a")
        self.assertTrue(parity.title_for([a, a]).startswith("fix: "))
        self.assertTrue(parity.title_for([a, b]).startswith("feat: "))
        self.assertTrue(parity.title_for([b, c]).startswith("feat!: "))


if __name__ == "__main__":
    unittest.main()
