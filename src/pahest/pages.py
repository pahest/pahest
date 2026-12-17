"""Web pages: a start page, a page for each app with its sessions, and a page for each session.

The pages work offline, straight from the disk. They load nothing from the internet. Text from
sessions is always escaped, so nothing in a session can run in the browser.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import urllib.parse
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import HOME_URL, __version__, apps, backup, markdown
from .markdown import attr, esc
from .transcripts import Session, parse_time, read_claude, read_codex

ASSETS = Path(__file__).with_name("assets")
AI_NAME = {"claude-code": "Claude", "codex": "Codex", "claude-desktop": "Claude"}


@dataclass
class Job:
    """One session page to make."""
    agent: str
    path: str                       # the transcript
    page: str                       # the page, from the top folder: pages/<agent>/<id>.html
    raw: str                        # the link from the page to the transcript
    title: str = ""                 # the name the app gave the session, if it keeps one apart
    parent: str = ""                # the page of the session that started this one
    children: List[Tuple[str, str]] = field(default_factory=list)   # (page, label): sessions this one started
    calls: Dict[str, str] = field(default_factory=dict)             # tool call id -> page of the subagent it started
    previous: str = ""              # the previous backup: its pages and pictures are reused when they are the same


# ── small helpers ─────────────────────────────────────────────────────────────

def when(dt: Optional[datetime], date: bool = True) -> str:
    """Local time: "18 Dec 2026, 10:04", or "10:04"."""
    if not dt:
        return ""
    try:
        dt = dt.astimezone()
    except (OverflowError, ValueError, OSError):
        return ""
    return f"{dt.day} {dt:%b %Y, %H:%M}" if date else f"{dt:%H:%M}"


def short_path(path: str) -> str:
    home = str(Path.home())
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def _count(n: int, word: str) -> str:
    return f"{n:,} {word}{'s' if n != 1 else ''}"


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)[:120] or "session"


def _write(path: Path, data, same: Optional[Path] = None) -> None:
    """Write a file. If `same` (the file in the previous backup) has the same bytes, the file is a clone of
    it: it then takes no more disk space."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = data.encode("utf-8") if isinstance(data, str) else data
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        if same and same.is_file() and same.stat().st_size == len(data) and same.read_bytes() == data:
            backup.copy_file(same, tmp, backup.Stats())
        else:
            tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _link(page: Path, target: Path, top: Path) -> str:
    """A link from a page to a file: relative inside the top folder (a backup can be moved), else absolute."""
    try:
        target.resolve().relative_to(top.resolve())
    except ValueError:
        return target.resolve().as_uri()
    return urllib.parse.quote(os.path.relpath(target.resolve(), page.resolve().parent))


def layout(title: str, body: str, up: str) -> str:
    """A whole page. `up`: the way from the page to the top folder ("" or "../../")."""
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(title)}</title><link rel="stylesheet" href="{up}assets/style.css"></head>\n'
            f'<body><main>\n{body}\n</main><script src="{up}assets/pahest.js"></script></body></html>\n')


# ── a session page ────────────────────────────────────────────────────────────

def _files(files: List[Tuple[bytes, str]], out: Path, previous: str) -> str:
    """Pictures and documents: saved once each (named by their content), shown or linked."""
    parts = []
    for data, ext in files:
        name = f"{hashlib.sha256(data).hexdigest()[:20]}.{ext}"
        path = out / "pages" / "files" / name
        if not path.exists():
            _write(path, data, Path(previous, "pages", "files", name) if previous else None)
        if ext == "pdf":
            parts.append(f'<a class="doc" href="../files/{name}">Document ({ext.upper()})</a>')
        else:
            parts.append(f'<a href="../files/{name}"><img src="../files/{name}" alt="picture" loading="lazy"></a>')
    return f'<div class="files">{"".join(parts)}</div>' if parts else ""


