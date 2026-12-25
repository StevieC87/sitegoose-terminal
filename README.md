# SiteGoose Terminal

**See at a glance which AI coding session needs you.** A light Linux terminal whose tabs show whether your agent is *working*, *needs you* or is *done*. Free, from [SiteGoose](https://sitegoose.com).

![Tabs showing working, needs you and done](docs/tabs.png)

Running several Claude Code, Codex, Gemini or opencode sessions means clicking through windows to find the one that finished or is stuck waiting for a "yes". Mac has tools for this; on Linux nothing did it inside the terminal itself. Now something does.

## What it does

- **Status on every tab:** a small dot (or the word, when the tab is wide): orange **working…** · blue **needs you** · green **done** · red **stopped** when an API error ended Claude's turn (e.g. "Connection lost mid-response") · red **stuck?** when Claude is meant to be working but nothing has changed on screen for 5 minutes
- **Recap line:** above each terminal, the folder, your last request to Claude and when you sent it, how full the session's context is (e.g. *110k context*, or *45% context* for Codex), plus a note you can type. Hover a tab to see it too
- **A pop-up and a sound** when a tab you're not looking at needs you, finishes, stops or looks stuck, with a warning sound for those last two. When Claude asks permission, the pop-up has an **Approve** button, so you can say yes without leaving what you're doing. Each tab pings once until you've looked at it (either can be turned off in the tab ▾ menu)
- **Grid view** (Ctrl+Shift+G): all sessions at once, 2 side by side, 4 as squares and so on; drag the borders to resize, and drag a square by its top line onto another to swap them; untick ▾ → *Show in grid* to keep a tab out of it
- **Branch a Claude Code or Codex session:** ▾ → *Branch … session* opens a new tab with a copy of the conversation, so you can try another direction while the original stays as it was
- **Start a tab with your AI already running:** the ▾ next to + opens a new tab with Claude Code, Codex, Gemini… (whichever you have installed), and you can make + do that by default
- **Favourite folders:** the folder button opens a new tab straight in a project you use often, click the folder for a shell, or the Claude / Codex / Gemini button beside it to start that tool there; no more `cd`. New tabs also open in the folder of the tab you're in
- **Clickable links and paths:** Ctrl+click a URL to open it, a folder to open it, or a file to see it selected in its folder, even when the path is split over two lines
- **Snippets:** saved text you paste often (a prompt, a command); click one in the snippets button or press Ctrl+Shift+1…9, and reorder them with the ▲ ▼ arrows
- **Find** (Ctrl+Shift+F): search a tab's text, e.g. for the error your agent printed ten screens ago
- **Asks before closing** a tab or the window while Claude or another program is still running in it; idle tabs just close
- **Your own name and colour per tab**, separate from the status colour (double-click to rename, ▾ for the menu); new tabs take the colour of the tab you open them from
- **Picks up where you left off:** tabs, names, colours, folders, grid and zoom come back on restart, and so do the Claude Code and Codex conversations that were running in them (turn off in the tab ▾ menu)
- **Light and native:** Python + GTK + VTE (the engine behind GNOME Terminal), about 65 MB of RAM with 4 tabs, no Electron, no accounts, no telemetry

![Grid view](docs/grid.png)

![Branching a session: the original on the left, the branch with the same context on the right](docs/branch.png)

## Works with

| Tool | Working | Needs you | Done | Recap | Branch | Back after restart |
|---|---|---|---|---|---|---|
| Claude Code (hooks) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Codex CLI (notify) | ✓ | | ✓ | ✓ | ✓ | ✓ |
| Anything else: Gemini CLI, opencode, Aider, long builds… | ✓ | | ✓ | | | |

"Anything else" works by watching the tab: output moving means working, output stopping means done. Only tools that report a permission prompt (Claude Code today) can show **needs you**.

## Install

Linux only (it uses GNOME's terminal engine). Needs Python 3 with GTK 3 and VTE:

```sh
# Ubuntu / Debian
sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-vte-2.91
# Fedora:  sudo dnf install python3-gobject vte291
# Arch:    sudo pacman -S python-gobject vte3

git clone https://github.com/StevieC87/sitegoose-terminal.git
cd sitegoose-terminal
./install.sh
```

`install.sh` adds **SiteGoose Terminal** to your app menu and connects Claude Code, Codex, Gemini CLI and opencode. It keeps your existing settings and backs them up first (`*.bak-sitegoose`). The hooks do nothing outside SiteGoose Terminal, so your other terminals are unaffected. Restart running AI sessions afterwards.

Optional: the free [JetBrains Mono](https://www.jetbrains.com/lp/mono/) font (`sudo apt install fonts-jetbrains-mono`). Without it, your system's monospace font is used.

Moved the folder? Run `./install.sh` again and it re-points the app menu and hooks to the new place.

To remove: `./uninstall.sh`

## Secret Guard

AI tools read files and command output freely, and whatever they read is sent to the AI provider. In
SiteGoose Terminal tabs, Secret Guard keeps the usual secrets out of their view. It's on by default:

- **Env variables** that look secret (`*_KEY`, `*_TOKEN`, `*_SECRET`, `*_PASSWORD`, `DATABASE_URL`…) are hidden from
  the commands the AI runs. The tool itself and your own shell keep them. Need the AI to use one, such as `GH_TOKEN`?
  Tick it in the tab ▾ menu → *Variables AI tools may see*, then start a new session.
- **Secret files** can't be read: `.env` files, private keys, `~/.ssh`, `~/.aws` and other login files. The AI gets the
  variable names in a `.env`, never the values. `.env.example` files stay readable.
- **Keys in output** (API keys, tokens, private keys, passwords in URLs, and the values in your project's `.env`) are
  replaced by a tag before the AI sees what a command printed or a file holds.
- **Pasting a key** into an AI session asks first: leave the key out, save it in your keyring, or paste it anyway.
  A message with a key in it is stopped too (opencode sends it without the key); send it again to send it anyway.
- **Commits and pushes** the AI makes are checked for keys. For your own, tick ▾ → *Check this repo's commits and
  pushes for keys* (once per repo; it adds a line to its git hooks).
- **On screen**, keys are covered by a grey bar, for screenshots and screen sharing. Copying still gives the real text.
- **Keys in your keyring:** save one with ▾ → *Keys in your keyring…* or `sitegoose-key add STRIPE_KEY`. Then you or
  the AI can run `sitegoose-key run STRIPE_KEY -- your-command`: the command gets the key, the AI doesn't see it.
  Needs `gir1.2-secret-1` (Ubuntu/Debian) or `libsecret` (Fedora, Arch).

| | Files, env variables, output, messages, AI commits | Paste warning, covered keys, repo check |
|---|---|---|
| Claude Code, Codex, Gemini CLI, opencode | ✓ | ✓ |
| Aider | no hooks to do it with | ✓ |

**opencode** downloads a package the first time it loads any plugin, which can be slow or hang. So unless you already
use plugins, its Secret Guard is off until you run `python3 install-hooks.py --opencode`.

**Codex skips new hooks until you trust them:** after installing, start `codex`, type `/hooks` and trust the
secret-guard ones.

It stops accidental leaks; it is not a sandbox. It knows the common kinds of key, not every kind, and a script the AI
runs can still read your `.env` and send it somewhere. A file you hand over yourself with `@.env` may be sent. Turn it
off in any tab's ▾ menu.

## Updates

Once a day the app asks GitHub for this project's latest release. That one request is all it sends: no
usage data, nothing about you. When a newer version is out, an **Update** button appears in the title bar;
it shows what's new and updates your copy with one click (`git pull`, then `install.sh` again for the hooks).
Close and reopen the app afterwards. Turn the check off in any tab's ▾ menu → *Check for updates*.

What changed in each version: [CHANGELOG.md](CHANGELOG.md). To hear about new versions by email, click
**Watch → Custom → Releases** at the top of the GitHub page.

To update by hand: `cd sitegoose-terminal && git pull && ./install.sh`

## Keys

| Keys | Action |
|---|---|
| Ctrl+Shift+T | New tab (in the current folder; opens your AI tool if you set + to) |
| Ctrl+Shift+A | New tab with your AI tool running |
| Ctrl+W or Ctrl+Shift+W | Close tab (asks first if something is running) |
| Ctrl+Shift+Q | Close the window |
| Ctrl+Shift+G | Grid view on/off |
| Ctrl+Tab / Ctrl+Shift+Tab | Next / previous tab |
| Ctrl+PgUp / PgDn, Alt+1…9 | Switch tabs |
| Ctrl+Shift+PgUp / PgDn | Move the tab left / right |
| Ctrl+Shift+F | Find in the tab (Enter / Shift+Enter: next / previous, Esc: close) |
| F11 | Full screen |
| Ctrl+Shift+C / V, or right-click | Copy / paste |
| Ctrl+C / Ctrl+V | Copy when text is selected (otherwise Ctrl+C stops the program) / paste |
| Ctrl+Shift+1…9 | Paste snippet 1…9 (their order in the snippets menu: ▲ ▼ arrows, Sort A–Z) |
| Ctrl + / − / 0 | Zoom in / out / reset |
| Ctrl+click a link / path | Open link in browser · open folder · show file in its folder |
| Double-click tab | Rename |
| Middle-click tab | Close |
| Drag tab | Reorder (with one tab: move the window) |
| Drag a grid square by its top line | Swap it with another square |
| Right-click + drag anywhere | Move the window |

## How it works

Each tab sets `SITEGOOSE_TAB_ID`. Agent hooks run `sitegoose-hook.sh <status>`, which writes the status to a small file in `$XDG_RUNTIME_DIR/sitegoose-terminal/`; the app checks those files a few times a second. Any tool can report status the same way:

```sh
printf working > "$SITEGOOSE_TAB_DIR/$SITEGOOSE_TAB_ID"   # or waiting / done
```

Each tab is its own process: if a program in one tab crashes, only that tab closes.

## Releasing a new version

1. Raise `VERSION` at the top of `sitegoose-terminal.py` (1.2 → 1.3).
2. Add its section at the top of `CHANGELOG.md`, in plain words.
3. Commit and push, then publish the release with that section as its notes:
   `gh release create v1.3 --title "1.3" --notes "…"`

Every copy with update checks on shows the Update button within a day.

## License

MIT. SiteGoose name and logo © SiteGoose.
