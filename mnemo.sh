#!/bin/bash

driverPy="$(dirname "${BASH_SOURCE[0]}")"/mnemo/driver.py
dirRepo="$(dirname "${driverPy}")/.."

# Executed rather than sourced: act as driver.py itself, e.g. ./mnemo.sh --heavy-number 20 --source ~/Downloads
if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
  exec "${driverPy}" "$@"
fi

function mnemo_quick_personal() {
  clear
  ${driverPy} --whitelist "${dirRepo}/whitelist_personal.txt" --blacklist "${dirRepo}/blacklist_personal.txt" \
    --destination /run/media/pbertoni/storage/pb-backup/ --backup "${@}"
}


# Usage: mnemo_quick_work [--dry-run] [other driver.py flags]
# Backs up all of /home (minus blacklist_work.txt) to the work SSD (git repos skipped).
# Works from any cwd: the lists are taken from the repo dir.
function mnemo_quick_work() {
  clear
  ${driverPy} --whitelist "${dirRepo}/whitelist_work.txt" --blacklist "${dirRepo}/blacklist_work.txt" \
    --destination /media/bug/BG-BKP/ --backup "${@}"
}


# Usage: mnemo_squeeze_dups DIR [DIR...] [--dry-run] [--destination DEST]
function mnemo_squeeze_dups() {
  ${driverPy} --squeeze-dups --source "${@}"
}


# Usage: mnemo_stt DIR [DIR...] [--dry-run]
# Writes FILE.txt next to every .m4a/.aac/.amr FILE under the given dirs.
function mnemo_stt() {
  ${driverPy} --stt --source "${@}"
}