def conversation(job: Job, s: Session, out: Path) -> str:
    html: List[str] = []
    ai_name = AI_NAME[job.agent]
    side = ""                       # a heading is shown each time the speaker changes
    for it in s.items:
        t = f'<span class="t">{when(it.when, date=False)}</span>' if it.when else ""
        if it.kind == "you":
            html.append(f'<div class="msg you{" auto" if it.who else ""}"><div class="who">{esc(it.who or "You")}{t}'
                        f'</div><div class="text">{esc(it.text)}</div>{_files(it.files, out, job.previous)}</div>')
            side = "you"
            continue
        if it.kind in ("ai", "think", "tool") and side != "ai":
            html.append(f'<div class="who ai">{ai_name}{t}</div>')
            side = "ai"
        if it.kind == "ai":
            html.append(f'<div class="msg ai">{markdown.to_html(it.text)}{_files(it.files, out, job.previous)}</div>')
        elif it.kind == "think":
            html.append(f'<details class="think"><summary>Thinking</summary><div class="text">{esc(it.text)}</div>'
                        '</details>')
        elif it.kind == "tool":
            err = ' <span class="err">error</span>' if it.error else ""
            res = "" if it.output is None else (f'<div class="label">Result</div><pre>{esc(it.output)}</pre>'
                                                if it.output.strip() else '<div class="label">No output</div>')
            html.append(f'<details class="tool"><summary><b>{esc(it.who)}</b> {esc(it.text)}{err}</summary>'
                        f'<pre>{esc(it.input)}</pre>{res}{_files(it.files, out, job.previous)}</details>')
            if it.call in job.calls:
                html.append(f'<a class="subagent" href="../../{job.calls[it.call]}">Open this subagent\'s session →</a>')
        elif it.kind == "note":
            html.append(f'<div class="note"><div class="who">{esc(it.who)}{t}</div><pre>{esc(it.text)}</pre></div>')
            side = ""
        elif it.kind == "summary":
            html.append(f'<details class="think"><summary>Summary of the earlier conversation</summary>'
                        f'{markdown.to_html(it.text)}</details>')
        elif it.kind == "compacted":
            html.append('<div class="cut">The conversation was compacted here: from this point the AI saw a summary '
                        'instead of the earlier messages.</div>')
            side = ""
    return "\n".join(html)


def session_page(job: Job, s: Session, title: str, error: str, out: Path) -> str:
    agent = apps.AGENTS[job.agent]
    span = when(s.started)
    if s.ended and s.started and s.ended != s.started:
        same_day = s.ended.astimezone().date() == s.started.astimezone().date()
        span += " – " + when(s.ended, date=not same_day)
    facts = [span, short_path(s.folder), f"branch {s.branch}" if s.branch and s.branch != "HEAD" else "", s.model,
             s.where]
    raw = Path(job.path).name
    head = [f'<nav><a href="../../index.html">Pahest</a> › <a href="../../{job.agent}.html">{agent}</a></nav>',
            f"<h1>{esc(title)}</h1>",
            f'<p class="meta">{" · ".join(esc(x) for x in facts if x)}</p>',
            f'<p class="meta">Transcript file: <a href="{attr(job.raw)}">{esc(raw)}</a>'
            f' · <button type="button" id="expand">Expand all</button></p>']
    if job.parent:
        head.append(f'<p class="meta">A subagent. <a href="../../{job.parent}">Open the session that started it</a>.</p>')
    if error:
        head.append(f'<p class="problem">Pahest could not read all of this session: {esc(error)}</p>')
    body = conversation(job, s, out) or '<p class="meta">This session has no messages.</p>'
    tail = ""
    if job.children:
        links = "".join(f'<li><a href="../../{p}">{esc(label)}</a></li>' for p, label in job.children)
        tail = f'<h2>Sessions this one started ({len(job.children)})</h2><ul class="children">{links}</ul>'
    return layout(f"{title} · {agent}", "\n".join(head) + f'\n<div class="conv">\n{body}\n</div>\n' + tail, "../../")


def _worth_listing(s: Session) -> bool:
    """A session with something in it: not only a command such as /clear."""
    return any(i.kind in ("ai", "think", "tool") or (i.kind == "you" and not i.text.startswith("/")) for i in s.items)


def render(job: Job, out: str) -> dict:
    """Read one transcript and write its page. Runs in a worker process; returns what the lists need."""
    path, top, error = Path(job.path), Path(out), ""
    try:
        s = read_codex(path) if job.agent == "codex" else read_claude(path)
    except Exception as e:  # noqa: BLE001 - one bad session must not stop the others
        s, error = Session(), f"{type(e).__name__}: {e}"
    title = job.title or s.title or ("Subagent" if job.parent else "Untitled session")
    _write(top / job.page, session_page(job, s, title, error, top), Path(job.previous, job.page) if job.previous else None)
    return {"agent": job.agent, "page": job.page, "title": title, "listed": not job.parent,
            "started": s.started.isoformat() if s.started else "", "ended": s.ended.isoformat() if s.ended else "",
            "prompts": s.prompts, "empty": not _worth_listing(s), "folder": s.folder, "where": s.where,
            "first": s.first[:300], "error": error}


# ── the lists ─────────────────────────────────────────────────────────────────

def list_page(agent: str, rows: List[dict], where: str) -> str:
    rows = sorted(rows, key=lambda r: r["ended"] or r["started"], reverse=True)
    groups: Dict[str, List[str]] = {}
    for r in rows:
        last = parse_time(r["ended"] or r["started"])
        month = f"{last.astimezone():%B %Y}" if last else "No date"
        sub = [short_path(r["folder"]), _count(r["prompts"], "message"), r["where"],
               "could not be read in full" if r["error"] else ""]
        search = " ".join([r["title"], r["folder"], r["first"]]).lower()
        groups.setdefault(month, []).append(
            f'<li data-s="{attr(search)}"><a href="{attr(r["page"])}"><span class="title">{esc(r["title"])}</span>'
            f'<span class="t">{when(last)}</span></a><div class="sub">{esc(" · ".join(x for x in sub if x))}</div></li>')
    body = "".join(f'<section><h2>{esc(m)}</h2><ul class="list">{"".join(items)}</ul></section>'
                   for m, items in groups.items())
    name = apps.AGENTS[agent]
    return layout(name, f'<nav><a href="index.html">Pahest</a> › {name}</nav><h1>{name}</h1>'
                        f'<p class="meta">{_count(len(rows), "session")} · from {esc(short_path(where))}</p>'
                        '<input id="q" type="search" placeholder="Search titles, folders and first messages" autofocus>'
                        f'{body}<p id="none" class="meta" hidden>No session matches your search.</p>', "")


