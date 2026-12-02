#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
#
# Run all V1.8 in-app macOS acceptance suites (T4 forced rollback, T6 live view,
# and T4/T1 Accept & Apply on real FX3 footage) against a mounted or installed
# Bang On Pro.app using isolated HOME/TMPDIR folders so personal settings are
# never touched.
#
# Usage:
#   bash tests/bangonpro/acceptance/run_in_app_suite.sh \
#       "/Volumes/Bang On Pro/Bang On Pro.app"
set -uo pipefail

APP_BUNDLE="${1:-/Volumes/Bang On Pro/Bang On Pro.app}"
SOURCE_CLIP="${2:-/Volumes/PortableSSD/FX3_20261107_7580.MP4}"
MODEL_DIR="${3:-$HOME/Library/Caches/BangOnPro/models}"

REPO_ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
PE="$APP_BUNDLE/Contents/Resources/python-env"
export PATH="$APP_BUNDLE/Contents/MacOS:$PATH"
export PYTHONPATH="$REPO_ROOT"

if [[ ! -d "$APP_BUNDLE" ]]; then
  echo "ERROR: App bundle not found at: $APP_BUNDLE" >&2
  exit 1
fi
if [[ ! -x "$PE/bin/python3" ]]; then
  echo "ERROR: Bundled python3 not found at: $PE/bin/python3" >&2
  exit 1
fi

rc1=0; rc2=0; rc3=0

echo "=== [1/3] T4 Forced Mid-Batch Rollback (in-app) ==="
"$PE/bin/python3" -m tests.bangonpro.acceptance.run_t4_rollback \
  --app "$APP_BUNDLE" \
  --source "$SOURCE_CLIP" \
  --work-dir /tmp/bop-v18-t4-rollback \
  --out "$REPO_ROOT/docs/evidence/v1.8/phase2/T4/forced-failure" || rc1=$?

echo ""
echo "=== [2/3] T6 Live View Step-by-Step, Playhead Follow, Pause/Stop/Undo (in-app) ==="
"$PE/bin/python3" -m tests.bangonpro.acceptance.run_t6_live_view \
  --app "$APP_BUNDLE" \
  --source "$SOURCE_CLIP" \
  --out "$REPO_ROOT/docs/evidence/v1.8/phase2/T6" || rc2=$?

echo ""
echo "=== [3/3] T4/T1 Accept & Apply + Undo on 4K60 FX3 (in-app) ==="
"$PE/bin/python3" -m tests.bangonpro.acceptance.run_in_app \
  --app "$APP_BUNDLE" \
  --source "$SOURCE_CLIP" \
  --model-dir "$MODEL_DIR" \
  --work-dir /tmp/bop-v18-in-app-t4 \
  --out "$REPO_ROOT/docs/evidence/v1.8/phase2/T4/v18-rc1" || rc3=$?

echo ""
echo "=== IN-APP SUITE SUMMARY ==="
echo "  [1/3] T4 Forced Rollback : rc=$rc1 (docs/evidence/v1.8/phase2/T4/forced-failure/)"
echo "  [2/3] T6 Live View       : rc=$rc2 (docs/evidence/v1.8/phase2/T6/)"
echo "  [3/3] T4/T1 Accept/Apply : rc=$rc3 (docs/evidence/v1.8/phase2/T4/v18-rc1/)"
exit $(( rc1 != 0 || rc2 != 0 || rc3 != 0 ))
