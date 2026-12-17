"""Test helpers: a fake home folder with small Claude Code and Codex sessions."""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ["TZ"] = "Etc/GMT-4"          # the pages show local time: UTC+4 in the tests, on any computer
time.tzset()

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
PNG64 = base64.b64encode(PNG).decode()


def write(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


def jsonl(path: Path, records: List[dict]) -> Path:
    return write(path, "".join(json.dumps(r) + "\n" for r in records))


def cc(t: str, n: int, **kw) -> dict:
    """A Claude Code record at minute n."""
    return dict({"type": t, "timestamp": f"2026-10-24T10:{n:02d}:00.000Z", "cwd": "/Users/you/projects/demo",
                 "sessionId": "s1", "gitBranch": "main", "entrypoint": "cli"}, **kw)


def cx(t: str, n: int, payload: dict) -> dict:
    """A Codex record at minute n."""
    return {"type": t, "timestamp": f"2026-10-25T09:{n:02d}:00.000Z", "payload": payload}


CLAUDE_SESSION = [
    cc("user", 0, message={"role": "user", "content": "Fix the <b>login</b> page\n<system-reminder>secret note</system-reminder>"}),
    cc("assistant", 1, message={"role": "assistant", "model": "claude-opus-5-5", "content": [
        {"type": "thinking", "thinking": "I should read the file first."}]}),
    cc("assistant", 1, message={"role": "assistant", "model": "claude-opus-5-5", "content": [
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "cat login.html", "description": "Read"}}]}),
    cc("user", 2, message={"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "<html>old page</html>"}]}),
    cc("assistant", 2, message={"role": "assistant", "content": [
        {"type": "tool_use", "id": "t2", "name": "Agent", "input": {"description": "Check tests", "prompt": "Run the tests"}}]}),
    cc("user", 3, message={"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t2", "content": [{"type": "text", "text": "All tests pass"}]}]}),
    cc("assistant", 3, message={"role": "assistant", "content": [{"type": "text", "text": "Done: **fixed** the `login` page."}]}),
    cc("attachment", 4, attachment={"type": "queued_command", "prompt": "Also add a test"}),
    cc("user", 5, message={"role": "user", "content": "Also add a test"}),
    cc("user", 5, isMeta=True, message={"role": "user", "content": "Caveat: a note from the app"}),
    cc("user", 6, message={"role": "user", "content": [
        {"type": "text", "text": "Look at this"}, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG64}}]}),
    cc("user", 7, message={"role": "user", "content": "<command-name>/model</command-name>\n<command-args>opus</command-args>"}),
    cc("user", 7, message={"role": "user", "content": "<local-command-stdout>Set model to opus</local-command-stdout>"}),
    cc("system", 8, subtype="compact_boundary", content="Conversation compacted"),
    cc("user", 8, isCompactSummary=True, message={"role": "user", "content": "Earlier we fixed the login page."}),
    cc("system", 9, subtype="turn_duration", durationMs=5000),
    {"type": "api-request-blob", "data": "x" * 100},
    {"type": "ai-title", "aiTitle": "Fix the login page"},
]

SUBAGENT = [
    cc("user", 2, isSidechain=True, message={"role": "user", "content": "Run the tests"}),
    cc("assistant", 3, isSidechain=True, message={"role": "assistant", "content": [{"type": "text", "text": "Subagent says: pass"}]}),
]

