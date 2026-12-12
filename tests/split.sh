#!/bin/bash
# Exercises --heavy-size SIZE --split CHUNK on a throwaway tree in /tmp. Needs 7z. Exits non-zero on failure.

dirTest=/tmp/mnemo-split-test
src=${dirTest}/src
dest=${dirTest}/dest
copy=${dest}${src}   # same DEST/<absolute path> layout as --backup

# Usage: check DESCRIPTION COMMAND...   (passes if COMMAND succeeds)
function check()
{
  local what=$1; shift
  if "$@"; then
    echo "OK: ${what}"
  else
    echo "FAIL: ${what}"
    failures=$((failures + 1))
  fi
}

# Usage: expect_exit STATUS ARGS...   (runs driver.py; its output is kept in ${out})
function expect_exit()
{
  local expected=$1; shift
  out="$("${driverPyPath}" "$@" 2>&1)"
  local status=$?
  echo "${out}"
  check "exit ${expected} for: $*" test ${status} -eq ${expected}
}

# Usage: restores_to SPLIT_DIR ORIGINAL   (extracts the volumes elsewhere and compares with the original)
function restores_to()
{
  local name tmp
  name="$(basename "$2")"
  tmp="$(mktemp -d)"
  7z x -bso0 -bsp0 -o"${tmp}" "$1/${name}.7z.001" && cmp -s "${tmp}/${name}" "$2"
  local status=$?
  rm -rf "${tmp}"
  return ${status}
}

rootPath="$(realpath "$(dirname "${BASH_SOURCE[0]}")/..")"
pushd "${rootPath}" || exit 1
driverPyPath=./mnemo/driver.py
failures=0

rm -rf ${dirTest}
mkdir -p ${src}/a ${src}/b
head -c 2500000 /dev/urandom > ${src}/a/big
head -c 2500000 /dev/urandom > "${src}/b/@we*ird -x.bin"
head -c 700000 /dev/urandom > ${src}/b/mid
echo tiny > ${src}/tiny

echo "=== bad arguments ==="
expect_exit 2 --heavy-number --split 1MB --source ${src}
expect_exit 2 --heavy-size 500KB --split 0 --source ${src}
expect_exit 2 --heavy-size 500KB --split 3XB --source ${src}
expect_exit 1 --heavy-size 500KB --split 1MB --source ${src} --destination ${src}/inside </dev/null

echo "=== dry run and 'n' ==="
expect_exit 0 --heavy-size 500KB --split 1MB --dry-run --source ${src} --destination ${dest} </dev/null
check "plan lists big" grep -q "${src}/a/big  ->  ${copy}/a/splitted_big/ (~3 volumes)" <<< "${out}"
check "plan skips mid (not bigger than the chunk)" grep -q "${src}/b/mid  \[SKIPPED: not bigger than 1.0M\]" <<< "${out}"
check "plan totals" grep -q "2 files to split into 1.0M volumes" <<< "${out}"
check "dry run writes nothing" test ! -e ${dest}
expect_exit 1 --heavy-size 500KB --split 1MB --source ${src} --destination ${dest} <<< n
check "'n' writes nothing" test ! -e ${copy}

echo "=== split ==="
expect_exit 0 --heavy-size 500KB --split 1MB --source ${src} --destination ${dest} <<< y
check "3 volumes for big" test "$(ls ${copy}/a/splitted_big | tr '\n' ' ')" == "big.7z.001 big.7z.002 big.7z.003 "
check "volumes are 1 MiB" test "$(stat -c %s ${copy}/a/splitted_big/big.7z.001)" -eq 1048576
check "big restores identical" restores_to ${copy}/a/splitted_big ${src}/a/big
check "odd name restores identical" restores_to "${copy}/b/splitted_@we*ird -x.bin" "${src}/b/@we*ird -x.bin"
check "mid not split" test ! -e ${copy}/b/splitted_mid
check "no partial dirs left" test -z "$(find ${dest} -name '*.mnemo-partial')"
check "originals untouched" test "$(stat -c %s ${src}/a/big)" -eq 2500000

echo "=== re-run, interrupted run, failure ==="
expect_exit 0 --heavy-size 500KB --split 1MB --source ${src} --destination ${dest} </dev/null
check "existing splitted_ dirs are skipped without asking" grep -q "0 files to split" <<< "${out}"

rm -r ${copy}/a/splitted_big
mkdir ${copy}/a/.splitted_big.mnemo-partial && echo junk > ${copy}/a/.splitted_big.mnemo-partial/big.7z.001
expect_exit 0 --heavy-size 500KB --split 1MB --source ${src} --destination ${dest} <<< y
check "a stale partial dir is replaced" restores_to ${copy}/a/splitted_big ${src}/a/big

head -c 1500000 /dev/urandom > ${src}/a/locked && chmod 000 ${src}/a/locked
expect_exit 1 --heavy-size 500KB --split 1MB --source ${src} --destination ${dest} <<< y
check "an unreadable file is reported" grep -q "Cannot split ${src}/a/locked" <<< "${out}"
check "and leaves nothing behind" test -z "$(ls -A ${copy}/a | grep locked)"
chmod 600 ${src}/a/locked

echo "=== --unsplit ==="
mkdir ${copy}/splitted_novolumes
expect_exit 0 --unsplit --dry-run --source ${dest} </dev/null
check "plan lists big" grep -q "${copy}/a/splitted_big/ (3 volumes)  ->  ${copy}/a/big$" <<< "${out}"
check "plan skips a dir without a first volume" grep -q "splitted_novolumes/  \[SKIPPED: no novolumes.7z.001 inside\]" <<< "${out}"
check "dry run rebuilds nothing" test ! -e ${copy}/a/big
expect_exit 1 --unsplit --source ${dest} <<< n
check "'n' rebuilds nothing" test ! -e ${copy}/a/big
expect_exit 0 --unsplit --source ${dest} <<< y
check "big rebuilt identical, next to its dir" cmp -s ${copy}/a/big ${src}/a/big
check "odd name rebuilt identical" cmp -s "${copy}/b/@we*ird -x.bin" "${src}/b/@we*ird -x.bin"
check "splitted_ dirs are kept" test -f ${copy}/a/splitted_big/big.7z.003
check "no partial dirs left" test -z "$(find ${dest} -name '*.mnemo-partial')"
expect_exit 0 --unsplit --source ${dest} </dev/null
check "existing files are skipped without asking" grep -q "0 files to rebuild" <<< "${out}"

# A damaged volume: 7z's CRC check fails, and the damaged file must not land next to the dir
rm ${copy}/a/big
printf 'XXXX' | dd of=${copy}/a/splitted_big/big.7z.002 bs=1 seek=5000 conv=notrunc status=none
expect_exit 1 --unsplit --source ${dest} <<< y
check "a damaged volume is reported" grep -q "Cannot unsplit ${copy}/a/splitted_big: .*CRC Failed" <<< "${out}"
check "and nothing is rebuilt" test ! -e ${copy}/a/big
check "and no partial dir is left" test -z "$(find ${dest} -name '*.mnemo-partial')"

rm -rf ${dirTest}
popd || exit 1

echo -e "\n${failures} failure(s)"
[[ ${failures} -eq 0 ]]
