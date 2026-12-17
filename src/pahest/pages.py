"""Web pages: a start page, a page for each app with its sessions, and a page for each session.

The pages work offline, straight from the disk. They load nothing from the internet. Text from
sessions is always escaped, so nothing in a session can run in the browser.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import signal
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
TOP = "Your AI sessions"                # the start page


@dataclass
class Job:
    """One session page to make."""
    app: str
    path: str                       # the transcript
    page: str                       # the page, from the top folder: pages/<app>/<id>.html
    raw: str                        # the link from the page to the transcript
    title: str = ""                 # the name the app gave the session, if it keeps one apart
    parent: str = ""                # the page of the session that started this one
    children: List[Tuple[str, str]] = field(default_factory=list)   # (page, label): sessions this one started
    calls: Dict[str, str] = field(default_factory=dict)             # tool call id -> page of the subagent it started
    place: str = ""                 # where the transcript is (or was) in your home folder: ~/.claude/...
    out: str = ""                   # the top folder of the pages
    reuse: str = ""                 # the previous backup, if there is one: see _write()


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


def _home(text: str) -> str:
    """Paths in the home folder written short: ~/projects/app."""
    return text.replace(str(Path.home()) + os.sep, "~" + os.sep)


def count(n: int, word: str) -> str:
    return f"{n:,} {word}{'s' if n != 1 else ''}"


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)[:120] or "session"


def _write(path: Path, data, same: Optional[Path] = None) -> None:
    """Write a file in one step (two workers can write the same picture at the same time). If `same`, the
    file in the previous backup, has the same bytes, the new file is a clone of it: it then takes no more
    disk space. Most pages do not change from one backup to the next."""
    data = data.encode("utf-8") if isinstance(data, str) else data
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        cloned = bool(same) and same.stat().st_size == len(data) and same.read_bytes() == data and backup.clone(same, tmp)
    except OSError:
        cloned = False
    if not cloned:
        tmp.write_bytes(data)
    os.replace(tmp, path)


def _save(job: Job, rel: str, data) -> None:
    _write(Path(job.out, rel), data, Path(job.reuse, rel) if job.reuse else None)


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

def _files(files: List[Tuple[bytes, str]], job: Job) -> str:
    """Pictures and documents: saved once each (named by their content), shown or linked."""
    parts = []
    for data, ext in files:
        name = f"{hashlib.sha256(data).hexdigest()[:20]}.{ext}"
        if not Path(job.out, "pages", "files", name).exists():
            _save(job, f"pages/files/{name}", data)
        if ext == "pdf":
            parts.append(f'<a class="doc" href="../files/{name}">Document ({ext.upper()})</a>')
        else:
            parts.append(f'<a href="../files/{name}"><img src="../files/{name}" alt="picture" loading="lazy"></a>')
    return f'<div class="files">{"".join(parts)}</div>' if parts else ""


def conversation(job: Job, s: Session) -> str:
    html: List[str] = []
    ai_name = apps.AI[job.app]
    side = ""                       # a heading is shown each time the speaker changes
    for it in s.items:
        t = f'<span class="t">{when(it.when, date=False)}</span>' if it.when else ""
        if it.kind == "you":
            html.append(f'<div class="msg you{" auto" if it.who else ""}"><div class="who">{esc(it.who or "You")}{t}'
                        f'</div><div class="text">{esc(it.text)}</div>{_files(it.files, job)}</div>')
            side = "you"
            continue
        if it.kind in ("ai", "think", "tool") and side != "ai":
            html.append(f'<div class="who ai">{ai_name}{t}</div>')
            side = "ai"
        if it.kind == "ai":
            html.append(f'<div class="msg ai">{markdown.to_html(it.text)}{_files(it.files, job)}</div>')
        elif it.kind == "think":
            html.append(f'<details class="think"><summary>Thinking</summary><div class="text">{esc(it.text)}</div>'
                        '</details>')
        elif it.kind == "tool":
            err = ' <span class="err">error</span>' if it.error else ""
            res = "" if it.output is None else (f'<div class="label">Result</div><pre>{esc(it.output)}</pre>'
                                                if it.output.strip() else '<div class="label">No output</div>')
            call = f'<pre>{esc(it.input)}</pre>' if it.input.strip() else ""
            html.append(f'<details class="tool"><summary><b>{esc(it.name)}</b> {esc(_home(it.text))}{err}</summary>'
                        f'{call}{res}{_files(it.files, job)}</details>')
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


def session_page(job: Job, s: Session, title: str, error: str) -> str:
    name = apps.NAMES[job.app]
    span = when(s.started)
    if s.ended and s.started and s.ended != s.started:
        span += " – " + when(s.ended, date=when(s.ended).split(",")[0] != when(s.started).split(",")[0])
    body = conversation(job, s) or '<p class="meta">This session has no messages.</p>'
    facts = " · ".join(esc(x) for x in (span, short_path(s.folder), s.where) if x)
    if "<details" in body:
        facts += ' · <button type="button" id="expand">Expand all</button>'
    head = [f'<nav><a href="../../index.html">{TOP}</a> › <a href="../../{job.app}.html">{name}</a></nav>',
            f'<h1>{esc(title)}</h1><p class="meta">{facts}</p>']
    if job.parent:
        head.append(f'<p class="meta">Started by <a href="../../{job.parent}">another session</a>.</p>')
    if error:
        head.append(f'<p class="problem">Pahest could not read all of this session: {esc(error)}</p>')
    tail = ""
    if job.children:
        links = "".join(f'<li><a href="../../{p}">{esc(label)}</a></li>' for p, label in job.children)
        tail = f'<h2>Sessions this one started ({len(job.children)})</h2><ul class="children">{links}</ul>'
    tail += f'<p class="foot">The file of this session: <a href="{attr(job.raw)}">{esc(job.place)}</a></p>'
    return layout(f"{title} · {name}", "\n".join(head) + f'\n<div class="conv">\n{body}\n</div>\n' + tail, "../../")


def _worth_listing(s: Session) -> bool:
    """A session with something in it: not only a command such as /clear."""
    return any(i.kind in ("ai", "think", "tool") or (i.kind == "you" and not i.text.startswith("/")) for i in s.items)


def _reason(e: Exception) -> str:
    if isinstance(e, OSError):
        return str(e.args[0] if len(e.args) == 1 else e.strerror or e)
    return f"{type(e).__name__}: {e}"


def render(job: Job) -> dict:
    """Read one transcript and write its page. Runs in a worker process; returns what the lists need.
    A session that cannot be read, or whose page cannot be made, gets a page that says why."""
    path, error = Path(job.path), ""
    try:
        s = read_codex(path) if job.app == "codex" else read_claude(path)
    except Exception as e:  # noqa: BLE001 - one bad session must not stop the others
        s, error = Session(), _reason(e)
    title = job.title or s.title or ("Subagent" if job.parent else "Untitled session")
    try:
        page = session_page(job, s, title, error)
    except Exception as e:  # noqa: BLE001
        error = f"the page could not be made: {_reason(e)}"
        page = session_page(job, Session(), title, error)
    _save(job, job.page, page)
    listed = not job.parent and (bool(error) or _worth_listing(s))
    return {"app": job.app, "page": job.page, "title": title, "listed": listed,
            "started": s.started.isoformat() if s.started else "", "ended": s.ended.isoformat() if s.ended else "",
            "folder": s.folder, "where": s.where, "first": s.first[:300], "error": error}


# ── the lists ─────────────────────────────────────────────────────────────────

def list_page(app: str, rows: List[dict]) -> str:
    rows = sorted(rows, key=lambda r: r["ended"] or r["started"], reverse=True)
    groups: Dict[str, List[str]] = {}
    for r in rows:
        last = parse_time(r["ended"] or r["started"])
        local = last.astimezone() if last else None
        month = f"{local:%B %Y}" if local else "No date"
        folder = short_path(r["folder"])
        sub = [folder, r["where"] if app != "claude-desktop" else "", "could not be read in full" if r["error"] else ""]
        search = " ".join([r["title"], folder, r["first"]]).lower()
        groups.setdefault(month, []).append(
            f'<li data-s="{attr(search)}"><a href="{attr(r["page"])}"><span class="title">{esc(r["title"])}</span>'
            f'<span class="t">{f"{local.day} {local:%b, %H:%M}" if local else ""}</span></a>'
            f'<div class="sub">{esc(" · ".join(x for x in sub if x))}</div></li>')
    body = "".join(f'<section><h2>{esc(m)}</h2><ul class="list">{"".join(items)}</ul></section>'
                   for m, items in groups.items())
    name = apps.NAMES[app]
    return layout(name, f'<nav><a href="index.html">{TOP}</a> › {name}</nav><h1>{name}</h1>'
                        f'<p class="meta">{count(len(rows), "session")}</p>'
                        '<input id="q" type="search" placeholder="Search titles, folders and first messages" autofocus>'
                        f'{body}<p id="none" class="meta" hidden>No session matches your search.</p>', "")


def index_page(counts: Dict[str, dict], note: str) -> str:
    cards = []
    for app, c in counts.items():
        last = when(parse_time(c["last"]))
        cards.append(f'<a class="app" href="{app}.html"><b>{apps.NAMES[app]}</b>'
                     f'<span>{count(c["sessions"], "session")}</span><span class="t">Last: {esc(last)}</span></a>')
    body = "".join(cards) or f'<p>No sessions found. {esc(apps.WHERE)}</p>'
    return layout(TOP, f'<h1>{TOP}</h1><p class="meta">{esc(note)}</p>'
                                      f'<div class="apps">{body}</div>'
                                      f'<p class="foot">Made by <a href="{HOME_URL}">Pahest</a> {__version__}</p>', "")


# ── everything ────────────────────────────────────────────────────────────────

def plan(places: apps.Places, out: Path, reuse: Optional[Path] = None) -> List[Job]:
    found = apps.find_sessions(places)
    pages: List[str] = []                               # the page of each session: each one has its own
    by_id: Dict[Tuple[str, str], str] = {}
    taken = set()
    for f in found:
        base = f"pages/{f.app}/{_safe(f.id)}"
        page, n = f"{base}.html", 2
        while page in taken:
            page, n = f"{base}-{n}.html", n + 1
        pages.append(page)
        taken.add(page)
        by_id.setdefault((f.app, f.id), page)
    children: Dict[Tuple[str, str], List[Tuple[str, str]]] = {}
    calls: Dict[Tuple[str, str], Dict[str, str]] = {}      # for a session and all its subagents
    for f, page in zip(found, pages):
        if f.parent and (f.app, f.parent) in by_id:
            label = f.title + (f", {when(f.when)}" if f.when else "")
            children.setdefault((f.app, f.parent), []).append((page, label))
            if f.call:
                calls.setdefault((f.app, f.parent), {})[f.call] = page
    return [Job(f.app, str(f.path), page, _link(out / page, f.path, out), title=f.title, place=places.place(f.path),
                parent=by_id.get((f.app, f.parent), "") if f.parent else "",
                children=children.get((f.app, f.id), []), calls=calls.get((f.app, f.parent or f.id), {}),
                out=str(out), reuse=str(reuse or ""))
            for f, page in zip(found, pages)]


def _worker() -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)    # Ctrl+C goes to the main process, which stops the workers


def _file_size(job: Job) -> int:
    try:
        return os.path.getsize(job.path)
    except OSError:
        return 0


def build(out: Path, places: apps.Places, note: str, progress: Optional[Callable[[int, int], None]] = None,
          reuse: Optional[Path] = None, workers: Optional[int] = None) -> Dict[str, dict]:
    """Make every page in `out`. `reuse`: the previous backup, whose files are cloned where they are the same.
    Returns, for each app with sessions: the number of sessions, the newest message, and why sessions
    could not be read in full."""
    jobs = sorted(plan(places, out, reuse), key=_file_size, reverse=True)  # the largest first: workers end together
    workers = workers or min(8, os.cpu_count() or 1)
    results: List[dict] = []
    tick = progress or (lambda done, total: None)
    if workers > 1 and len(jobs) > 20:
        pool = ProcessPoolExecutor(workers, initializer=_worker)
        try:
            futures = [pool.submit(render, j) for j in jobs]
            for fut in as_completed(futures):
                results.append(fut.result())
                tick(len(results), len(jobs))
        except BaseException:       # Ctrl+C: stop at once, but let the workers end the page they are on
            stop = signal.signal(signal.SIGINT, signal.SIG_IGN)
            try:
                pool.shutdown(wait=True, cancel_futures=True)
            finally:
                signal.signal(signal.SIGINT, stop)
            raise
        pool.shutdown()
    else:
        for j in jobs:
            results.append(render(j))
            tick(len(results), len(jobs))
    (out / "assets").mkdir(parents=True, exist_ok=True)
    for name in ("style.css", "pahest.js"):
        shutil.copyfile(ASSETS / name, out / "assets" / name)
    counts: Dict[str, dict] = {}
    for app in apps.NAMES:
        mine = [r for r in results if r["app"] == app]
        rows = [r for r in mine if r["listed"]]
        if rows:
            _write(out / f"{app}.html", list_page(app, rows))
            counts[app] = {"sessions": len(rows), "last": max(r["ended"] or r["started"] for r in rows),
                           "errors": [r["error"] for r in mine if r["error"]]}
    _write(out / "index.html", index_page(counts, note))
    return counts
