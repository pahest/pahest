import re
import sys
import unittest
from unittest import mock

from helpers import HomeTest, jsonl, cc

from pahest import apps, pages


class PagesTest(HomeTest):
    def build(self, **kw):
        self.out = self.tmp / "out"
        self.counts = pages.build(self.out, apps.on_this_computer(), "A note", **kw)
        return self.counts

    def page(self, rel: str) -> str:
        return (self.out / rel).read_text()

    def test_start_page_has_one_card_per_app(self):
        counts = self.build()
        self.assertEqual({k: v["sessions"] for k, v in counts.items()}, {"claude-code": 1, "codex": 1})
        index = self.page("index.html")
        self.assertIn('href="claude-code.html"', index)
        self.assertIn('href="codex.html"', index)
        self.assertNotIn("claude-desktop.html", index)        # no sessions there
        self.assertIn("A note", index)
        self.assertTrue((self.out / "assets" / "style.css").is_file())

    def test_list_of_an_app(self):
        self.build()
        cc_list = self.page("claude-code.html")
        self.assertIn("Fix the login page", cc_list)
        self.assertIn('<div class="sub">/Users/you/projects/demo</div>', cc_list)
        self.assertIn("<p class=\"meta\">1 session</p>", cc_list)
        self.assertNotIn("Untitled", cc_list)                 # s2 holds only /clear
        self.assertNotIn("Check tests", cc_list)              # a subagent: linked from its session instead
        codex_list = self.page("codex.html")
        self.assertIn("Health check", codex_list)             # the name from session_index.jsonl
        self.assertIn("Desktop app", codex_list)
        self.assertNotIn("Judge this action", codex_list)     # an automatic review: linked from its session

    def test_session_page(self):
        self.build()
        p = self.page("pages/claude-code/s1.html")
        self.assertIn("Fix the &lt;b&gt;login&lt;/b&gt; page", p)    # your text, escaped
        self.assertNotIn("secret note", p)
        self.assertNotIn("a note from the app", p)
        self.assertIn("<summary><b>Bash</b> cat login.html</summary>", p)
        self.assertIn("&lt;html&gt;old page&lt;/html&gt;", p)
        self.assertIn("<strong>fixed</strong>", p)
        self.assertIn('href="../../pages/claude-code/s1-agent-a1.html">Open this subagent', p)
        self.assertIn("Sessions this one started (1)", p)
        self.assertIn("The conversation was compacted here", p)
        pic = re.search(r'<img src="\.\./files/([0-9a-f]{20}\.png)"', p).group(1)
        self.assertTrue((self.out / "pages" / "files" / pic).is_file())
        raw = re.search(r'The file of this session: <a href="([^"]+)">([^<]+)</a>', p)
        self.assertTrue(raw.group(1).startswith("file:///") and raw.group(1).endswith("/s1.jsonl"))
        self.assertEqual(raw.group(2), "~/.claude/projects/-Users-you-projects-demo/s1.jsonl")

    def test_subagent_and_review_pages(self):
        self.build()
        sub = self.page("pages/claude-code/s1-agent-a1.html")
        self.assertIn("<h1>Check tests</h1>", sub)
        self.assertIn('Started by <a href="../../pages/claude-code/s1.html">another session', sub)
        parent = self.page("pages/codex/rollout-2026-10-25T09-00-00-c1.html")
        self.assertIn("Automatic review, 25 Oct 2026, 13:05", parent)
        self.assertIn("Low risk", self.page("pages/codex/rollout-2026-10-25T09-05-00-c2.html"))

    def test_link_to_the_transcript_inside_the_folder_is_relative(self):
        out = self.tmp / "backup"
        files = out / "files"
        jsonl(files / ".claude/projects/p/x.jsonl", [cc("user", 0, message={"role": "user", "content": "hi"})])
        pages.build(out, apps.in_backup(files), "")
        p = (out / "pages/claude-code/x.html").read_text()
        self.assertIn('<a href="../../files/.claude/projects/p/x.jsonl">', p)

    def test_unreadable_session_still_gets_a_page(self):
        bad = self.home / ".claude/projects/p/bad.jsonl"
        bad.parent.mkdir(parents=True)
        bad.write_bytes(b"\xff\xfe not json\n")
        self.build()
        self.assertTrue((self.out / "pages/claude-code/bad.html").is_file())

    def test_search_uses_the_folder_as_shown(self):
        jsonl(self.home / ".claude/projects/p/here.jsonl", [
            cc("user", 0, cwd=str(self.home / "projects" / "garden"), message={"role": "user", "content": "plan"})])
        self.build()
        self.assertIn('data-s="plan ~/projects/garden plan"', self.page("claude-code.html"))

    def test_expand_all_only_when_something_is_folded(self):
        jsonl(self.home / ".claude/projects/p/talk.jsonl", [
            cc("user", 0, message={"role": "user", "content": "hello"}),
            cc("assistant", 1, message={"role": "assistant", "content": [{"type": "text", "text": "Hi!"}]})])
        self.build()
        self.assertNotIn("Expand all", self.page("pages/claude-code/talk.html"))
        self.assertIn("Expand all", self.page("pages/claude-code/s1.html"))

    def test_a_session_that_cannot_be_read_stays_in_the_list(self):
        bad = self.home / ".codex/sessions/2026/10/26/rollout-2026-10-26T09-00-00-c3.jsonl.zst"
        bad.parent.mkdir(parents=True)
        bad.write_bytes(b"(\xb5/\xfd not really zstd")
        with mock.patch("shutil.which", return_value=None), mock.patch("os.path.exists", return_value=False), \
                mock.patch.dict(sys.modules, {"compression": None}):
            counts = self.build()
        self.assertEqual(len(counts["codex"]["errors"]), 1)
        self.assertIn("could not be read in full", self.page("codex.html"))
        self.assertIn("install zstd", self.page("pages/codex/rollout-2026-10-26T09-00-00-c3.html"))

    @unittest.skipUnless(__import__("shutil").which("zstd"), "needs the zstd program")
    def test_a_cut_short_session_keeps_what_was_read(self):
        import os, subprocess
        from helpers import cx
        plain = self.tmp / "rollout-2026-10-26T09-00-00-c4.jsonl"
        jsonl(plain, [cx("session_meta", 0, {"id": "c4", "cwd": "/Users/you/projects/api"}),
                      cx("response_item", 0, {"type": "message", "role": "user",
                                              "content": [{"type": "input_text", "text": "Count the words"}]})]
              + [cx("response_item", 1, {"type": "message", "role": "assistant",
                                         "content": [{"type": "output_text", "text": f"Part {n}: " + os.urandom(1500).hex()}]})
                 for n in range(300)])
        zst = self.home / ".codex/sessions/2026/10/26" / (plain.name + ".zst")
        zst.parent.mkdir(parents=True)
        subprocess.run(["zstd", "-q", str(plain), "-o", str(zst)], check=True)
        zst.write_bytes(zst.read_bytes()[:int(zst.stat().st_size * 0.7)])
        counts = self.build()
        self.assertEqual(len(counts["codex"]["errors"]), 1)
        page = self.page("pages/codex/rollout-2026-10-26T09-00-00-c4.html")
        self.assertIn("could not read all of this session", page)
        self.assertIn("<title>Count the words", page)
        self.assertIn("Part 1:", page)

    def test_a_page_that_cannot_be_made_does_not_stop_the_others(self):
        jsonl(self.home / ".claude/projects/p/deep.jsonl", [
            cc("user", 0, message={"role": "user", "content": "quote"}),
            cc("assistant", 1, message={"role": "assistant", "content": [{"type": "text", "text": ">" * 3000 + " x"}]}),
            cc("user", 2, timestamp="9999-12-31T23:59:59Z", message={"role": "user", "content": "far"})])
        self.build()
        self.assertIn("quote", self.page("pages/claude-code/deep.html"))

    def test_same_session_id_in_two_projects(self):
        from helpers import SUBAGENT, CLAUDE_SESSION
        for proj in ("-a", "-b"):
            jsonl(self.home / f".claude/projects/{proj}/same.jsonl", CLAUDE_SESSION)
            jsonl(self.home / f".claude/projects/{proj}/same/subagents/agent-x.jsonl", SUBAGENT)
        self.build()
        pages_ = sorted(p.name for p in (self.out / "pages/claude-code").glob("same*.html"))
        self.assertEqual(pages_, ["same-2.html", "same-agent-x-2.html", "same-agent-x.html", "same.html"])
        self.assertIn('href="../../pages/claude-code/same-2.html">another session', self.page("pages/claude-code/same-agent-x-2.html"))
        own = self.page("pages/claude-code/same.html")
        self.assertIn("same-agent-x.html", own)
        self.assertNotIn("same-agent-x-2.html", own)

    def test_two_codex_files_with_one_id_have_two_pages(self):
        from helpers import cx
        day = self.home / ".codex/sessions/2026/10/27"
        jsonl(day / "rollout-2026-10-27T09-00-00-c1.jsonl", [cx("session_meta", 0, {"id": "c1", "cwd": "/x"})])
        self.build()
        self.assertIn("ls src", self.page("pages/codex/rollout-2026-10-25T09-00-00-c1.html"))
        self.assertIn("no messages", self.page("pages/codex/rollout-2026-10-27T09-00-00-c1.html"))
        self.assertEqual(self.page("codex.html").count("Health check"), 1)

    def test_many_sessions_in_parallel(self):
        for n in range(30):
            jsonl(self.home / f".claude/projects/p/m{n}.jsonl",
                  [cc("user", n, message={"role": "user", "content": f"message {n}"})])
        counts = self.build(workers=2)
        self.assertEqual(counts["claude-code"]["sessions"], 31)
        self.assertIn("message 29", self.page("claude-code.html"))


if __name__ == "__main__":
    unittest.main()
