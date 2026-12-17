import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import HomeTest

from pahest import cli


class Tty(io.StringIO):
    def isatty(self):
        return True


def run(*args, stdin=None):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), mock.patch.object(sys, "stdin", stdin or io.StringIO()):
        code = cli.main(list(args))
    return code, out.getvalue()


class ViewTest(HomeTest):
    def test_shows_the_pages_then_deletes_them(self):
        opened = []

        def browser(url):
            opened.append(url)
            self.assertIn("Fix the login page", (Path(url[7:]).parent / "claude-code.html").read_text())
        before = self.snapshot()
        with mock.patch("webbrowser.open", browser), mock.patch("builtins.input", return_value=""):
            code, out = run(stdin=Tty())
        self.assertEqual(code, 0)
        self.assertEqual(len(opened), 1)
        self.assertFalse(Path(opened[0][7:]).exists())
        self.assertIn("Claude Code", out)
        self.assertIn("The temporary pages are deleted", out)
        self.assertEqual(self.snapshot(), before)

    def test_ctrl_c_deletes_the_pages_too(self):
        opened = []
        with mock.patch("webbrowser.open", opened.append), mock.patch("builtins.input", side_effect=KeyboardInterrupt):
            code, _ = run(stdin=Tty())
        self.assertEqual(code, 0)
        self.assertFalse(Path(opened[0][7:]).exists())

    def test_needs_a_terminal(self):
        code, out = run()
        self.assertEqual(code, 2)
        self.assertIn("pahest backup", out)

    def test_removes_pages_left_by_a_run_that_was_killed(self):
        left = Path(tempfile.mkdtemp(prefix="pahest-view-"))
        (left / ".pid").write_text("999999")
        cli._remove_old_views()
        self.assertFalse(left.exists())


class BackupTest(HomeTest):
    def test_backup_then_restore(self):
        root = self.tmp / "backups"
        before = self.snapshot()
        code, out = run("backup", str(root))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.snapshot(), before)
        made = [d for d in root.iterdir()]
        self.assertEqual(len(made), 1)
        b = made[0]
        self.assertRegex(b.name, r"^\d{4}-\d\d-\d\d-\d\d-\d\d-\d\d$")
        for rel in ("index.html", "claude-code.html", "codex.html", "README.txt", "files/.claude/history.jsonl"):
            self.assertTrue((b / rel).is_file(), rel)
        self.assertIn((b / "index.html").as_uri(), out)
        with mock.patch.object(cli, "DEFAULT_FOLDER", str(root)):
            code, out = run("restore")
            self.assertIn(b.name, out)
            code, out = run("restore", b.name, str(self.tmp / "restored"))
        self.assertEqual(code, 0, out)
        self.assertTrue((self.tmp / "restored/.claude/projects/-Users-you-projects-demo/s1.jsonl").is_file())

    def test_restore_never_replaces_files(self):
        root = self.tmp / "backups"
        run("backup", str(root))
        b = next(root.iterdir())
        code, out = run("restore", str(b), str(self.home))
        self.assertEqual(code, 2)
        self.assertIn("not empty", out)

    def test_refuses_a_folder_of_the_apps(self):
        code, out = run("backup", str(self.home / ".codex" / "backups"))
        self.assertEqual(code, 2)
        self.assertIn("where an app keeps its own files", out)
        self.assertFalse((self.home / ".codex" / "backups").exists())

    def test_nothing_to_back_up(self):
        import shutil
        for d in (".claude", ".codex", "Library", ".config", "AppData"):
            shutil.rmtree(self.home / d, ignore_errors=True)
        (self.home / ".claude.json").unlink()
        code, out = run("backup", str(self.tmp / "backups"))
        self.assertEqual(code, 1)
        self.assertIn("Found nothing to back up", out)
        self.assertEqual(list((self.tmp / "backups").iterdir()), [])

    def test_stopped_backup_leaves_nothing(self):
        root = self.tmp / "backups"
        with mock.patch("pahest.pages.build", side_effect=KeyboardInterrupt):
            code, out = run("backup", str(root))
        self.assertEqual(code, 130)
        self.assertEqual(list(root.iterdir()), [])


class CommandLineTest(unittest.TestCase):
    def test_version_and_help(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["--version"])
        self.assertRegex(out.getvalue(), r"^pahest \d+\.\d+\.\d+")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["--help"])
        self.assertIn("pahest backup [FOLDER]", out.getvalue())

    def test_no_network_code(self):
        src = Path(cli.__file__).parent
        for f in src.glob("*.py"):
            text = f.read_text()
            self.assertIsNone(re.search(r"^\s*(import|from)\s+(socket|urllib\.request|http|ftplib|smtplib|ssl)\b",
                                        text, re.M), f.name)


if __name__ == "__main__":
    unittest.main()
