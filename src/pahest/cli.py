"""The command line: pahest, pahest backup, pahest restore."""
from __future__ import annotations

import difflib
import os
import shlex
import shutil
import signal
import sys
import tempfile
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from . import __version__, apps, backup, pages

DEFAULT_FOLDER = "~/pahest-backups"
HELP = f"""\
Pahest shows your sessions with Claude Code, Codex and the Claude desktop app in your browser,
and makes backups of them. It only reads the apps' files and never goes online.

  pahest                          show your sessions in the browser (nothing is saved)
  pahest backup                   save a backup in {DEFAULT_FOLDER}
  pahest backup FOLDER            save a backup in FOLDER
  pahest restore                  list your backups
  pahest restore FOLDER           list the backups in another FOLDER
  pahest restore BACKUP FOLDER    copy the files of a backup into a new FOLDER
  pahest --version                show the version of Pahest"""


def _short(path) -> str:
    return pages.short_path(str(path))


def _size(n: float) -> str:
    if n < 1000:
        return f"{n:,.0f} bytes"
    for unit in ("KB", "MB"):
        n /= 1000
        if n < 1000:
            return f"{n:,.1f} {unit}"
    return f"{n / 1000:,.1f} GB"


def _seconds(t0: float) -> str:
    s = int(time.time() - t0)
    return f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"


def _status(text: str) -> None:
    """A line that the next one replaces (only in a terminal)."""
    if sys.stdout.isatty():
        print(f"\r\033[K  {text}", end="", flush=True)


def _done_status() -> None:
    if sys.stdout.isatty():
        print("\r\033[K", end="", flush=True)


def _make_pages(out: Path, places: apps.Places, note: str, reuse: Optional[Path] = None) -> Dict[str, dict]:
    """Make the pages, and print the number of sessions of each app and the sessions that could not be read."""
    counts = pages.build(out, places, note, lambda done, total: _status(f"Making the pages: {done:,} of {total:,}"),
                         reuse)
    _done_status()
    for app, c in counts.items():
        print(f"  {apps.NAMES[app]:<14}{pages.count(c['sessions'], 'session'):>14}")
    errors = [e for c in counts.values() for e in c["errors"]]
    if errors:
        common = max(set(errors), key=errors.count)
        if len(errors) == 1:
            print(f"  1 session could not be read in full: {common}.")
        else:
            print(f"  {len(errors):,} sessions could not be read in full. Their pages say why"
                  + (f", for example: {common}." if errors.count(common) > 1 else "."))
    return counts


def _stop_on_signals() -> None:
    """Closing the Terminal window (SIGHUP) or `kill` (SIGTERM) end the run like Ctrl+C, so it cleans up."""
    def stop(*_):
        raise KeyboardInterrupt
    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if sig is not None:
            signal.signal(sig, stop)


def _running(folder: Path) -> bool:
    """For a folder named ...-<process id>-...: is that process still running?"""
    try:
        os.kill(int(folder.name.split("-")[2]), 0)
    except (OSError, ValueError, IndexError):
        return False
    return True


def view() -> int:
    if not sys.stdin.isatty():
        print("Pahest shows your sessions until you press Enter, so it needs a terminal. "
              "To keep the pages, make a backup: pahest backup")
        return 2
    for old in Path(tempfile.gettempdir()).glob("pahest-view-*"):     # left by a run that could not clean up
        if not _running(old):
            shutil.rmtree(old, ignore_errors=True)
    folder = Path(tempfile.mkdtemp(prefix=f"pahest-view-{os.getpid()}-")).resolve()
    _stop_on_signals()
    try:
        print("Reading your sessions. Nothing is saved.")
        counts = _make_pages(folder, apps.on_this_computer(),
                             f"Read from this computer on {pages.when(datetime.now().astimezone())}. "
                             "These pages are deleted when you close Pahest.")
        if not counts:
            print(f"No sessions found. {apps.WHERE}")
            return 1
        url = (folder / "index.html").as_uri()
        webbrowser.open(url)
        print(f"\nOpened in your browser: {url}")
        input("Press Enter to close. The pages are then deleted. ")
    except (KeyboardInterrupt, EOFError):
        print()
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    print("Closed.")
    return 0


def _new_stamp(root: Path) -> str:
    """The name of a new backup: the date and time. Two backups in the same second: the second one waits."""
    while True:
        stamp = datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
        if not (root / stamp).exists():
            return stamp
        time.sleep(1)


