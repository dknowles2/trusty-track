#!/usr/bin/env bash
# Trusty Track -- verify the built macOS .app bundle and its code signature
#
# Runs after packaging/build-mac.sh in both the packaging check and the
# release workflow, so the two cannot drift.
#
# Checks two things:
#   1. Layout: the server executable, Info.plist, built frontend, and database
#      migrations are all present inside the bundle (the frontend and
#      migrations are loaded from disk at runtime, so a bundle missing them
#      builds cleanly and dies on a user's machine).
#   2. Code signature: `codesign --verify --deep --strict` passes, Info.plist
#      is sealed (`Info.plist=not bound` is the specific damage that makes
#      macOS report the app as "damaged and can't be opened" when the version
#      is stamped after signing), and when APPLE_SIGN_IDENTITY is set, the
#      bundle actually carries that identity with the hardened runtime that
#      notarization requires (catching a silent fall back to ad-hoc signing).
#
# Usage:
#   ./packaging/verify-mac-app.sh [path/to/TrustyTrack.app]
#
# Reads from the environment:
#   APPLE_SIGN_IDENTITY  optional; when set, verifies the bundle is signed by
#                        this exact Developer ID with the hardened runtime

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP="${1:-$SCRIPT_DIR/dist/TrustyTrack.app}"

# 1. Check the bundle is what the installer expects
test -x "$APP/Contents/MacOS/trustytrack-server" \
    || { echo "ERROR: missing executable $APP/Contents/MacOS/trustytrack-server" >&2; exit 1; }
test -f "$APP/Contents/Info.plist" \
    || { echo "ERROR: missing $APP/Contents/Info.plist" >&2; exit 1; }

# The frontend and the migrations are loaded from disk at runtime, so a bundle
# without them builds fine and dies on a user's machine.
test -d "$APP/Contents/Resources/frontend/dist" \
    || test -d "$APP/Contents/Frameworks/frontend/dist" \
    || { echo "ERROR: missing frontend/dist inside $APP" >&2; exit 1; }
test -d "$APP/Contents/Resources/backend/migrations" \
    || test -d "$APP/Contents/Frameworks/backend/migrations" \
    || { echo "ERROR: missing backend/migrations inside $APP" >&2; exit 1; }

# 2. Check the bundle's signature verifies
# A bundle whose signature does not verify is reported by macOS as "damaged
# and can't be opened", with no way past it in the interface -- a strictly
# worse outcome than being unsigned, and invisible to every check above, all
# of which passed on the v1.1.1 build that shipped broken. Stamping the
# version into Info.plist after PyInstaller signed the bundle is what breaks
# it.
codesign --verify --deep --strict --verbose=2 "$APP"

CODESIGN_OUT="$(mktemp)"
trap 'rm -f "$CODESIGN_OUT"' EXIT

# `Info.plist=not bound` is the specific damage: the seal no longer covers the
# file the version was written into.
codesign -dv --verbose=2 "$APP" 2>&1 | tee "$CODESIGN_OUT"
if grep -Fq "Info.plist=not bound" "$CODESIGN_OUT"; then
    echo "ERROR: Info.plist is not covered by the signature" >&2
    exit 1
fi

# With an identity available, the bundle must actually carry it, with the
# hardened runtime notarization insists on -- a silent fall back to ad-hoc
# would only be noticed by the next release's users.
if [[ -n "${APPLE_SIGN_IDENTITY:-}" ]]; then
    grep -Fxq "Authority=$APPLE_SIGN_IDENTITY" "$CODESIGN_OUT" \
        || { echo "ERROR: Bundle is not signed by $APPLE_SIGN_IDENTITY" >&2; exit 1; }
    grep -q "flags=.*(runtime)" "$CODESIGN_OUT" \
        || { echo "ERROR: Bundle is signed without the hardened runtime" >&2; exit 1; }
fi
