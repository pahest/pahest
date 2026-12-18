"""Copying files: into a backup, and from a backup into a folder (restore).

On an APFS disk (every Mac) a copy is made as a clone: it is complete and independent, but it shares
disk space with the original until one of them changes. So a backup of 10 GB of sessions takes almost
no extra space while the apps still have the same files.
"""
from __future__ import annotations

import ctypes
import errno
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import apps

STAMP = re.compile(r"^\d{4}-\d\d-\d\d-\d\d-\d\d-\d\d$")
SKIP = {".DS_Store", "node_modules", "__pycache__", ".venv"}


@dataclass
class Stats:
    files: int = 0
    bytes: int = 0
    problems: List[str] = field(default_factory=list)
    tick: Optional[Callable[["Stats"], None]] = None     # told about the progress, every 200 files

    def add(self, other: "Stats") -> None:
        self.files += other.files
        self.bytes += other.bytes
        self.problems += other.problems


_clonefile = None


def clone(src: Path, dst: Path) -> bool:
    """An APFS clone of a file (macOS). False where clones are not possible."""
    global _clonefile
    if _clonefile is None:
        _clonefile = False
        if sys.platform == "darwin":
            try:
                fn = ctypes.CDLL(None, use_errno=True).clonefile
                fn.argtypes, fn.restype = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32], ctypes.c_int
                _clonefile = fn
            except (OSError, AttributeError):
                pass
    if not _clonefile:
        return False
    if _clonefile(os.fsencode(str(src)), os.fsencode(str(dst)), 0) == 0:
        return True
    e = ctypes.get_errno()
    if e in (errno.EXDEV, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL, errno.ENOSYS):
        return False
    raise OSError(e, os.strerror(e), str(src))


def copy_file(src: Path, dst: Path, stats: Stats) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    size = src.stat().st_size
    if not clone(src, dst):
        shutil.copy2(src, dst)
    stats.files += 1
    stats.bytes += size
    if stats.tick and stats.files % 200 == 0:
        stats.tick(stats)


def copy_tree(src: Path, dst: Path, stats: Stats, avoid: Optional[Path] = None) -> None:
    """Copy a file, or a folder with everything in it. Links are followed (some people link their
    skills or settings from elsewhere), but never in a loop and never into `avoid` (the backups)."""
    if not src.exists():
        return
    if src.is_file():
        _copy_one(src, dst, stats)
        return
    seen = set()

    def cannot_read(e: OSError) -> None:
        stats.problems.append(f"{e.filename}: {e.strerror or e}")
    for folder, dirs, names in os.walk(src, onerror=cannot_read, followlinks=True):
        real = os.path.realpath(folder)
        st = os.stat(folder)
        if (st.st_dev, st.st_ino) in seen or (avoid and (real + os.sep).startswith(str(avoid) + os.sep)):
            dirs[:] = []
            continue
        seen.add((st.st_dev, st.st_ino))
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        rel = os.path.relpath(folder, src)
        for name in sorted(names):
            if name not in SKIP:
                _copy_one(Path(folder, name), dst / rel / name, stats)


def _copy_one(src: Path, dst: Path, stats: Stats) -> None:
    try:
        if src.is_file():
            copy_file(src, dst, stats)
    except FileNotFoundError:
        pass                        # the app deleted it while it was copied
    except OSError as e:
        stats.problems.append(f"{src}: {e.strerror or e}")


# ── backups ───────────────────────────────────────────────────────────────────

def backups(root: Path) -> List[Path]:
    """The finished backups in a folder, oldest first."""
    if not root.is_dir():
        return []
    return sorted(d for d in root.iterdir() if STAMP.match(d.name) and (d / "files").is_dir())


def overlaps_apps(folder: Path) -> Optional[Path]:
    """The app folder that `folder` is in, or that is in `folder`. Pahest never writes in the folders of the
    apps, and a folder for backups must not hold them (the backup would then leave them out)."""
    real = os.path.realpath(folder)
    p = apps.on_this_computer()
    for app in (p.claude, p.codex, p.desktop):
        a = os.path.realpath(app)
        if real == a or real.startswith(a + os.sep) or a.startswith(real.rstrip(os.sep) + os.sep):
            return app
    return None


def make(root: Path, work: Path, previous: Optional[Path],
         progress: Optional[Callable[[str, Stats], None]] = None) -> Tuple[Dict[str, Stats], Stats]:
    """Copy the apps' files into work/files. Files that the apps deleted since the `previous` backup are
    kept: they are copied from it. Returns what was copied for each app, and what was kept."""
    src, dst = apps.on_this_computer(), apps.in_backup(work / "files")
    copied: Dict[str, Stats] = {}
    for app, a, b in apps.copied(src, dst):
        stats = copied.setdefault(app, Stats(tick=(lambda st, app=app: progress(app, st)) if progress else None))
        copy_tree(a, b, stats, avoid=root.resolve())
    kept = Stats()
    if previous:
        old = previous / "files"
        moved = _codex_names(dst.codex)
        for folder, _dirs, names in os.walk(old):
            for name in names:
                rel = Path(folder, name).relative_to(old)
                if not (work / "files" / rel).exists() and name.split(".jsonl")[0] not in moved:
                    _copy_one(Path(folder, name), work / "files" / rel, kept)
    return copied, kept


def _codex_names(codex: Path) -> set:
    """The Codex sessions in a backup, by name. Codex moves old sessions to archived_sessions/ and compresses
    them (.jsonl.zst): such a session is not deleted, so its old file is not kept."""
    return {f.name.split(".jsonl")[0] for folder in ("sessions", "archived_sessions")
            for f in (codex / folder).glob("**/rollout-*.jsonl*")}


def readme(folder: Path, stamp: str, version: str, name: str) -> None:
    """name: what to type in `pahest restore NAME` for this backup."""
    made = datetime.strptime(stamp, "%Y-%m-%d-%H-%M-%S")
    (folder / "README.txt").write_text(
        f"A backup of your AI sessions, made by Pahest {version} on {made:%d %B %Y at %H:%M}.\n\n"
        "index.html  Open it in a browser to read your sessions.\n"
        "files/      Exact copies of the apps' files, in the same folders as in your home folder:\n"
        "            .claude and .claude.json (Claude Code), .codex (Codex),\n"
        f"            {apps.DESKTOP} (the Claude desktop app).\n"
        "            In Finder, press Cmd+Shift+. to see the folders whose names start with a dot.\n"
        "pages/      The page of each session. The other .html files and assets/ are part of the web pages too.\n\n"
        f"To copy the files into a new folder:  pahest restore {name} FOLDER\n", encoding="utf-8")


def restore(backup: Path, target: Path) -> Stats:
    stats = Stats()
    copy_tree(backup / "files", target, stats)
    return stats
