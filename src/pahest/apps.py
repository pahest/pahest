"""The AI apps: where they keep their files, what a backup copies, and where the sessions are."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from .transcripts import codex_helper, codex_meta, parse_time

# The apps, by the short name that Pahest uses for files: the name of the app, and the name of its AI.
NAMES = {"claude-code": "Claude Code", "codex": "Codex", "claude-desktop": "Cowork"}
AI = {"claude-code": "Claude", "codex": "Codex", "claude-desktop": "Claude"}
WHERE = ("Pahest looks for Claude Code in ~/.claude, Codex in ~/.codex, and Cowork in the folder of the "
         "Claude desktop app.")
# The Claude desktop app's folder, from the home folder.
DESKTOP = "Library/Application Support/Claude" if sys.platform == "darwin" else ".config/Claude"


@dataclass(frozen=True)
class Places:
    """The folders of the apps: on this computer, or in a backup (its files/ folder has the layout of a home folder)."""
    claude: Path          # Claude Code: ~/.claude, or $CLAUDE_CONFIG_DIR
    claude_json: Path     # Claude Code's settings: ~/.claude.json
    codex: Path           # Codex: ~/.codex, or $CODEX_HOME
    desktop: Path         # the Claude desktop app
    home: Path            # the home folder, or the files/ folder of a backup

    def place(self, path: Path) -> str:
        """Where a file is, or was, in the home folder: ~/.claude/projects/..."""
        try:
            return "~/" + path.relative_to(self.home).as_posix()
        except ValueError:
            return str(path)


def on_this_computer() -> Places:
    home = Path.home()
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    claude = Path(config).expanduser() if config else home / ".claude"
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser()
    return Places(claude, claude / ".claude.json" if config else home / ".claude.json", codex, home / DESKTOP, home)


def in_backup(files: Path) -> Places:
    return Places(files / ".claude", files / ".claude.json", files / ".codex", files / DESKTOP, files)


# What a backup copies: the sessions, and the files that go with them (prompt history, plans, pictures,
# settings, skills). Never logins (.credentials.json, auth.json), caches, logs or installed programs.
COPIED = (
    ("claude-code", "claude", ("projects", "history.jsonl", "plans", "todos", "file-history", "paste-cache",
                               "settings.json", "CLAUDE.md", "keybindings.json", "skills", "agents", "commands",
                               "output-styles", "hooks")),
    ("claude-code", "claude_json", ("",)),
    ("codex", "codex", ("sessions", "archived_sessions", "session_index.jsonl", "history.jsonl", "attachments",
                        "generated_images", "visualizations", "memories", ".chatgpt-projects", "config.toml",
                        "AGENTS.md", "rules", "skills", "prompts", "automations")),
    ("claude-desktop", "desktop", ("local-agent-mode-sessions", "claude-code-sessions", "claude_desktop_config.json")),
)


def copied(src: Places, dst: Places) -> Iterator[Tuple[str, Path, Path]]:
    """(app, file or folder on this computer, its place in the backup) for everything a backup copies."""
    for app, attr, names in COPIED:
        a, b = getattr(src, attr), getattr(dst, attr)
        for name in names:
            yield app, (a / name if name else a), (b / name if name else b)


# ── sessions ──────────────────────────────────────────────────────────────────

@dataclass
class Found:
    app: str              # claude-code | codex | claude-desktop
    path: Path            # the transcript
    id: str               # the name of its page (plan() adds -2 when two sessions have one id)
    parent: str = ""      # the transcript of the session that started this one (a subagent)
    title: str = ""       # the name the app keeps for it apart from the transcript, or what a subagent was for
    call: str = ""        # a Claude Code subagent: the id of the tool call that started it
    when: Optional[datetime] = None


def _claude_sessions(app: str, root: Path, pattern: str) -> List[Found]:
    """Claude Code keeps a session in <project>/<id>.jsonl, and its subagents in <project>/<id>/subagents/."""
    out = []
    for f in sorted(root.glob(pattern)):
        if "subagents" in f.parts[len(root.parts):]:
            continue
        out.append(Found(app, f, f.stem))
        for sub in sorted((f.parent / f.stem / "subagents").glob("*.jsonl")):
            try:
                meta = json.loads(sub.with_suffix(".meta.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                meta = {}
            meta = meta if isinstance(meta, dict) else {}
            out.append(Found(app, sub, f"{f.stem}-{sub.stem}", parent=str(f), call=str(meta.get("toolUseId") or ""),
                             title=str(meta.get("description") or meta.get("agentType") or "Subagent")))
    return out


def _codex_sessions(codex: Path) -> List[Found]:
    """Codex keeps a session in sessions/YYYY/MM/DD/rollout-<time>-<id>.jsonl, often compressed (.jsonl.zst).
    The same session can be in archived_sessions/ too, or both plain and compressed: the newest copy is used."""
    newest: Dict[str, Path] = {}
    for folder in ("sessions", "archived_sessions"):
        for f in (codex / folder).glob("**/rollout-*.jsonl*"):
            if f.name.endswith((".jsonl", ".jsonl.zst")):
                key = f.name.split(".jsonl")[0]
                try:
                    if key not in newest or f.stat().st_mtime > newest[key].stat().st_mtime:
                        newest[key] = f
                except OSError:
                    continue
    titles = _codex_titles(codex)
    metas = {key: codex_meta(f) for key, f in newest.items()}
    largest: Dict[str, Tuple[int, Path]] = {}     # session id -> its largest file: Codex can write two with one id
    for key, f in newest.items():
        sid = str(metas[key].get("id") or "")
        try:
            size = f.stat().st_size
        except OSError:
            size = 0
        if sid and (sid not in largest or size > largest[sid][0]):
            largest[sid] = (size, f)
    out = []
    for key, f in sorted(newest.items()):
        meta = metas[key]
        sid = str(meta.get("id") or "")
        helper = codex_helper(meta)
        parent = str(largest.get(str(meta.get("parent_thread_id") or ""), (0, ""))[1]) if helper else ""
        out.append(Found("codex", f, key, parent=parent, title=titles.get(sid) or helper.capitalize(),
                         when=parse_time(meta.get("timestamp"))))
    return out


def find_sessions(p: Places) -> List[Found]:
    # Cowork, in the Claude desktop app, keeps Claude Code sessions deeper in its own folder.
    return (_claude_sessions("claude-code", p.claude / "projects", "*/*.jsonl") + _codex_sessions(p.codex)
            + _claude_sessions("claude-desktop", p.desktop / "local-agent-mode-sessions", "**/*.jsonl"))


def _codex_titles(codex: Path) -> Dict[str, str]:
    """The names Codex gave its sessions (the newest name of each)."""
    titles: Dict[str, str] = {}
    try:
        with open(codex / "session_index.jsonl", encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, dict) and o.get("id") and o.get("thread_name"):
                    titles[str(o["id"])] = str(o["thread_name"])
    except OSError:
        pass
    return titles
