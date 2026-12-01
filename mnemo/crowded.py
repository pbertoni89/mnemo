"""--crowded: list the directories with the most files under each source."""
import heapq
import os
import sys
import time

from mnemo import logger, format_elapsed

# How often (seconds) the "dirs scanned" progress line is refreshed
CROWDED_PROGRESS_INTERVAL = 1.0


def count_files_per_dir(directory, progress=None):
    """Walk `directory` once and return [(number of regular files directly inside, dir path)] for every dir.

    Counts what `find DIR -maxdepth 1 -type f` would: symlinks are neither counted nor followed, and dirs
    that can't be read count 0 files and aren't descended. `progress(dirs_done)` is called after each dir.
    """
    counts = []
    stack = [directory]
    while stack:
        current = stack.pop()
        files = 0
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            files += 1
                    except OSError:
                        pass
        except OSError:
            pass
        counts.append((files, current))
        if progress:
            progress(len(counts))
    return counts


def find_crowded(limit=10, directory="."):
    """Prints the first `limit` directories with the most files under `directory`."""
    start_time = time.time()
    logger.info(f"--- Top {limit} most crowded directories in {directory} ---")

    # A live, overwritten counter on the terminal only: it would just be noise in the log file
    show_progress = sys.stderr.isatty()
    last_shown = [start_time]

    def progress(dirs_done):
        now = time.time()
        if now - last_shown[0] >= CROWDED_PROGRESS_INTERVAL:
            last_shown[0] = now
            sys.stderr.write(f"\r{dirs_done} dirs scanned...")
            sys.stderr.flush()

    counts = count_files_per_dir(directory, progress if show_progress else None)
    if show_progress:
        sys.stderr.write("\r\033[K")
        sys.stderr.flush()

    # Most files first; ties by path, so the output is stable
    for files, path in heapq.nsmallest(limit, counts, key=lambda c: (-c[0], c[1])):
        print(f"{files} {path}")
    logger.info(f"Scanned {len(counts)} dirs. find_crowded elapsed time: {format_elapsed(start_time)}")
