#!/bin/bash
# Puts the newest Hika on GitHub: ./publish.sh "What changed"
# Stops if a file holds something private, or if a test fails.
cd "$(dirname "$0")" || exit 1
found=$(git ls-files -co --exclude-standard -z | xargs -0 grep -nIiE \
  '([0-9a-f]{2}:){5}[0-9a-f]{2}|/home/[a-z]|gh[pousr]_[a-z0-9]{20}|sk-[a-z0-9_-]{20}|webhooks/[0-9]{8}|BEGIN [A-Z ]*PRIVATE KEY|[a-z0-9._-]+@[a-z0-9-]+\.(com|in|org|net)' \
  | grep -vE 'AA:BB:CC:DD:EE:FF|@(example|x)\.com|^publish\.sh:')
if [ -n "$found" ]; then echo "Not published. This looks private:"; echo "$found"; exit 1; fi
# No screen for the tests, so that none of them can open a window on it.
env -u DISPLAY -u WAYLAND_DISPLAY python3 -B -m unittest 2>&1 | tail -3 | grep -q '^OK' || { echo "Not published. A test fails."; exit 1; }
git add -A
git diff --cached --quiet || git commit -qm "${1:-Update Hika}" || exit 1
git push -q && echo "Published."
