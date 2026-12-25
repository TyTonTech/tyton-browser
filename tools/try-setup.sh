#!/bin/bash
# try-setup.sh <mach command...>: runs the engine's build system here, without compiling
[ -n "$NOSYNC" ] || /home/user/work/engine/tools/sync-tyton.py
cd /home/user/mozilla-firefox/firefox
export MOZCONFIG=${MOZCONFIG:-/home/user/work/engine/tools/mozconfig-try} MACH_NO_TERMINAL_FOOTER=1 MOZBUILD_STATE_PATH=/home/user/work/mozbuild-state MACH_BUILD_PYTHON_NATIVE_PACKAGE_SOURCE=none DISABLE_TELEMETRY=1
timeout ${LIMIT:-110} ./mach --no-interactive "$@"
