"""--split and --unsplit: cut big files into 7z volumes, and rebuild them.

--heavy-size SIZE --split CHUNK: each file F bigger than SIZE (and CHUNK) under a source gets
DEST/<absolute path of F's dir>/splitted_<name of F>/<name>.7z.001, .002…, the same DEST/<absolute path>
layout as --backup. The volumes are uncompressed (7z -mx0). The original files are never modified.

--unsplit: every splitted_<name> dir under the sources gets <name> rebuilt next to it (7z x, which checks
every volume's CRC). The splitted_ dirs are kept.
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


def require_7z(flag):
    """Halt unless 7z is installed."""
    if not shutil.which(SEVEN_ZIP):
        logger.error(f"{flag} needs '{SEVEN_ZIP}' (dnf install 7zip / apt install 7zip). Halting.")
        sys.exit(1)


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
            ok, err = run_7z(["t", "-spd", "--", archive + ".001"])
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
    require_7z("--split")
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


def find_split_dirs(src):
    """Return every splitted_<name> directory under `src` (symlinks not followed), sorted. Doesn't look inside them."""
    found = []
    for root, dirs, _files in os.walk(src):
        for d in list(dirs):
            if d.startswith(SPLIT_DIR_PREFIX) and len(d) > len(SPLIT_DIR_PREFIX):
                found.append(os.path.join(root, d))
                dirs.remove(d)
    return sorted(found)


def unsplit_one(split_path, name, output):
    """Rebuild `output` from the volumes `split_path`/`name`.7z.001…; return True on success.

    7z extracts into a hidden sibling dir, and the file is moved into place only if 7z succeeded: on a CRC
    error 7z exits non-zero but leaves the damaged file behind, which must never land at `output`.
    """
    parent = os.path.dirname(output)
    # 7z replaces a '*' in the -o path with the archive name, so the partial dir must not contain one
    partial = os.path.join(parent, f".{name.replace('*', '_')}.mnemo-partial")
    if os.path.lexists(partial):
        shutil.rmtree(partial)  # left by an interrupted run: ours, and incomplete by construction
    os.mkdir(partial)
    try:
        ok, err = run_7z(["x", f"-o{partial}", "-spd", "-y", "--", os.path.join(split_path, name + ".7z.001")])
        extracted = os.path.join(partial, name)
        if ok and not (os.path.isfile(extracted) and not os.path.islink(extracted)):
            ok, err = False, f"the volumes don't contain a file named {name!r}"
        if ok and os.path.lexists(output):
            ok, err = False, f"{output} appeared meanwhile"
        if ok:
            os.rename(extracted, output)
        else:
            logger.warning(f"Cannot unsplit {split_path}: {err or 'unknown 7z error'}")
        shutil.rmtree(partial)
        return ok
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise


def unsplit_files(sources, dry_run, permissive):
    """Rebuild <name> next to every splitted_<name> dir under the sources, keeping the splitted_ dirs.

    Lists the plan (to rebuild, already there, no first volume), checks free space and asks for
    confirmation (dry-run stops after the list), then rebuilds one file at a time. Exits 1 if any failed.
    """
    start_time = time.time()
    require_7z("--unsplit")

    todo, present, broken = [], [], []
    for split_path in sorted({d for src in sources for d in find_split_dirs(src)}):  # nested sources: once each
        parent, dirname = os.path.split(split_path)
        name = dirname[len(SPLIT_DIR_PREFIX):]
        output = os.path.join(parent, name)
        volumes = sorted(v for v in os.listdir(split_path) if v.startswith(name + ".7z."))
        if name + ".7z.001" not in volumes:
            broken.append((split_path, name))
        elif os.path.lexists(output):
            present.append((split_path, output))
        else:
            size = sum(os.path.getsize(os.path.join(split_path, v)) for v in volumes)
            todo.append((size, split_path, name, output, len(volumes)))

    for size, split_path, name, output, n in todo:
        print(f"  {human_size(size):>6}  {split_path}/ ({n} volumes)  ->  {output}")
    for split_path, output in present:
        print(f"          {split_path}/  [SKIPPED: {output} already exists]")
    for split_path, name in broken:
        print(f"          {split_path}/  [SKIPPED: no {name}.7z.001 inside]")
    needed = sum(entry[0] for entry in todo)
    logger.info(f"{len(todo)} files to rebuild ({human_size(needed)}); skipped: {len(present)} already there, "
                f"{len(broken)} without a first volume.")

    if not todo:
        return
    if dry_run:
        logger.info("[DRY-RUN] Nothing rebuilt.")
        return

    # The files are rebuilt in place, so each needs room on the mount its splitted_ dir is on
    needed_per_mount = {}
    for size, split_path, _name, _output, _n in todo:
        mount = get_mountpoint(split_path)
        needed_per_mount[mount] = needed_per_mount.get(mount, 0) + size
    free = {mount: shutil.disk_usage(mount).free for mount in needed_per_mount}
    short = [mount for mount, n in needed_per_mount.items() if n > free[mount]]
    if short and not permissive:
        for mount in short:
            logger.warning(f"The files to rebuild on {mount} need {human_size(needed_per_mount[mount])}, "
                           f"but only {human_size(free[mount])} is free.")
        if not ask_yes_no("Proceed anyway? Files that don't fit will fail one by one [y/N]: "):
            logger.info("Aborted by user.")
            sys.exit(1)
    if not ask_yes_no(f"Rebuild these {len(todo)} files next to their splitted_ dirs? [y/N]: "):
        logger.info("Aborted by user.")
        sys.exit(1)

    rebuilt = failed = 0
    for i, (size, split_path, name, output, _n) in enumerate(todo, 1):
        logger.info(f"[{i}/{len(todo)}] Rebuilding {output} ({human_size(size)})...")
        try:
            ok = unsplit_one(split_path, name, output)
        except KeyboardInterrupt:
            print()
            logger.error(f"Interrupted while rebuilding {output}; its partial file was removed.")
            sys.exit(1)
        if ok:
            rebuilt += 1
            logger.info(f"[{i}/{len(todo)}] Rebuilt and CRC-checked: {output}")
        else:
            failed += 1

    logger.info(f"Rebuilt {rebuilt} files, {failed} failed; the splitted_ dirs are kept. "
                f"unsplit elapsed time: {format_elapsed(start_time)}")
    if failed:
        sys.exit(1)
