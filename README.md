# mnemo

A small backup helper for Linux. It copies the directories you care about onto an external drive with `rsync`, and it gives you a few tools for deciding what is worth copying.

- **Incremental**: only new or changed files are copied, so the second run is much faster than the first.
- **Safe by default**: it refuses to write anywhere that isn't a separate mount or that lies inside a folder being backed up, checks free space before starting, asks before deleting anything, and has `--dry-run` for every mode.
- **Transcripts of voice notes**: `--stt` writes a text transcript next to each audio recording, so they can be searched (see below).
- **Readable layout**: `--backup` puts files at `DESTINATION/<their absolute path>`. For example, `/home/me/Documents/cv.pdf` ends up at `DESTINATION/home/me/Documents/cv.pdf`, so restoring a file is a plain copy. `--squeeze-dups` uses the same layout.

## Requirements

- Python 3 (standard library only)
- For `--stt` only: [uv](https://docs.astral.sh/uv/), which builds a separate environment with [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (see below). An NVIDIA GPU is used if present.
- `rsync` 3.1 or later (for `--info=progress2`), plus `du`, `find` and `tail` (coreutils/findutils; `tail` only for `--no-progress-bar`)
- `ncdu` (optional), used to investigate when the destination is too small

## Setup

```bash
git clone <this repo> ~/opt/mnemo
cd ~/opt/mnemo
```

Create two plain-text files in the repo root. Like every `whitelist_*.txt` and `blacklist_*.txt`, they are gitignored, because they're specific to your machine. The suffix names a profile: `mnemo.sh`'s `mnemo_quick_personal` reads the `_personal` pair, and `mnemo_quick_work` reads `whitelist_work.txt` and `blacklist_work.txt`.

**`whitelist_personal.txt`** lists what to back up, one directory per line. Lines starting with `#` are comments.

```text
/home/me/Documents
/home/me/Pictures
/home/me/opt
```

**`blacklist_personal.txt`** lists what to skip, using `rsync` exclude patterns, one per line. A leading `/` anchors a pattern at the full path (`/home/me/.cache/`), and a trailing `/` makes it match directories only; either way the space estimate leaves the match out too.

```text
# DIRECTORIES
node_modules
.venv
cmake-build-debug
Trash-1000

# FILES
*.iso
*.tmp
```

Optionally, load the shell shortcuts:

```bash
source ~/opt/mnemo/mnemo.sh   # add this to ~/.bashrc to always have them
```

Then type `mnemo_` and press Tab to see them. Run instead of sourced, `mnemo.sh` passes its arguments to `mnemo/driver.py`, so `~/opt/mnemo/mnemo.sh --heavy-number 20 --source ~/Downloads` works from anywhere.

## Usage

```text
driver.py (--backup | --heavy-number [N] | --heavy-size SIZE | --crowded [N] | --squeeze-dups | --stt | --sed-names | --unsplit) [options]
```

Pick exactly one mode.

| Mode | What it does |
|---|---|
| `--backup` | Copies the sources to the destination. |
| `--heavy-number [N]` | Lists the N largest files in each source (default 10). |
| `--unsplit` | Rebuilds the original file next to every `splitted_<name>` folder made by `--split` in the sources, keeping the folders. Ignores `--destination`. |
| `--heavy-size SIZE` | Lists every file in each source bigger than SIZE, largest first. SIZE is a number with an optional unit: `5` (bytes), `1B`, `2KB`, `3MB`, `1.5GB`, `1TB`. Units are powers of 1024, so `KB` and `KiB` mean the same; case doesn't matter. |
| `--crowded [N]` | Lists the N directories with the most files directly inside them, in each source (default 10). Symlinks are not counted or followed. |
| `--squeeze-dups` | Keeps only one copy of each set of identical files, chosen by you. It either moves the other copies out of the sources into the destination, or copies a squeezed version of each source to the destination. |
| `--stt` | Transcribes every `.m4a`, `.aac` and `.amr` file in the sources to a `.txt` file next to it. Ignores `--destination`. |
| `--sed-names` | Renames every file and folder in the sources whose name contains `--from`, replacing that text with `--to`. Ignores `--destination`. |

| Option | Meaning |
|---|---|
| `--source DIR [DIR ...]` | Directories to work on. |
| `--whitelist FILE` | Reads the directories to work on from a file (it can be combined with `--source`). |
| `--destination DIR` | Where to copy to. Must be on a separate mount, such as a USB drive. A trailing `/` makes no difference. It must be a directory: if it doesn't exist yet it is created, but an existing file there (or above it) is refused. Default: `/run/media/pbertoni/storage/pb-backup/`. |
| `--from OLD`, `--to NEW` | `--sed-names` only: the text to replace in names, and its replacement. |
| `--split CHUNK` | `--heavy-size` only: cuts each listed file bigger than CHUNK into 7z volumes of CHUNK bytes under the destination (same size syntax; see below). |
| `--squeeze-mode discard\|merge` | `--squeeze-dups` only: mode 1 (`discard`) or mode 2 (`merge`), so it isn't asked. |
| `--blacklist FILE` | `rsync` exclude patterns (`--backup` only). |
| `--exclude PAT [PAT ...]` | Extra exclude patterns on the command line (`--backup` only). |
| `--dry-run` | Shows what would happen without copying anything. |
| `--delete` | Also deletes files from the destination that no longer exist in the sources. They are listed first, and you are asked to confirm. |
| `--permissive` | Skips the free-space check and doesn't ask (`--backup`, `--split`, `--unsplit`). |
| `--also-repos` | Also backs up git repositories, which are skipped by default. |
| `--no-cache` | Rescans for git repositories instead of using the cache. |
| `--no-progress-bar` | `--backup` only: instead of rsync's single progress line (bytes, %, speed, time left), print the name of every transferred file as it goes. |
| `-v`, `--verbose` | Prints the list of selected files instead of saving it to `logs/`. |

Whenever mnemo asks a question, an answer it doesn't recognise is rejected and the question is asked again, so a typo is never taken as a choice. In `[y/N]` questions, pressing Enter means no. Ctrl-C or Ctrl-D at a question aborts the run.

## Examples

### Back up everything in your whitelist

```bash
cd ~/opt/mnemo
./mnemo/driver.py --whitelist whitelist_personal.txt --blacklist blacklist_personal.txt --backup
```

With `mnemo.sh` loaded, `mnemo_quick_personal` does the same thing from any folder. Extra flags are passed on, e.g. `mnemo_quick_personal --dry-run`.

Before copying, mnemo:

1. checks that the destination is on an external mount,
2. skips any git repositories it finds (they usually live on a remote anyway),
3. writes the list of files it will copy to `logs/`,
4. compares the space needed with the space free on the drive.

While it copies, rsync's output scrolls past. When it finishes, mnemo reminds you to unmount the drive (unless the destination is on the same partition as `/`, or on a RAM disk like `/tmp`).

### See what would happen first

```bash
./mnemo/driver.py --whitelist whitelist_personal.txt --blacklist blacklist_personal.txt --backup --dry-run
```

### Back up a single folder to another drive

```bash
./mnemo/driver.py --backup --source ~/Pictures --destination /run/media/me/BIGDISK/backup
```

### Make the backup an exact mirror

This also removes from the destination the files you have deleted locally. Before copying anything, mnemo lists what would go and asks:

```text
./mnemo/driver.py --whitelist whitelist_personal.txt --blacklist blacklist_personal.txt --backup --delete
  /run/media/me/BIGDISK/backup/home/me/Documents/old-cv.pdf
  /run/media/me/BIGDISK/backup/home/me/Pictures/2019/
  ...
DELETE MODE: 312 entries at the destination are not in the sources and would be permanently removed: 309 files and 3 directories. Full list: logs/mnemo_backup_deleting_<timestamp>.txt
Permanently delete these 312 entries from /run/media/me/BIGDISK/backup? [y/N]:
```

- Only the first 100 entries are shown on screen; the log file has them all.
- If nothing would be deleted, mnemo says so and doesn't ask.
- With `--dry-run` you get the same list without the question, and nothing is deleted.
- Files left out by the blacklist or by `--exclude` are never deleted from the destination.

### Find out why the backup is too big

```bash
./mnemo/driver.py --whitelist whitelist_personal.txt --heavy-number 20     # the 20 largest files
./mnemo/driver.py --whitelist whitelist_personal.txt --heavy-size 1GB      # every file over 1 GB
./mnemo/driver.py --whitelist whitelist_personal.txt --crowded 20   # the 20 most crowded folders
```

Add the culprits to `blacklist_personal.txt` and run the backup again. If the destination is too small, `--backup` also offers to open `ncdu` on your largest source.

### Cut big files into chunks

Some files are too big for where they have to go: a FAT32 stick takes at most 4 GB per file, and an upload or mail service often less. `--split CHUNK` cuts every file found by `--heavy-size` into pieces of CHUNK bytes:

```bash
./mnemo/driver.py --heavy-size 4GB --split 2GB --source ~/Videos --destination /run/media/me/STICK --dry-run
./mnemo/driver.py --heavy-size 4GB --split 2GB --source ~/Videos --destination /run/media/me/STICK
```

```text
     11G  /home/me/Videos/2024/trip.mp4  ->  /run/media/me/STICK/home/me/Videos/2024/splitted_trip.mp4/ (~6 volumes)
    8.0G  /home/me/Videos/2025/wedding.mov  ->  /run/media/me/STICK/home/me/Videos/2025/splitted_wedding.mov/ (~4 volumes)
    3.0G  /home/me/Videos/old.mkv  [SKIPPED: not bigger than 2.0G]
2 files to split into 2.0G volumes (19G); skipped: 1 not bigger than 2.0G, 0 already split.
Split these 2 files into /run/media/me/STICK? [y/N]:
```

Each file gets its own `splitted_<name>` folder, in the same place `--backup` would put the file, holding `<name>.7z.001`, `.002`, … To get the files back, let mnemo find every `splitted_` folder under some folders and rebuild each file next to its folder:

```bash
./mnemo/driver.py --unsplit --source /run/media/me/STICK --dry-run
./mnemo/driver.py --unsplit --source /run/media/me/STICK
# -> /run/media/me/STICK/home/me/Videos/2024/trip.mp4, next to splitted_trip.mp4/
```

or do it by hand on one file, with all its volumes in one folder: `7z x trip.mp4.7z.001`.

Things to know:

- It needs `7z` (`dnf install 7zip` / `apt install 7zip`). The volumes aren't compressed, so splitting is about as fast as copying, and the volumes take as much space as the file.
- Each file's volumes are checked with `7z t` before its `splitted_` folder appears. If anything fails, nothing is left behind for that file, and the run ends with exit status 1.
- Files not bigger than CHUNK are listed and skipped: there would be nothing to cut.
- A `splitted_` folder that already exists is skipped, so you can run the same command again after an interruption. It isn't redone if the original changed since; delete it to redo it.
- If the files don't fit in the free space, mnemo warns and asks first (`--permissive` skips that question).
- The original files are never modified.

About `--unsplit`:

- It lists every `splitted_` folder it found, with what it would rebuild and what it skips: files already next to their folder, and folders without a `<name>.7z.001`. Then it asks (after a free-space warning, if needed).
- 7z checks every volume's checksum while extracting. A damaged or missing volume makes that file fail, and nothing is written for it; the others go on, and the run ends with exit status 1.
- An existing file is never overwritten, and the `splitted_` folders are kept. Delete them yourself once you're happy with the result.

### Back up a messy folder without its duplicates

`--squeeze-dups` suits folders like `Downloads` or an old photo dump, where the same file sits in several places. For each set of byte-identical files it shows you every copy and asks which one to keep. First it checks the destination is usable (not inside a source, not overlapping one), then asks what to do with the copies you don't keep:

```text
How do you want to squeeze duplicates?
  1) Just remove the discarded ones (moved out of the sources into DEST/<source path>/mnemo-trash, nothing else is copied) [--squeeze-mode discard]
  2) Squeeze and merge inside destination (the sources are left untouched) [--squeeze-mode merge]
Choice [1-2]:
```

To skip this question, pass `--squeeze-mode discard` (mode 1) or `--squeeze-mode merge` (mode 2).

The questions about each group of duplicates are the same in both modes:

```text
--- Duplicate group 1/2: md5 b1946ac92492d2347c6235b4d2611184, 6 bytes each ---
  1) /home/me/Downloads/baz/gem.txt
  2) /home/me/Downloads/foo/bar.txt
Save which one? [1-2], a=always first, b=always last, s=skip, q=quit: 1
```

| Answer | Effect |
|---|---|
| `1`, `2`, … | Keep that copy. |
| `a` | Keep the first copy, for this group and every group after it, without asking again. |
| `b` | Keep the last copy, for this group and every group after it, without asking again. |
| `s` | Skip this group: leave all its copies in the source (mode 1) or copy none of them (mode 2). |
| `q` | Quit. The choices made so far in the current folder are still carried out; nothing else is done. |

#### Mode 1: move the discarded copies out of the sources

This keeps the chosen copy where it is and moves the others out of your source folders. They go into the destination, under a `mnemo-trash` folder that mirrors where they came from. Nothing is deleted, and nothing else is copied.

```bash
mnemo_squeeze_dups ~/Downloads --destination /run/media/me/BIGDISK/squeezed    # then answer 1
# or, without the question:
mnemo_squeeze_dups ~/Downloads --destination /run/media/me/BIGDISK/squeezed --squeeze-mode discard
```

Pressing `1` in the example above keeps `~/Downloads/baz/gem.txt` and moves `~/Downloads/foo/bar.txt` to `/run/media/me/BIGDISK/squeezed/home/me/Downloads/mnemo-trash/foo/bar.txt`. As in mode 2, mnemo first confirms where things will go:

```text
Ready to squeeze duplicates. Discarded copies will be moved to /run/media/me/BIGDISK/squeezed/home/me/Downloads/mnemo-trash. Proceed? [y/N]:
```

Things to know:

- To undo, move the files back; `logs/mnemo_squeeze_dups_moved_<timestamp>.csv` lists every move as `moved_path,trash_path,kept_path,md5sum`.
- When the destination is on another drive, each file is copied, the copy's md5 is checked, and only then is the original deleted. If anything goes wrong, the original stays where it is.
- Just before moving, mnemo checks the kept copy still matches. If it changed after the scan or is gone, the discarded copy stays in place with a warning.
- A copy that is really the same file as the kept one (a hardlink, or the same file seen through a bind mount) is left alone: moving it would free nothing, or would move the kept copy itself.
- Nothing in `mnemo-trash` is ever overwritten. If a file of the same name is already there from an earlier run, the new one gets `~1`, `~2`, … appended.
- Folders left empty in the source are not removed.
- At the end mnemo shows each source folder's size before and after, the size of its `mnemo-trash`, and the total space spared in the sources.
- With `--dry-run`, it lists what it would move and an estimate of the space spared, and moves nothing.
- `mnemo-trash` sits inside `DESTINATION/<source path>`, the same folder mode 2 and `--backup` write to. If you use them with the same destination, the trash ends up inside the copy. `--backup --delete` never deletes a `mnemo-trash` folder, even though it isn't in the sources.

#### Mode 2: squeeze and merge inside the destination

This copies everything to the destination, except the copies you didn't choose. Your source folders are left untouched.

```bash
./mnemo/driver.py --squeeze-dups --source ~/Downloads --destination /run/media/me/BIGDISK/squeezed
# or, with mnemo.sh loaded:
mnemo_squeeze_dups ~/Downloads --destination /run/media/me/BIGDISK/squeezed
```

As with `--backup`, each source keeps its full path under the destination, so `~/Downloads` becomes `/run/media/me/BIGDISK/squeezed/home/me/Downloads`. If the destination is your backup folder, the squeezed copy lands exactly where `--backup` would put the same files.

mnemo refuses a source that lies inside another source (for example `~/Downloads` and `~/Downloads/old`), because duplicates are matched per source and the two would be squeezed into the same place.

Before doing anything, mnemo shows where the output will go and waits for confirmation. This is handy when you forget `--destination` and would otherwise get the default:

```text
Ready to squeeze duplicates. Output directory will be /run/media/pbertoni/storage/pb-backup/home/me/Downloads. Proceed? [y/N]:
```

`n` or just pressing Enter stops without creating or copying anything. With `--dry-run` there's no question; the output folder is only printed.

In the example above, pressing `1` saves `DESTINATION/home/me/Downloads/baz/gem.txt`. `foo/bar.txt` is not copied.

Things to know:

- Your answers are collected first. The copying happens in one go afterwards, so you can answer and walk away.
- Files with no duplicates are copied without asking, along with empty files and symlinks.
- Each file actually copied gets its own line on screen and in the log, for example `Copied (non-duplicate): /home/me/Downloads/x/u` or `Copied (chosen duplicate): /home/me/Downloads/baz/gem.txt`. Files already up to date at the destination aren't copied again; only their number is reported.
- Duplicates are matched only within the same `--source` folder, not across folders.
- The blacklist does **not** apply to this mode.
- Your source folders are never modified. To free space in the sources themselves, use mode 1.
- At the end, mnemo shows how much space each source and its squeezed copy take, and the total space spared across all sources:

  ```text
  --- Space used (du -sh) ---
       41G  /home/me/Downloads
       29G  /run/media/me/BIGDISK/squeezed/home/me/Downloads
  squeeze_dups elapsed time: 00h 12m 40s, spared space: 12G
  ```

  On a dry run nothing is copied, so the copy's size and the spared space show `n/a`.

Each run also records every file it sent to the destination in `logs/mnemo_squeeze_dups_<timestamp>.csv`:

```csv
was_dup,md5sum,path
true,b1946ac92492d2347c6235b4d2611184,/home/me/Downloads/baz/gem.txt
false,58695d384396a0e0c2ed9cbd9dbb5076,/home/me/Downloads/x/u
false,d41d8cd98f00b204e9800998ecf8427e,/home/me/Downloads/e1
false,,/home/me/Downloads/x/linkdir
```

- `was_dup` is `true` for the copy you chose from a duplicate group and `false` for everything else.
- `md5sum` is filled for every regular file, so it matches what `md5sum FILE` prints. It's empty only for symlinks and unreadable files. Hashing reads every file once, so on a large source expect a "Hashing … for the CSV record" step that takes about as long as reading the whole source.
- Copies you didn't choose, and groups you skipped, aren't listed.

A quick way to see only the duplicates you kept: `grep '^true,' logs/mnemo_squeeze_dups_*.csv`.

To preview the choices and the list of files that would be copied, without copying anything:

```bash
mnemo_squeeze_dups ~/Downloads --destination /run/media/me/BIGDISK/squeezed --dry-run
```

A dry run still asks which mode you want (unless `--squeeze-mode` is given), since that decides what gets previewed.

### Transcribe voice recordings

`--stt` (speech-to-text) finds every `.m4a`, `.aac` and `.amr` file under each source, in any letter case, and writes its transcript next to it, adding `.txt` to the name: `memo.m4a` gets `memo.m4a.txt`. Nothing is copied and `--destination` is ignored.

It needs faster-whisper, which is the only part of mnemo that isn't in the standard library, so it lives in its own environment in `.venv/` in the repo. Create it once, with `mnemo.sh` loaded:

```bash
mnemo_stt_setup         # creates .venv/ (Python 3.12, faster-whisper, CUDA libraries if there's an NVIDIA GPU)
mnemo_stt_setup force   # deletes .venv/ and builds it again
```

Then:

```bash
mnemo_stt ~/Recordings ~/Phone/Voice --dry-run   # list the files that would be transcribed
mnemo_stt ~/Recordings ~/Phone/Voice
# or: ./mnemo/driver.py --stt --source ~/Recordings ~/Phone/Voice
```

You can run `mnemo/driver.py` with the system Python: for `--stt`, it restarts itself inside `.venv/`. The first run downloads the Whisper model into `~/.cache/huggingface`.

```text
Loading Whisper model: model=small, device=cuda, compute_type=int8_float32, num_workers=2, cpu_threads=4
Transcribing 3 files: language=auto, beam_size=5, vad_filter=True
[1/3] /home/me/Recordings/sub/ciao.aac.txt (it 91%, 3s audio in 2s)
[2/3] /home/me/Recordings/memo.m4a.txt (en 96%, 4s audio in 3s)
```

Things to know:

- Several files are transcribed in parallel (see `MNEMO_NUM_WORKERS`). Lines appear in the order files finish.
- Files that already have a `.txt` are skipped, so if you stop a run with Ctrl-C, running it again picks up where it stopped. To transcribe a file again, delete its `.txt`.
- A `.txt` is never left half-written: each transcript is written to a hidden temporary file and renamed when complete.
- If the GPU can't be used (no CUDA libraries, unsupported compute type, out of memory at load), mnemo says so and continues on the CPU.
- A file that fails to transcribe is logged and the others go on. The run then exits with status 1.

Settings come from environment variables, for example `MNEMO_MODEL=medium MNEMO_LANGUAGE=it mnemo_stt ~/Recordings`:

| Variable | Default | Meaning |
|---|---|---|
| `MNEMO_MODEL` | `small` | Whisper model name (`tiny`, `base`, `small`, `medium`, `large-v3`, …) or path. |
| `MNEMO_DEVICE` | `auto` | `cuda`, `cpu`, or `auto` (the GPU if there is one). |
| `MNEMO_COMPUTE_TYPE` | `float16` on GPU, `int8` on CPU | If the device doesn't support it, the best supported type is used instead, with a warning. Older GPUs (before compute capability 7.0, such as Pascal cards) have no efficient `float16` and get `int8_float32`. |
| `MNEMO_NUM_WORKERS` | 2 on GPU, CPU cores / 4 on CPU | Files transcribed at the same time. On GPU each one needs extra video memory. |
| `MNEMO_CPU_THREADS` | CPU cores / workers | Threads per worker. |
| `MNEMO_LANGUAGE` | detected per file | Language code, such as `en` or `it`. Setting it skips detection. |
| `MNEMO_BEAM_SIZE` | `5` | Beam search width. `1` is faster and a bit less accurate. |
| `MNEMO_VAD_FILTER` | `true` | Skip silences before transcribing. This avoids invented text during long pauses. |

### Rename files and folders in bulk

`--sed-names` replaces a piece of text in the names of every file and folder under the sources, at any depth. Only names change: nothing is moved, and the source folders themselves keep their names.

```bash
mnemo_sed_names PB_Sogno sogno ~/Recordings/sogni --dry-run   # list what would be renamed
mnemo_sed_names PB_Sogno sogno ~/Recordings/sogni
# or: ./mnemo/driver.py --sed-names --source ~/Recordings/sogni --from PB_Sogno --to sogno
```

With `--from PB_Sogno --to sogno`, `AbcdPB_Sogno_Kek` becomes `Abcdsogno_Kek`. mnemo first lists every rename and the totals, then asks before touching anything:

```text
  dir   /home/me/Recordings/sogni/AbcdPB_Sogno_Kek  ->  Abcdsogno_Kek
  file  /home/me/Recordings/sogni/AbcdPB_Sogno_Kek/20250417_PB_Sogno_Cavallo.m4a  ->  20250417_sogno_Cavallo.m4a
2 entries to rename: 1 files and 1 directories
Rename these 2 entries? [y/N]:
```

Things to know:

- `--from` and `--to` are plain text, not patterns, and the match is case-sensitive: `pb_sogno` is left alone. Both may only contain letters, digits, `.`, `-` and `_`.
- Every occurrence in a name is replaced: `PB_Sogno-PB_Sogno.txt` becomes `sogno-sogno.txt`.
- Nothing is ever overwritten. If the new name is already taken, that entry is marked `[SKIPPED: target already exists]` in the list and left as it is.
- Symlinks are renamed themselves; what they point to is not followed or changed.
- `--dry-run` shows the list and the totals, and renames nothing.
- `logs/mnemo_sed_names_<timestamp>.csv` lists every rename as `old_path,new_path`, so you can undo them.

## Logs

Every run writes into `logs/` in the repo, with a timestamp in each file name:

| File | Contents |
|---|---|
| `mnemo_log_*.log` | Everything printed on screen. |
| `mnemo_selected_*.txt` | The files `--backup` selected. |
| `mnemo_backup_rsync_*.log` | Every file `--backup` transferred (rsync's `--log-file`). Follow it with `tail -f` during a run. |
| `mnemo_backup_stdout_*.log` | With `--no-progress-bar`, rsync's `-v` output instead: every transferred file. |
| `mnemo_backup_stderr_*.log` | rsync's errors during `--backup`. |
| `mnemo_backup_deleting_*.txt` | What `--backup --delete` deleted (or would delete, with `--dry-run`) from the destination. |
| `mnemo_squeeze_dups_*.csv` | Every file `--squeeze-dups` copied or found up to date, as `was_dup,md5sum,path` (see below). |
| `mnemo_squeeze_dups_stderr_*.log` | rsync's errors during `--squeeze-dups`. |
| `mnemo_sed_names_*.csv` | Every rename `--sed-names` did, as `old_path,new_path`. |
| `mnemo_squeeze_dups_moved_*.csv` | Every file `--squeeze-dups` mode 1 moved to `mnemo-trash`, as `moved_path,trash_path,kept_path,md5sum`. |

To follow a long backup from another terminal:

```bash
watch ls -lh ~/opt/mnemo/logs/mnemo_backup_*
```

## Compacting VirtualBoxVDIs:
Read this [guide](https://gemini.google.com/app/6d2a37f6d31d8fff?pli=1).

### Zero out free space inside the guest OS
With the VM running:

#### Linux
```
sudo dd if=/dev/zero of=/zerofile bs=1M
sudo fstrim -av  # if SSD/discard is enabled
sudo rm -f /zerofile
```
#### Windows
```
.\cipher.exe /wC:\
```
Or better:
```
$stream = [System.IO.File]::Create("C:\zerofile.tmp")
$buf = New-Object byte[] (1MB) # initialized to 0x00 by default in .NET
try {
    while ($true) { $stream.Write($buf, 0, $buf.Length) }
} catch [System.IO.IOException] {
    # Expected when disk hits 0 bytes free
} finally {
    $stream.Close()
    Remove-Item "C:\zerofile.tmp" -Force
}
```
Then shut down the VM completely.

### On the host

```
VBoxManage modifymedium disk /path/to/disk.vdi --compact
```

## Troubleshooting

- **"Destination mountpoint is '/'"**: the drive isn't mounted, so the destination would end up on your system disk. Mount the drive and try again.
- **"Permission denied creating destination directory"**: same cause; check that the drive is mounted and writable.
- **"Destination … is inside source …"**: the destination is one of the folders being backed up, or lies inside one. Every run would copy the backup into itself. Pick a destination outside all sources, such as a sibling folder (`../something`).
- **"Source … would be written to …, which overlaps it"** (`--squeeze-dups`): the copy would land on the source itself, for example with `--destination /` or a destination containing a symlink back into the sources. Use a different destination.
- **A new git repository is still being backed up, or an old one skipped**: the list of repositories is cached in `.cache/cache.json`. Delete that file to rescan, or use `--no-cache` for a single run.
- **"Backup completed with rsync warnings (code 23/24)"**: some files couldn't be read or vanished during the copy. Check the `*_stderr_*` log for details.


## Open issues

- adding new git repositories won't make them available i.e. the cache.json should always be updated to discover them