# Usage: mnemo_crowded N DIR [DIR...]
# Lists the N dirs with the most files under each given dir.
function mnemo_crowded() {
  if [[ $# -lt 2 || ! "${1}" =~ ^[0-9]+$ ]]; then
    echo "Usage: mnemo_crowded N DIR [DIR...]" >&2
    return 1
  fi
  local n="${1}"
  shift
  ${driverPy} --crowded "${n}" --source "${@}"
}


# Usage: mnemo_sed_names FROM TO DIR [DIR...] [--dry-run]
# Replaces FROM with TO in the name of every file and dir under the given dirs (asks first).
function mnemo_sed_names() {
  if [[ $# -lt 3 ]]; then
    echo "Usage: mnemo_sed_names FROM TO DIR [DIR...] [--dry-run]" >&2
    return 1
  fi
  local from="${1}" to="${2}"
  shift 2
  ${driverPy} --sed-names --from "${from}" --to "${to}" --source "${@}"
}


# Usage: mnemo_stt_setup [force]
# Creates the uv environment (REPO/.venv) that --stt needs: faster-whisper, plus the
# CUDA 12 / cuDNN 9 runtime wheels when an NVIDIA GPU is visible. "force" recreates it.
function mnemo_stt_setup() {
  local repo venv
  repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  venv="${repo}/.venv"

  if ! command -v uv >/dev/null 2>&1; then
    echo "mnemo_stt_setup: uv not found, see https://docs.astral.sh/uv/" >&2
    return 1
  fi

  if [[ "${1}" == "force" ]]; then
    rm -rf "${venv}"
  elif [[ -n "${1}" ]]; then
    echo "Usage: mnemo_stt_setup [force]" >&2
    return 1
  fi

  if [[ ! -x "${venv}/bin/python" ]]; then
    # faster-whisper's native deps lag behind new Python releases, so pin one they support
    uv venv --python 3.12 "${venv}" || return 1
  fi

  # av 19 dropped the metadata_errors argument that faster-whisper 1.2.x passes to av.open()
  local pkgs=(faster-whisper "av<19")
  if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
    echo "mnemo_stt_setup: NVIDIA GPU found, also installing the CUDA runtime libraries"
    pkgs+=(nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*")
  else
    echo "mnemo_stt_setup: no NVIDIA GPU found, transcription will run on CPU"
  fi

  uv pip install --python "${venv}/bin/python" "${pkgs[@]}" || return 1
  "${venv}/bin/python" -c 'import faster_whisper, ctranslate2; print("faster-whisper", faster_whisper.__version__, "- CUDA devices:", ctranslate2.get_cuda_device_count())'
}


function mnemo_old_stuff_ignore_yet_keep_me() {
  dstPathRoot=/run/media/pbertoni/PBHDL/$(date -I"minutes")-linux-backup
  dstPathArch=${dstPathRoot}.tar.gz
  dstPathLog=${dstPathRoot}.txt

  while true; do
    read -p "Do you wish to backup everything under ${dstPathRoot}? " yn
    case $yn in
      [Yy]* ) break;;
      [Nn]* ) exit;;
      * ) echo "Please answer yes or no.";;
    esac
  done

  set -x

  time sudo tar czfv "${dstPathArch}" \
    --exclude=/backup.tar.gz \
    --exclude=/dev \
    --exclude=/mnt \
    --exclude=/proc \
    --exclude=/sys \
    --exclude=/tmp \
    --exclude=/media \
    --exclude=/lost+found \
    --exclude=/home/pbertoni/.cache \
    --exclude=/home/pbertoni/.mozilla \
    --exclude=/run/media/pbertoni/PBHDL \
    --exclude=/run/media/pbertoni/PBHDW \
    / \
      | tee "${dstPathLog}"

  set +x
}


# Usage: _mnemo_compression_report SOURCE ARCHIVE
# Prints "Source: X GB, Dest: Y GB, Compression Ratio: Z %", where Z is the archive size as a percentage of the
# source (lower is better). GB are 1024^3 bytes, as in mnemo's own space report. A missing source prints n/a.
function _mnemo_compression_report() {
  local src_bytes dst_bytes
  src_bytes="$(stat -c %s "${1}" 2>/dev/null)"
  dst_bytes="$(stat -c %s "${2}" 2>/dev/null)" || return 1
  awk -v s="${src_bytes}" -v d="${dst_bytes}" 'BEGIN {
    gb = 1024 ^ 3
    if (s == "") { printf "    Source: n/a, Dest: %.2f GB, Compression Ratio: n/a\n", d / gb; exit }
    if (s == 0) { printf "    Source: 0.00 GB, Dest: %.2f GB, Compression Ratio: n/a\n", d / gb; exit }
    printf "    Source: %.2f GB, Dest: %.2f GB, Compression Ratio: %.1f %%\n", s / gb, d / gb, 100 * d / s
  }'
}


# Usage: mnemo_compress_vdis
# Packs each VM disk below into DST/NAME.tar.zst. zstd -T0 compresses each file on all cores, so the files go
# one at a time: running them side by side would only split the same cores and the same USB disk.
# Shut the VMs down first: a disk that is in use gives an inconsistent image.
# Each archive is written as NAME.tar.zst.part and renamed when complete, and existing archives are skipped,
# so after an interruption just run it again. Shows a progress bar with pv when it's installed
# (apt install pv / dnf install pv); otherwise zstd prints how much it has read.
# Unpack with: tar -C / --zstd -xf NAME.tar.zst   (or: zstd -dc NAME.tar.zst | tar -C / -xf -)
function mnemo_compress_vdis() {
  local dst=/media/bug/BG-BKP/home/r4p/virtualbox-vms/20261201-vdi-tarballs
  # One "NAME PATH" pair per line, packed into DST/NAME.tar.zst; comment out a line to leave that disk out
  local -a pairs=(
    buster      "/home/r4p/virtualbox-vms/HD_Buster64_Base.vdi"
    stretch     "/home/r4p/virtualbox-vms/HD_Stretch64_Base.vdi"
    bookworm    "/home/bug/VirtualBox VMs/bookworm64-xenomai/r4p-image-vbox-disk001.vdi"
    win-jolly   "/home/r4p/virtualbox-vms/win11_optix.vdi"
    win-ansaldo "/home/r4p/orders/ansaldo/250405_ansaldo_automated-line-stack-aem/archives/win11_tia20_up4.vdi"
  )
  if (( ${#pairs[@]} % 2 )); then
    echo "mnemo_compress_vdis: every disk needs a NAME and a PATH, check the pairs list" >&2
    return 1
  fi

  if ! command -v zstd >/dev/null 2>&1; then
    echo "mnemo_compress_vdis: zstd not found (apt install zstd / dnf install zstd)" >&2
    return 1
  fi
  echo "Remember to read 'Compacting VirtualBoxVDIs' section inside README.md!"
  mkdir -p "${dst}" || return 1

  local i n tag name vdi out failed=0
  n=$(( ${#pairs[@]} / 2 ))
  for (( i = 0; i < n; i++ )); do
    name="${pairs[2 * i]}"
    vdi="${pairs[2 * i + 1]}"
    out="${dst}/${name}.tar.zst"
    tag="[$((i + 1))/${n}]"
    if [[ -e "${out}" ]]; then
      echo "${tag} ${out} already exists, skipped"
      _mnemo_compression_report "${vdi}" "${out}"
      continue
    fi
    if [[ ! -f "${vdi}" ]]; then
      echo "${tag} ${vdi} not found, skipped" >&2
      failed=$((failed + 1))
      continue
    fi
    echo "${tag} ${vdi} -> ${out}"
    # -C / with a relative path: the archive holds home/..., as tar would store it anyway, without the warning
    if (
      set -o pipefail
      if command -v pv >/dev/null 2>&1; then
        tar -C / -cf - "${vdi#/}" | pv -s "$(stat -c %s "${vdi}")" | zstd -T0 -q -f -o "${out}.part"
      else
        tar -C / -cf - "${vdi#/}" | zstd -T0 -f -o "${out}.part"
      fi
    ); then
      mv "${out}.part" "${out}" && _mnemo_compression_report "${vdi}" "${out}"
    else
      echo "mnemo_compress_vdis: failed on ${vdi}" >&2
      rm -f "${out}.part"
      failed=$((failed + 1))
    fi
  done
  [[ ${failed} -eq 0 ]]
}


# Only in interactive shells: anything printed while ~/.bashrc is sourced by scp/rsync over ssh breaks them
if [[ $- == *i* ]]; then
  echo "Sourced mnemo.sh. Type mnemo_ and press Tab to discover its functions."
fi
