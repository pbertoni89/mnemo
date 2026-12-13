# CLAUDE.md

This file guides Claude Code (claude.ai/code) when working in this repository.

## What this is

`mnemo` is a personal backup tool: a Python 3 CLI (`mnemo/mnemo.py`) that wraps `rsync` to copy a set of source directories onto an external drive in increments. It has no dependencies beyond the standard library and the system tools `rsync`, `du`, `find`, `tail` (for `--no-progress-bar`) and `ncdu` (optional), plus `7z` for `--split` and `--unsplit`. The one exception is `--stt`, which needs faster-whisper from the uv venv in `.venv/` (see below). There is no build step or linter config. The tests are bash scripts that work on throwaway dirs in `/tmp` and exit non-zero on failure: `tests/squeeze_dups.sh`, `tests/sed_names.sh`, `tests/split.sh`, and `tests/other_modes.sh` (`--backup` including the trailing-`/` blacklist size check, `--heavy-number`, `--heavy-size`, `--delete`'s listing, `--crowded`, `--stt --dry-run` and source handling; `--backup` runs with `--no-cache` so `.cache/cache.json` is untouched). Each run leaves `logs/` files to delete.

The code is the `mnemo/` package, one module per mode, plus a small command line:

| File | Contents |
|---|---|
| `mnemo/mnemo.py` | The executable: argparse, source/whitelist resolution, and dispatch to the modes (`main()`). |
| `mnemo/backup.py` | `--backup`: `backup()`. |
| `mnemo/heavy.py` | `--heavy-number`: `find_heavy()` (`du` disk usage, via a shell pipeline). `--heavy-size`: `find_bigger_than()`, an `os.walk` listing regular files whose apparent size (`st_size`) is strictly bigger than the threshold, largest first; symlinks are neither followed nor listed. |
| `mnemo/crowded.py` | `--crowded`: `find_crowded()`, a single `os.scandir` walk (`count_files_per_dir()`) that counts the regular files directly in each dir, like `find -maxdepth 1 -type f` (symlinks neither counted nor followed). On a terminal it shows a `N dirs scanned...` line on stderr, refreshed every second and kept out of the log. |
| `mnemo/squeeze_dups.py` | `--squeeze-dups`: duplicate scan, group prompting, mode 1 (move to `mnemo-trash`) and mode 2 (rsync copy). |
| `mnemo/sed_names.py` | `--sed-names`: plan, preview and apply the bulk renames. |
| `mnemo/split.py` | `--heavy-size … --split CHUNK`: `split_files()` (plan, checks, prompt) and `split_one()` (7z volumes of one file). `--unsplit`: `unsplit_files()` and `unsplit_one()`. |
| `mnemo/stt.py` | `--stt`: the venv re-exec, Whisper model loading and the transcription pool. |
| `mnemo/__init__.py` | Shared plumbing. |

`__init__.py` contains:
- the repo paths (`DATA_DIR`, `LOGS_DIR`, `CACHE_DIR`, `DATE_SUFFIX`) and the tee `logger`;
- the prompt helpers (`ask`, `ask_yes_no`, `ask_number`);
- the destination helpers used by more than one mode (`check_destination_outside_sources`, `prepare_destination`, `remind_unmount`);
- generic helpers (`get_env`, `parse_bool`, `format_elapsed`, `get_mountpoint`, `is_within`, `get_directory_size`, `du_bytes`, `human_size`, `md5_file`) and `parse_size()`, which reads `--heavy-size` values: a number (decimals allowed) with an optional unit B/K/KB/KiB/M/…/T, case-insensitive, always powers of 1024, no unit meaning bytes. `mnemo.py` wraps it as the argparse type `size_arg()`.

Mode modules import from the package with absolute imports (`from mnemo import …`). `mnemo.py` runs as a script, so Python puts `mnemo/` first on `sys.path`. There, `import mnemo` would find the script itself (it shares the package's name) and fail with a circular import, and `mnemo/*.py` could shadow other top-level modules. So, before any `from mnemo import`, `mnemo.py` drops its own dir from `sys.path` wherever it is (also a `''`/cwd entry pointing there; with `python -P` it isn't added at all) and inserts the repo root first. Keep that block first in the file. The script is also importable as `mnemo.mnemo`, which nothing uses.

New code goes in the module of its mode. Helpers used by more than one mode go in `__init__.py`. A new mode gets a new module and a dispatch branch in `mnemo.py`.

`stt.py` must only import faster-whisper, ctranslate2 and numpy inside functions: `mnemo.py` imports every mode module at start-up under the system Python, where those packages don't exist. `ensure_stt_runtime(script)` takes `mnemo.py`'s path from `main()`, because it re-execs the command-line script, not `stt.py`.

`README.md` is the user-facing documentation. Keep it in sync when you change flags, prompts or behaviour.

## Running

```bash
# Typical invocation. mnemo.sh's mnemo_quick_personal runs it from any cwd (it takes the lists from the
# repo dir); by hand, run it from the repo root, because these list paths are relative
./mnemo/mnemo.py --whitelist ./whitelist_personal.txt --blacklist ./blacklist_personal.txt --backup

# Always try changes with a dry run first
./mnemo/mnemo.py --whitelist ./whitelist_personal.txt --blacklist ./blacklist_personal.txt --backup --dry-run

# Analysis modes
./mnemo/mnemo.py --whitelist ./whitelist_personal.txt --heavy-number 20     # heaviest files per source
./mnemo/mnemo.py --whitelist ./whitelist_personal.txt --heavy-size 1GB      # files over 1 GiB per source
./mnemo/mnemo.py --source DIR --heavy-size 4GB --split 2GB --destination DEST [--dry-run]   # 7z volumes of the big files
./mnemo/mnemo.py --unsplit --source DIR [--dry-run]   # rebuild <name> next to every splitted_<name> under DIR
./mnemo/mnemo.py --whitelist ./whitelist_personal.txt --crowded 20   # dirs with the most files per source

# Copy keeping one copy of each set of duplicates (mnemo.sh: mnemo_squeeze_dups DIR [DIR...])
./mnemo/mnemo.py --squeeze-dups --source DIR [DIR...] [--squeeze-mode discard|merge] [--dry-run]

# Replace literal text in every file/dir name under the sources (mnemo.sh: mnemo_sed_names FROM TO DIR [DIR...])
./mnemo/mnemo.py --sed-names --source DIR [DIR...] --from OLD --to NEW [--dry-run]

# Transcribe audio to sibling .txt files (mnemo.sh: mnemo_stt DIR [DIR...]; env built by mnemo_stt_setup [force])
./mnemo/mnemo.py --stt --source DIR [DIR...] [--dry-run]
```

The modes `--backup`, `--heavy-number`, `--heavy-size`, `--crowded`, `--squeeze-dups`, `--stt`, `--sed-names` and `--unsplit` are mutually exclusive, and exactly one is required. Sources come from `--source` and/or `--whitelist`; `main()` in `mnemo.py` makes them absolute and checks they exist.

`mnemo.sh` is meant to be `source`d: it defines the `mnemo_*` functions, and prints a hint about them only in interactive shells (output from `~/.bashrc` breaks scp/rsync over ssh). Executed instead, it `exec`s `mnemo.py` with its arguments before defining anything, so `./mnemo.sh --heavy-number 20 …` is the same as `./mnemo/mnemo.py --heavy-number 20 …`. `mnemo_old_stuff_ignore_yet_keep_me` is a legacy full-system `tar` backup that the user wants kept; don't delete or "clean up" it.

## Layout and local state

- `whitelist_personal.txt`: source directories, one per line, with `#` comments. Gitignored (`whitelist_*.txt`) because it's machine-specific.
- `blacklist_personal.txt`: rsync exclude patterns, passed as `--exclude-from`. Gitignored (`blacklist_*.txt`).
- `whitelist_work.txt` / `blacklist_work.txt`: the same for `mnemo.sh`'s `mnemo_quick_work` (all of `/home` to `/media/bug/BG-BKP/`). Gitignored.
- `logs/`: per-run files named with a shared `DATE_SUFFIX` (`%Y%m%d-%H%M%S`). Gitignored.
  - All modes: `mnemo_log_*`, the logger tee.
  - `--backup`: `mnemo_selected_*` (the file list) and `mnemo_backup_rsync_*` (rsync's `--log-file`: one line per transferred file; `mnemo_backup_stdout_*`, rsync's `-v` output, with `--no-progress-bar`) / `mnemo_backup_stderr_*` (rsync errors). With `--delete`, also `mnemo_backup_deleting_*` (the destination paths to delete).
  - `--sed-names`: `mnemo_sed_names_*.csv` (`old_path,new_path`, one row per rename done, flushed as it goes).
  - `--squeeze-dups`: `mnemo_squeeze_dups_*.csv` (`was_dup,md5sum,path` for every entry sent to rsync, appended per source) and `mnemo_squeeze_dups_stderr_*`. Mode 1 writes `mnemo_squeeze_dups_moved_*.csv` instead (`moved_path,trash_path,kept_path,md5sum`, one row per file actually moved).
- `.cache/cache.json`: `{"git_repos": {<abs source path>: [<repo dirs>]}}`. Gitignored.
- `.venv/`: the uv environment for `--stt` (Python 3.12, faster-whisper, `av<19`, and the `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` wheels when `nvidia-smi` sees a GPU). Built by `mnemo_stt_setup`. Gitignored.

`DATA_DIR` is resolved as the parent of the package directory (the repo root), so logs and cache always land in the repo, whatever the cwd. The log file is opened when the `mnemo` package is imported, so **every invocation, even `--help`, creates a `logs/mnemo_log_*` file**. Delete the ones your own test runs create.

## Destination handling (shared)

Both modes first turn `--destination` into a clean absolute path with `resolve_destination()`: trailing and doubled slashes don't matter. It halts if the path exists and isn't a directory (a symlink to one is fine), is a broken symlink, or if its nearest existing ancestor isn't a directory (so it couldn't be created). This runs before any prompt.

