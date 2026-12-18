import contextlib
import io
import os
import shlex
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
        self.assertIn("1 session\n", out)
        self.assertIn("Closed.", out)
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
        left = Path(tempfile.mkdtemp(prefix="pahest-view-999999-"))
        running = Path(tempfile.mkdtemp(prefix=f"pahest-view-{os.getppid()}-"))
        self.addCleanup(lambda: running.exists() and running.rmdir())
        with mock.patch("webbrowser.open"), mock.patch("builtins.input", return_value=""):
            run(stdin=Tty())
        self.assertFalse(left.exists())
        self.assertTrue(running.exists())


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
        self.assertIn(".claude (Claude Code), .codex (Codex)", out)

    def test_two_backups_in_the_same_second(self):
        root = self.tmp / "backups"
        with mock.patch("time.sleep") as sleep, mock.patch.object(cli, "datetime") as dt:
            from datetime import datetime
            times = iter([datetime(2026, 10, 26, 10, 0, 0)] * 6 + [datetime(2026, 10, 26, 10, 0, 1)] * 6)
            dt.now.side_effect = lambda *a: next(times)
            self.assertEqual(run("backup", str(root))[0], 0)
            code, out = run("backup", str(root))
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(d.name for d in root.iterdir()), ["2026-10-26-10-00-00", "2026-10-26-10-00-01"])

    def test_second_backup_has_the_new_pages(self):
        root = self.tmp / "backups"
        run("backup", str(root))
        s1 = self.home / ".claude/projects/-Users-you-projects-demo/s1.jsonl"
        s1.write_text(s1.read_text().replace("Fix the login page", "Fix the signup page"))
        with mock.patch("time.sleep"):
            run("backup", str(root))
        old, new = sorted(root.iterdir())
        page = "pages/claude-code/s1.html"
        self.assertIn("signup", (new / page).read_text())
        self.assertNotIn("signup", (old / page).read_text())
        sub = "pages/claude-code/s1-agent-a1.html"
        self.assertEqual((new / sub).read_text(), (old / sub).read_text())

    def test_help_after_a_command_makes_nothing(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)
        for args in (("backup", "--help"), ("restore", "x", "-h")):
            code, out = run(*args)
            self.assertEqual(code, 0)
            self.assertIn("pahest restore BACKUP FOLDER", out)
        code, out = run("backup", "--fast")
        self.assertEqual(code, 2)
        self.assertIn('Pahest has no option "--fast"', out)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["home"])

    def test_the_restore_command_of_a_backup_in_another_folder(self):
        root = self.tmp / "My Disk" / "backups"
        self.assertEqual(run("backup", str(root))[0], 0)
        readme = next(root.iterdir()) / "README.txt"
        line = readme.read_text().splitlines()[-1]
        name = shlex.split(line.split("pahest restore ")[1])[0]
        code, out = run("restore", name, str(self.tmp / "restored"))
        self.assertEqual(code, 0, out)
        code, out = run("restore", str(root))
        self.assertIn(f"pahest restore {line.split('pahest restore ')[1].split(' FOLDER')[0]} ~/restored", out)

    def test_a_stopped_run_with_the_same_process_id(self):
        root = self.tmp / "backups"
        (root / f".in-progress-{os.getpid()}" / "files").mkdir(parents=True)
        code, out = run("backup", str(root))
        self.assertEqual(code, 0, out)
        self.assertEqual(len([d for d in root.iterdir()]), 1)

    def test_lists_backups_in_another_folder(self):
        root = self.tmp / "disk" / "backups"
        run("backup", str(root))
        code, out = run("restore", str(root))
        self.assertEqual(code, 0)
        self.assertIn(next(root.iterdir()).name, out)

    def test_restore_never_replaces_files(self):
        root = self.tmp / "backups"
        run("backup", str(root))
        b = next(root.iterdir())
        full = self.tmp / "full"
        full.mkdir()
        (full / "notes.txt").write_text("mine")
        code, out = run("restore", str(b), str(full))
        self.assertEqual(code, 2)
        self.assertIn("not empty", out)
        code, out = run("restore", str(b), str(b / "files" / "again"))
        self.assertEqual(code, 2)
        self.assertIn("Pahest does not write in a backup", out)
        code, out = run("restore", str(b), str(self.home / ".codex" / "old"))
        self.assertEqual(code, 2)
        self.assertIn("Pahest cannot copy into ~/.codex/old: an app keeps its own files in ~/.codex.", out)
        self.assertFalse((self.home / ".codex" / "old").exists())
        code, out = run("restore", str(b), str(self.home))
        self.assertEqual(code, 2)
        self.assertIn("Pahest cannot copy into ~: an app keeps its own files in ~/.claude.", out)

    def test_refuses_a_folder_of_the_apps(self):
        code, out = run("backup", str(self.home / ".codex" / "backups"))
        self.assertEqual(code, 2)
        self.assertIn("an app keeps its own files", out)
        self.assertFalse((self.home / ".codex" / "backups").exists())
        code, out = run("backup", str(self.home))
        self.assertEqual(code, 2)
        self.assertIn("Choose a folder only for backups", out)

    def test_nothing_to_back_up(self):
        import shutil
        for d in (".claude", ".codex", "Library", ".config"):
            shutil.rmtree(self.home / d, ignore_errors=True)
        (self.home / ".claude.json").unlink()
        code, out = run("backup", str(self.tmp / "backups"))
        self.assertEqual(code, 1)
        self.assertIn("Found nothing to back up", out)
        self.assertFalse((self.tmp / "backups").exists())

    def test_stopped_backup_leaves_nothing(self):
        root = self.tmp / "backups"
        with mock.patch("pahest.pages.build", side_effect=KeyboardInterrupt):
            code, out = run("backup", str(root))
        self.assertEqual(code, 130)
        self.assertEqual(list(root.iterdir()), [])


class CommandLineTest(unittest.TestCase):
    def test_version_and_help(self):
        self.assertRegex(run("--version")[1], r"^pahest \d+\.\d+\.\d+")
        for word in ("help", "--help", "-h"):
            self.assertIn("pahest restore BACKUP FOLDER", run(word)[1])

    def test_wrong_commands(self):
        code, out = run("bakup")
        self.assertEqual(code, 2)
        self.assertIn('Pahest has no command "bakup". Did you mean  pahest backup?', out)
        code, out = run("backup", "a", "b")
        self.assertEqual(code, 2)
        self.assertIn("Too many words", out)

    def test_no_network_code(self):
        src = Path(cli.__file__).parent
        for f in src.glob("*.py"):
            text = f.read_text()
            self.assertIsNone(re.search(r"^\s*(import|from)\s+(socket|urllib\.request|http|ftplib|smtplib|ssl)\b",
                                        text, re.M), f.name)


if __name__ == "__main__":
    unittest.main()
