"""Reading session transcripts: Claude Code and Codex sessions as a plain list of items.

Both apps write a session as JSON Lines: one record per line. This module only reads them.
What you wrote, what the AI wrote, its visible thinking, and every tool call with its result are
kept in full. Records that are only the apps' bookkeeping (ids, token counts, settings, the system
prompt, reminders the app adds) are not shown; they stay in the transcript file.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple


@dataclass
class Item:
    kind: str                       # you | ai | think | tool | note | summary | compacted
    text: str = ""                  # ai and summary: Markdown; tool: a short description; others: plain text
    when: Optional[datetime] = None
    who: str = ""                   # you: who sent it, if not you; note: a label
    name: str = ""                  # tool: its name
    input: str = ""                 # tool: the call
    output: Optional[str] = None    # tool: the result (None: no result was saved)
    error: bool = False             # tool: the result is an error
    files: List[Tuple[bytes, str]] = field(default_factory=list)   # pictures and documents: (data, extension)
    call: str = ""                  # tool: the id of the call


@dataclass
class Session:
    title: str = ""
    items: List[Item] = field(default_factory=list)
    started: Optional[datetime] = None
    ended: Optional[datetime] = None
    folder: str = ""                # the working folder
    where: str = ""                 # Desktop app | VS Code | JetBrains | Automation ("" for the terminal)
    first: str = ""                 # your first message

    def saw(self, when: Optional[datetime]) -> None:
        if when:
            self.started = self.started or when
            self.ended = when


# ── reading lines ─────────────────────────────────────────────────────────────

_TYPE = re.compile(rb'"type"\s*:\s*"([\w-]+)"')
_TIME = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:?\d\d)?$")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class _Unzstd:
    """A Codex session compressed with zstd, read through the zstd program (Python before 3.14)."""

    def __init__(self, path: Path):
        prog = shutil.which("zstd") or next((p for p in ("/opt/homebrew/bin/zstd", "/usr/local/bin/zstd")
                                             if os.path.exists(p)), None)
        if not prog:
            raise OSError("this session is compressed. To read it, install zstd (brew install zstd), "
                          "or use Python 3.14 or later")
        self.proc = subprocess.Popen([prog, "-dcq", "--", str(path)], stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL)

    def __enter__(self):
        return self.proc.stdout

    def __exit__(self, kind, *_):
        self.proc.stdout.close()
        code = self.proc.wait()
        if kind is None and code not in (0, -13):     # -13: the reader stopped early (SIGPIPE): no problem
            raise OSError("the compressed file is damaged: only a part of it could be read")


def open_transcript(path: Path):
    if path.suffix != ".zst":
        return open(path, "rb")
    try:
        from compression import zstd     # Python 3.14 and later
        return zstd.open(path, "rb")
    except ImportError:
        return _Unzstd(path)


def records(path: Path, skip: frozenset = frozenset()) -> Iterator[dict]:
    """The records of a transcript. Lines whose type is in `skip` are not parsed (much faster)."""
    with open_transcript(path) as f:
        for line in f:
            m = _TYPE.search(line, 0, 4000)
            if m and m.group(1).decode() in skip:
                continue
            try:
                o = json.loads(line)
            except (ValueError, RecursionError):
                continue            # e.g. the last line of a session that is still being written
            if isinstance(o, dict):
                yield o


def parse_time(v) -> Optional[datetime]:
    m = _TIME.match(v) if isinstance(v, str) else None
    if not m:
        return None
    try:
        dt = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    if not 1970 <= dt.year <= 2200:     # a broken time: dates near the year 9999 cannot even be shown
        return None
    tz = (m.group(2) or "Z").replace(":", "")
    if tz == "Z":
        return dt.replace(tzinfo=timezone.utc)
    sign = 1 if tz[0] == "+" else -1
    return dt.replace(tzinfo=timezone(sign * timedelta(hours=int(tz[1:3]), minutes=int(tz[3:5]))))


# ── small helpers ─────────────────────────────────────────────────────────────

_MEDIA = {"image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg", "image/gif": "gif", "image/webp": "webp",
          "application/pdf": "pdf"}


def decode_file(source) -> Optional[Tuple[bytes, str]]:
    """A picture or document stored as base64 (a source block or a data: URL): (bytes, extension)."""
    media, data = "", None
    if isinstance(source, dict):
        media, data = str(source.get("media_type") or ""), source.get("data")
    elif isinstance(source, str) and source.startswith("data:"):
        head, _, data = source.partition(",")
        media = head[5:].split(";")[0]
    if not isinstance(data, str) or not data:
        return None
    try:
        raw = base64.b64decode(data)
    except (binascii.Error, ValueError):
        return None
    ext = _MEDIA.get(media.lower()) or ("png" if raw[:4] == b"\x89PNG" else "jpg" if raw[:2] == b"\xff\xd8" else
                                        "gif" if raw[:4] == b"GIF8" else "webp" if raw[8:12] == b"WEBP" else "")
    return (raw, ext) if ext else None


def fields(v, shown: str = "") -> str:
    """A tool's input as readable text: `key: value` lines, text with several lines below its key. The key
    `shown` is left out: the one line that describes the call shows it in full."""
    if isinstance(v, str):
        return v
    if not isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False, indent=2)
    out = []
    for k, x in v.items():
        if k == shown:
            continue
        if isinstance(x, str):
            out.append(f"{k}:\n{x}" if "\n" in x else f"{k}: {x}")
        else:
            out.append(f"{k}: {json.dumps(x, ensure_ascii=False, indent=2)}")
    return "\n".join(out)


def first_line(text: str, limit: int = 120) -> str:
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"
    return ""


_SUMMARY_KEYS = ("command", "cmd", "file_path", "notebook_path", "path", "pattern", "url", "query", "description",
                 "prompt", "skill", "title")


def describe(inp) -> Tuple[str, str]:
    """One short line that says what a tool call does (its command, file, search …), and the key of the input
    that this line shows in full ("" if none)."""
    if isinstance(inp, str):
        files = re.findall(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", inp, re.M)     # a patch
        return first_line(", ".join(files) if files else inp), ""
    if isinstance(inp, dict):
        for k in _SUMMARY_KEYS:
            v = inp.get(k)
            if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
                v = " ".join(shlex.quote(x) for x in v)
            if isinstance(v, str) and v.strip():
                line = first_line(v)
                return line, (k if line == v.strip() else "")
    return "", ""


def _add_you(s: Session, item: Item) -> None:
    s.items.append(item)
    if not item.who and not s.first and item.text and not item.text.startswith("/"):
        s.first = item.text


# ── Claude Code ───────────────────────────────────────────────────────────────

CLAUDE_SKIP = frozenset({
    "api-request-blob", "api-request", "api-request-shape", "api-request-route", "last-prompt", "atis-latch", "mode",
    "permission-mode", "pr-link", "agent-name", "queue-operation", "session-owner", "bridge-session",
    "file-history-snapshot", "file-history-delta", "tools-used", "frame-link", "cost-state", "history-suppression",
    "isolation-latch", "fork-context-ref"})
# Messages that Claude Code sends in your place: who sent them, by the "origin" it records.
CLAUDE_SENDERS = {"task-notification": "Background task", "peer": "Another session", "coordinator": "Coordinator",
                  "auto-continuation": "Claude Code"}
_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
_CAVEAT = re.compile(r"<local-command-caveat>.*?</local-command-caveat>", re.S)
_TAG = re.compile(r"<(command-name|command-args|command-message|local-command-stdout|local-command-stderr|"
                  r"bash-input|bash-stdout|bash-stderr)>(.*?)</\1>", re.S)


def where(app_name, automation: bool) -> str:
    """Where a session ran, from the name of the program that wrote it ("" for the terminal)."""
    e = str(app_name or "").lower()
    if "desktop" in e:
        return "Desktop app"
    if "vscode" in e:
        return "VS Code"
    if "jetbrains" in e:
        return "JetBrains"
    return "Automation" if automation else ""


def _claude_sender(o: dict, text: str) -> str:
    origin = o.get("origin") if isinstance(o.get("origin"), dict) else {}
    kind = str(origin.get("kind") or "")
    if kind and kind != "human":
        return CLAUDE_SENDERS.get(kind, "Claude Code")
    if text.lstrip().startswith("<task-notification>"):
        return CLAUDE_SENDERS["task-notification"]
    if text.lstrip().startswith("<fork-boilerplate>"):
        return "Claude Code"
    return ""


def _claude_blocks(content, files: list) -> List[str]:
    """The texts of a message (pictures and documents go to `files`)."""
    if isinstance(content, str):
        return [content]
    texts = []
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text":
            texts.append(str(b.get("text") or ""))
        elif b.get("type") in ("image", "document"):
            f = decode_file(b.get("source"))
            if f:
                files.append(f)
        elif b.get("type") == "tool_reference":
            texts.append(f"(tool: {b.get('tool_name')})")
        elif b.get("type") != "tool_result":
            texts.append(json.dumps(b, ensure_ascii=False, indent=2))
    return texts


def _repeated(s: Session, kind: str, text: str) -> bool:
    return bool(s.items) and s.items[-1].kind == kind and s.items[-1].text == text


def _claude_you(s: Session, o: dict, text: str, files: list, when, queued: List[str]) -> None:
    """A message in your place: what you typed, a slash command, a ! command, or one sent by the app."""
    text = _CAVEAT.sub("", _REMINDER.sub("", text)).strip()
    tags = {m.group(1): m.group(2).strip() for m in _TAG.finditer(text)}
    if tags:
        rest = _TAG.sub("", text).strip()
        if "command-name" in tags:
            text = (tags["command-name"] + " " + tags.get("command-args", "")).strip()
            text += f"\n\n{rest}" if rest else ""
        elif "bash-input" in tags:
            text = "! " + tags["bash-input"]
        else:                       # the output of a slash command or a ! command
            out = _ANSI.sub("", "\n".join(v for k, v in tags.items() if k.endswith(("stdout", "stderr")) and v)
                            + "\n\n" + rest).strip()
            if out and not _repeated(s, "note", out):
                s.items.append(Item("note", out, when, who="Command output"))
            return
        if _repeated(s, "you", text):   # Claude Code can write a command twice: as your message and as a note
            return
    if not text and not files:
        return
    if re.fullmatch(r"\[Request interrupted by user[^\]]*\]", text):
        text = "(You stopped this turn.)"
    if text in queued:              # already shown when you sent it, while Claude was working
        queued.remove(text)
        return
    queued.clear()                  # a queued message comes before the next message that you type
    _add_you(s, Item("you", text, when, who=_claude_sender(o, text), files=files))


def read_claude(path: Path, s: Optional[Session] = None) -> Session:
    """Read into s, if given, so that what was read stays when a part of the file cannot be read."""
    s = Session() if s is None else s
    calls: Dict[str, Item] = {}
    queued: List[str] = []
    ai_title = custom = summary = ""
    for o in records(path, CLAUDE_SKIP):
        t = o.get("type")
        if t == "ai-title":
            ai_title = str(o.get("aiTitle") or ai_title)
            continue
        if t == "custom-title":
            custom = str(o.get("customTitle") or o.get("title") or custom)
            continue
        if t == "summary":
            summary = summary or str(o.get("summary") or "")
            continue
        if t not in ("user", "assistant", "system", "attachment"):
            continue
        when = parse_time(o.get("timestamp"))
        s.saw(when)
        s.folder = s.folder or str(o.get("cwd") or "")
        if not s.where:
            e = str(o.get("entrypoint") or "").lower()
            s.where = where(e, e.startswith("sdk") or "action" in e)
        if t == "system":
            if o.get("subtype") == "compact_boundary":
                s.items.append(Item("compacted", when=when))
            elif o.get("subtype") == "local_command" and isinstance(o.get("content"), str):
                _claude_you(s, o, o["content"], [], when, queued)      # a slash command, or its output
            continue
        if t == "attachment":
            a = o.get("attachment") if isinstance(o.get("attachment"), dict) else {}
            if a.get("type") == "queued_command":       # a message you sent while Claude was working
                files: list = []
                text = "\n\n".join(_claude_blocks(a.get("prompt"), files)).strip()
                if text or files:
                    queued.append(text)
                    sender = _claude_sender(a, text)
                    _add_you(s, Item("you", text, when, who=sender, files=files))
            continue
        msg = o.get("message") if isinstance(o.get("message"), dict) else {}
        content = msg.get("content")
        if t == "assistant":
            for b in content if isinstance(content, list) else [{"type": "text", "text": content}]:
                if not isinstance(b, dict):
                    continue
                k = b.get("type")
                if k == "text" and str(b.get("text") or "").strip():
                    s.items.append(Item("ai", str(b["text"]).strip(), when))
                elif k == "thinking" and str(b.get("thinking") or "").strip():
                    s.items.append(Item("think", str(b["thinking"]).strip(), when))
                elif k == "tool_use":
                    inp = b.get("input")
                    line, shown = describe(inp)
                    item = Item("tool", line, when, name=str(b.get("name") or "tool"), input=fields(inp, shown),
                                call=str(b.get("id") or ""))
                    calls[item.call] = item
                    s.items.append(item)
            continue
        if o.get("isMeta"):             # a note Claude Code added, not typed by you: only its pictures are shown
            files = []
            _claude_blocks(content, files)
            mine = next((i for i in reversed(s.items) if i.kind == "you"), None) if files else None
            if mine:
                mine.files += files         # the pictures you sent with a command (/review with a screenshot)
            continue
        files = []
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                item = calls.get(str(b.get("tool_use_id")))
                if item is not None:
                    out = b.get("content")
                    item.output = _ANSI.sub("", "\n".join(_claude_blocks(out, item.files)) if not isinstance(out, str)
                                            else out)
                    item.error = bool(b.get("is_error"))
        text = "\n\n".join(x for x in _claude_blocks(content, files) if x.strip())
        if o.get("isCompactSummary"):
            s.items.append(Item("summary", _REMINDER.sub("", text).strip(), when))
        elif text.strip() or files:
            _claude_you(s, o, text, files, when, queued)
    s.title = first_line(custom or ai_title or summary or s.first or "")
    return s


# ── Codex ─────────────────────────────────────────────────────────────────────

CODEX_SKIP = frozenset({"event_msg", "world_state", "token_usage_record", "inter_agent_communication_metadata",
                        "retained_context"})
# Text that Codex puts into your messages by itself (seen in real sessions): not shown.
CODEX_CONTEXT_TAGS = {"environment_context", "codex_internal_context", "goal_context", "guardian_tool_descriptions",
                      "recommended_plugins", "heartbeat", "skill", "user_instructions", "INSTRUCTIONS",
                      "collaboration_mode", "personality_spec", "external_codex_apps_open_page",
                      "external_codex_apps_writing_block_edits", "permissions", "image"}
CODEX_CONTEXT_STARTS = ("# AGENTS.md instructions", "## AGENTS.md instructions", "<permissions instructions>",
                        "</image>")
_OPEN_TAG = re.compile(r"\s*<([A-Za-z_][\w\-]*)[^>\n]*>")


def codex_helper(meta: dict) -> str:
    """For a session that Codex started itself: what it is ("" for your own sessions)."""
    src = meta.get("source")
    kind = str(meta.get("thread_source") or "")
    if kind == "guardian_review" or (isinstance(src, dict) and "guardian" in json.dumps(src)):
        return "automatic review"
    if meta.get("parent_thread_id") or kind == "subagent" or (isinstance(src, dict) and "subagent" in src):
        return "subagent"
    return ""


_REQUEST = re.compile(r"^## My request(?: for Codex)?:[ \t]*$", re.M)
_CONTEXT_HEADS = ("# Files mentioned by the user:", "# Files pasted by the user:", "# Applications mentioned by the user:",
                  "# In app browser:", "# Chrome tabs:", "## Referenced ChatGPT conversation:", "<in-app-browser-context")
_ATTACHED = re.compile(r"^# Files (?:mentioned|pasted) by the user:\s*$(.*?)(?=^# |\Z)", re.M | re.S)


def _codex_text(text: str) -> Optional[str]:
    """What to show of one part of a user message; None for context that Codex added."""
    request = _REQUEST.search(text) if text.lstrip().startswith(_CONTEXT_HEADS) else None
    if request:                     # Codex put context (files, browser tabs, a chat) above your words
        above, mine = text[:request.start()], text[request.end():].strip()
        chat = "## Referenced ChatGPT conversation:"
        files = re.findall(r"^## (.+?):", "".join(_ATTACHED.findall(above.split(chat)[0])), re.M)
        notes = ([f"(Files: {', '.join(files)})"] if files else []) + (["(With a ChatGPT conversation)"]
                                                                        if chat in above else [])
        return "\n".join(notes) + "\n\n" + mine if notes else mine
    if text.lstrip().startswith(CODEX_CONTEXT_STARTS):
        return None
    m = _OPEN_TAG.match(text)       # text in a tag: <environment_context>...</environment_context>
    if m:
        tag, inner = m.group(1), text[m.end():].rstrip()
        inner = (inner[:-len(f"</{tag}>")] if inner.endswith(f"</{tag}>") else inner).strip()
        if tag in CODEX_CONTEXT_TAGS:
            return None
        if tag == "turn_aborted":
            return "(You stopped this turn.)"
        if tag == "send_user_message_question_reply":
            return inner
    return text


def _codex_output(out, files: list) -> str:
    if isinstance(out, str):
        try:
            j = json.loads(out)
        except ValueError:
            return out
        if isinstance(j, dict) and isinstance(j.get("output"), str):
            return j["output"]
        return out
    if isinstance(out, list):
        texts = []
        for x in out:
            if isinstance(x, dict) and x.get("type") in ("input_text", "output_text", "text"):
                texts.append(str(x.get("text") or ""))
            elif isinstance(x, dict) and x.get("type") in ("input_image", "image"):
                f = decode_file(x.get("image_url"))
                if f:
                    files.append(f)
            else:
                texts.append(json.dumps(x, ensure_ascii=False, indent=2))
        return "\n".join(texts)
    return json.dumps(out, ensure_ascii=False, indent=2) if out is not None else ""


def codex_meta(path: Path) -> dict:
    """The first record of a Codex session: its id, folder, and the session that started it."""
    try:
        for o in records(path):
            p = o.get("payload")
            if o.get("type") != "session_meta" or not isinstance(p, dict):
                return {}
            return dict(p, timestamp=p.get("timestamp") or o.get("timestamp"))
    except Exception:  # noqa: BLE001 - a damaged file must not stop the others; its page says what is wrong
        pass
    return {}


def read_codex(path: Path, s: Optional[Session] = None) -> Session:
    """Read into s, if given, so that what was read stays when a part of the file cannot be read."""
    s = Session() if s is None else s
    calls: Dict[str, Item] = {}
    meta: dict = {}
    for o in records(path, CODEX_SKIP):
        t = o.get("type")
        p = o.get("payload") if isinstance(o.get("payload"), dict) else {}
        when = parse_time(o.get("timestamp"))
        s.saw(when)
        if t == "session_meta":
            if not meta:
                meta = p
                origin = str(p.get("originator") or "").lower()
                s.folder, s.where = str(p.get("cwd") or ""), where(origin, "exec" in origin or p.get("source") == "exec")
            continue
        if t == "compacted":
            s.items.append(Item("compacted", when=when))
            if isinstance(p.get("message"), str) and p["message"].strip():
                s.items.append(Item("summary", p["message"].strip(), when))
            continue
        if t != "response_item":
            continue
        kind = p.get("type")
        if kind == "message":
            role = p.get("role")
            texts, files = [], []
            for b in p.get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") in ("input_text", "output_text", "text"):
                    text = str(b.get("text") or "")
                    text = _codex_text(text) if role == "user" else text
                    if text and text.strip():
                        texts.append(text.strip())
                elif b.get("type") in ("input_image", "image"):
                    f = decode_file(b.get("image_url") or b.get("source"))
                    if f:
                        files.append(f)
            if role == "user" and (texts or files):
                _add_you(s, Item("you", "\n\n".join(texts), when, files=files))
            elif role == "assistant" and (texts or files):
                s.items.append(Item("ai", "\n\n".join(texts), when, files=files))
        elif kind == "reasoning":
            texts = [str(x.get("text") or "") for x in (p.get("summary") or []) + (p.get("content") or [])
                     if isinstance(x, dict) and str(x.get("text") or "").strip()]
            if texts:
                s.items.append(Item("think", "\n\n".join(texts).strip(), when))
        elif kind in ("function_call", "custom_tool_call", "local_shell_call", "web_search_call", "tool_search_call"):
            name = str(p.get("name") or {"local_shell_call": "shell", "web_search_call": "web search",
                                         "tool_search_call": "tool search"}.get(kind, "tool"))
            if isinstance(p.get("namespace"), str) and p["namespace"]:
                name = f"{p['namespace']}.{name}"
            raw = p.get("arguments") if kind in ("function_call", "tool_search_call") \
                else p.get("input") if kind == "custom_tool_call" else p.get("action")
            if isinstance(raw, str) and kind == "function_call":
                try:
                    raw = json.loads(raw)
                except ValueError:
                    pass
            line, shown = describe(raw)
            item = Item("tool", line, when, name=name, input=fields(raw, shown), call=str(p.get("call_id") or ""))
            if kind == "web_search_call":
                item.output = ""
            calls[item.call] = item
            s.items.append(item)
        elif kind in ("function_call_output", "custom_tool_call_output", "tool_search_output"):
            item = calls.get(str(p.get("call_id") or ""))
            if item is not None:
                out = p.get("output") if "output" in p else json.dumps(p.get("tools"), ensure_ascii=False, indent=2)
                item.output = _ANSI.sub("", _codex_output(out, item.files))
        elif kind == "image_generation_call":
            f = decode_file({"media_type": "image/png", "data": p.get("result")})
            if f:
                s.items.append(Item("ai", str(p.get("revised_prompt") or ""), when, files=[f]))
    s.title = first_line(s.first)
    return s