Then `check_destination_outside_sources()` halts if the destination equals or lies inside any source (both modes). Paths are compared with `realpath` via `is_within()`, so symlinks and `..` can't bypass it. `squeeze_dups()` additionally halts if one source lies inside another (duplicates are matched per source, so it would be squeezed twice into the same place), and if a source and its `DEST/<abs path>` overlap after `realpath` (only possible with `--destination /` or a symlink back into the sources). These checks run before anything is created.

`prepare_destination()` creates the destination if needed (it only logs in dry-run mode) and **refuses if its mountpoint is `/`**: the destination must be an external mount. The default is `/run/media/pbertoni/storage/pb-backup/`. Every mode that writes there uses one layout: absolute source paths mirrored under the destination (`DEST/home/…`). `--backup` gets it from `rsync -R`, `--squeeze-dups` from `squeeze_target()`. Keep it that way for new modes. `SQUEEZE_TRASH_DIR` (`mnemo-trash`) is in `__init__.py` because `--backup --delete` adds `--filter='P mnemo-trash/'` (to both its listing and its real pass): mode 1's trash sits inside the mirror and must never be deleted.

At the end, `remind_unmount()` logs the "safely unmount" reminder only when `is_on_root_device()` is false, i.e. when the destination's mount is backed by a `/dev/…` device (read from `/proc/self/mountinfo` by `mount_source()`) other than the one behind `/`. A tmpfs such as `/tmp`, a btrfs subvolume or a bind mount on the root partition gets no reminder.

