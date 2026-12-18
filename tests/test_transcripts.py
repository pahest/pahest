import shutil
import subprocess
import unittest

from helpers import PNG, PNG64, HomeTest, jsonl, cc, CODEX_SESSION

from pahest.transcripts import parse_time, read_claude, read_codex


class ClaudeCodeTest(HomeTest):
    def read(self):
        return read_claude(self.home / ".claude/projects/-Users-you-projects-demo/s1.jsonl")

    def test_messages_in_order(self):
        s = self.read()
        kinds = [(i.kind, i.who or i.name) for i in s.items]
        self.assertEqual(kinds, [
            ("you", ""), ("think", ""), ("tool", "Bash"), ("tool", "Agent"), ("ai", ""), ("you", ""), ("you", ""),
            ("you", ""), ("note", "Command output"), ("compacted", ""), ("summary", "")])

    def test_your_text_without_reminders(self):
        first = self.read().items[0]
        self.assertEqual(first.text, "Fix the <b>login</b> page")

    def test_tool_result_joins_its_call(self):
        bash = self.read().items[2]
        self.assertEqual(bash.text, "cat login.html")
        self.assertNotIn("cat login.html", bash.input)      # the line above shows it in full
        self.assertIn("description: Read", bash.input)
        self.assertEqual(bash.output, "<html>old page</html>")
        self.assertEqual(bash.call, "t1")

    def test_queued_message_is_shown_once(self):
        texts = [i.text for i in self.read().items if i.kind == "you"]
        self.assertEqual(texts.count("Also add a test"), 1)

    def test_picture_and_commands(self):
        s = self.read()
        pic = [i for i in s.items if i.files][0]
        self.assertEqual(pic.files, [(PNG, "png")])
        self.assertIn("/model opus", [i.text for i in s.items])
        self.assertEqual([i.text for i in s.items if i.kind == "note"], ["Set model to opus"])

    def test_facts(self):
        s = self.read()
        self.assertEqual(s.title, "Fix the login page")
        self.assertEqual(s.folder, "/Users/you/projects/demo")
        self.assertEqual(sum(1 for i in s.items if i.kind == "you" and not i.who), 4)   # the request, queued, picture, /model
        self.assertEqual(s.started, parse_time("2026-10-24T10:00:00Z"))
        self.assertEqual(s.ended, parse_time("2026-10-24T10:09:00Z"))

    def test_sender_that_is_not_you(self):
        f = jsonl(self.tmp / "t.jsonl", [cc("user", 0, origin={"kind": "task-notification"},
                                             message={"role": "user", "content": "<task-notification>done</task-notification>"})])
        s = read_claude(f)
        self.assertEqual(s.items[0].who, "Background task")

    def test_broken_last_line_is_skipped(self):
        f = self.tmp / "t.jsonl"
        jsonl(f, [cc("user", 0, message={"role": "user", "content": "hello"})])
        with open(f, "a") as fh:
            fh.write('{"type": "assistant", "mess')
        self.assertEqual([i.text for i in read_claude(f).items], ["hello"])


class CodexTest(HomeTest):
    def read(self):
        return read_codex(self.home / ".codex/sessions/2026/10/25/rollout-2026-10-25T09-00-00-c1.jsonl")

    def test_messages_in_order(self):
        s = self.read()
        self.assertEqual([i.kind for i in s.items], ["you", "think", "tool", "tool", "ai", "compacted", "summary"])

    def test_context_codex_added_is_not_yours(self):
        you = self.read().items[0]
        self.assertEqual(you.text, "Add a health check")
        self.assertEqual(you.files, [(PNG, "png")])

    def test_tools(self):
        s = self.read()
        cmd, patch = s.items[2], s.items[3]
        self.assertEqual((cmd.name, cmd.text, cmd.output), ("exec_command", "ls src", "main.py\n"))
        self.assertEqual((patch.name, patch.output), ("apply_patch", "Patch applied"))
        self.assertIn("+def health(): pass", patch.input)

    def test_facts(self):
        s = self.read()
        self.assertEqual((s.title, s.folder, s.where), ("Add a health check", "/Users/you/projects/api", "Desktop app"))

    @unittest.skipUnless(shutil.which("zstd"), "needs the zstd program")
    def test_compressed_session(self):
        plain = self.tmp / "rollout-x.jsonl"
        jsonl(plain, CODEX_SESSION)
        subprocess.run(["zstd", "-q", str(plain), "-o", str(plain) + ".zst"], check=True)
        self.assertEqual(read_codex(plain.with_name(plain.name + ".zst")).title, "Add a health check")


class TimeTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_time("2026-10-24T10:00:00.123456789Z").isoformat(), "2026-10-24T10:00:00+00:00")
        self.assertEqual(parse_time("2026-10-24T10:00:00+02:00").isoformat(), "2026-10-24T10:00:00+02:00")
        self.assertIsNone(parse_time("yesterday"))
        self.assertIsNone(parse_time(12))



class CodexRequestTest(HomeTest):
    def test_shows_only_your_request_and_the_file_names(self):
        from helpers import cx
        text = ("<in-app-browser-context source=\"x\">\n# In app browser:\n- tab\n</in-app-browser-context>\n\n"
                "# Files mentioned by the user:\n\n## Photo 1.jpg: /tmp/a.jpg\n\n## Photo 2.jpg: /tmp/b.jpg\n\n"
                "## My request for Codex:\nMake it blue.\n")
        path = self.tmp / "rollout.jsonl"
        jsonl(path, [cx("session_meta", 0, {"id": "c9", "cwd": "/Users/you/x"})] + [
            cx("response_item", i + 1, {"type": "message", "role": "user", "content": [{"type": "input_text", "text": t}]})
            for i, t in enumerate([text, "# Chrome tabs:\n- one\n\n## My request:\nHi", "## Notes\nplain text"])])
        self.assertEqual([i.text for i in read_codex(path).items],
                         ["(Files: Photo 1.jpg, Photo 2.jpg)\n\nMake it blue.", "Hi", "## Notes\nplain text"])



class MoreShapesTest(HomeTest):
    def test_pictures_sent_with_a_command(self):
        path = self.tmp / "s.jsonl"
        jsonl(path, [cc("user", 0, message={"role": "user", "content": "<command-name>/review</command-name>"}),
                     cc("user", 0, isMeta=True, message={"role": "user", "content": [
                         {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG64}},
                         {"type": "text", "text": "Review the code."}]})])
        you = read_claude(path).items[0]
        self.assertEqual((you.text, len(you.files)), ("/review", 1))

    def test_codex_tool_search(self):
        from helpers import cx
        path = self.tmp / "rollout.jsonl"
        jsonl(path, [cx("response_item", 0, {"type": "tool_search_call", "call_id": "t", "arguments": {"query": "pdf"}}),
                     cx("response_item", 1, {"type": "tool_search_output", "call_id": "t", "tools": [{"name": "read_pdf"}]})])
        tool = read_codex(path).items[0]
        self.assertEqual((tool.name, tool.text), ("tool search", "pdf"))
        self.assertIn("read_pdf", tool.output)

    def test_slash_commands_in_system_records(self):
        path = self.tmp / "s.jsonl"
        command = "<command-name>/model</command-name>\n<command-message>model</command-message>\n<command-args>opus</command-args>"
        jsonl(path, [cc("user", 0, message={"role": "user", "content": "hi"}),
                     cc("system", 1, subtype="local_command", isMeta=False, content=command),
                     cc("user", 1, message={"role": "user", "content": command}),       # the same, written twice
                     cc("system", 1, subtype="local_command", isMeta=False,
                        content="<local-command-stdout>Set model to opus</local-command-stdout>")])
        self.assertEqual([(i.kind, i.text) for i in read_claude(path).items],
                         [("you", "hi"), ("you", "/model opus"), ("note", "Set model to opus")])

if __name__ == "__main__":
    unittest.main()

