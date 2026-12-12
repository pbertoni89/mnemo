"""Shared plumbing for mnemo: repo paths, the tee logger, and small generic helpers.

Each mode has its own module (backup, heavy, crowded, squeeze_dups, stt), all importing from here;
driver.py is the command line.
"""
import os
import re
import sys
import subprocess
import logging
import time
import math
import hashlib

# Set up global directories
DATA_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
LOGS_DIR = os.path.join(DATA_DIR, "logs")
CACHE_DIR = os.path.join(DATA_DIR, ".cache")
DATE_SUFFIX = time.strftime("%Y%m%d-%H%M%S")

# --squeeze-dups mode 1 moves discarded duplicates into DEST/<abs path of source>/mnemo-trash, inside the same
# mirror --backup writes to; --backup --delete protects these dirs, so nothing is ever deleted outright.
SQUEEZE_TRASH_DIR = "mnemo-trash"

# Configure logger to tee to both stdout and a date-stamped file
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
formatter = logging.Formatter('%(asctime)s - %(levelname)s: %(message)s', datefmt='%H:%M:%S')

stdout_handler = logging.StreamHandler(sys.stdout)
stdout_handler.setFormatter(formatter)
logger.addHandler(stdout_handler)

try:
    os.makedirs(LOGS_DIR, exist_ok=True)
    main_log_file = os.path.join(LOGS_DIR, f"mnemo_log_{DATE_SUFFIX}.log")
    file_handler = logging.FileHandler(main_log_file)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
except Exception as e:
    logger.warning(f"Failed to set up file logger in {LOGS_DIR}: {e}")


def get_env(name, default, cast=str):
    """Read the MNEMO_<name> environment variable, falling back to `default` when unset or empty."""
    raw = os.environ.get(f"MNEMO_{name}", "").strip()
    if not raw:
        return default
    try:
        return cast(raw)
    except ValueError:
        logger.error(f"Invalid value for MNEMO_{name}: {raw!r}")
        sys.exit(1)


def parse_bool(raw):
    """Parse a yes/no string (1/0, true/false, yes/no, on/off); raise ValueError otherwise."""
    low = raw.lower()
    if low in ("1", "true", "yes", "on"):
        return True
    if low in ("0", "false", "no", "off"):
        return False
    raise ValueError(raw)


def ask(prompt, accept):
    """Prompt until `accept(answer)` returns something other than None, and return that.

    The answer is passed stripped and lowercased. Anything `accept` rejects prints a notice
    and asks again, so a typo can never be taken as a choice. Returns None on Ctrl-C or EOF.
    """
    while True:
        try:
            raw = input(prompt)
        except (KeyboardInterrupt, EOFError):
            print()
            return None
        value = accept(raw.strip().lower())
        if value is not None:
            return value
        print(f"Invalid answer {raw.strip()!r}, please try again.")


def ask_yes_no(prompt):
    """Ask a [y/N] question: y/yes is True, n/no or a bare Enter (the default) is False.

    Any other answer asks again. Returns None on Ctrl-C or EOF, which callers treat as no.
    """
    return ask(prompt, {"y": True, "yes": True, "n": False, "no": False, "": False}.get)


def ask_number(prompt, count, letters=()):
    """Ask for an integer in [1, count] or one of `letters`; returns the int or the letter (None on Ctrl-C/EOF)."""
    def accept(answer):
        if answer in letters:
            return answer
        # isdecimal(), not isdigit(): int() rejects digits like '²' that isdigit() accepts
        if answer.isdecimal() and 1 <= int(answer) <= count:
            return int(answer)
        return None
    return ask(prompt, accept)


def format_elapsed(start_time):
    """Helper to format elapsed time in hours, minutes, seconds."""
    elapsed = int(time.time() - start_time)
    hours, remainder = divmod(elapsed, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}h {minutes:02d}m {seconds:02d}s"


def get_mountpoint(path):
    """Find the mountpoint of a given path."""
    path = os.path.abspath(path)
    while not os.path.ismount(path):
        path = os.path.dirname(path)
    return path