## How `backup()` works

The steps run in this order, and each one matters:

1. Run `prepare_destination()`.
2. Unless `--also-repos` is given, find every git working tree under each source (`find -name .git -prune`) and add its parent dir to the excludes. Results are cached per source in `.cache/cache.json`. The cache is **never invalidated automatically**: `--no-cache` bypasses it for one run without rewriting it, so to pick up new repos you delete `cache.json`.
3. Build the file list with an rsync `--dry-run --out-format='%i %n'` pass, so the list honours exactly the same excludes. `%i` is always 11 characters plus a space; with `--delete`, lines whose itemize starts with `*deleting` are the entries to delete (relative to DEST, dirs ending in `/`) and are kept out of the file list.
4. Check space with `du -scb` against the destination's free space. `du` doesn't read rsync syntax, so `du_exclude_patterns()` converts the excludes and blacklist: it skips comments/blank lines and `+ ` rules, drops a leading `- `, and strips the trailing `/` (which `du` would never match, counting the dir). If it doesn't fit: `--permissive` proceeds silently; otherwise the user is prompted, and on "no" can open `ncdu` on the heaviest source.
5. If `--delete` is set, `confirm_deletions()` writes those entries to `mnemo_backup_deleting_*`, prints the first `DELETE_LIST_SHOWN` (100), logs the totals (files and dirs), and asks `Permanently delete these N entries…? [y/N]`; anything but yes exits 1. With nothing to delete it only logs that; in dry-run it shows the list without asking.
6. Run `rsync -aR --info=progress2 --no-inc-recursive --log-file=…`. The terminal shows rsync's single progress line (bytes, %, speed, ETA, `xfr#`/`to-chk` counts), which also moves inside big files; `--no-inc-recursive` scans everything first so the totals are exact. File names go only to the `--log-file`, stderr to its log file. `--no-progress-bar` (rejected without `--backup`) restores the former output instead: `rsync -aRv` with stdout sent to `mnemo_backup_stdout_*`, followed live by a `tail -f` process. Exit codes 0, 23 and 24 count as success (23 and 24 log a warning); 11 means the disk is full; anything else is fatal.

