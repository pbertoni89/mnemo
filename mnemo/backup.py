"""--backup: incremental rsync of the sources to DEST/<absolute path>."""
import json
import os
import shutil
import subprocess
import sys
import time

from mnemo import (
    CACHE_DIR, LOGS_DIR, DATE_SUFFIX, SQUEEZE_TRASH_DIR, logger,
    format_elapsed, get_directory_size, ask_yes_no,
    check_destination_outside_sources, prepare_destination, remind_unmount, resolve_destination,
)


# Two-row column titles for rsync's --info=progress2 line, which rsync prints as
# "%15s %3d%% %7.2f%s %4d:%02d:%02d (xfr#%d, to-chk=%d/%d)", e.g.
# " 13,136,049,775   7%  153.37MB/s    0:16:41 (xfr#11, to-chk=133704/138578)". The first four titles are
# right-aligned over those fixed-width columns; the last two are left-aligned where "xfr#" starts and where
# "to-chk=" starts once xfr# has 6 digits (earlier it sits a few columns left of its title). A byte count past
# 999 GB pushes the whole line right.
PROGRESS2_HEADER = "\n".join(
    f"{copied:>15} {done:>4} {speed:>11} {eta:>10}  {xfr:<11} {chk}".rstrip()
    for copied, done, speed, eta, xfr, chk in (
        ("bytes", "% of", "transfer", "estimated", "files", "files to check/"),
        ("copied", "size", "speed", "time left", "transferred", "total files"),
    ))


DELETE_LIST_SHOWN = 100  # beyond this, --delete shows only the first entries; the log file has them all


def confirm_deletions(deleting, dest, dry_run):
    """Show what --delete would remove from `dest` and ask for confirmation (exit 1 unless yes).

    `deleting` holds the names rsync's listing pass reported as "*deleting", relative to `dest`
    (directories end with '/'). With nothing to delete there is nothing to ask. A dry run only shows the list.
    """
    if not deleting:
        logger.info("Delete mode: nothing at the destination would be deleted.")
        return
    list_path = os.path.join(LOGS_DIR, f"mnemo_backup_deleting_{DATE_SUFFIX}.txt")
    paths = [os.path.join(dest, name) for name in deleting]
    with open(list_path, 'w') as f:
        f.write("\n".join(paths) + "\n")
    for path in paths[:DELETE_LIST_SHOWN]:
        print(f"  {path}")
    if len(paths) > DELETE_LIST_SHOWN:
        print(f"  ... and {len(paths) - DELETE_LIST_SHOWN} more")
    n_dirs = sum(1 for name in deleting if name.endswith("/"))
    logger.warning(f"DELETE MODE: {len(paths)} entries at the destination are not in the sources and would be "
                   f"permanently removed: {len(paths) - n_dirs} files and {n_dirs} directories. "
                   f"Full list: {list_path}")
    if dry_run:
        return
    if not ask_yes_no(f"Permanently delete these {len(paths)} entries from {dest}? [y/N]: "):
        logger.info("Aborted by user.")
        sys.exit(1)