def make_backup(target: str) -> int:
    root = Path(target).expanduser().resolve()
    app = backup.overlaps_apps(root)
    if app:
        print(f"Pahest cannot save backups in {_short(root)}: an app keeps its own files in {_short(app)}. "
              f"Choose a folder only for backups, for example {DEFAULT_FOLDER}.")
        return 2
    here = apps.on_this_computer()
    if not any(a.exists() for _, a, _ in apps.copied(here, here)):
        print(f"Found nothing to back up. {apps.WHERE}")
        return 1
    t0 = time.time()
    work = root / f".in-progress-{os.getpid()}"     # the name has the process id: see _running()
    os.umask(0o077)
    try:
        root.mkdir(parents=True, exist_ok=True)
        for old in root.glob(".in-progress-*"):         # left by a run that was stopped
            if old == work or not _running(old):
                shutil.rmtree(old, ignore_errors=True)
        work.mkdir()
        free = shutil.disk_usage(root).free
    except OSError as e:
        print(f"Pahest cannot write in {_short(root)}: {e.strerror or e}")
        return 2
    _stop_on_signals()
    previous = (backup.backups(root) or [None])[-1]
    stamp = _new_stamp(root)
    try:
        print(f"Saving a backup in {_short(root / stamp)}")
        copied, kept = backup.make(root, work, previous,
                                   lambda app, st: _status(f"Copying {apps.NAMES[app]}: {st.files:,} files"))
        _done_status()
        total = backup.Stats()
        for st in list(copied.values()) + [kept]:
            total.add(st)
        if not total.files:
            print(f"Found nothing to back up. {apps.WHERE}")
            shutil.rmtree(work, ignore_errors=True)
            return 1
        _make_pages(work, apps.in_backup(work / "files"), f"Backup of {pages.when(datetime.now())}.", previous)
        if kept.files:
            print(f"  Kept {pages.count(kept.files, 'file')} that the apps deleted, from the previous backup.")
        if (root / stamp).exists():                     # another backup took this name while this one ran
            stamp = _new_stamp(root)
        backup.readme(work, stamp, __version__, _name(root / stamp))
        work.rename(root / stamp)
    except KeyboardInterrupt:
        shutil.rmtree(work, ignore_errors=True)
        print("\nStopped. Nothing was saved.")
        return 130
    except OSError as e:
        shutil.rmtree(work, ignore_errors=True)
        print(f"\nThe backup stopped: {e.strerror or e}. Nothing was saved.")
        return 1
    for p in total.problems[:10]:
        print(f"  Could not copy {_short(p)}")
    if len(total.problems) > 10:
        print(f"  … and {len(total.problems) - 10:,} more files could not be copied.")
    used = max(0, free - shutil.disk_usage(root).free)
    print(f"Done in {_seconds(t0)}. It uses {_size(used)} of new disk space.")
    print(f"\nOpen your sessions: {(root / stamp / 'index.html').as_uri()}")
    return 1 if total.problems else 0


def _name(folder: Path) -> str:
    """What to type in `pahest restore NAME` for this backup."""
    if folder.parent.resolve() == Path(DEFAULT_FOLDER).expanduser().resolve():
        return folder.name
    return shlex.quote(_short(folder)) if " " in str(folder) else _short(folder)


def _list(root: Path) -> int:
    found = backup.backups(root)
    if not found:
        print(f"No backups in {_short(root)}. Type  pahest backup  to make one.")
        return 0
    print(f"Backups in {_short(root)}:")
    for b in reversed(found):
        print(f"  {b.name}")
    print(f"\nTo copy the files of one into a new folder:  pahest restore {_name(found[-1])} ~/restored")
    return 0


def restore(name: Optional[str], target: Optional[str]) -> int:
    root = Path(DEFAULT_FOLDER).expanduser()
    if not name:
        return _list(root)
    source = Path(name).expanduser()
    if not (source / "files").is_dir():
        if not target and backup.backups(source):     # a folder of backups, on another disk for example
            return _list(source)
        source = root / name
    if not (source / "files").is_dir():
        print(f"{name} is not a Pahest backup. Type  pahest restore  to see your backups.")
        return 2
    if not target:
        print(f"Give the folder to copy into, for example:  pahest restore {name} ~/restored")
        return 2
    dest = Path(target).expanduser().resolve()
    app = backup.overlaps_apps(dest)
    if app:
        print(f"Pahest cannot copy into {_short(dest)}: an app keeps its own files in {_short(app)}. "
              "Give a new folder, for example ~/restored. Then copy the files that you need yourself.")
        return 2
    if os.path.commonpath([dest, source.resolve()]) == str(source.resolve()):
        print("Pahest does not write in a backup. Give a new folder outside it.")
        return 2
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        print(f"{_short(dest)} is not empty. Give a new or empty folder, so that nothing in it is replaced.")
        return 2
    t0 = time.time()
    st = backup.restore(source, dest)
    for p in st.problems[:10]:
        print(f"  Could not copy {_short(p)}")
    folders = ", ".join(f"{rel} ({name})" for rel, name in ((".claude", "Claude Code"), (".codex", "Codex"),
                                                           (apps.DESKTOP, "Claude desktop app")) if (dest / rel).exists())
    print(f"Copied {pages.count(st.files, 'file')} ({_size(st.bytes)}) into {_short(dest)} in {_seconds(t0)}: "
          f"{folders}.\n"
          "To see these folders in Finder, press Cmd+Shift+. (their names start with a dot).\n"
          "To use a session again, copy its file to the same place in your home folder. The end of each\n"
          "session page shows that place.")
    return 1 if st.problems else 0


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return view()
    command, rest = args[0], args[1:]
    if command in ("help", "--help", "-h") or "--help" in rest or "-h" in rest:
        print(HELP)
        return 0
    if command == "--version":
        print(f"pahest {__version__}")
        return 0
    options = [w for w in rest if w.startswith("-")]
    if command in ("backup", "restore") and options:
        print(f'Pahest has no option "{options[0]}".  Type  pahest help  to see the commands.')
        return 2
    if command == "backup" and len(rest) <= 1:
        return make_backup(rest[0] if rest else DEFAULT_FOLDER)
    if command == "restore" and len(rest) <= 2:
        return restore(*(rest + [None, None])[:2])
    if command in ("backup", "restore"):
        example = {"backup": '"/Volumes/My Disk/pahest-backups"', "restore": 'BACKUP "/Volumes/My Disk/restored"'}
        print(f"Too many words after  pahest {command}.  If a folder name has a space, put quotes around it, "
              f"for example:  pahest {command} {example[command]}")
        return 2
    guess = difflib.get_close_matches(command, ["backup", "restore", "help"], 1)
    print(f'Pahest has no command "{command}".' + (f" Did you mean  pahest {guess[0]}?" if guess else "")
          + "  Type  pahest help  to see the commands.")
    return 2