def index_page(counts: Dict[str, dict], note: str) -> str:
    cards = []
    for agent, c in counts.items():
        last = when(parse_time(c["last"]))
        cards.append(f'<a class="app" href="{agent}.html"><b>{apps.AGENTS[agent]}</b>'
                     f'<span>{_count(c["sessions"], "session")}</span><span class="t">last: {esc(last)}</span></a>')
    body = "".join(cards) or '<p>No sessions found. Pahest looks for Claude Code in ~/.claude, Codex in ~/.codex ' \
                             'and the Claude desktop app in its own folder.</p>'
    return layout("Your AI sessions", f'<h1>Your AI sessions</h1><p class="meta">{esc(note)}</p>'
                                      f'<div class="apps">{body}</div>'
                                      f'<p class="foot">Made by <a href="{HOME_URL}">Pahest</a> {__version__}</p>', "")


# ── everything ────────────────────────────────────────────────────────────────

def plan(places: apps.Places, out: Path, previous: Optional[Path] = None) -> List[Job]:
    found = apps.find_sessions(places)
    titles = apps.codex_titles(places)
    page = {(f.agent, f.id): f"pages/{f.agent}/{_safe(f.id)}.html" for f in found}
    children: Dict[Tuple[str, str], List[Tuple[str, str]]] = {}
    calls: Dict[Tuple[str, str], Dict[str, str]] = {}
    for f in found:
        if f.parent and (f.agent, f.parent) in page:
            label = f.label + (f", {when(f.when)}" if f.when else "")
            children.setdefault((f.agent, f.parent), []).append((page[(f.agent, f.id)], label))
            if f.call:
                calls.setdefault((f.agent, f.parent), {})[f.call] = page[(f.agent, f.id)]
    jobs = []
    for f in found:
        key = (f.agent, f.id)
        has_parent = (f.agent, f.parent) in page
        title = titles.get(f.id, "") if f.agent == "codex" else ""
        jobs.append(Job(f.agent, str(f.path), page[key], _link(out / page[key], f.path, out),
                        title=title or (f.label if has_parent else ""),
                        parent=page[(f.agent, f.parent)] if has_parent else "",
                        children=children.get(key, []), calls=calls.get((f.agent, f.parent or f.id), {}),
                        previous=str(previous or "")))
    return jobs


def _size(job: Job) -> int:
    try:
        return os.path.getsize(job.path)
    except OSError:
        return 0


def build(out: Path, places: apps.Places, note: str, progress: Optional[Callable[[int, int], None]] = None,
          workers: Optional[int] = None, previous: Optional[Path] = None) -> Dict[str, dict]:
    """Make every page in `out`. Returns, for each app with sessions: the number of sessions, the newest
    message, and the sessions that could not be read in full. `previous`: the previous backup, whose
    pages and pictures are reused (as clones) where they are the same."""
    jobs = sorted(plan(places, out, previous), key=_size, reverse=True)   # the largest first: workers end together
    workers = workers or min(8, os.cpu_count() or 1)
    results: List[dict] = []
    tick = progress or (lambda done, total: None)
    if workers > 1 and len(jobs) > 20:
        with ProcessPoolExecutor(workers) as pool:
            futures = [pool.submit(render, j, str(out)) for j in jobs]
            for fut in as_completed(futures):
                results.append(fut.result())
                tick(len(results), len(jobs))
    else:
        for j in jobs:
            results.append(render(j, str(out)))
            tick(len(results), len(jobs))
    for name in ("style.css", "pahest.js"):
        (out / "assets").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ASSETS / name, out / "assets" / name)
    counts: Dict[str, dict] = {}
    for agent in apps.AGENTS:
        mine = [r for r in results if r["agent"] == agent]
        rows = [r for r in mine if r["listed"] and not r["empty"]]
        if not rows:
            continue
        live = apps.on_this_computer()          # where the app keeps the sessions (a backup copied them from there)
        root = {"claude-code": live.claude, "codex": live.codex, "claude-desktop": live.desktop}[agent]
        _write(out / f"{agent}.html", list_page(agent, rows, str(root)))
        counts[agent] = {"sessions": len(rows), "last": max(r["ended"] or r["started"] for r in rows),
                         "errors": sum(1 for r in mine if r["error"])}
    _write(out / "index.html", index_page(counts, note))
    return counts

