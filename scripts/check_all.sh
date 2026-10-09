#!/bin/bash
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
# Run every static check and unit test of the corpus. Exit 1 if any fails.
#   bash scripts/check_all.sh            (needs shellcheck on PATH or SHELLCHECK=<path>; ALLOW_NO_SHELLCHECK=1 skips it)
# Execution-level regression (builds and runs the samples) is separate: scripts/regression/run.sh
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd); fail=0
step() { echo "== $1"; shift; "$@" || fail=1; }
step "format (validate_playbooks.py)" python3 -I "$ROOT/scripts/validate_playbooks.py"
step "python syntax (py_compile)" python3 -I -m py_compile "$ROOT"/scripts/*.py "$ROOT"/scripts/qt-migration/*.py "$ROOT"/scripts/tests/*.py "$ROOT"/samples/*/*.py
step "shell syntax of scripts (bash -n / sh -n)" bash -c 'for f in "$0"/scripts/*.sh "$0"/scripts/regression/*.sh "$0"/scripts/qt-migration/*.sh; do case $(head -1 "$f") in "#!/bin/sh") sh -n "$f";; *) bash -n "$f";; esac || exit 1; done' "$ROOT"
# The shellcheck tool is required: a run with bash -n alone is not a pass (ALLOW_NO_SHELLCHECK=1 to skip on a machine without it)
if [ "${ALLOW_NO_SHELLCHECK:-0}" = 1 ]; then step "bash blocks in playbooks (check_commands.py, no shellcheck)" python3 -I "$ROOT/scripts/check_commands.py"
else step "bash blocks in playbooks (check_commands.py)" python3 -I "$ROOT/scripts/check_commands.py" --require-shellcheck; fi
step "cross references (check_links.py)" python3 -I "$ROOT/scripts/check_links.py"
step "license files and SPDX headers" bash -c '
  for f in LICENSES/MIT.txt LICENSES/Apache-2.0.txt LICENSE.md; do [ -s "$0/$f" ] || { echo "missing $f"; exit 1; }; done
  grep -q "MIT OR Apache-2.0" "$0/LICENSE.md" || { echo "LICENSE.md does not state MIT OR Apache-2.0 for scripts/ and samples/"; exit 1; }
  miss=$(grep -rL "SPDX-License-Identifier: MIT OR Apache-2.0" "$0/scripts" "$0/samples" --include="*.py" --include="*.sh" --include="*.cpp" --include="*.h" --include="*.qml" --include="CMakeLists.txt")
  [ -z "$miss" ] || { echo "files without SPDX header:"; echo "$miss"; exit 1; }
  echo "license files ok, SPDX headers ok"' "$ROOT"
# Local identifiers must not be published: home directories other than the placeholders /home/u and /home/user,
# and (in saved agent records) scratch paths that embed the home directory name
step "no local user names in paths (mask before saving records, COMMON.md 秘密情報のmask)" bash -c '
  hit=$(grep -rInP --exclude-dir=.git --exclude-dir=__pycache__ "/home/(?!(u|user)\\b|<)[A-Za-z0-9_.-]+|/Users/(?!user\\b|<)[A-Za-z0-9_.-]+" "$0" | cut -c1-200)
  rec=$(grep -rInP -- "-home-(?!user-)[A-Za-z0-9_.]+-" "$0/scripts/regression/records" | cut -c1-200)
  [ -z "$hit$rec" ] || { echo "unmasked home directory names:"; echo "$hit"; echo "$rec"; exit 1; }
  echo "no unmasked home directory names"' "$ROOT"
step "unit tests (scripts/tests)" python3 -I -m unittest discover -s "$ROOT/scripts/tests" -q
echo "== result: $([ $fail = 0 ] && echo ok || echo FAILED)"; exit $fail
