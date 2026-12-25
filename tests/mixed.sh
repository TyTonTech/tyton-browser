#!/bin/bash
# run.sh with the mixed engine (tools/mix.py): TyTon's own files, Mozilla's compiled engine.
export TYTON_ENGINE=${TYTON_ENGINE:-/home/user/work/engine-mixed}
export TYTON_APP=$TYTON_ENGINE
exec "$(dirname "$0")/run.sh" "$@"
