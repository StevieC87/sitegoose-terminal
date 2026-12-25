#!/bin/sh
# SiteGoose Terminal installer: checks what it needs, adds it to your app menu,
# and connects Claude Code, Codex, Gemini CLI and opencode (tab status, Secret Guard).
set -e
DIR=$(cd "$(dirname "$0")" && pwd)

if ! python3 -c "import gi; gi.require_version('Gtk','3.0'); gi.require_version('Vte','2.91')" 2>/dev/null; then
  echo "Missing GTK/VTE for Python. On Ubuntu/Debian run:"
  echo "  sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-vte-2.91"
  echo "Fedora: sudo dnf install python3-gobject vte291   ·   Arch: sudo pacman -S python-gobject vte3"
  exit 1
fi

chmod +x "$DIR/sitegoose-terminal.py" "$DIR/sitegoose-hook.sh" "$DIR/install-hooks.py" "$DIR/secret-guard.py" \
  "$DIR/secret_scan.py" "$DIR/sitegoose_keys.py"

mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/sitegoose-terminal.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=SiteGoose Terminal
Comment=Terminal whose tabs show when your AI coding agent is working, needs you, or is done
Exec=$DIR/sitegoose-terminal.py
Icon=$DIR/icon.png
Terminal=false
Categories=System;TerminalEmulator;
StartupWMClass=sitegoose-terminal
DESKTOP
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo "menu: added SiteGoose Terminal to your app menu"

if ! python3 -c "import gi; gi.require_version('Secret','1')" 2>/dev/null; then
  echo "keys: to keep keys in your keyring, also install: sudo apt install gir1.2-secret-1 (Fedora/Arch: libsecret)"
fi

python3 "$DIR/install-hooks.py"

if ! fc-list : family | grep -qi "JetBrains Mono"; then
  echo
  echo "Tip: it looks best with the free JetBrains Mono font (falls back to your system font otherwise):"
  echo "  Ubuntu/Debian: sudo apt install fonts-jetbrains-mono"
fi
echo
echo "Done. Start it from your app menu or run: $DIR/sitegoose-terminal.py"
echo "Restart any running AI sessions so they pick up the hooks."