## How `squeeze_dups()` works

There are two modes. 1 (`SQUEEZE_MOVE`, `--squeeze-mode discard`) moves the discarded copies out of the sources into the destination. 2 (`SQUEEZE_MERGE`, `--squeeze-mode merge`) copies a squeezed tree to the destination. `SQUEEZE_MODE_NAMES` maps the flag values to them; `mnemo.py` rejects `--squeeze-mode` without `--squeeze-dups`. Without the flag, `ask_squeeze_mode()` asks, in dry-run too, but only after the nested-source and overlap checks, so a bad destination fails without prompting. Both modes share `find_duplicate_groups()` and `choose_from_groups()`, which shows each group and returns `(picks, skipped, sticky, quit_requested)`, with picks as `[(digest, paths, kept)]`.

### Mode 1: `move_dups()`

The chosen copy stays in place; the others are moved to `trash_dir()` = `DEST/<abs path of src>/mnemo-trash/<path relative to src>`. Nothing is deleted outright, and nothing else is copied. Because mode 1 writes under `DEST/<abs path of src>` like mode 2, the nested-source check, the overlap checks, the "Proceed?" prompt (worded "Discarded copies will be moved to …/mnemo-trash") and `prepare_destination()` all run before the branch. Free space on the destination is deliberately not checked.

For each source: ask about every group, build `[(discarded, kept, digest)]`, and call `move_discarded()`. For each file, that function:

1. re-hashes the kept copy (once per kept file) and skips if it no longer matches the scanned md5;
2. skips if `os.path.samefile(discarded, kept)` (a hardlink or bind-mount alias: moving it frees nothing, or moves the kept copy out);
3. picks a target with `free_trash_path()`, which appends `~N` and never overwrites;
4. calls `move_verified()`. That tries `os.rename`. On `EXDEV`, it does `copy2` to `<target>.mnemo-partial`, checks the md5, `os.replace`s it into place, and only then removes the original. On any failure the partial is removed and the original stays.

