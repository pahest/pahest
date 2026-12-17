import os
import unittest

from helpers import HomeTest, write

from pahest import apps, backup


class BackupTest(HomeTest):
    def make(self, root=None, stamp="2026-10-26-10-00-00"):
        root = root or self.tmp / "backups"
        previous = (backup.backups(root) or [None])[-1]
        work = root / stamp
        work.mkdir(parents=True)
        return work, backup.make(root, work, previous)

    def test_copies_the_sessions_and_their_files(self):
        work, stats = self.make()
        files = work / "files"
        for rel in (".claude/projects/-Users-you-projects-demo/s1.jsonl",
                    ".claude/projects/-Users-you-projects-demo/s1/subagents/agent-a1.jsonl",
                    ".claude/history.jsonl", ".claude/settings.json", ".claude.json",
                    ".codex/sessions/2026/10/25/rollout-2026-10-25T09-00-00-c1.jsonl", ".codex/session_index.jsonl",
                    ".codex/config.toml", f"{apps.DESKTOP}/claude_desktop_config.json"):
            self.assertTrue((files / rel).is_file(), rel)
        copied, kept = stats
        self.assertEqual(copied["claude-code"].files, 7)
        self.assertEqual(kept.files, 0)

    def test_never_copies_logins_or_caches(self):
        work, _ = self.make()
        names = {p.name for p in (work / "files").rglob("*")}
        for secret in (".credentials.json", "auth.json", "Cookies", "big.bin"):
            self.assertNotIn(secret, names)

    def test_changes_nothing_in_the_apps(self):
        before = self.snapshot()
        self.make()
        self.assertEqual(self.snapshot(), before)

    def test_keeps_what_the_apps_deleted(self):
        root = self.tmp / "backups"
        self.make(root, "2026-10-26-10-00-00")
        gone = self.home / ".claude/projects/-Users-you-projects-demo/s1.jsonl"
        gone.unlink()
        work, stats = self.make(root, "2026-10-27-10-00-00")
        self.assertTrue((work / "files/.claude/projects/-Users-you-projects-demo/s1.jsonl").is_file())
        self.assertEqual(stats[1].files, 1)

    def test_follows_links_but_not_loops(self):
        skills = self.tmp / "elsewhere" / "skills"
        write(skills / "one" / "SKILL.md", "a skill")
        os.symlink(skills, self.home / ".claude" / "skills")
        os.symlink(skills, skills / "one" / "loop")
        work, _ = self.make()
        self.assertTrue((work / "files/.claude/skills/one/SKILL.md").is_file())

    def test_list_of_backups(self):
        root = self.tmp / "backups"
        self.make(root, "2026-10-26-10-00-00")
        (root / "2026-10-27-10-00-00").mkdir()              # not a backup: no files/ in it
        (root / "notes").mkdir()
        self.assertEqual([b.name for b in backup.backups(root)], ["2026-10-26-10-00-00"])

    def test_overlaps_apps(self):
        self.assertEqual(backup.overlaps_apps(self.home / ".claude" / "backups"), self.home / ".claude")
        self.assertEqual(backup.overlaps_apps(self.home), self.home / ".claude")
        self.assertIsNone(backup.overlaps_apps(self.home / "pahest-backups"))

    def test_moved_codex_sessions_are_not_kept_twice(self):
        root = self.tmp / "backups"
        self.make(root, "2026-10-26-10-00-00")
        old = self.home / ".codex/sessions/2026/10/25/rollout-2026-10-25T09-00-00-c1.jsonl"
        archived = self.home / ".codex/archived_sessions/rollout-2026-10-25T09-00-00-c1.jsonl"
        archived.parent.mkdir(parents=True)
        old.rename(archived)
        work, (_, kept) = self.make(root, "2026-10-27-10-00-00")
        self.assertEqual(kept.files, 0)
        self.assertFalse((work / "files/.codex/sessions/2026/10/25/rollout-2026-10-25T09-00-00-c1.jsonl").exists())

    def test_tells_about_folders_it_cannot_read(self):
        if os.geteuid() == 0:
            self.skipTest("root can read every folder")
        locked = self.home / ".claude/projects/-Users-you-projects-demo"
        locked.chmod(0)
        try:
            _, (copied, _) = self.make()
        finally:
            locked.chmod(0o755)
        self.assertTrue(any("-Users-you-projects-demo" in p for p in copied["claude-code"].problems))

    def test_restore(self):
        work, _ = self.make()
        target = self.tmp / "restored"
        st = backup.restore(work, target)
        self.assertEqual(st.files, sum(1 for p in (work / "files").rglob("*") if p.is_file()))
        self.assertEqual((target / ".codex/config.toml").read_text(), 'model = "gpt-6"\n')


if __name__ == "__main__":
    unittest.main()