CODEX_SESSION = [
    cx("session_meta", 0, {"id": "c1", "cwd": "/Users/you/projects/api", "originator": "Codex Desktop",
                           "git": {"branch": "dev"}, "base_instructions": {"text": "You are Codex"}}),
    cx("turn_context", 0, {"model": "gpt-6", "cwd": "/Users/you/projects/api"}),
    cx("response_item", 0, {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "dev rules"}]}),
    cx("response_item", 0, {"type": "message", "role": "user", "content": [
        {"type": "input_text", "text": "<environment_context>cwd</environment_context>"},
        {"type": "input_text", "text": "# AGENTS.md instructions for /x\nrules"},
        {"type": "input_text", "text": "Add a health check"},
        {"type": "input_image", "image_url": f"data:image/png;base64,{PNG64}"}]}),
    cx("event_msg", 0, {"type": "user_message", "message": "Add a health check"}),
    cx("response_item", 1, {"type": "reasoning", "summary": [{"type": "summary_text", "text": "Plan the endpoint"}],
                            "encrypted_content": "gAAAA"}),
    cx("response_item", 1, {"type": "function_call", "name": "exec_command", "call_id": "k1",
                            "arguments": json.dumps({"cmd": "ls src", "workdir": "/x"})}),
    cx("response_item", 2, {"type": "function_call_output", "call_id": "k1",
                            "output": json.dumps({"output": "main.py\n", "metadata": {"exit_code": 0}})}),
    cx("response_item", 2, {"type": "custom_tool_call", "name": "apply_patch", "call_id": "k2",
                            "input": "*** Begin Patch\n+def health(): pass"}),
    cx("response_item", 3, {"type": "custom_tool_call_output", "call_id": "k2",
                            "output": [{"type": "input_text", "text": "Patch applied"}]}),
    cx("response_item", 3, {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Added `/health`."}]}),
    cx("compacted", 4, {"message": "Summary: health check added", "replacement_history": []}),
]

CODEX_REVIEW = [
    cx("session_meta", 5, {"id": "c2", "parent_thread_id": "c1", "thread_source": "guardian_review",
                           "source": {"subagent": {"other": "guardian"}}, "cwd": "/Users/you/projects/api"}),
    cx("response_item", 5, {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Judge this action"}]}),
    cx("response_item", 6, {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Low risk"}]}),
]


def make_home(home: Path) -> None:
    """Claude Code, Codex and Claude desktop files, as the apps keep them."""
    proj = home / ".claude" / "projects" / "-Users-you-projects-demo"
    jsonl(proj / "s1.jsonl", CLAUDE_SESSION)
    jsonl(proj / "s1" / "subagents" / "agent-a1.jsonl", SUBAGENT)
    write(proj / "s1" / "subagents" / "agent-a1.meta.json", json.dumps({"description": "Check tests", "toolUseId": "t2"}))
    jsonl(proj / "s2.jsonl", [cc("user", 0, message={"role": "user", "content": "<command-name>/clear</command-name>"})])
    write(home / ".claude" / "history.jsonl", '{"display": "Fix the login page"}\n')
    write(home / ".claude" / "settings.json", '{"cleanupPeriodDays": 30}')
    write(home / ".claude" / ".credentials.json", '{"token": "SECRET"}')
    write(home / ".claude" / "cache" / "big.bin", b"cache")
    write(home / ".claude.json", '{"projects": {}}')
    day = home / ".codex" / "sessions" / "2026" / "10" / "25"
    jsonl(day / "rollout-2026-10-25T09-00-00-c1.jsonl", CODEX_SESSION)
    jsonl(day / "rollout-2026-10-25T09-05-00-c2.jsonl", CODEX_REVIEW)
    write(home / ".codex" / "session_index.jsonl", '{"id": "c1", "thread_name": "Health check"}\n')
    write(home / ".codex" / "auth.json", '{"token": "SECRET"}')
    write(home / ".codex" / "config.toml", 'model = "gpt-6"\n')
    from pahest import apps
    write(home / apps.DESKTOP / "claude_desktop_config.json", "{}")
    write(home / apps.DESKTOP / "Cookies", b"SECRET")


class HomeTest(unittest.TestCase):
    """Each test gets its own home folder with the apps' files in it."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pahest-test-")
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self._env = {k: os.environ.get(k) for k in ("HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME")}
        os.environ["HOME"] = str(self.home)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.environ.pop("CODEX_HOME", None)
        make_home(self.home)

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def snapshot(self) -> dict:
        """Every file in the home folder, with its content and time: to check that nothing was changed."""
        out = {}
        for p in sorted(self.home.rglob("*")):
            if p.is_file():
                out[str(p)] = (p.read_bytes(), p.stat().st_mtime_ns)
        return out