Moves are appended to `logs/mnemo_squeeze_dups_moved_*.csv` (`moved_path,trash_path,kept_path,md5sum`). On `q`, the current source's choices so far are still moved, and later sources are skipped. The summary shows source `du` before -> after and the trash size, and `spared space` is the source shrinkage. Dry-run logs `Would move` lines and `would spare about` (sum of file sizes). Empty directories are left in the source. The directory name is `mnemo-trash` (`SQUEEZE_TRASH_DIR`), spelled as the user asked.

### Mode 2: copy to the destination

It copies each source to `DEST/<absolute path of source>`, keeping only one copy of each set of identical files. Each source is handled on its own; duplicates are never matched across sources. The blacklist, `--exclude` and git-repo exclusion are deliberately **not** applied here.

0. After those checks, and before `prepare_destination()`, it asks `Ready to squeeze duplicates. Output directory will be … Proceed? [y/N]`, listing every `DEST/<abs path of source>`. Only yes continues; no, Enter, Ctrl-C and EOF abort with exit 1. This exists because the user often forgets `--destination` and gets the default. Dry-run skips the prompt and only logs the output dirs. Scripted test runs must therefore pass `--squeeze-mode` (or feed `1`/`2` on stdin) and then feed `y`; `tests/squeeze_dups.sh` does this. Mode 1 shows the same prompt.
1. `find_duplicate_groups()` walks the source and buckets files by size, then md5-hashes only the files whose size matches another's. It returns `(groups, singles)`. Singles are everything else: unique files, empty files, symlinks (including symlinks to directories), and unreadable files, which are left for rsync to report.
2. For each group, the paths are listed sorted alphabetically and `choose_from_groups()` asks: `N` picks that file; `a`/`b` mean always first/always last, sticky for the rest of the run (no more prompts); `s` skips the group, so none of its files are copied; `q`, Ctrl-C or EOF quits.
3. `rsync_file_list()` copies the chosen duplicates plus all singles in a single `rsync -a --from0 --files-from=LIST --out-format=%n / DEST/` pass. LIST paths are relative to `/`, so `--files-from`'s implied `--relative` recreates them as `DEST/<abs path>`, as `--backup` does, so files already up to date are skipped and an existing target is overwritten. It reads rsync's stdout and logs one line per transferred file, tagged `chosen duplicate` or `non-duplicate`, skipping directory lines. It then logs how many entries were already up to date. Dry-run adds `--dry-run` and logs `[DRY-RUN] Would copy …` lines instead. It uses the same exit-code rules as `backup()`. LIST is a NUL-separated temp file, deleted afterwards. The readable record is the CSV, written with the `csv` module (so odd names are quoted). Before the copy, `squeeze_dups()` md5-hashes every single that is a regular file (not a symlink) and was never hashed, so the CSV `md5sum` is empty only for symlinks and unreadable files. This is a full read of the source, which is the expensive part on big trees. Singles come from `find_duplicate_groups()` as `(path, md5 or None)` pairs, and chosen duplicates are tracked as `(path, md5)`.

On `q`, only the choices made so far in the current source are copied, without its singles, and the remaining sources aren't processed. At the end, for every source processed, it logs the size of the source and of `DEST/<abs path of source>` (`n/a` if missing, e.g. in dry-run). The final elapsed-time line ends with `, spared space: X`, the sum of source minus copy over all processed sources. Sizes are measured with `du -s --block-size=1` (`du_bytes()`) and formatted by `human_size()`, which matches `du -h` output (1024-based, rounded up, one decimal below 10). That way the spared figure is exact, not a difference of rounded strings. Nothing in the sources is ever modified.

## How `sed_names()` works