def mount_source(mountpoint):
    """Return what is mounted at `mountpoint` (e.g. '/dev/sdb1', 'tmpfs'), from /proc/self/mountinfo.

    None if it can't be found. The last matching line wins, as a later mount hides earlier ones.
    """
    source = None
    try:
        with open("/proc/self/mountinfo") as f:
            for line in f:
                # <id> <parent> <maj:min> <root> <mount point> <options...> - <fstype> <source> <super options>
                left, _, right = line.partition(" - ")
                fields, tail = left.split(), right.split()
                if len(fields) < 5 or len(tail) < 2:
                    continue
                # The kernel escapes space, tab, newline and backslash in the mount point as octal, e.g. '\040'
                target = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields[4])
                if target == mountpoint:
                    source = tail[1]
    except OSError:
        return None
    return source


def is_on_root_device(mountpoint):
    """False only if `mountpoint` is backed by a block device other than the one behind '/'.

    A different mountpoint isn't enough: btrfs subvolumes and bind mounts sit on the root
    partition, and tmpfs or other virtual filesystems aren't a drive one could unplug.
    """
    source, root_source = mount_source(mountpoint), mount_source("/")
    if not source or not source.startswith("/dev/"):
        return True
    return root_source is not None and os.path.realpath(source) == os.path.realpath(root_source)


def remind_unmount(mountpoint):
    """Remind to unmount the destination's drive, unless it lives on the root partition."""
    if not is_on_root_device(mountpoint):
        logger.info(f"*** Reminder: Please safely unmount '{mountpoint}' "
                    "before physically disconnecting the drive. ***")


def is_within(path, parent):
    """True if `path` is `parent` or lies under it, after resolving symlinks and '..'."""
    path, parent = os.path.realpath(path), os.path.realpath(parent)
    return os.path.commonpath([path, parent]) == parent


def du_exclude_patterns(exclude_list=None, blacklist_path=None):
    """Turn rsync exclude patterns (--exclude values and a --exclude-from file) into du --exclude patterns.

    The file is read the way rsync reads it: blank lines and lines starting with '#' or ';' are skipped, and a
    leading '- ' is dropped. '+ ' include rules have no du equivalent and are skipped. A trailing '/' (rsync's
    "directories only") is stripped, since du matches paths without it and would otherwise count that directory.
    """
    patterns = list(exclude_list or [])
    if blacklist_path:
        with open(blacklist_path, 'r') as f:
            for line in f:
                line = line.rstrip('\n')
                if not line.strip() or line[0] in '#;' or line.startswith('+ '):
                    continue
                patterns.append(line[2:] if line.startswith('- ') else line)
    return [p.rstrip('/') or p for p in patterns]


def get_directory_size(sources, exclude_list=None, blacklist_path=None):
    """Precompute total required size for the given sources using du, respecting exclusions."""
    cmd = ["du", "-scb"]
    cmd.extend(f"--exclude={pattern}" for pattern in du_exclude_patterns(exclude_list, blacklist_path))
    cmd.extend(sources)
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.stderr:
        for line in result.stderr.strip().split('\n'):
            logger.warning(f"Size calculation skipped some items: {line}")

    if not result.stdout.strip():
        logger.error("Failed to calculate sizes: no output from du.")
        return 0

    try:
        lines = result.stdout.strip().split('\n')
        total_line = lines[-1]
        if 'total' in total_line:
            return int(total_line.split()[0])
    except Exception as e:
        logger.error(f"Failed to parse du output: {e}")

    return 0


def du_bytes(path):
    """Disk usage of `path` in bytes (du -s), or None if it can't be measured."""
    if not os.path.exists(path):
        return None
    result = subprocess.run(["du", "-s", "--block-size=1", path], capture_output=True, text=True)
    try:
        return int(result.stdout.split()[0])
    except (IndexError, ValueError):
        return None


SIZE_UNITS = {"": 0, "b": 0, "k": 1, "m": 2, "g": 3, "t": 4}
SIZE_PATTERN = re.compile(r"\s*(\d+(?:\.\d+)?)\s*([kmgt]?)(i?b)?\s*", re.IGNORECASE)


