#!/bin/bash
# Runs all window tests, the files side by side, and prints what matters.
#   run.sh                         everything
#   run.sh "test_tabs.py -k name"  only these; each argument is one group, and all groups run at once
cd "$(dirname "$0")"
[ $# = 0 ] && set -- test_tabs.py test_pages.py test_extras.py test_start.py test_pdf.py test_saving.py test_shield.py test_errors.py test_printing.py test_programs.py test_upkeep.py test_protected.py test_suggestions.py test_sleep.py test_devices.py test_pip.py test_slim.py test_session.py test_updates.py test_small_update.py test_safety.py test_passwords.py test_vpn.py
out=$(mktemp -d)
n=0
for group in "$@"; do n=$((n+1)); (eval "timeout ${LIMIT:-150} python3 -m pytest -q $group" > "$out/$n" 2>&1) & done
wait
n=0
for group in "$@"; do
  n=$((n+1))
  echo "== $group"
  grep -E "^(FAILED|ERROR)|passed|failed|^E  |^>|rror:" "$out/$n" | cut -c1-260 | awk '!seen[$0]++' | head -"${LINES_EACH:-30}"
done
if grep -qE "^(FAILED|ERROR)" "$out"/*; then
  rm -rf /tmp/failed-tests; mv "$out" /tmp/failed-tests; echo "everything they said: /tmp/failed-tests"
else
  rm -r "$out"
fi
