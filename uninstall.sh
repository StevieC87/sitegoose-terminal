#!/bin/sh
# Removes the app-menu entry and the Claude Code / Codex hooks. Your saved tabs stay in
# ~/.config/sitegoose-terminal (delete that folder too if you want them gone).
DIR=$(cd "$(dirname "$0")" && pwd)
rm -f "$HOME/.local/share/applications/sitegoose-terminal.desktop"
python3 "$DIR/install-hooks.py" --remove
echo "Uninstalled. You can now delete $DIR."
