"""--heavy-size SIZE --split CHUNK: cut every file bigger than SIZE into CHUNK-sized 7z volumes.

Each file F under a source gets DEST/<absolute path of F's dir>/splitted_<name of F>/<name>.7z.001, .002…,
the same DEST/<absolute path> layout as --backup. The volumes are uncompressed (7z -mx0), so restoring is
`7z x <name>.7z.001`. The original files are never modified.
"""
import math
import os
import shutil
import subprocess
import sys
import time

from mnemo import (
    logger, format_elapsed, human_size, ask_yes_no, get_mountpoint,
    check_destination_outside_sources, prepare_destination, remind_unmount, resolve_destination,
)

SPLIT_DIR_PREFIX = "splitted_"
SEVEN_ZIP = "7z"


def split_dir(path, dest):
    """Where --split puts the volumes of `path` (absolute): dest/<abs dir of path>/splitted_<name>."""
    parent, name = os.path.split(path)
    return os.path.join(dest, parent.lstrip(os.sep), SPLIT_DIR_PREFIX + name)


def run_7z(args, cwd=None):
    """Run 7z quietly (progress only, on a terminal) and return (ok, error text)."""
    progress = "-bsp1" if sys.stdout.isatty() else "-bsp0"
    proc = subprocess.run([SEVEN_ZIP, *args[:1], "-bso0", progress, *args[1:]],
                          cwd=cwd, stderr=subprocess.PIPE, text=True, errors='replace')
    return proc.returncode == 0, "; ".join(line.strip() for line in proc.stderr.splitlines() if line.strip())


def split_one(path, target, chunk):
    """Write the volumes of `path` into `target`, verify them, and return the number of volumes (None on failure).

    Everything goes to a hidden sibling dir first, renamed to `target` only once 7z t has passed, so an
    interrupted or failed run never leaves a splitted_ dir that a later run would skip as done.
    """
    parent, name = os.path.split(target)
    os.makedirs(parent, exist_ok=True)
    partial = os.path.join(parent, f".{name}.mnemo-partial")
    if os.path.lexists(partial):
        shutil.rmtree(partial)  # left by an interrupted run: ours, and incomplete by construction
    os.mkdir(partial)
    archive = os.path.join(partial, os.path.basename(path) + ".7z")
    try:
        # -spd: no wildcards in the name; '--': no switches or @listfile after it. 7z stores the bare name
        # because it runs in the file's dir, so extracting recreates just <name>.
        ok, err = run_7z(["a", "-t7z", "-mx0", f"-v{chunk}b", "-spd", "-y", archive, "--", os.path.basename(path)],
                         cwd=os.path.dirname(path))
        if ok:
            ok, err = run_7z(["t", archive + ".001"])
            err = f"7z t failed: {err}" if not ok else err
        if not ok:
            logger.warning(f"Cannot split {path}: {err or 'unknown 7z error'}")
            shutil.rmtree(partial)
            return None
        if os.path.lexists(target):
            logger.warning(f"Cannot split {path}: {target} appeared meanwhile")
            shutil.rmtree(partial)
            return None
        os.rename(partial, target)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return len(os.listdir(target))


def split_files(found, sources, dest_raw, chunk, dry_run, permissive):
    """Split every (size, path) in `found` bigger than `chunk` bytes into 7z volumes under `dest_raw`.

    Lists the plan (to split, too small, already split), checks free space and asks for confirmation
    (dry-run stops after the list), then splits the files one at a time. Exits 1 if any file failed.
    """
    start_time = time.time()
    if not shutil.which(SEVEN_ZIP):
        logger.error(f"--split needs '{SEVEN_ZIP}' (dnf install 7zip / apt install 7zip). Halting.")
        sys.exit(1)
    dest = resolve_destination(dest_raw)
    check_destination_outside_sources(dest, sources)

    todo, small, done = [], [], []
    for size, path in sorted(set(found), key=lambda entry: entry[1]):  # nested sources may list a file twice
        target = split_dir(path, dest)
        if size <= chunk:
            small.append((size, path))
        elif os.path.lexists(target):
            done.append((size, path, target))
        else:
            todo.append((size, path, target))

    for size, path, target in todo:
        print(f"  {human_size(size):>6}  {path}  ->  {target}/ (~{math.ceil(size / chunk)} volumes)")
    for size, path in small:
        print(f"  {human_size(size):>6}  {path}  [SKIPPED: not bigger than {human_size(chunk)}]")
    for size, path, target in done:
        print(f"  {human_size(size):>6}  {path}  [SKIPPED: {target} already exists]")
    needed = sum(size for size, _path, _target in todo)
    logger.info(f"{len(todo)} files to split into {human_size(chunk)} volumes ({human_size(needed)}); skipped: "
                f"{len(small)} not bigger than {human_size(chunk)}, {len(done)} already split.")

    if not todo:
        return
    if dry_run:
        prepare_destination(dest, dry_run)
        logger.info("[DRY-RUN] Nothing split.")
        return

    free = shutil.disk_usage(get_mountpoint(dest)).free
    if needed > free and not permissive:
        logger.warning(f"The files to split need {human_size(needed)}, but only {human_size(free)} is free "
                       f"on {get_mountpoint(dest)}.")
        if not ask_yes_no("Proceed anyway? Files that don't fit will fail one by one [y/N]: "):
            logger.info("Aborted by user.")
            sys.exit(1)
    if not ask_yes_no(f"Split these {len(todo)} files into {dest}? [y/N]: "):
        logger.info("Aborted by user.")
        sys.exit(1)
    mountpoint = prepare_destination(dest, dry_run)

    split = failed = 0
    for i, (size, path, target) in enumerate(todo, 1):
        logger.info(f"[{i}/{len(todo)}] Splitting {path} ({human_size(size)})...")
        try:
            volumes = split_one(path, target, chunk)
        except KeyboardInterrupt:
            print()
            logger.error(f"Interrupted while splitting {path}; its partial volumes were removed.")
            sys.exit(1)
        if volumes is None:
            failed += 1
            continue
        split += 1
        logger.info(f"[{i}/{len(todo)}] Split and verified: {target}/ ({volumes} volumes)")

    logger.info(f"Split {split} files, {failed} failed. split elapsed time: {format_elapsed(start_time)}")
    if split:
        remind_unmount(mountpoint)
    if failed:
        sys.exit(1)
