"""The command line: pahest [view | backup | restore]."""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import sys
import tempfile
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from . import __version__, apps, backup, pages

DEFAULT_FOLDER = "~/pahest-backups"
HELP = f"""\
Pahest shows your sessions with Claude Code, Codex and the Claude desktop app in your browser,
and makes backups of them. It only reads the apps' files and never goes online.

commands:
  pahest                         show your sessions in the browser (nothing is saved)
  pahest backup [FOLDER]         save a backup in FOLDER (default: {DEFAULT_FOLDER})
  pahest restore [BACKUP FOLDER] copy the files of a backup into a new FOLDER;
                                 without BACKUP, list the backups
"""


def _size(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit == "bytes" else f"{n:,.1f} {unit}"
        n /= 1000
    return ""


def _seconds(t0: float) -> str:
    s = int(time.time() - t0)
    return f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"


def _progress(done: int, total: int) -> None:
    if sys.stdout.isatty():
        print(f"\r  Making the pages: {done:,} of {total:,} sessions", end="" if done < total else "\n", flush=True)


def _make_pages(out: Path, places: apps.Places, note: str, previous: Optional[Path] = None) -> dict:
    t0 = time.time()
    counts = pages.build(out, places, note, _progress, previous=previous)
    if counts:
        found = " and ".join(f"{c['sessions']:,} {apps.AGENTS[a]}" for a, c in counts.items())
        print(f"  Made the pages of {found} sessions in {_seconds(t0)}.")
    errors = sum(c["errors"] for c in counts.values())
    if errors:
        print(f"  {errors:,} sessions could not be read in full; their pages say why.")
    return counts


def _stop_on_signals() -> None:
    """Closing the Terminal window (SIGHUP) or `kill` (SIGTERM) end the run like Ctrl+C, so it cleans up."""
    def stop(*_):
        raise KeyboardInterrupt
    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if sig is not None:
            signal.signal(sig, stop)


def _remove_old_views() -> None:
    """Pages of earlier `pahest` runs that could not clean up (the computer was turned off, for example)."""
    for d in Path(tempfile.gettempdir()).glob("pahest-view-*"):
        try:
            os.kill(int((d / ".pid").read_text()), 0)
        except (OSError, ValueError):
            shutil.rmtree(d, ignore_errors=True)


def view() -> int:
    if not sys.stdin.isatty():
        print("pahest shows your sessions until you press Enter, so it needs a terminal. "
              "To keep the pages, make a backup: pahest backup")
        return 2
    _remove_old_views()
    folder = Path(tempfile.mkdtemp(prefix="pahest-view-")).resolve()
    (folder / ".pid").write_text(str(os.getpid()))
    _stop_on_signals()
    try:
        print(f"Pahest {__version__}: reading your sessions. Nothing is saved.")
        counts = _make_pages(folder, apps.on_this_computer(),
                             f"Read from this computer on {pages.when(datetime.now().astimezone())}. "
                             "These pages are temporary: they are deleted when you close Pahest.")
        if not counts:
            print("No sessions found. Pahest looks for Claude Code in ~/.claude, Codex in ~/.codex and the Claude "
                  "desktop app in its own folder.")
            return 1
        url = (folder / "index.html").as_uri()
        webbrowser.open(url)
        print(f"\nOpened in your browser: {url}")
        input("Press Enter to close. The pages are then deleted. ")
    except (KeyboardInterrupt, EOFError):
        print()
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    print("Closed. The temporary pages are deleted.")
    return 0


def make_backup(target: str) -> int:
    root = Path(target).expanduser().resolve()
    app = backup.inside_apps(root)
    if app:
        print(f"Pahest cannot save backups in {root}: it is in {app}, where an app keeps its own files. "
              f"Choose another folder, for example {DEFAULT_FOLDER}.")
        return 2
    t0 = time.time()
    stamp = datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
    folder = root / stamp
    work = root / f".{stamp}-in-progress"
    os.umask(0o077)
    try:
        root.mkdir(parents=True, exist_ok=True)
        for old in root.glob(".*-in-progress"):         # left by a run that was stopped
            shutil.rmtree(old, ignore_errors=True)
        work.mkdir()
        free = shutil.disk_usage(root).free
    except OSError as e:
        print(f"Pahest cannot write in {root}: {e.strerror or e}")
        return 2
    _stop_on_signals()
    try:
        print(f"Pahest {__version__}: saving a backup in {pages.short_path(str(folder))}")
        copied = backup.make(root, work)
        kept = copied.pop("kept")
        total = backup.Stats()
        for name, st in copied.items():
            total.add(st)
            if st.files:
                print(f"  Copied {name + ':':<16}{st.files:>7,} files {_size(st.bytes):>9}")
        if kept.files:
            print(f"  Kept {kept.files:,} files that the apps deleted, from the previous backup.")
        total.add(kept)
        if not total.files:
            print("Found nothing to back up. Pahest looks for Claude Code in ~/.claude, Codex in ~/.codex and the "
                  "Claude desktop app in its own folder.")
            shutil.rmtree(work, ignore_errors=True)
            return 1
        previous = backup.backups(root)
        _make_pages(work, apps.in_backup(work / "files"), f"Backup of {pages.when(datetime.now())}.",
                    previous[-1] if previous else None)
        backup.readme(work, stamp, __version__)
        work.rename(folder)
    except KeyboardInterrupt:
        shutil.rmtree(work, ignore_errors=True)
        print("\nStopped. Nothing was saved.")
        return 130
    except OSError as e:
        shutil.rmtree(work, ignore_errors=True)
        print(f"\nThe backup stopped: {e}. Nothing was saved.")
        return 1
    for p in total.problems[:10]:
        print(f"  Could not copy {p}")
    if len(total.problems) > 10:
        print(f"  … and {len(total.problems) - 10:,} more files could not be copied.")
    used = max(0, free - shutil.disk_usage(root).free)
    print(f"Done in {_seconds(t0)}. It takes {_size(used)} of new disk space"
          + (": most files are clones, which share space with the originals." if total.new_space < total.bytes else "."))
    print(f"\nOpen your sessions: {(folder / 'index.html').as_uri()}")
    return 1 if total.problems else 0


def restore(name: Optional[str], target: Optional[str]) -> int:
    root = Path(DEFAULT_FOLDER).expanduser()
    if not name:
        found = backup.backups(root)
        if not found:
            print(f"No backups in {root}.")
            return 0
        print(f"Backups in {root}:")
        for b in reversed(found):
            print(f"  {b.name}")
        print(f"\nTo copy the files of one into a new folder:  pahest restore {found[-1].name} ~/restored")
        return 0
    if not target:
        print(f"Give the folder to copy into, for example:  pahest restore {name} ~/restored")
        return 2
    source = Path(name).expanduser()
    if not (source / "files").is_dir():
        source = root / name
    if not (source / "files").is_dir():
        print(f"{name} is not a Pahest backup. Run  pahest restore  to see your backups.")
        return 2
    dest = Path(target).expanduser().resolve()
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        print(f"{dest} is not empty. Give a new or empty folder, so that nothing in it is replaced.")
        return 2
    t0 = time.time()
    st = backup.restore(source, dest)
    for p in st.problems[:10]:
        print(f"  Could not copy {p}")
    print(f"Copied {st.files:,} files ({_size(st.bytes)}) into {dest} in {_seconds(t0)}.")
    print("The folder has the layout of a home folder: .claude is Claude Code, .codex is Codex,\n"
          f"{apps.DESKTOP} is the Claude desktop app. To use a session again, copy its file\n"
          "to the same place in your home folder.")
    return 1 if st.problems else 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="pahest", usage="pahest [backup [FOLDER] | restore [BACKUP FOLDER]]",
                                 description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"pahest {__version__}")
    ap.add_argument("command", nargs="?", default="view", choices=["view", "backup", "restore"],
                    help=argparse.SUPPRESS)
    ap.add_argument("args", nargs="*", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.command == "view" and not a.args:
        return view()
    if a.command == "backup" and len(a.args) <= 1:
        return make_backup(a.args[0] if a.args else DEFAULT_FOLDER)
    if a.command == "restore" and len(a.args) <= 2:
        return restore(*(a.args + [None, None])[:2])
    ap.error("too many arguments")
    return 2