def parse_size(text):
    """Parse a size such as '5', '1B', '2KB', '3MiB', '1.5G' or '4 gb' into bytes.

    Units are powers of 1024 whatever the spelling (KB, KiB and K are all 1024 bytes), case doesn't
    matter, and no unit means bytes. Raises ValueError on anything else.
    """
    match = SIZE_PATTERN.fullmatch(text)
    if not match or (match[3] and match[3].lower() == "ib" and not match[2]):  # a bare "iB" is no unit
        raise ValueError(f"invalid size {text!r}: use a number with an optional unit B, KB, MB, GB or TB")
    return int(float(match[1]) * 1024 ** SIZE_UNITS[match[2].lower()])


def human_size(n):
    """Format a byte count like du -h does (powers of 1024, rounded up, one decimal below 10)."""
    if n is None:
        return "n/a"
    sign = "-" if n < 0 else ""
    value = abs(n)
    if value < 1024:
        return f"{sign}{value}"
    for unit in "KMGTPE":
        value /= 1024
        if value < 10:
            value = math.ceil(value * 10) / 10
            if value < 10:
                return f"{sign}{value:.1f}{unit}"
        value = math.ceil(value)
        if value < 1024 or unit == "E":
            return f"{sign}{value}{unit}"


def md5_file(path, chunk_size=1024 * 1024):
    """Return the hex md5 digest of a file, or None if it cannot be read."""
    h = hashlib.md5()
    try:
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(chunk_size), b''):
                h.update(chunk)
    except OSError as e:
        logger.warning(f"Cannot hash {path}: {e}")
        return None
    return h.hexdigest()


def resolve_destination(dest_raw):
    """Return --destination as a clean absolute path, halting unless it is (or can become) a directory.

    A trailing '/' makes no difference, and nor do doubled slashes. An existing destination must be a directory
    (a symlink to one is fine). A missing one is created later by prepare_destination(), so its nearest existing
    ancestor must be a directory.
    """
    dest = os.path.normpath(os.path.abspath(dest_raw))
    if dest.startswith('//'):  # POSIX lets normpath keep exactly two leading slashes
        dest = '/' + dest.lstrip('/')
    if os.path.exists(dest):
        if not os.path.isdir(dest):
            logger.error(f"Destination {dest} exists but is not a directory. Halting.")
            sys.exit(1)
        return dest
    if os.path.islink(dest):
        logger.error(f"Destination {dest} is a broken symlink. Halting.")
        sys.exit(1)
    ancestor = os.path.dirname(dest)
    while not os.path.lexists(ancestor):
        ancestor = os.path.dirname(ancestor)
    if not os.path.isdir(ancestor):
        logger.error(f"Destination {dest} can't be created: {ancestor} is not a directory. Halting.")
        sys.exit(1)
    return dest


def check_destination_outside_sources(dest, sources):
    """Halt if the destination is one of the sources or lies inside one of them.

    Otherwise each run would copy the destination into itself (and --delete could
    remove files from the source).
    """
    for src in sources:
        if is_within(dest, src):
            logger.error(f"Destination {dest} is inside source {src}: it would be copied into itself. Halting.")
            sys.exit(1)


def prepare_destination(dest, dry_run):
    """Create the destination if needed and return its mountpoint, halting if it is '/'."""
    if not os.path.exists(dest):
        if dry_run:
            logger.info(f"[DRY-RUN] Would create destination directory: {dest}")
        else:
            try:
                os.makedirs(dest, exist_ok=True)
                logger.info(f"Created destination directory: {dest}")
            except PermissionError:
                logger.error(f"Permission denied creating destination directory '{dest}'. "
                             "Is the destination partition mounted?")
                sys.exit(1)
            except OSError as e:
                logger.error(f"Failed to create destination directory '{dest}': {e}")
                sys.exit(1)

    mountpoint = get_mountpoint(dest if os.path.exists(dest) else os.path.dirname(dest))
    if mountpoint == '/':
        logger.error("Destination mountpoint is '/'. Expected an external mount. Halting.")
        sys.exit(1)
    return mountpoint
