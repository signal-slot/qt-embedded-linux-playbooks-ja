#!/bin/sh
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
#
# Judge whether a Qt platform (QPA) plugin was loaded, from a log captured with
#   QT_DEBUG_PLUGINS=1 QT_LOGGING_DEBUG=1 \
#   QT_LOGGING_RULES="qt.core.plugin.*.debug=true;qt.core.library.debug=true;qt.qpa.plugin.debug=true"
# (COMMON-QT.md "plugin loadの判定").  POSIX sh only, so it also runs on a target
# without bash (busybox ash).
#
# Usage:
#   sh check_plugin_load.sh LOG QPA QT_VERSION [PLUGIN_FILE]
#     LOG          log file (stdout+stderr of the application)
#     QPA          expected platform plugin key: eglfs, wayland, linuxfb, xcb, offscreen, vnc ...
#     QT_VERSION   Qt version of the running Qt, e.g. 5.15.19, 6.5.3, 6.10.2
#     PLUGIN_FILE  plugin file name (default: libq<QPA>.so; for wayland any libqwayland*.so)
#
# Output: matched lines with a tag, then one line "result=<pass|fail|undetermined> reason=<...>".
# Exit status: 0 pass, 1 fail, 2 undetermined (0 matching lines is never a pass), 3 usage error.
#
# Rules (source positions are listed in the playbooks' 根拠 sections):
#   - Qt >= 6.4: pass only on 'Successfully loaded Qt platform plugin "<QPA>"'.
#     A 'loaded library' line alone means dlopen() succeeded, not that the
#     platform integration was created.
#   - Qt 5.15 and Qt 6.0-6.3: pass on a 'loaded library' line for PLUGIN_FILE
#     and no fail line.  Word order differs: Qt 5.15-6.3 'loaded library "<path>"',
#     Qt >= 6.4 '"<path>" loaded library'.  Both match the same pattern.
#   - 'unloaded library' (Qt 6) is excluded with '(^|[^n])loaded library'.
#   - fail: 'Could not load the Qt platform plugin "<QPA>" ... even though it
#     was found' and 'Could not find the Qt platform plugin "<QPA>"' for the
#     expected QPA only (QT_QPA_PLATFORM="wayland;xcb" prints one such line per
#     failed candidate before the next one is tried, so a line for another
#     candidate is reported as other-candidate: and is not a fail);
#     'no Qt platform plugin could be initialized' (the final failure); and
#     Qt >= 6.8.1 'Ignoring QPA plugin due to mismatching Qt versions' when the
#     preceding 'looking at "<path>"' line names PLUGIN_FILE (the line itself
#     has no plugin name and is printed for every stale plugin in the
#     directory; 6.8.0 drops such a plugin without this line).
#   - 'Cannot load library' / 'cannot load:' lines are reported but are a fail
#     only when they name PLUGIN_FILE (other candidate plugins may fail harmlessly).

if [ $# -lt 3 ]; then
    sed -n '11,18p' "$0" >&2
    exit 3
fi
LOG=$1; QPA=$2; QTV=$3; PF=${4:-}
if [ ! -r "$LOG" ]; then
    echo "result=undetermined reason=log-not-readable:$LOG"
    exit 2
fi

MAJOR=${QTV%%.*}
REST=${QTV#*.}
MINOR=${REST%%.*}
case "$MAJOR$MINOR" in
    *[!0-9]*|'') echo "result=undetermined reason=bad-qt-version:$QTV"; exit 3;;
esac

if [ -z "$PF" ]; then
    case "$QPA" in
        wayland*) PFPAT='libqwayland[^/" ]*\.so';;
        *) PFPAT="libq${QPA}\\.so";;
    esac
else
    PFPAT=$(printf '%s' "$PF" | sed 's/[.[\*^$]/\\&/g')
fi

# Which rule files were read (QT_LOGGING_DEBUG=1, Qt 6).  A file that turns the
# rules off makes every check below come back empty.
grep -E 'Checking ".*" for rules|Loaded [0-9]+ rules from' "$LOG" | sed 's/^/rule-file: /'

