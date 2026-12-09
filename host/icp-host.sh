#!/usr/bin/env bash
# Launcher for the native-messaging host. The browser execs this with the extension's stdio.
# Resolve the repo's venv python so the `icp` package + its deps are importable, and point
# at the user's D-Bus session bus if the browser stripped DBUS_SESSION_BUS_ADDRESS so the
# GNOME login keyring remains reachable.
set -euo pipefail
if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "/run/user/$(id -u)/bus" ]; then
  export DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$(id -u)/bus"
fi
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$REPO/.venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"
exec "$PY" -m icp.vault.host
