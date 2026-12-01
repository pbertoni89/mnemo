#!/bin/bash

driverPy="$(dirname "${BASH_SOURCE[0]}")"/mnemo/driver.py
dirRepo="$(dirname "${driverPy}")/.."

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
