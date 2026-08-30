#!/usr/bin/env bash
# Install the Omarchy bar widget for iCloud Keychain.
#
# Assumes `icp login` has already succeeded - the widget presents the vault, it does
# not create it. Run this from the repo root: omarchy/install.sh
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLUGIN_ID="icloud.keychain"
PLUGIN_DIR="$HOME/.config/omarchy/plugins/$PLUGIN_ID"
BIN_DIR="$HOME/.local/bin"
UNIT_DIR="$HOME/.config/systemd/user"
SHELL_JSON="$HOME/.config/omarchy/shell.json"

command -v omarchy-shell >/dev/null || { echo "This installer is for Omarchy." >&2; exit 1; }
[ -x "$REPO/.venv/bin/icp" ] || { echo "No icp venv at $REPO/.venv - see OMARCHY.md steps 1-3." >&2; exit 1; }

echo "==> plugin"
mkdir -p "$PLUGIN_DIR"
cp "$REPO/omarchy/plugin/"* "$PLUGIN_DIR/"

echo "==> helper scripts"
mkdir -p "$BIN_DIR"
cp "$REPO/omarchy/bin/"* "$BIN_DIR/"
chmod +x "$BIN_DIR"/omarchy-keychain-*

# The scripts find the checkout through ICP_HOME; default matches this clone.
if [ "$REPO" != "$HOME/Code/Omakeychain/src" ]; then
  echo "    (repo is not the default path; export ICP_HOME=$REPO in ~/.config/environment.d/)"
fi

echo "==> systemd units"
mkdir -p "$UNIT_DIR"
cp "$REPO/omarchy/systemd/"*.service "$REPO/omarchy/systemd/"*.timer "$UNIT_DIR/"
systemctl --user daemon-reload
systemctl --user enable --now anisette.service            2>/dev/null || true
systemctl --user enable --now omarchy-keychain-sync.timer 2>/dev/null || true

echo "==> bar layout"
python3 - "$SHELL_JSON" "$PLUGIN_ID" <<'PY'
import json, sys
path, pid = sys.argv[1], sys.argv[2]
d = json.load(open(path))
right = d.setdefault("bar", {}).setdefault("layout", {}).setdefault("right", [])
if any(w.get("id") == pid for w in right):
    print("    already in the bar")
else:
    right.insert(max(0, len(right) - 4), {"id": pid})
    json.dump(d, open(path, "w"), indent=2)
    print("    added to the bar")
PY

echo "==> restarting the shell"
omarchy restart shell >/dev/null 2>&1 || true
echo
echo "Done. A key icon should appear in the bar; click it for codes and actions."
echo "Toggle from a keybinding with:  omarchy-shell $PLUGIN_ID toggle"
