"""--heavy-number / --heavy-size: list the heaviest files under each source."""
import os
import stat
import subprocess
import time

from mnemo import logger, format_elapsed, human_size


def find_heavy(limit=10, directory="."):
    """Prints the first `limit` heavier files under `directory`."""
    start_time = time.time()
    logger.info(f"--- Top {limit} heaviest files in {directory} ---")
    cmd = (f"find {subprocess.list2cmdline([directory])} -type f -exec du -h {{}} + 2>/dev/null"
           f" | sort -rh | head -n {limit}")
    subprocess.run(cmd, shell=True)
    logger.info(f"find_heavy elapsed time: {format_elapsed(start_time)}")


def find_bigger_than(threshold, directory=".", show=True):
    """Return [(size, path)] for every regular file under `directory` bigger than `threshold` bytes, largest first.

    Sizes are apparent sizes (st_size, as ls shows them), not disk usage. Symlinks are neither
    followed nor listed; unreadable directories are skipped. With `show`, the list is also printed
    (--split prints its own plan instead).
    """
    start_time = time.time()
    logger.info(f"--- Files bigger than {human_size(threshold)} ({threshold} bytes) in {directory} ---")
    found = []
    for root, _dirs, files in os.walk(directory):
        for name in files:
            path = os.path.join(root, name)
            try:
                st = os.lstat(path)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode) and st.st_size > threshold:
                found.append((st.st_size, path))
    found.sort(reverse=True)
    if show:
        for size, path in found:
            print(f"{human_size(size):>6}  {path}")
    logger.info(f"{len(found)} files, {human_size(sum(size for size, _ in found))} in total. "
                f"find_bigger_than elapsed time: {format_elapsed(start_time)}")
    return found
