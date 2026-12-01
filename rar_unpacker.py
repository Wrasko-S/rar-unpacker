#!/usr/bin/env python3
"""RAR Unpacker: finds RAR sets in folders, verifies them against .sfv and extracts them with 7-Zip.

Made by Wrasko Games - Discord: https://discord.gg/nkxkg4PWa
Released under the MIT License (see LICENSE).

Usage:
  python rar_unpacker.py                 extracts the folders listed in config.json
  python rar_unpacker.py "D:\\Folder"     extracts a specific folder (drag-and-drop onto the .bat works too)
  python rar_unpacker.py --test ...      shows what would happen, without extracting anything
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zlib
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_FILE = HERE / "config.json"
STATE_FILE = HERE / "unpacked.json"
LOG_FILE = HERE / "log.txt"

DEFAULT_CONFIG = {
    "roots": [],
    "sevenzip": "",
    "destination": "same",       # "same" = same folder as the rar files, "subfolder" = own subfolder per set
    "check_sfv": True,
    "after_success": "keep",     # "keep", "move" (to _rar_done) or "delete"
    "exclude_dirs": ["#recycle", "#snapshot", "@eaDir", "@Recycle", "@Recently-Snapshot",
                     "$RECYCLE.BIN", "System Volume Information", "_rar_done"],
}

RE_PART = re.compile(r"^(?P<base>.+)\.part(?P<num>\d+)\.rar$", re.I)
RE_OLD = re.compile(r"^(?P<base>.+)\.(?P<letter>[r-z])(?P<num>\d{2,3})$", re.I)
TMP_PREFIX = ".unpacker_tmp_"


# ---------------------------------------------------------------- logging
def log(msg=""):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}" if msg else ""
    print(msg, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def size_txt(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024


# ---------------------------------------------------------------- config / state
def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE, encoding="utf-8") as f:
            cfg.update(json.load(f))
    return cfg


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state):
    tmp = STATE_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1, ensure_ascii=False)
    os.replace(tmp, STATE_FILE)


def find_7zip(cfg):
    candidates = [cfg.get("sevenzip") or "", shutil.which("7z") or "", shutil.which("7z.exe") or "",
                  r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return None


# ---------------------------------------------------------------- finding sets
class RarSet:
    def __init__(self, folder, base, volumes, style):
        self.folder = folder          # Path
        self.base = base              # name without extension, e.g. "2d1"
        self.volumes = volumes        # list of file names in the right order, first volume first
        self.style = style            # "old" (.rar + .r00), "part" (.part01.rar) or "single"
        self.problems = []

    @property
    def first(self):
        return self.folder / self.volumes[0]

    def total_size(self):
        return sum((self.folder / v).stat().st_size for v in self.volumes)


def old_index(letter, num):
    # .r00-.r99, then .s00-.s99 etc. Three digits (.r000) are used as-is.
    if len(num) == 3:
        return int(num)
    return (ord(letter.lower()) - ord("r")) * 100 + int(num)


def find_sets_in_dir(folder, filenames):
    sets = []
    by_lower = {n.lower(): n for n in filenames}

    # New-style names: name.part01.rar, name.part02.rar ...
    parts = {}
    for n in filenames:
        m = RE_PART.match(n)
        if m:
            parts.setdefault(m["base"].lower(), []).append((int(m["num"]), n, m["base"]))
    for key, items in parts.items():
        items.sort()
        s = RarSet(folder, items[0][2], [n for _, n, _ in items], "part")
        nums = [num for num, _, _ in items]
        if nums[0] != 1:
            s.problems.append(f"first volume (part1) is missing, first found is part{nums[0]}")
        missing = sorted(set(range(1, nums[-1] + 1)) - set(nums))
        if missing:
            s.problems.append("missing volume " + ", ".join(f"part{x}" for x in missing[:10]))
        sets.append(s)

    # Old-style names: name.rar + name.r00, name.r01 ... and plain single .rar files
    for n in filenames:
        low = n.lower()
        if not low.endswith(".rar") or RE_PART.match(n):
            continue
        base = n[:-4]
        vols = []
        for other in filenames:
            m = RE_OLD.match(other)
            if m and m["base"].lower() == base.lower():
                vols.append((old_index(m["letter"], m["num"]), other))
        vols.sort()
        s = RarSet(folder, base, [n] + [v for _, v in vols], "old" if vols else "single")
        if vols:
            idx = [i for i, _ in vols]
            missing = sorted(set(range(0, idx[-1] + 1)) - set(idx))
            if missing:
                s.problems.append(f"missing {len(missing)} volume(s), e.g. "
                                  + ", ".join(f".r{x:02d}" if x < 100 else f"no. {x}" for x in missing[:5]))
        sets.append(s)

    # Leftovers: .r00 files without a .rar
    covered = {v.lower() for s in sets for v in s.volumes}
    orphans = {}
    for n in filenames:
        m = RE_OLD.match(n)
        if m and n.lower() not in covered and m["letter"].lower() == "r":
            orphans.setdefault(m["base"], []).append(n)
    for base, vols in orphans.items():
        if f"{base}.rar".lower() not in by_lower:
            s = RarSet(folder, base, sorted(vols), "old")
            s.problems.append(f"{base}.rar (first volume) is missing")
            sets.append(s)
    return sets


def find_sets(root, cfg):
    exclude = {d.lower() for d in cfg["exclude_dirs"]}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if d.lower() not in exclude and not d.startswith(TMP_PREFIX))
        if any(f.lower().endswith((".rar", ".r00")) for f in filenames):
            yield from find_sets_in_dir(Path(dirpath), sorted(filenames))


# ---------------------------------------------------------------- SFV
def find_sfv(s):
    preferred = s.folder / f"{s.base}.sfv"
    if preferred.exists():
        return preferred
    first = s.volumes[0].lower()
    for p in s.folder.glob("*.sfv"):
        entries = parse_sfv(p)
        if first in {k.lower() for k in entries}:
            return p
    return None


def parse_sfv(path):
    entries = {}
    try:
        with open(path, encoding="latin-1") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith(";"):
                    continue
                name, _, crc = line.rpartition(" ")
                if name and re.fullmatch(r"[0-9a-fA-F]{8}", crc):
                    entries[name.strip()] = crc.lower()
    except OSError:
        pass
    return entries


def crc32_file(path):
    crc = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(8 * 1024 * 1024)
            if not chunk:
                break
            crc = zlib.crc32(chunk, crc)
    return f"{crc & 0xFFFFFFFF:08x}"


def check_sfv(s, sfv):
    entries = parse_sfv(sfv)
    if not entries:
        return [f"{sfv.name} could not be read"]
    vols = {v.lower() for v in s.volumes}
    errors = []
    base = s.base.lower()
    listed = [(n, c) for n, c in entries.items()
              if n.lower() in vols or n.lower().startswith(base + ".")]
    for i, (name, crc) in enumerate(listed, 1):
        p = s.folder / name
        if not p.exists():
            errors.append(f"{name} is missing (listed in {sfv.name})")
            continue
        print(f"\r  Checking {sfv.name}: {i}/{len(listed)}  {name:<40}", end="", flush=True)
        actual = crc32_file(p)
        if actual != crc:
            errors.append(f"{name} is damaged (CRC {actual}, should be {crc})")
    print("\r" + " " * 80 + "\r", end="", flush=True)
    return errors


# ---------------------------------------------------------------- extraction
def unique_target(path):
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    i = 2
    while True:
        cand = path.with_name(f"{stem} ({i}){suffix}")
        if not cand.exists():
            return cand
        i += 1


def move_tree(src, dest):
    """Move the contents of src into dest. If a file with the same size already exists, the old one is kept."""
    moved, skipped = [], []
    for item in sorted(src.iterdir()):
        target = dest / item.name
        if item.is_dir() and target.is_dir():
            m, s = move_tree(item, target)
            moved += m
            skipped += s
            continue
        if target.exists():
            if item.is_file() and target.is_file() and item.stat().st_size == target.stat().st_size:
                skipped.append(target)
                continue
            target = unique_target(target)
        shutil.move(str(item), str(target))
        moved.append(target)
    return moved, skipped


def extract(s, cfg, sevenzip):
    dest = s.folder / s.base if cfg["destination"] == "subfolder" else s.folder
    dest.mkdir(parents=True, exist_ok=True)
    tmp = s.folder / f"{TMP_PREFIX}{s.base}"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()

    cmd = [sevenzip, "x", str(s.first), f"-o{tmp}", "-y", "-pNO_PASSWORD", "-bsp1", "-bso0"]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE)
    err = proc.stderr.decode("utf-8", "replace").strip() if proc.stderr else ""

    if proc.returncode not in (0, 1):
        shutil.rmtree(tmp, ignore_errors=True)
        reason = {2: "archive error", 7: "command line error", 8: "not enough memory", 255: "aborted"}.get(proc.returncode, "unknown error")
        if "password" in err.lower():
            reason = "the archive is password protected"
        return False, f"7-Zip failed ({proc.returncode}: {reason})" + (f"\n    {err.splitlines()[-1]}" if err else "")

    moved, skipped = move_tree(tmp, dest)
    shutil.rmtree(tmp, ignore_errors=True)
    note = f"{len(moved)} file(s) extracted to {dest}"
    if skipped:
        note += f", {len(skipped)} already existed and were skipped"
    if proc.returncode == 1:
        note += " (7-Zip gave a warning)"
        return "warning", note
    return True, note


def after_success(s, cfg, sfv):
    action = cfg["after_success"]
    files = [s.folder / v for v in s.volumes] + ([sfv] if sfv else [])
    if action == "move":
        done = s.folder / "_rar_done"
        done.mkdir(exist_ok=True)
        for f in files:
            if f.exists():
                shutil.move(str(f), str(unique_target(done / f.name)))
        return f"rar files moved to {done}"
    if action == "delete":
        for f in files:
            if f.exists():
                f.unlink()
        return "rar files deleted"
    return None


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Extract RAR sets with 7-Zip")
    ap.add_argument("folders", nargs="*", help="Folders to go through (otherwise roots in config.json is used)")
    ap.add_argument("--test", action="store_true", help="Show what would happen, without extracting")
    ap.add_argument("--again", action="store_true", help="Extract again even if the set was extracted before")
    args = ap.parse_args()

    cfg = load_config()
    roots = args.folders or cfg["roots"]
    if not roots:
        log("No folders given. Add them to \"roots\" in config.json, or drag a folder onto start.bat.")
        return 1

    sevenzip = find_7zip(cfg)
    if not sevenzip and not args.test:
        log("7-Zip not found. Install it from 7-zip.org, or put the path to 7z.exe in \"sevenzip\" in config.json.")
        return 1

    state = load_state()
    count = {"ok": 0, "skip": 0, "fail": 0, "done_before": 0}
    started = time.time()
    log("")
    log(f"=== RAR Unpacker {'(test, nothing is extracted) ' if args.test else ''}started ===")

    for root in roots:
        if not Path(root).is_dir():
            log(f"Folder not found: {root}")
            continue
        log(f"Scanning {root}")
        for s in find_sets(root, cfg):
            key = str(s.first)
            label = f"{s.folder}\\{s.volumes[0]}" if os.name == "nt" else str(s.first)
            if s.problems:
                log(f"[INCOMPLETE] {label}: " + "; ".join(s.problems))
                count["skip"] += 1
                continue
            size = s.total_size()
            if key in state and state[key].get("size") == size and not args.again:
                count["done_before"] += 1
                continue

            log(f"[SET] {label}  ({len(s.volumes)} volume(s), {size_txt(size)})")

            sfv = find_sfv(s) if cfg["check_sfv"] else None
            if sfv:
                errors = check_sfv(s, sfv)
                if errors:
                    log(f"  Skipped, {sfv.name} shows errors:")
                    for e in errors[:10]:
                        log(f"    {e}")
                    if len(errors) > 10:
                        log(f"    ... and {len(errors) - 10} more")
                    count["fail"] += 1
                    continue
                log(f"  {sfv.name}: all volumes are intact")

            dest_root = s.folder
            free = shutil.disk_usage(dest_root).free
            if free < size * 1.05:
                log(f"  Skipped: not enough space ({size_txt(free)} free, needs about {size_txt(size)})")
                count["skip"] += 1
                continue

            if args.test:
                log("  Would be extracted")
                count["ok"] += 1
                continue

            ok, note = extract(s, cfg, sevenzip)
            if not ok:
                log(f"  ERROR: {note}")
                count["fail"] += 1
                continue
            log(f"  OK: {note}")
            state[key] = {"size": size, "time": datetime.now().isoformat(timespec="seconds")}
            save_state(state)
            if ok is True:
                extra = after_success(s, cfg, sfv)
                if extra:
                    log(f"  {extra}")
            count["ok"] += 1

    mins = (time.time() - started) / 60
    log(f"=== Done in {mins:.1f} min: {count['ok']} extracted{' (test)' if args.test else ''}, "
        f"{count['fail']} failed, {count['skip']} skipped, {count['done_before']} already extracted ===")
    return 0 if count["fail"] == 0 else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        log("Aborted.")
        sys.exit(130)