def backup(dest_raw, sources, exclude, dry_run, verbose, blacklist=None, permissive=False, delete_mode=False,
           also_repos=False, no_cache=False, progress_bar=True):
    """Main backup logic handling Rsync, size checks, mountpoints, and file listing."""
    start_time = time.time()
    dest = resolve_destination(dest_raw)

    cache_file = os.path.join(CACHE_DIR, "cache.json")

    check_destination_outside_sources(dest, sources)
    mountpoint = prepare_destination(dest, dry_run)

    # Prepare exclusions for Rsync
    blacklist_path = None
    if blacklist:
        blacklist_path = os.path.abspath(blacklist)
        if not os.path.isfile(blacklist_path):
            logger.error(f"Blacklist file does not exist: {blacklist_path}")
            sys.exit(1)

    # Dynamically find and exclude git repositories using cache
    if not also_repos:
        git_excludes = []
        cache_data = {}
        git_cache = {}
        cache_updated = False

        if not no_cache and os.path.exists(cache_file):
            try:
                with open(cache_file, 'r') as f:
                    cache_data = json.load(f)
                    git_cache = cache_data.get("git_repos", {})
            except Exception as e:
                logger.warning(f"Failed to read cache file: {e}")

        for src in sources:
            if not no_cache and src in git_cache:
                cached_repos = git_cache[src]
                logger.info(f"Loaded {len(cached_repos)} cached git repositories for {src}")
                git_excludes.extend(cached_repos)
            else:
                logger.info(f"Scanning for git repositories in {src}...")
                src_git_excludes = []
                try:
                    # -prune prevents traversing into the .git dir itself once found
                    cmd = ["find", src, "-type", "d", "-name", ".git", "-prune"]
                    find_res = subprocess.run(cmd, capture_output=True, text=True)
                    for line in find_res.stdout.splitlines():
                        line = line.strip()
                        if line:
                            repo_dir = os.path.dirname(line)
                            src_git_excludes.append(repo_dir)
                            git_excludes.append(repo_dir)

                    git_cache[src] = src_git_excludes
                    cache_updated = True
                except Exception as e:
                    logger.warning(f"Failed to scan for git repositories in {src}: {e}")

        if cache_updated and not no_cache:
            try:
                os.makedirs(CACHE_DIR, exist_ok=True)
                cache_data["git_repos"] = git_cache
                with open(cache_file, 'w') as f:
                    json.dump(cache_data, f, indent=4)
                logger.info("Updated git repositories cache.")
            except Exception as e:
                logger.warning(f"Failed to write cache file: {e}")

        if git_excludes:
            exclude.extend(git_excludes)

    # List selected files (using rsync dry-run to perfectly respect exclusions). %i tells deletions
    # ("*deleting", with --delete) from transfers; it is always 11 characters, followed by a space.
    logger.info("Listing selected files...")
    list_cmd = ["rsync", "-aR", "--dry-run", "--out-format=%i %n"]
    if delete_mode:
        list_cmd.extend(["--delete", f"--filter=P {SQUEEZE_TRASH_DIR}/"])
    for exc in exclude:
        list_cmd.extend(["--exclude", exc])
    if blacklist_path:
        list_cmd.append(f"--exclude-from={blacklist_path}")
    list_cmd.extend(sources)
    list_cmd.append(dest + "/")

    list_result = subprocess.run(list_cmd, capture_output=True, text=True)

    if list_result.stderr:
        for line in list_result.stderr.strip().split('\n'):
            if line:
                logger.warning(f"File listing skipped some items: {line}")

    files_list, deleting = [], []
    for line in list_result.stdout.split('\n'):
        if not line.strip():
            continue
        item, name = line[:11], line[12:]
        (deleting if item.startswith("*deleting") else files_list).append(name)

    if verbose:
        for f in files_list:
            print(f)
    else:
        selected_log_path = os.path.join(LOGS_DIR, f"mnemo_selected_{DATE_SUFFIX}.txt")
        with open(selected_log_path, 'w') as tf:
            tf.write("\n".join(files_list) + "\n")
        logger.info(f"Selected files list dumped to: {selected_log_path}")

    # Precompute size requirements
    logger.info("Calculating required disk space...")
    required_bytes = get_directory_size(sources, exclude_list=exclude, blacklist_path=blacklist_path)
    free_bytes = shutil.disk_usage(mountpoint).free

    logger.info(f"Required space: {required_bytes / (1024**3):.2f} GB ({len(files_list)} total files under sync)")
    logger.info(f"Available space: {free_bytes / (1024**3):.2f} GB (on {dest})")

    if required_bytes > free_bytes:
        if permissive:
            logger.info("Permissive mode active: ignoring space constraints and proceeding.")
        else:
            logger.warning("Insufficient space on the destination partition (based on total source size).")
            proceed = ask_yes_no("Do you want to proceed with the backup anyway (assuming delta is smaller)? [y/N]: ")
            if proceed is None:
                logger.info("Prompt aborted by user.")
                sys.exit(1)
            if not proceed:
                tool = "ncdu"
                if ask_yes_no(f"Do you want to run '{tool}' on the heaviest source entry to investigate? [y/N]: "):
                    if shutil.which(tool):
                        logger.info("Determining the heaviest source entry...")
                        source_sizes = []
                        for src in sources:
                            source_sizes.append((get_directory_size([src], exclude, blacklist_path), src))

                        # Sort by size descending and pick ONLY the top 1
                        source_sizes.sort(key=lambda x: x[0], reverse=True)
                        heaviest_source = source_sizes[0][1]

                        logger.info(f"Launching '{tool}' on: {heaviest_source}")
                        subprocess.run([tool, heaviest_source])
                    else:
                        logger.error(f"The '{tool}' utility is not installed or not found in PATH.")
                logger.info("Halting backup process.")
                sys.exit(1)

    if delete_mode:
        confirm_deletions(deleting, dest, dry_run)

    stderr_log_path = os.path.join(LOGS_DIR, f"mnemo_backup_stderr_{DATE_SUFFIX}.log")
    if progress_bar:
        # The terminal gets a single, constantly updated progress line (bytes, %, speed, ETA, files left) that also
        # moves while a big file is copied; the name of every transferred file goes to the --log-file instead.
        # --no-inc-recursive makes rsync scan everything first, so the totals are exact.
        files_log_path = os.path.join(LOGS_DIR, f"mnemo_backup_rsync_{DATE_SUFFIX}.log")
        rsync_cmd = ["rsync", "-aR", "--info=progress2", "--no-inc-recursive", f"--log-file={files_log_path}"]
    else:
        # --no-progress-bar: rsync -v prints every file name to stdout, which goes to a log file shown by tail -f
        files_log_path = os.path.join(LOGS_DIR, f"mnemo_backup_stdout_{DATE_SUFFIX}.log")
        rsync_cmd = ["rsync", "-aRv"]
    if dry_run:
        rsync_cmd.append("--dry-run")
    if delete_mode:
        # P(rotect): a squeeze-dups trash inside the mirror is never in the sources, but must survive --delete
        rsync_cmd.extend(["--delete", f"--filter=P {SQUEEZE_TRASH_DIR}/"])

    for exc in exclude:
        rsync_cmd.extend(["--exclude", exc])

    if blacklist_path:
        rsync_cmd.append(f"--exclude-from={blacklist_path}")

    # Rsync inherently processes arguments in exact array order
    rsync_cmd.extend(sources)
    rsync_cmd.append(dest + "/")

    if dry_run:
        logger.info(f"[DRY-RUN] Would execute: {' '.join(rsync_cmd)}")
        logger.info(f"backup elapsed time: {format_elapsed(start_time)}")
        return

    # Run backup
    logger.info("Starting backup...")
    tail_proc = None
    try:
        with open(stderr_log_path, 'w') as err_f:
            logger.info(f"Transferred files are logged to: {files_log_path}")
            logger.info(f"Rsync errors are logged to: {err_f.name}")
            if progress_bar:
                logger.info(f"To watch the file names in another terminal, run: tail -f {files_log_path}")
                logger.info("Rsync first scans all the sources: the progress line appears once that is done.")
                print(PROGRESS2_HEADER, flush=True)  # before rsync writes to the same stdout
                backup_result = subprocess.run(rsync_cmd, stderr=err_f)
                print()  # the progress line ends with a carriage return, not a newline
            else:
                with open(files_log_path, 'w') as out_f:
                    logger.info("Starting live tail of rsync stdout...")
                    # Spawn tail in the background to output to the current terminal
                    tail_proc = subprocess.Popen(["tail", "-f", out_f.name])
                    backup_result = subprocess.run(rsync_cmd, stdout=out_f, stderr=err_f)
                    tail_proc.terminate()
                    tail_proc.wait()
                    tail_proc = None

            # 11 = Error in file I/O (e.g. ENOSPC / Disk Full)
            if backup_result.returncode == 11:
                logger.error(f"Insufficient space encountered during transfer (rsync code 11). "
                             f"Check {err_f.name} for details. Halting immediately.")
                sys.exit(1)

            # Codes 23 and 24 are partial transfers due to permissions or vanished files
            elif backup_result.returncode in (0, 23, 24):
                if backup_result.returncode != 0:
                    logger.warning(f"Backup completed with rsync warnings (code {backup_result.returncode}). "
                                   f"Check {err_f.name} for details.")
                else:
                    logger.info("Backup completed successfully.")
            else:
                logger.error(f"Rsync failed with return code {backup_result.returncode}. "
                             f"Check {err_f.name} for details.")
                sys.exit(1)
    except KeyboardInterrupt:
        print()
        logger.critical("Backup interrupted by user (KeyboardInterrupt). Exiting gracefully.")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Backup execution failed: {e}")
        sys.exit(1)
    finally:
        if tail_proc:
            tail_proc.terminate()
            tail_proc.wait()
        logger.info(f"backup elapsed time: {format_elapsed(start_time)}")
        remind_unmount(mountpoint)