SUCCESS=$(grep -E 'Successfully loaded Qt platform plugin' "$LOG")
SUCCESS_OK=$(printf '%s\n' "$SUCCESS" | grep -E "Successfully loaded Qt platform plugin \"?${QPA}\"?([^A-Za-z0-9_-]|\$)")
DLOPEN=$(grep -E '(^|[^n])loaded library' "$LOG" | grep -E "$PFPAT")
# Per-candidate lines carry the plugin name in quotes; keep only the expected QPA's.
NAMED=$(grep -E 'even though it was found|Could not find the Qt platform plugin' "$LOG")
NAMED_QPA=$(printf '%s\n' "$NAMED" | grep -E "Qt platform plugin \"${QPA}\"")
NAMED_OTHER=$(printf '%s\n' "$NAMED" | grep -vE "Qt platform plugin \"${QPA}\"")
FATAL=$(grep -E 'no Qt platform plugin could be initialized' "$LOG")
# The version-mismatch line has no name: attribute it to the last 'looking at "<path>"' line before it.
MISMATCH=$(awk '/looking at "/ {lib=$0} /Ignoring QPA plugin due to mismatching Qt versions/ {print lib " :: " $0}' "$LOG")
MISMATCH_PF=$(printf '%s\n' "$MISMATCH" | grep -E "$PFPAT")
MISMATCH_OTHER=$(printf '%s\n' "$MISMATCH" | grep -vE "$PFPAT")
FAILS=$(printf '%s\n%s\n%s\n' "$NAMED_QPA" "$FATAL" "$MISMATCH_PF" | grep -v '^$')
LIBERR=$(grep -E 'Cannot load library|cannot load:' "$LOG")
LIBERR_PF=$(printf '%s\n' "$LIBERR" | grep -E "$PFPAT")

[ -n "$SUCCESS" ] && printf '%s\n' "$SUCCESS" | sed 's/^/success: /'
[ -n "$DLOPEN" ] && printf '%s\n' "$DLOPEN" | sed 's/^/dlopen: /'
[ -n "$FAILS" ] && printf '%s\n' "$FAILS" | sed 's/^/fail: /'
[ -n "$NAMED_OTHER" ] && printf '%s\n' "$NAMED_OTHER" | sed 's/^/other-candidate: /'
[ -n "$MISMATCH_OTHER" ] && printf '%s\n' "$MISMATCH_OTHER" | sed 's/^/other-candidate: /'
[ -n "$LIBERR" ] && printf '%s\n' "$LIBERR" | sed 's/^/liberr: /'

if [ -n "$FAILS" ] || [ -n "$LIBERR_PF" ]; then
    case "$FAILS" in
        *mismatching*) R=mismatching-qt-version;;
        *'even though it was found'*) R=found-but-integration-failed;;
        *'Could not find the Qt platform plugin'*) R=plugin-not-found;;
        *'no Qt platform plugin could be initialized'*) R=no-plugin-initialized;;
        *) R=library-load-error;;
    esac
    echo "result=fail reason=$R qpa=$QPA"
    exit 1
fi

if [ "$MAJOR" -gt 6 ] || { [ "$MAJOR" -eq 6 ] && [ "$MINOR" -ge 4 ]; }; then
    if [ -n "$SUCCESS_OK" ]; then
        echo "result=pass reason=successfully-loaded qpa=$QPA"; exit 0
    fi
    if [ -n "$SUCCESS" ]; then
        echo "result=fail reason=other-plugin-loaded qpa=$QPA"; exit 1
    fi
    if [ -n "$DLOPEN" ]; then
        echo "result=undetermined reason=dlopen-only-check-qt.qpa.plugin-rule qpa=$QPA"; exit 2
    fi
    echo "result=undetermined reason=no-matching-lines-check-rule-files qpa=$QPA"; exit 2
fi

if [ -n "$DLOPEN" ]; then
    echo "result=pass reason=dlopen-and-no-fail-line qt=$QTV qpa=$QPA"; exit 0
fi
echo "result=undetermined reason=no-matching-lines-check-rule-files qpa=$QPA"
exit 2