`--sed-names` never touches the destination. `--from`/`--to` are validated in `mnemo.py` by `check_sed_names_args()`: both required, both matching `SED_NAMES_ALLOWED` (`[A-Za-z0-9._-]+`, so no `/`, no empty string, nothing a shell or regex would interpret), and different. `--from`/`--to` without `--sed-names` is an argparse error. The replacement is `str.replace`: literal, case-sensitive, every occurrence in a name.

1. It halts if one source lies inside another, since its entries would be planned twice.
2. `plan_renames()` walks each source with `os.walk(topdown=False)` and returns `[(parent, name, new_name, kind)]` (`kind` is `dir`, `file` or `link`), deepest first. Children are renamed while their parent still has its old name, so every planned path stays valid. Source roots are never renamed. Symlinks, including those to directories, are renamed as links and never followed.
3. `find_conflicts()` marks entries to skip: the new name is `.`/`..`, something else already exists there, or an earlier entry claims the same new path. A target that `samestat`s the entry itself (a case-only rename on a case-insensitive filesystem) is not a conflict.
4. It prints every entry in path order (`print`, as a raw listing), with conflicts tagged `[SKIPPED: target already exists]`, then logs the totals by kind. Dry-run stops here. Otherwise `ask_yes_no()` must say yes; anything else exits 1.
5. Each rename re-checks the target right before `os.rename`, because `os.rename` silently replaces an existing file. Failures are logged and the run goes on, then exits 1 at the end.

## How `--split` works

`--split CHUNK` extends `--heavy-size` (argparse rejects it alone, and a CHUNK of 0). `main()` collects `find_bigger_than(…, show=False)` over the sources and hands the list to `split_files()`. The user's design choices, keep them: 7z volumes with no compression, the `--backup` layout, a `splitted_` prefix, files not bigger than CHUNK skipped, always verified, free space checked like `--backup`, existing dirs skipped without any staleness check.

1. It halts if `7z` is missing, then runs `resolve_destination()` and `check_destination_outside_sources()`.
2. Each file goes to `split_dir()` = `DEST/<abs dir of the file>/splitted_<name>`. It's skipped if the file isn't bigger than CHUNK or if that dir already exists (`lexists`). Files are deduplicated, since nested sources can list one twice.
3. It prints the plan (`print`: to split with `~ceil(size/CHUNK)` volumes, then the skipped ones with their reason) and logs the totals. With nothing to split it returns. Dry-run calls `prepare_destination()` (log only) and stops.
4. If the total size exceeds the destination mount's free space, it warns and asks, unless `--permissive`. Then `Split these N files into DEST? [y/N]`, then `prepare_destination()`, which refuses `/`.
5. `split_one()` works in a hidden sibling `.splitted_<name>.mnemo-partial` (removed first if a crashed run left one). It runs `7z a -t7z -mx0 -v<CHUNK>b -spd -y ARCHIVE -- NAME` with cwd set to the file's dir: `-spd` turns off wildcards, `--` turns off switches and `@listfile` parsing, and the archive stores the bare name. Then `7z t NAME.7z.001`. Only after both succeed is the partial dir renamed to `splitted_<name>`. Any failure, Ctrl-C included, removes it. `run_7z()` adds `-bso0` and `-bsp1` (progress) on a terminal, and joins 7z's stderr into one warning line. Failures are counted and the run exits 1 at the end.

### `--unsplit`

A mode of its own (in the group), which ignores `--destination`. The user chose to **keep** the `splitted_` dirs after rebuilding.

