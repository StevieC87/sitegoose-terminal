# What's new

The app checks this project's GitHub releases once a day and shows an **Update** button when a newer
version is out. Each release's notes are its section below.

## 1.5 (25 December 2026)

- **Secret Guard works in Codex, Gemini CLI and opencode too**, not only Claude Code. Codex asks you to trust new hooks
  first: start it, type `/hooks` and trust the secret-guard ones. For opencode, run `python3 install-hooks.py --opencode`.
- **Keys are taken out of what the AI reads.** A command that prints an API key, a token or a value from your `.env`
  shows the AI a tag instead.
- **Pasting a key into an AI session asks first.** Leave it out, save it in your keyring, or paste it anyway. Messages
  with a key in them are stopped until you send them again.
- **Commits and pushes are checked for keys** when the AI makes them. The tab ▾ menu adds the same check to a repo's git
  hooks for your own.
- **Keys on screen are covered**, for screenshots and screen sharing. Turn it off in the tab ▾ menu.
- **Keep keys in your keyring.** `sitegoose-key run NAME -- command` gives a command a key without showing it to the AI.

## 1.4 (22 December 2026)

- **Secret Guard keeps your keys out of Claude's view.** In SiteGoose Terminal tabs, env variables that look like
  keys, tokens or passwords are hidden from the commands Claude Code runs, and it can't open `.env` files, private
  keys or saved logins. It still sees the variable names in a `.env`, so it can write code that uses them. On by
  default; the tab ▾ menu turns it off or lets Claude see chosen variables. It stops accidental leaks, but a script
  Claude runs can still read those files. Claude Code only for now; restart your Claude sessions to start it.
- **Ctrl+click works on every path split over two lines.** A path that filled the whole width of the window lost a
  character, so nothing opened.

## 1.3.1 (18 December 2026)

- **The window no longer gets stuck in the grid.** Clicking the line at the top of a grid square could make the
  window taller than the screen, so it couldn't be resized or maximized. The opened line now shows up to 4 lines.
- **"Done" pings wait for background work.** While Claude is still waiting on background agents or shells, it no
  longer pings you each time one finishes, only when the last one is done.
- **Branching warns about background work.** Branching a tab while its agents or shells are still running asks
  first, since the branch may start that work again.
- **Roomier tabs.** The tab bar gives more of its width to the tabs.
- **Hover a tab you renamed** to also see the program's own title.

## 1.3 (15 December 2026)

- **Closing a tab works again.** Clicking a tab's ×, middle-clicking it, "Close tab" and "Close other tabs"
  could do nothing, e.g. on a tab whose SSH connection had timed out. They all close the tab now.
- **Narrow windows get compact tabs.** When the window is narrow, tabs drop the ▾ button (right-click a tab for
  its menu), only the active tab shows its ×, and titles get more room.
- **Right-click to copy and paste** in the terminal.
- **Ctrl+C copies when text is selected**, and stops the program as usual when nothing is. Ctrl+V pastes.

## 1.2 (13 December 2026)

- **Your Claude and Codex conversations come back.** Close the app or restart your computer, and each tab
  reopens the Claude Code or Codex session that was running in it, right where you left off. Turn it off in the
  tab ▾ menu.
- **See how full each session's context is.** The recap line shows it, e.g. *110k context* for Claude, or
  *45% context* for Codex, so you know when it's time for a fresh session.
- **Approve from the pop-up.** When Claude asks permission in a tab you're not looking at, the pop-up has an
  Approve button. It only answers if that same question is still on screen.
- **Reorder snippets with arrows.** The snippets button opens a panel that stays open: ▲ ▼ to move a snippet
  (and its Ctrl+Shift number), ✎ to edit, ✕ to remove.
- **Ctrl+click works on paths split over two lines.** Claude breaks long file paths onto the next line; clicking
  either half now opens the whole path.
- **Ideas or problems?** The tab ▾ menu has a link to tell us on GitHub.

## 1.1.1 (13 December 2026)

- **Codex tabs keep their green "done".** Switching to another tab or square, clicking in a Codex pane or
  scrolling it with the mouse wheel no longer wipes the green light before you've seen it. Only typing does.

## 1.1 (13 December 2026)

- **Red "stopped" when Claude hits an error.** When an API error ends Claude's turn (e.g. "Connection lost
  mid-response", a usage limit, needing to log in again), the tab turns red and the pop-up says why. Before, it
  stayed orange "working" with no alert.
- **Red "stuck?" when a session hangs.** A tab that's meant to be working, with nothing new on screen for
  5 minutes, turns red and pings you.
- **One ping per tab until you look.** A session that keeps waking up (background shells and agents finishing)
  no longer pops up and sounds again and again; it pings again once you've looked at the tab.
- **Click a pop-up to jump to its tab.** On Wayland the window now comes to the front, not only the tab behind it.
- **Drag tabs to reorder them.** Dragging a tab used to move the whole window.
- **Grid view:** an X on each square's top line closes it (shown on hover), and the square you're in has a clear
  light frame.
- **Favourite folders:** click a folder for a shell there, or the Claude / Codex / Gemini button beside it. No
  more submenu.
- **Snippets:** Ctrl+Shift+1…9 pastes snippet 1…9; Move up / down and Sort A–Z set the order.
- **Updates:** the app tells you when a new version is out, shows what's new, and updates with one click.
  Turn it off in the tab ▾ menu.

After updating: run `./install.sh` again (the Update button does this for you), then restart running Claude
Code / Codex sessions so they pick up the new error hook.

## 1.0 (12 December 2026)

First release: tabs that show whether your AI coding agent is working, needs you or is done; grid view; recap
line; pop-ups and sounds; favourite folders; new tabs with your AI tool running; branching a Claude Code or
Codex session; find; snippets; tab colours; drop or paste files to type their paths.