1. `find_split_dirs()` walks each source for `splitted_<name>` dirs (not followed when symlinked, and not entered). They are deduplicated across nested sources. Each one is to rebuild, skipped because `<name>` already exists next to it (never overwritten), or skipped because it has no `<name>.7z.001`.
2. It prints the plan, then checks free space **per mount** (each file is rebuilt on its dir's mount) and asks like `--split`, then `Rebuild these N files…? [y/N]`. Dry-run stops after the plan.
3. `unsplit_one()` runs `7z x -o<partial> -spd -y -- <name>.7z.001` into a hidden sibling `.<name>.mnemo-partial`, and moves `<name>` into place only if 7z exited 0, the file is there, and the target is still free. **On a CRC error 7z exits non-zero but leaves the damaged file**, hence the partial dir. **7z replaces `*` in the `-o` path with the archive name**, so the partial dir's name has `*` replaced by `_`. The partial dir is always removed.

## How `stt()` works

`--stt` never touches the destination. It writes `FILE.txt` (the full name plus `.txt`) next to every `.m4a`/`.aac`/`.amr` file under each source, matching the extension case-insensitively. Files whose `.txt` exists are skipped, which makes runs resumable.

1. `main()` calls `ensure_stt_runtime(script)` with its own path right after parsing, before anything is logged, unless it's a dry run. That re-execs `mnemo.py` with `.venv/bin/python` and `LD_LIBRARY_PATH` set to the venv's `site-packages/nvidia/*/lib` dirs, since the loader only reads that variable at process start. `MNEMO_STT_REEXEC=1` prevents a loop. The parent's log file, still empty, is deleted first, so each run leaves a single log. A dry run doesn't need the venv: it only lists files.
2. All `MNEMO_*` settings are read through `get_env()` before the model loads, so a bad value fails fast. The defaults are documented in the README.
3. `load_whisper_model()` resolves `MNEMO_DEVICE=auto` with `ctranslate2.get_cuda_device_count()`. If the requested compute type isn't in `get_supported_compute_types(device)`, it takes the first supported one from `STT_COMPUTE_FALLBACK`. On the user's Pascal GPU, `float16` isn't supported, so this gives `int8_float32`. Missing CUDA libraries only show up at inference time, so the GPU model transcribes one second of silence as a warm-up. Any exception there rebuilds the model on CPU.
4. One `WhisperModel` with `num_workers=N` is shared by a `ThreadPoolExecutor` of N threads, which is faster-whisper's supported way of running transcriptions concurrently. Each transcript goes to a hidden `.FILE.txt.*.part` temp file in the same directory and is `os.replace`d into place. On Ctrl-C the pending futures are cancelled, the in-flight temp files removed, and the process ends with `os._exit(1)`, because the worker threads are stuck in native code.

Pins: `av<19` because PyAV 19 removed the `metadata_errors` argument that faster-whisper 1.2.1 passes to `av.open()`, and Python 3.12 because the system Python (3.14) is ahead of faster-whisper's native wheels.

## Conventions

- Python follows PEP 8 with a 120-character line limit. Check with `uvx pycodestyle --max-line-length=120 mnemo/` (and `uvx pyflakes mnemo/`); both must be clean. Wrap long log messages and help strings with implicit string concatenation, and long calls with aligned continuation lines.
- Output goes through the module `logger`, which writes to both stdout and `logs/mnemo_log_*`. Use `print` only for raw listings (such as `--verbose` file lists) and prompt feedback.
- Fatal conditions use `logger.error(...)` followed by `sys.exit(1)`.
- **Every prompt goes through `ask()` / `ask_yes_no()` / `ask_number()` in `__init__.py`; never call `input()` directly.** They re-ask on any unrecognised answer, so a typo is never taken as a choice. `ask_yes_no` accepts y/yes/n/no, with Enter meaning no. `ask_number` validates with `isdecimal()`, because `isdigit()` accepts characters like `²` that `int()` rejects. All of them return None on Ctrl-C/EOF, which callers treat as no or abort.
- External commands are passed as argument lists to `subprocess.run`. The exception is `find_heavy`, which uses a `shell=True` pipeline and quotes the path with `list2cmdline`.
- This tool writes to the user's backup drive. Never run it for real (without `--dry-run`), and especially never with `--delete`, unless the user asks. For testing, use throwaway directories as both source and `--destination`, on a mount other than `/` (for example `/tmp` when it's a tmpfs).
