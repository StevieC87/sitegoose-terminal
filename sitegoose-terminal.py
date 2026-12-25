#!/usr/bin/env python3
"""SiteGoose Terminal: a light GTK terminal whose tabs show what your AI coding agent is doing.

Any program gets working/done from its output (moving = working, quiet = done).
For exact status, each tab exports SITEGOOSE_TAB_ID and agent hooks (sitegoose-hook.sh)
write working / waiting / done to $SITEGOOSE_TAB_DIR/<id>; the app polls those files.
Status shows as a coloured dot (or word, if the tab is wide) on the tab; your own tab colour (▾ menu) is the
bar along the bottom of the tab. Tabs, names, colours, folders, grid and zoom are
saved to ~/.config/sitegoose-terminal/session.json. A window opened while another is running starts
fresh with one tab; only the first window's tabs are saved.
"""
import fcntl, glob, json, math, os, re, shlex, shutil, signal, stat, subprocess, threading, time, unicodedata, \
    urllib.parse, urllib.request, uuid
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Vte", "2.91")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gtk, Vte, GLib, Gdk, GdkPixbuf, Gio, Pango
import secret_scan, sitegoose_keys

# private per-user folder; without XDG_RUNTIME_DIR, a per-uid one in /tmp (checked in status_dir())
STATUS_DIR = (os.path.join(os.environ["XDG_RUNTIME_DIR"], "sitegoose-terminal") if os.environ.get("XDG_RUNTIME_DIR")
              else os.path.join("/tmp", f"sitegoose-terminal-{os.getuid()}"))
SESSION = os.path.join(GLib.get_user_config_dir(), "sitegoose-terminal", "session.json")
GUARD = os.path.join(os.path.dirname(SESSION), "guard.json")  # Secret Guard settings, read by secret-guard.py
# failed: an API error ended the turn (Claude's StopFailure hook), e.g. "Connection lost mid-response".
# stuck: the hook says working, but nothing has changed on screen for STUCK_S; Claude's spinner
# redraws every second while it's alive, so that much silence means it has hung.
STATUSES = ("working", "waiting", "done", "failed", "stuck")
STUCK_S = 300
POLL_MS = 400
AUTOSAVE_MS = 30000
FONT = "JetBrains Mono 10.5"
STATUS_COLORS = {"working": "#f5a623", "waiting": "#3b8beb", "done": "#2ecc71",
                 "failed": "#ff3b30", "stuck": "#ff3b30"}
WORD_MIN_WIDTH = 300  # px; narrower tabs show only the status dot
BADGE = {"working": "working…", "waiting": "needs you", "done": "done", "failed": "stopped", "stuck": "stuck?"}
NOTIFY = {"waiting": ("needs your input", "message"), "done": ("is done", "complete"),
          "failed": ("stopped with an error. Type to carry on", "dialog-warning"),
          "stuck": ("has shown nothing new for 5 minutes. It may be stuck", "dialog-warning")}
# the StopFailure hook's "error" field, in words for the pop-up
ERROR_WORDS = {"rate_limit": "you hit a usage or rate limit", "overloaded": "the API is overloaded",
               "authentication_failed": "it needs you to log in again", "billing_error": "a billing problem",
               "server_error": "an API server error", "max_output_tokens": "its reply got too long",
               "unknown": "an API error, e.g. the connection was lost"}

BG = "#1e1f22"
FG = "#d4d4d4"
# black red green yellow blue magenta cyan white, then bright versions
PALETTE = ["#1e1f22", "#e06c75", "#98c379", "#e5c07b", "#61afef", "#c678dd", "#56b6c2", "#abb2bf",
           "#5c6370", "#ff7b86", "#b5e890", "#ffd58a", "#7cc4ff", "#de95f0", "#6fd3df", "#ffffff"]
# tab colours you can pick (kept away from the status orange/blue/green)
TAB_COLORS = [("Red", "#e5484d"), ("Pink", "#e93d82"), ("Purple", "#8e4ec6"),
              ("Indigo", "#5b5bd6"), ("Cyan", "#00a2c7"), ("Teal", "#12a594"),
              ("Lime", "#99d52a"), ("Yellow", "#ffe629"), ("Brown", "#ad7f58"),
              ("White", "#eeeeee")]

CSS = f"""
window, headerbar {{ background: {BG}; }}
headerbar {{
  min-height: 0; padding: 0 4px 0 0; border: none; box-shadow: none;
  background: #17181a;
}}
headerbar button.titlebutton {{ color: #9a9da3; padding: 0 6px; min-height: 0; }}
headerbar button.titlebutton:hover {{ color: #fff; background: #2b2d31; }}
vte-terminal {{ padding: 8px 12px; }}
scrollbar, scrollbar trough {{ background: {BG}; border: none; }}
scrollbar slider {{ background: #3a3c41; min-width: 6px; border-radius: 3px; }}

.ct-tab {{
  background: transparent; color: #8b8e94;
  border-top: 2px solid transparent;
  border-bottom: 3px solid transparent;
  border-right: 1px solid #3c3e44;  /* where one tab ends and the next starts */
  margin-right: 2px;                /* and a gap between the colour bars */
  min-height: 36px;
}}
.ct-tab:hover {{ background: #222327; color: #c9ccd1; }}
.ct-tab.active {{ background: #383a40; color: #ffffff; border-top-color: #9a9da3; }}
.ct-num {{ color: #5f6268; font-size: 10px; }}
.ct-tab.active .ct-num {{ color: #8b8e94; }}


.ct-badge {{ font-size: 10px; font-weight: bold; padding: 1px 7px; border-radius: 9px; }}
/* favourite folders menu: the AI tool buttons beside each folder */
.ct-chip {{ font-size: 10px; padding: 1px 8px; border-radius: 9px; background: #2b2d31; color: #9a9da3; }}
.ct-chip.on {{ background: #5b5bd6; color: #ffffff; }}
.ct-badge.b-working {{ background: #f5a623; color: #1a1a1a; }}
.ct-badge.b-waiting {{ background: #3b8beb; color: #ffffff; }}
.ct-badge.b-done    {{ background: #2ecc71; color: #1a1a1a; }}
.ct-badge.b-failed, .ct-badge.b-stuck {{ background: #ff3b30; color: #ffffff; }}

.ct-more {{
  background: none; border: none; box-shadow: none; color: #6b6e75;
  min-height: 0; min-width: 0; padding: 2px; border-radius: 4px; opacity: 0.6;
}}
.ct-tab:hover .ct-more, .ct-tab.active .ct-more {{ opacity: 1; }}
.ct-more:hover {{ background: #33353a; color: #fff; }}
.ct-edit {{ background: #2b2d31; color: #fff; border: none; box-shadow: none;
  min-height: 0; padding: 2px 6px; border-radius: 4px; }}

.ct-mask {{ background: #3a3c41; border-radius: 3px; }}
.ct-recap {{ background: #18191c; border-bottom: 1px solid #26282c; min-height: 26px; }}
.ct-recap label {{ color: #9a9da3; font-size: 11px; }}
.ct-find {{ background: #18191c; border-bottom: 1px solid #26282c; padding: 3px 0; }}
.ct-find label {{ color: #9a9da3; font-size: 11px; }}
.ct-note {{ background: transparent; color: #e5c07b; border: none; box-shadow: none;
  font-size: 11px; min-height: 0; padding: 2px 6px; }}
.ct-note:focus {{ background: #26282c; }}

.ct-close, .ct-add {{
  background: none; border: none; box-shadow: none; color: #6b6e75;
  min-height: 0; min-width: 0; padding: 4px; border-radius: 4px;
}}
.ct-close {{ opacity: 0; }}
.ct-tab:hover .ct-close, .ct-tab.active .ct-close, .ct-close:hover {{ opacity: 1; }}
.ct-handle:hover .ct-pane-close {{ opacity: 1; }}
.ct-pane-close {{ margin-right: 4px; }}
.ct-close:hover, .ct-add:hover {{ background: #33353a; color: #fff; }}
.ct-add {{ padding: 6px 10px; margin-left: 2px; }}
.ct-add.on {{ background: #33353a; color: #fff; }}
.ct-add.ct-split {{ padding: 6px 2px; margin-left: 0; }}
.ct-add.ct-update {{ background: #5b5bd6; color: #ffffff; padding: 3px 10px; margin: 6px 4px; font-size: 11px; }}
.ct-add.ct-update:hover {{ background: #6e6ee0; }}

/* grid view: each pane gets a frame; top bar = Claude status, left bar = your colour */
.ct-grid.on {{ background: #121315; }}
.ct-grid.on paned > separator {{ background: #121315; min-width: 5px; min-height: 5px; }}
.ct-grid.on paned > separator:hover {{ background: #3a3c41; }}
.ct-grid.on .ct-pane {{ border: 1px solid #2b2d31; }}
.ct-grid.on .ct-pane.ct-drop {{ border-color: #c8cbd1; }}
/* the open square: a light frame and its top line lit like the open tab, so it's plain which one you're in */
.ct-grid.on .ct-pane.active {{ border: 2px solid #d4d6db; }}
.ct-grid.on .ct-pane.active .ct-recap {{ background: #383a40; border-bottom-color: #4a4d54; }}
.ct-grid.on .ct-pane.active .ct-recap label {{ color: #ffffff; }}
/* the tab a clicked pop-up was about: flashes for a few seconds */
.ct-grid.on .ct-pane.ct-flash {{ border: 3px solid #fff; }}
.ct-tab.ct-flash {{ background: #4a4d54; }}
""".encode()


# markers a parent Claude Code session leaves behind; a tab is a fresh terminal, not its child
INHERITED = {"CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID",
             "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_SESSION_ATTENDED",
             "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_EXECPATH", "CLAUDE_EFFORT", "AI_AGENT",
             "IMPECCABLE_SESSION_ID"}
HERE = os.path.dirname(os.path.abspath(__file__))
# this copy's version; a GitHub release tagged higher (v1.2…) shows the Update button. Bump it,
# add the CHANGELOG.md entry and publish the release together (README, "Releasing").
VERSION = "1.5"
REPO = "StevieC87/sitegoose-terminal"
UPDATE_EVERY_S = 86400  # once a day, and 15 s after start
# what the terminal sends a program on its own: focus in / out, and mouse clicks and wheel (SGR or X10)
TERMINAL_REPORT = re.compile(r"(?:\x1b\[[IO]|\x1b\[<[\d;]*[Mm]|\x1b\[M[\s\S]{3})+")
LOGO = os.path.join(HERE, "goose.png")  # the picture the ASCII goose is drawn from
ICON = os.path.join(HERE, "icon.png")  # the ASCII goose: app menu, dock and title bar
_W, _O, _B, _D, _R = "\x1b[97m", "\x1b[38;5;214m", "\x1b[1m", "\x1b[2m", "\x1b[0m"
_TEXT = {6: f"{_B}{_W}S I T E G O O S E", 7: f"{_B}{_O}T E R M I N A L",
         9: f"{_D}free from sitegoose.com", 10: f"{_D}Ctrl+Shift+T tab · Ctrl+Shift+G grid"}


def goose_art(cols=34, rows=17):
    """The logo as coloured ASCII: each character's density follows how much goose is in that spot."""
    try:
        pb = GdkPixbuf.Pixbuf.new_from_file(LOGO)
    except Exception:
        return []
    w, h, n, stride, px = (pb.get_width(), pb.get_height(), pb.get_n_channels(),
                           pb.get_rowstride(), pb.get_pixels())
    bg, navy, orange, white = px[0:3], (18, 39, 64), (247, 148, 29), (255, 255, 255)
    classes = (bg, navy, orange, white)
    ramp = " .:-=+*#%@"
    lines = []
    for r in range(rows):
        row = []
        for c in range(cols):
            count = [0, 0, 0, 0]
            for y in range(r * h // rows, (r + 1) * h // rows, 2):
                for x in range(c * w // cols, (c + 1) * w // cols, 2):
                    i = y * stride + x * n
                    p = px[i:i + 3]
                    count[min(range(4), key=lambda k: sum((p[j] - classes[k][j]) ** 2 for j in range(3)))] += 1
            total = sum(count) or 1
            if count[3] / total > 0.06:
                row.append("\x1b[1;97mo")  # the eye
            elif count[2] / total > 0.2:
                row.append("\x1b[38;5;214m" + ramp[max(5, min(9, int(count[2] / total * 10)))])
            elif count[1] / total > 0.08:
                row.append("\x1b[38;2;95;140;195m" + ramp[max(1, min(9, int(count[1] / total * 10)))])
            else:
                row.append(" ")
            row.append("\x1b[0m")
        lines.append("".join(row).rstrip())
    return lines


def banner():
    """The goose greeting shown in the first tab at start-up."""
    out = ["\r\n"]
    for i, g in enumerate(goose_art()):
        out.append(f"  {g}    {_TEXT.get(i, '')}{_R}\r\n")
    return "".join(out + ["\r\n"]).encode()


def logo_pixbuf(size):
    """The ASCII goose icon (already rounded) for the title bar."""
    try:
        return GdkPixbuf.Pixbuf.new_from_file_at_size(ICON, size, size)
    except Exception:
        return None


def rgba(s):
    c = Gdk.RGBA()
    c.parse(s)
    return c


# Ctrl+click targets: web links, and file/folder paths (absolute, ~/..., ./..., or a/b relative)
PCRE2_FLAGS = 0x00000400 | 0x00080000  # MULTILINE (VTE requires it) | UTF
LINK_PATTERNS = [
    r"\b(?:https?|ftp|file)://[^\s<>\"'`]*[^\s<>\"'`.,;:!?)\]]",
    r"(?:~|\.{1,2})?/[\w.\-@+%~/]*[\w\-@+%~/](?::\d+){0,2}",
    r"\b[\w.\-@+]+(?:/[\w.\-@+%]+)+(?::\d+){0,2}",
]


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])


def latest_release():
    """(tag, notes, page) of the newest GitHub release; runs in a thread, may raise."""
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json",
                                          "User-Agent": f"sitegoose-terminal/{VERSION}"})
    with urllib.request.urlopen(req, timeout=10) as r:
        d = json.load(r)
    return d.get("tag_name") or "", d.get("body") or "", d.get("html_url") or f"https://github.com/{REPO}/releases"


def notes_markup(md):
    """Release notes (CHANGELOG markdown) as Pango markup: wrapped lines joined, **bold**, • bullets."""
    lines = []
    for line in md.strip().splitlines():
        s = line.strip()
        if line[:1] == " " and lines and s:  # a list item's continuation line
            lines[-1] += " " + s
        else:
            lines.append(s)
    text = GLib.markup_escape_text("\n".join(lines)).replace("`", "")
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    return re.sub(r"^- ", "•  ", text, flags=re.M)


def open_target(text, cwd):
    """Open a clicked link in the browser, a folder in the file manager, or show a file in its
    folder (selected). True if something was opened."""
    text = text.strip().strip("'\"`")
    try:
        if text.lower().startswith("file://"):  # a marked file link: treat it as the path it names
            text = Gio.File.new_for_uri(text).get_path() or ""
            if not text:
                return False
        if re.match(r"^[a-z][a-z0-9+.-]*://", text, re.I):
            Gio.AppInfo.launch_default_for_uri(text, None)
            return True
        path = re.sub(r"(?::\d+){1,2}$", "", text)  # drop :line:col
        path = os.path.expanduser(path)
        if not os.path.isabs(path):
            path = os.path.join(cwd or os.path.expanduser("~"), path)
        if os.path.isdir(path):
            Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(path).get_uri(), None)
            return True
        if os.path.exists(path):
            show_in_folder(path)
            return True
    except Exception:
        pass
    return False


def show_in_folder(path):
    """Open the file's folder with the file selected; plain folder if the file manager can't."""
    uri = Gio.File.new_for_path(path).get_uri()
    parent = Gio.File.new_for_path(os.path.dirname(path)).get_uri()

    def done(bus, res):
        try:
            bus.call_finish(res)
        except Exception:
            Gio.AppInfo.launch_default_for_uri(parent, None)
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                 "org.freedesktop.FileManager1", "ShowItems", GLib.Variant("(ass)", ([uri], "")),
                 None, Gio.DBusCallFlags.NONE, 3000, None, done)
    except Exception:
        Gio.AppInfo.launch_default_for_uri(parent, None)


# AI tools a new tab can start with (only installed ones are offered)
AGENTS = [("Claude Code", "claude"), ("Codex", "codex"), ("Gemini", "gemini"),
          ("opencode", "opencode"), ("Aider", "aider")]


def installed_agents():
    """Agents found on PATH or in the usual per-user install folders (the app may be started
    from the launcher, whose PATH lacks ~/.local/bin, nvm and friends)."""
    home = os.path.expanduser("~")
    extra = [f"{home}/.local/bin", f"{home}/.npm-global/bin", f"{home}/.bun/bin", f"{home}/.cargo/bin",
             f"{home}/.opencode/bin", "/usr/local/bin"] + sorted(glob.glob(f"{home}/.nvm/versions/node/*/bin"))
    path = os.pathsep.join([os.environ.get("PATH", "")] + extra)
    found = [(name, cmd, shutil.which(cmd, path=path)) for name, cmd in AGENTS]
    AGENT_PATHS.update({cmd: where for _, cmd, where in found if where})
    return [(name, cmd) for name, cmd, where in found if where]


AGENT_PATHS = {}  # command -> full path, so a tab can start it even if its PATH lacks the folder
SESSION_ID = r"[A-Za-z0-9-]{8,64}"  # a Claude / Codex session id, checked before it goes into a command


def time_ago(t):
    s = max(0, time.time() - (t or 0))
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{int(s // 60)} min ago"
    if s < 86400:
        return f"{int(s // 3600)} h ago"
    return f"{int(s // 86400)} d ago"


def status_dir():
    """Create the status folder, and refuse one that another user owns or could write to."""
    os.makedirs(STATUS_DIR, mode=0o700, exist_ok=True)
    st = os.lstat(STATUS_DIR)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise SystemExit(f"SiteGoose Terminal: {STATUS_DIR} is not a folder owned by you; remove it and retry")
    os.chmod(STATUS_DIR, 0o700)


def lock_file(name, wait):
    """Lock a file next to session.json; None if another window holds it. Closing the file (or exiting) unlocks it."""
    f = None
    try:
        os.makedirs(os.path.dirname(SESSION), exist_ok=True)
        f = open(os.path.join(os.path.dirname(SESSION), name), "w")
        fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        return f
    except BlockingIOError:
        f.close()
        return None
    except OSError:
        return f or open(os.devnull)  # no locking here (some network folders): carry on without it


def read_session():
    try:
        with open(SESSION) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}  # no session yet, or a broken file: start fresh


def read_guard():
    """Secret Guard settings: (on, env variables Claude may see)."""
    try:
        with open(GUARD) as f:
            d = json.load(f)
        keep = d.get("keep")
        return d.get("on") is not False, [k for k in keep if isinstance(k, str)] if isinstance(keep, list) else []
    except Exception:
        return True, []


def write_guard(on, keep):
    try:
        os.makedirs(os.path.dirname(GUARD), exist_ok=True)
        with open(GUARD + ".tmp", "w") as f:
            json.dump({"on": on, "keep": sorted(set(keep))}, f, indent=1)
        os.replace(GUARD + ".tmp", GUARD)
    except Exception:
        pass


def spawn_quiet(argv):
    """Run a helper (notify-send, sound) without blocking; GLib reaps it."""
    try:
        GLib.spawn_async(argv, flags=GLib.SpawnFlags.SEARCH_PATH
                         | GLib.SpawnFlags.STDOUT_TO_DEV_NULL
                         | GLib.SpawnFlags.STDERR_TO_DEV_NULL)
    except Exception:
        pass


def paste_paths(term, uris):
    """Type dropped or copied files into the terminal as quoted paths."""
    paths = [Gio.File.new_for_uri(u).get_path() or u for u in uris or []]
    if paths:
        term.paste_text(" ".join(shlex.quote(p) for p in paths) + " ")
        term.grab_focus()


def paste_clipboard(tab):
    """Paste into the terminal: copied files as their paths, a screenshot as Ctrl+V for Claude/Codex."""
    term, clip = tab.term, Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    if clip.wait_is_uris_available():  # files copied in Files: paste their paths
        paste_paths(term, clip.wait_for_uris())
    elif clip.wait_is_image_available() and not clip.wait_is_text_available():
        term.feed_child(b"\x16")  # a screenshot: send Ctrl+V so Claude/Codex reads the image itself
    else:
        text = clip.wait_for_text()
        if text and not tab.paste_has_key(text):
            term.paste_clipboard()


GIT_MARK = "# sitegoose secret guard"


def git_hooks(cwd):
    """(hooks folder, why it can't be used) of the repo this folder is in; (None, None) outside a repo."""
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel", "--git-path", "hooks", "--git-common-dir"],
                             cwd=cwd, capture_output=True, text=True, timeout=2).stdout.splitlines()
        if len(out) != 3:
            return None, None
        hooks, common = (os.path.realpath(os.path.join(cwd, p)) for p in out[1:])
        ok = hooks.startswith(common + "/")
        return hooks, None if ok else "This repo's hooks are in a folder of its own (e.g. husky), so add the check there yourself"
    except Exception:
        return None, None


def git_check_on(hooks):
    try:
        with open(os.path.join(hooks, "pre-commit")) as f:
            return GIT_MARK in f.read()
    except Exception:
        return False


def set_git_check(hooks, on):
    """Add our line to this repo's pre-commit and pre-push hooks, or take it out; the rest of them stays."""
    os.makedirs(hooks, exist_ok=True)
    scan = shlex.quote(os.path.join(HERE, "secret_scan.py"))
    commit = f"if [ -f {scan} ]; then python3 {scan} --staged || exit 1; fi  {GIT_MARK}"
    # git's list of what's pushed comes on stdin, once: keep it in a file, so the rest of the hook gets it too
    push = (f'if [ -f {scan} ] && sg=$(mktemp); then cat > "$sg"; python3 {scan} --push < "$sg" || {{ rm -f "$sg"; exit 1; }}; '
            f'exec < "$sg"; rm -f "$sg"; fi  {GIT_MARK}')
    new = {}
    for name, line in (("pre-commit", commit), ("pre-push", push)):  # check both before changing either
        path, lines = os.path.join(hooks, name), []
        if os.path.exists(path):
            with open(path) as f:
                before = f.read().splitlines()
            lines = [l for l in before if GIT_MARK not in l]
            if not on and lines == before:
                continue  # nothing of ours in it
        if on:
            if os.path.islink(path):
                raise ValueError(f"{path} is a link to another file, which may be shared, so add the check there yourself")
            if lines and not re.match(r"#!.*\b(ba|da|z)?sh\b", lines[0]):
                raise ValueError(f"{path} isn't a shell script, so the check can't be added to it")
            lines = [lines[0] if lines else "#!/bin/sh", line, *lines[1:]]
        elif not any(l.strip() for l in lines[1:]):
            lines = []  # only our line was in it
        new[path] = lines
    for path, lines in new.items():
        if lines:
            with open(path, "w") as f:
                f.write("\n".join(lines) + "\n")
            os.chmod(path, 0o755)
        elif os.path.exists(path):
            os.unlink(path)


class Tab(Gtk.Box):
    def __init__(self, app, cwd, name=None, color=None, greet=False, cmd=None, note=None, recap=None,
                 resume=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app = app
        self.id = uuid.uuid4().hex[:12]
        self.status_file = os.path.join(STATUS_DIR, self.id)
        self.status = None
        self.mtime = 0
        self.file_status = None
        self.gen = None  # status from output detection
        self.busy_since = None
        self.worked = 0
        self.error_kind = None  # what ended the turn, when the status is "failed"
        # what this tab has already pinged you about since you last looked at it: a session that
        # wakes up by itself (a background shell or agent finishing) is "done" again and again
        self.pinged = set()
        self.last_in = self.last_out = 0.0
        self.pid = None
        self.color = None
        self.name = name  # your own name; overrides the terminal title
        self.note = note  # your own reminder for this tab
        self.in_grid = True  # untick "Show in grid" to keep this tab out of the grid view
        recap = recap if isinstance(recap, dict) else {}
        self.last_prompt = recap.get("prompt") if isinstance(recap.get("prompt"), str) else None
        self.prompt_time = recap.get("time") if isinstance(recap.get("time"), (int, float)) else 0
        self.prompt_mtime = 0
        self.recap_tick = 0
        # the session this tab was reopened with: stands in until the hook reports one (it only
        # does on your first request, so a tab restarted twice without typing still has it)
        self.resume = resume
        self.saved_sid = None
        self.usage = None  # "110k context" (Claude) or "45% context" (Codex), from the tool's own log
        self.usage_src = None  # (session id, log file, its mtime)
        self.auto_title = "shell"
        self.num_text = ""
        self.color_css = Gtk.CssProvider()

        self.term = Vte.Terminal()
        self.term.set_scrollback_lines(10000)
        self.term.set_font(Pango.FontDescription(FONT))
        self.term.set_font_scale(app.scale)
        self.term.set_colors(rgba(FG), rgba(BG), [rgba(c) for c in PALETTE])
        self.term.set_cursor_blink_mode(Vte.CursorBlinkMode.OFF)
        self.term.set_mouse_autohide(True)
        self.term.connect("child-exited", self.on_child_exited)
        self.term.connect("window-title-changed", self.on_title)
        self.term.connect("focus-in-event", lambda *_: self.app.select(self, focus=False))
        self.term.connect("commit", self.on_input)
        self.term.connect("contents-changed", self.on_output)
        self.masks, self.mask_queued = [], False  # covers over keys on screen: [(x, y, width, height)]
        self.mask_layer = Gtk.Fixed()
        self.term.connect("contents-changed", self.masks_soon)
        self.term.connect("size-allocate", self.masks_soon)
        self.term.connect("char-size-changed", self.masks_soon)
        self.term.get_vadjustment().connect("value-changed", self.masks_soon)
        # Ctrl+click opens links, files and folders (plain click still selects text)
        self.term.set_allow_hyperlink(True)  # links programs mark themselves (OSC 8), e.g. Claude Code
        for pattern in LINK_PATTERNS:
            try:
                tag = self.term.match_add_regex(Vte.Regex.new_for_match(pattern, -1, PCRE2_FLAGS), 0)
                self.term.match_set_cursor_name(tag, "pointer")
            except Exception:
                pass
        self.term.connect("button-press-event", self.on_term_click)
        self.term.connect("button-release-event", self.on_term_release)
        self.term_rpress = False
        # drop files on the terminal: their paths are typed in (Claude Code reads PDFs, images etc. from a path)
        self.term.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.term.drag_dest_add_uri_targets()
        self.term.connect("drag-data-received",
                          lambda w, ctx, x, y, data, info, t: paste_paths(self.term, data.get_uris()))
        self.get_style_context().add_class("ct-pane")
        sb = Gtk.Scrollbar(orientation=Gtk.Orientation.VERTICAL,
                           adjustment=self.term.get_vadjustment())
        # recap line: folder · your last request · when, plus a note you can type
        self.recap = Gtk.Label(xalign=0, hexpand=True)
        self.recap.set_ellipsize(Pango.EllipsizeMode.END)
        self.recap.set_margin_start(12)
        self.note_entry = Gtk.Entry(has_frame=False, width_chars=26, text=note or "",
                                    placeholder_text="✎ add a note for this tab")
        self.note_entry.get_style_context().add_class("ct-note")
        self.note_entry.set_margin_end(8)
        self.note_entry.connect("activate", lambda *_: (self.save_note(), self.term.grab_focus()))
        self.note_entry.connect("focus-out-event", lambda *_: self.save_note() or False)
        self.recap_open = False  # click the line to see all of it, wrapped
        # in grid view the tab bar is far away, so the status dot sits here too
        self.recap_dot = Gtk.Label()
        self.recap_dot.set_margin_start(10)
        self.recap_dot.set_no_show_all(True)
        self.recap_row = Gtk.Box(spacing=8)
        self.recap_row.get_style_context().add_class("ct-recap")
        self.recap_row.pack_start(self.recap_dot, False, False, 0)
        self.recap_row.pack_start(self.recap, True, True, 0)
        self.recap_row.pack_start(self.note_entry, False, False, 0)
        # in grid view, an X at the end of the line closes this square's tab (shown on hover, see CSS)
        self.pane_close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        self.pane_close.get_style_context().add_class("ct-close")
        self.pane_close.get_style_context().add_class("ct-pane-close")
        self.pane_close.set_valign(Gtk.Align.CENTER)
        self.pane_close.set_tooltip_text("Close this tab")
        self.pane_close.connect("clicked", lambda *_: self.request_close())
        self.pane_close.set_no_show_all(True)  # only in the grid (App.layout)
        self.recap_row.pack_start(self.pane_close, False, False, 0)
        self.recap.show()
        self.note_entry.show()
        self.recap_row.set_no_show_all(True)  # the row itself follows the "Show recap line" setting
        body = Gtk.Box()
        over = Gtk.Overlay()  # the covers lie on top of the terminal; clicks go through them
        over.add(self.term)
        over.add_overlay(self.mask_layer)
        over.set_overlay_pass_through(self.mask_layer, True)
        body.pack_start(over, True, True, 0)
        body.pack_start(sb, False, False, 0)
        # find bar (Ctrl+Shift+F): Enter / Shift+Enter for next / previous, Esc closes
        self.find_entry = Gtk.SearchEntry(width_chars=28, placeholder_text="Find in this tab")
        self.find_entry.connect("search-changed", lambda *_: self.find(1, fresh=True))
        self.find_entry.connect("activate", lambda *_: self.find(1))
        self.find_entry.connect("key-press-event", self.on_find_key)
        self.find_info = Gtk.Label()
        self.find_info.get_style_context().add_class("ct-dim")
        self.find_row = Gtk.Box(spacing=6)
        self.find_row.get_style_context().add_class("ct-find")
        self.find_row.pack_end(self.find_entry, False, False, 8)
        self.find_row.pack_end(self.find_info, False, False, 0)
        for icon, step in (("go-down-symbolic", 1), ("go-up-symbolic", -1)):
            b = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.MENU)
            b.set_relief(Gtk.ReliefStyle.NONE)
            b.connect("clicked", lambda *_, st=step: self.find(st))
            self.find_row.pack_end(b, False, False, 0)
        self.find_row.show_all()
        self.find_row.set_no_show_all(True)
        self.find_row.hide()
        # in grid view, drag a square by this line onto another square to swap them
        handle = Gtk.EventBox()
        handle.add(self.recap_row)
        # enter/leave too, so the line gets :hover and shows its X
        handle.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                          | Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        handle.get_style_context().add_class("ct-handle")
        handle.connect("button-press-event", self.on_pane_press)
        handle.connect("motion-notify-event", self.on_pane_motion)
        handle.connect("button-release-event", self.on_pane_release)
        handle.show()
        self.pane_press = None
        self.pane_dragged = False
        self.drop_target = None
        self.pack_start(handle, False, False, 0)
        self.pack_start(self.find_row, False, False, 0)
        self.pack_start(body, True, True, 0)

        # the tab button in the title bar
        self.num = Gtk.Label()
        self.num.get_style_context().add_class("ct-num")
        self.title = Gtk.Label(label=name or "shell", xalign=0)
        self.title.set_ellipsize(Pango.EllipsizeMode.END)
        self.title.set_width_chars(4)
        self.title.set_hexpand(True)
        self.close_btn = close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        close.get_style_context().add_class("ct-close")
        close.set_valign(Gtk.Align.CENTER)
        close.connect("clicked", lambda *_: self.request_close())
        self.inner = inner = Gtk.Box(spacing=8)
        inner.set_margin_start(14)  # EventBox ignores CSS padding
        inner.set_margin_end(4)
        inner.pack_start(self.num, False, False, 0)
        self.editing = False
        self.edit = Gtk.Entry(has_frame=False, width_chars=4, hexpand=True)
        self.edit.get_style_context().add_class("ct-edit")
        self.edit.connect("activate", lambda *_: self.finish_rename(True))
        self.edit.connect("key-press-event", self.on_edit_key)
        self.edit.connect("focus-out-event", lambda *_: self.finish_rename(True, only_if_changed=True))
        self.title_stack = Gtk.Stack(hexpand=True)
        self.title_stack.add_named(self.title, "label")
        self.title_stack.add_named(self.edit, "edit")
        inner.pack_start(self.title_stack, True, True, 0)
        # status: a coloured dot; the word only when the tab is wide enough to fit it
        self.dot = Gtk.Label()
        self.dot.set_no_show_all(True)
        self.badge = Gtk.Label(valign=Gtk.Align.CENTER)
        self.badge.get_style_context().add_class("ct-badge")
        self.badge.set_no_show_all(True)
        inner.pack_start(self.dot, False, False, 0)
        inner.pack_start(self.badge, False, False, 0)
        self.wide = False
        self.more = Gtk.Button.new_from_icon_name("pan-down-symbolic", Gtk.IconSize.MENU)
        self.more.get_style_context().add_class("ct-more")
        self.more.set_valign(Gtk.Align.CENTER)
        self.more.set_tooltip_text("Tab options")
        self.more.connect("clicked", lambda *_: self.menu())
        inner.pack_start(self.more, False, False, 0)
        inner.pack_start(close, False, False, 0)
        self.button = Gtk.EventBox()
        self.button.add(inner)
        self.button.get_style_context().add_class("ct-tab")
        self.button.set_tooltip_text(name or "shell")
        # drag: reorders tabs, or moves the window when it's the only tab
        self.press = None
        self.dragging = False
        self.rpress = False
        # enter/leave too: without them the tab never gets :hover, so its X stays hidden until it's picked
        self.button.add_events(Gdk.EventMask.BUTTON_MOTION_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                               | Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.button.connect("button-press-event", self.on_click)
        self.button.connect("size-allocate", self.on_tab_size)
        self.button.connect("motion-notify-event", self.on_motion)
        self.button.connect("button-release-event", self.on_release)
        # The tabs sit in the title bar, whose own drag gesture moves the window and takes the
        # pointer away from us. GTK leaves a drag alone when the widget under it has a drag
        # gesture that saw the press, so this one is only there to say "this tab takes its drags";
        # the handlers above still do the work.
        self.claim_drag = Gtk.GestureDrag.new(self.button)
        self.claim_drag.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.button.show_all()
        # set_compact hides these; keep the window's show_all from bringing them back
        self.more.set_no_show_all(True)
        close.set_no_show_all(True)
        for w in (self.button, self):
            w.get_style_context().add_provider(
                self.color_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.set_color(color)

        shell = os.environ.get("SHELL") or "/bin/bash"
        for k in INHERITED:  # VTE adds env on top of ours, so drop them from our own
            os.environ.pop(k, None)
        env = [f"{k}={v}" for k, v in os.environ.items()
               if k not in ("SITEGOOSE_TAB_ID", "SITEGOOSE_TAB_DIR") and k not in INHERITED]
        env += [f"SITEGOOSE_TAB_ID={self.id}", f"SITEGOOSE_TAB_DIR={STATUS_DIR}",
                "TERM=xterm-256color", "COLORTERM=truecolor"]
        if greet:
            self.term.feed(banner())
        # with cmd: run it in an interactive shell, then stay in that shell when it ends
        argv = [shell, "-ic", f'{cmd}; exec "{shell}"'] if cmd else [shell]
        self.term.spawn_async(Vte.PtyFlags.DEFAULT, cwd, argv, env,
                              GLib.SpawnFlags.DEFAULT, None, None, -1, None,
                              self.on_spawned)

    def on_term_click(self, term, ev):
        if ev.button == 3 and ev.type == Gdk.EventType.BUTTON_PRESS:
            self.term_rpress = True  # menu opens on release, so right-drag can move the window
            return True
        if ev.button == 2 and ev.type == Gdk.EventType.BUTTON_PRESS:  # pastes the selected text; a key in it is asked about
            text = Gtk.Clipboard.get(Gdk.SELECTION_PRIMARY).wait_for_text()
            return bool(text) and self.paste_has_key(text)
        if ev.button != 1 or not (ev.state & Gdk.ModifierType.CONTROL_MASK):
            return False
        link = term.hyperlink_check_event(ev)
        if link and open_target(link, self.cwd()):
            return True  # a marked link that doesn't open (e.g. half a wrapped path) falls through
        if any(open_target(c, self.cwd()) for c in self.wrapped_paths(term, ev)):
            return True
        target = (term.match_check_event(ev) or (None,))[0]
        return bool(target) and open_target(target, self.cwd())

    def on_term_release(self, term, ev):
        if ev.button != 3 or not self.term_rpress:
            return False
        self.term_rpress = False
        menu = Gtk.Menu()
        for label, fn, ok in (("Copy", lambda: term.copy_clipboard_format(Vte.Format.TEXT), term.get_has_selection()),
                              ("Paste", lambda: paste_clipboard(self), True),
                              ("Select all", term.select_all, True)):
            item = Gtk.MenuItem(label=label, sensitive=ok)
            item.connect("activate", lambda _, fn=fn: (fn(), term.grab_focus()))
            menu.append(item)
        menu.show_all()
        menu.attach_to_widget(term, None)
        menu.popup_at_pointer(ev)
        return True

    def paste_has_key(self, text):
        """Text about to be pasted: if it has a key in it and an AI tool is running here, ask what to do.
        True if that was dealt with here, so the caller must not paste."""
        if not read_guard()[0] or self.running() not in [name for name, _ in AGENTS]:
            return False
        hits = [h for h in secret_scan.find(text)
                if not secret_scan.marked(self.status_file + ".allowed", [text[h[0]:h[1]]])]
        if not hits:
            return False
        what = self.running()
        kinds = ", ".join(dict.fromkeys(k for _, _, k in hits))
        dlg = Gtk.MessageDialog(transient_for=self.app, modal=True, message_type=Gtk.MessageType.WARNING,
                                buttons=Gtk.ButtonsType.NONE, text=f"This looks like it has a key in it ({kinds}).")
        dlg.format_secondary_text(f"What you paste into {what} is sent to its AI provider.")
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("Paste anyway", Gtk.ResponseType.YES)
        if len(hits) == 1 and sitegoose_keys.available():
            b = dlg.add_button("Save in keyring…", Gtk.ResponseType.APPLY)
            b.set_tooltip_text("Saves the key under a name, and pastes how to use it instead of the key")
        dlg.add_button("Paste without the key" + ("s" if len(hits) > 1 else ""), Gtk.ResponseType.ACCEPT)
        dlg.set_default_response(Gtk.ResponseType.ACCEPT)
        answer = dlg.run()
        dlg.destroy()
        start, end, _ = hits[0]
        if answer == Gtk.ResponseType.YES:
            secret_scan.mark(self.status_file + ".allowed", [text[s:e] for s, e, _ in hits])
            self.term.paste_text(text)
        elif answer == Gtk.ResponseType.ACCEPT:
            for s, e, kind in reversed(hits):
                text = text[:s] + f"[{kind} left out]" + text[e:]
            self.term.paste_text(text)
        elif answer == Gtk.ResponseType.APPLY:
            name = self.app.save_key(text[start:end])
            if name:
                self.term.paste_text(text[:start] + f"[key saved as {name}; to use it, run: sitegoose-key run {name} -- "
                                     f"your-command, which gets it as ${name}]" + text[end:])
        self.term.grab_focus()
        return True

    def find_masks(self, top, rows, cols):
        """Where the keys on screen are: [(row, column, cells)]. A long line carries on in the next row."""
        text = self.term.get_text_range_format(Vte.Format.TEXT, top, 0, top + rows, cols)[0] or ""
        hits = secret_scan.find(text)
        out, row, col, i = [], 0, 0, 0
        for start, end, _ in hits:
            while i < end:
                c = text[i]
                if c == "\n":
                    row, col = row + 1, 0
                else:
                    w = 0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1
                    if col + w > cols:
                        row, col = row + 1, 0
                    if i >= start and w:
                        if out and out[-1][0] == row and out[-1][1] + out[-1][2] == col:
                            out[-1] = (row, out[-1][1], out[-1][2] + w)
                        else:
                            out.append((row, col, w))
                    col += w
                i += 1
        return out

    def masks_soon(self, *_):
        """Look for keys on screen before the next redraw (once, however much has changed)."""
        if not self.mask_queued:
            self.mask_queued = True
            GLib.idle_add(self.place_masks, priority=GLib.PRIORITY_HIGH_IDLE)

    def place_masks(self):
        """Cover keys on screen, for screenshots and screen sharing. Only the picture: copying gives the real text."""
        self.mask_queued = False
        term, masks = self.term, []
        top = term.get_vadjustment().get_value()
        if self.app.mask_on:
            masks = self.find_masks(int(top), term.get_row_count(), term.get_column_count())
        pad = term.get_style_context().get_padding(term.get_state_flags())
        w, h = term.get_char_width(), term.get_char_height()
        want = [(pad.left + col * w, round(pad.top + (row - top % 1) * h), n * w, h) for row, col, n in masks]
        if want == self.masks:
            return False
        self.masks = want
        for child in self.mask_layer.get_children():
            child.destroy()
        for x, y, width, height in want:
            cover = Gtk.Box(visible=True)
            cover.set_size_request(width, height)
            cover.get_style_context().add_class("ct-mask")
            self.mask_layer.put(cover, x, y)
        return False

    def wrapped_paths(self, term, ev):
        """Paths under the click that the program broke onto the next line itself (Claude Code puts a
        real newline, plus indent, in long paths, so the terminal only sees half). Glues the lines
        around the click back together; longest first, since half a path can be a real folder too."""
        cols = term.get_column_count()
        pad = term.get_style_context().get_padding(term.get_state_flags())
        col = int((ev.x - pad.left) // term.get_char_width())
        row = int((ev.y - pad.top) // term.get_char_height() + term.get_vadjustment().get_value())

        def line(r):
            if r < 0:
                return None
            text = term.get_text_range_format(Vte.Format.TEXT, r, 0, r, cols)[0]  # end column is exclusive
            return None if text is None else text.rstrip("\n").rstrip()

        here = line(row)
        if not here:
            return []
        pathish = r"[\w.\-@+%~/]"
        # the rows to glue: going up, then down, while a path carries on over the line break
        run = [here]
        for step in (-1, 1):
            for k in range(1, 4):
                nxt = line(row + step * k)
                if not nxt:
                    break
                upper, lower = (nxt, run[0]) if step < 0 else (run[-1], nxt)
                if not (re.search(pathish + "$", upper) and re.match(r"\s*" + pathish, lower)):
                    break
                run.insert(0, nxt) if step < 0 else run.append(nxt)
        joined, joins, click = "", [], 0
        for i, text in enumerate(run):
            part = text if i == 0 else text.lstrip()
            if i:
                joins.append(len(joined))
            if text is here:
                click = len(joined) + max(0, col - (len(text) - len(part)))
            joined += part
        if not joins:
            return []  # nothing glued: the usual matching already covers it
        out = []
        for pattern in LINK_PATTERNS[1:]:  # paths only; wrapped web links come marked (OSC 8)
            for m in re.finditer(pattern, joined):
                if not (m.start() <= click < m.end()):
                    continue
                starts = [m.start()] + [b for b in joins if m.start() < b <= click]
                ends = [m.end()] + [b for b in joins if click < b < m.end()]
                out += [joined[a:b] for a in starts for b in ends]
        return sorted(set(out), key=len, reverse=True)

    def on_child_exited(self, *_):
        self.pid = None  # already reaped by VTE; the number may belong to another process now
        self.close()

    def on_spawned(self, term, pid, error):
        if error or pid == -1:
            self.close()
        else:
            self.pid = pid

    def on_click(self, w, ev):
        if ev.button == 1 and ev.type == Gdk.EventType._2BUTTON_PRESS:
            self.rename()
        elif ev.button == 1:
            self.press = (ev.x_root, ev.y_root)
            self.dragging = False
            self.app.select(self)
        elif ev.button == 2:
            self.request_close()
        elif ev.button == 3:
            self.rpress = True  # menu opens on release, so right-drag can move the window
        return True

    def on_motion(self, w, ev):
        if not self.press:
            return False
        px, py = self.press
        if not self.dragging:
            if abs(ev.x_root - px) < 8 and abs(ev.y_root - py) < 8:
                return True
            self.dragging = True
            if len(self.app.tabs()) == 1:
                self.press = None
                self.app.begin_move_drag(1, int(ev.x_root), int(ev.y_root), ev.time)
                return True
        self.app.drag_tab_to(self, ev.x_root)
        return True

    def on_release(self, w, ev):
        if ev.button == 3 and self.rpress:
            self.rpress = False
            self.menu(ev)
            return True
        if self.dragging:
            self.app.save_soon()
        self.press = None
        self.dragging = False
        return False

    def menu(self, ev=None):
        menu = Gtk.Menu()

        def add(label, fn, parent=menu, markup=False):
            item = Gtk.MenuItem()
            lbl = Gtk.Label(xalign=0)
            (lbl.set_markup if markup else lbl.set_text)(label)
            item.add(lbl)
            item.connect("activate", lambda *_: fn())
            parent.append(item)
            return item

        n, i = len(self.app.tabs()), self.app.tabs().index(self)
        add("Rename", self.rename)
        colours = Gtk.Menu()
        for name, hexc in TAB_COLORS + [("No colour", None)]:
            dot = f'<span foreground="{hexc}">●</span>  ' if hexc else "○  "
            add(dot + name, lambda c=hexc: (self.set_color(c), self.app.save_soon()), colours, True)
        add("Colour", lambda: None).set_submenu(colours)
        menu.append(Gtk.SeparatorMenuItem())
        add("New tab in this folder", lambda: self.app.new_tab(self.cwd(), color=self.color))
        sid = self.session_id()
        agent = self.session_agent()
        b = add(f"Branch {agent} session (copy with full context)", lambda: self.app.branch(self, sid))
        b.set_sensitive(bool(sid))
        if not sid:
            b.set_tooltip_text("Start Claude Code or Codex in this tab first (needs the hooks installed)")
        in_grid = Gtk.CheckMenuItem(label="Show in grid")
        in_grid.set_active(self.in_grid)
        in_grid.connect("toggled", lambda c: self.app.set_in_grid(self, c.get_active()))
        menu.append(in_grid)
        add("Move left", lambda: self.app.move_by(self, -1)).set_sensitive(i > 0)
        add("Move right", lambda: self.app.move_by(self, 1)).set_sensitive(i < n - 1)
        menu.append(Gtk.SeparatorMenuItem())
        add("Close other tabs", lambda: self.app.close_others(self)).set_sensitive(n > 1)
        add("Close tab", self.request_close)
        menu.append(Gtk.SeparatorMenuItem())
        recap = Gtk.CheckMenuItem(label="Show recap line (last request + note)")
        recap.set_active(self.app.show_recap)
        recap.connect("toggled", lambda r: self.app.set_show_recap(r.get_active()))
        menu.append(recap)
        for label, attr in (("Pop-up notifications", "notify_on"), ("Sounds", "sound_on"),
                            ("Bring back Claude / Codex sessions on restart", "resume_on"),
                            (f"Check for updates  (you have {VERSION})", "update_on")):
            chk = Gtk.CheckMenuItem(label=label)
            chk.set_active(getattr(self.app, attr))
            chk.connect("toggled", lambda c, a=attr: (setattr(self.app, a, c.get_active()), self.app.save_soon(),
                        self.app.update_btn.set_visible(bool(self.app.update) and self.app.update_on)))
            menu.append(chk)
        guard_on, keep = read_guard()
        guard = Gtk.CheckMenuItem(label="Secret Guard: hide keys and .env files from AI tools")
        guard.set_active(guard_on)
        guard.connect("toggled", lambda c: write_guard(c.get_active(), read_guard()[1]))
        menu.append(guard)
        names = sorted(set(self.hidden_vars()) | set(keep))
        if guard_on and names:
            seen = Gtk.Menu()
            for name in names:
                chk = Gtk.CheckMenuItem(label=name.replace("_", "__"))  # a single _ would be a menu shortcut
                chk.set_use_underline(True)
                chk.set_active(name in keep)
                chk.connect("toggled", lambda c, n=name: self.set_seen(n, c.get_active()))
                seen.append(chk)
            add("Variables AI tools may see (from their next session)", lambda: None).set_submenu(seen)
        mask = Gtk.CheckMenuItem(label="Cover keys on screen")
        mask.set_active(self.app.mask_on)
        mask.set_tooltip_text("Hides them in screenshots and screen sharing. Copying still gives the real text")
        mask.connect("toggled", lambda c: self.app.set_mask(c.get_active()))
        menu.append(mask)
        hooks, problem = git_hooks(self.cwd() or "/")
        check = Gtk.CheckMenuItem(label="Check this repo's commits and pushes for keys")
        check.set_active(bool(hooks) and git_check_on(hooks))
        check.set_sensitive(bool(hooks) and not problem)
        check.set_tooltip_text(problem or ("Adds a check to this repo's git hooks, for your own commits too"
                                           if hooks else "This tab isn't in a git repo"))
        check.connect("toggled", lambda c: self.app.set_git_check(hooks, c.get_active()))
        menu.append(check)
        keys = add("Keys in your keyring…", self.app.show_keys)
        if not sitegoose_keys.available():
            keys.set_sensitive(False)
            keys.set_tooltip_text("Needs the keyring library: sudo apt install gir1.2-secret-1")
        if self.app.update:
            add(f"Update to {self.app.update[0].lstrip('v')} (what's new)…", self.app.show_update)
        menu.append(Gtk.SeparatorMenuItem())
        add("Ideas or problems? Tell us on GitHub…", self.app.feedback)
        menu.show_all()
        menu.attach_to_widget(self.button, None)
        if ev:
            menu.popup_at_pointer(ev)
        else:
            menu.popup_at_widget(self.more, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None)

    def hidden_vars(self):
        """Names of the env variables Secret Guard hid from this tab's AI session."""
        try:
            with open(self.status_file + ".hidden") as f:
                return f.read().split()
        except Exception:
            return []

    def set_seen(self, name, on):
        guard_on, keep = read_guard()
        write_guard(guard_on, [k for k in keep if k != name] + ([name] if on else []))

    def rename(self):
        """Edit the name right in the tab: Enter saves, Esc cancels, empty = automatic."""
        self.editing = True
        self.edit_start = self.name or self.auto_title
        self.edit.set_text(self.edit_start)
        self.title_stack.set_visible_child_name("edit")
        self.edit.grab_focus()
        self.edit.select_region(0, -1)

    def finish_rename(self, commit, only_if_changed=False):
        """Enter saves (even an unchanged name: that pins it); clicking away saves only edits."""
        if not self.editing:
            return
        self.editing = False
        text = self.edit.get_text().strip()
        if commit and not (only_if_changed and text == self.edit_start):
            self.name = text or None
            self.title.set_text(self.label())
            self.app.save_soon()
        self.title_stack.set_visible_child_name("label")
        if self.app.current() is self:
            self.term.grab_focus()

    def on_edit_key(self, w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.finish_rename(False)
            return True
        return False

    def set_color(self, hexc):
        self.color = hexc
        css = (f".ct-tab {{ border-bottom-color: {hexc}; }}"
               f" .ct-grid.on .ct-pane {{ border-left: 4px solid {hexc}; }}" if hexc else "")
        self.color_css.load_from_data(css.encode())
        self.set_num(self.num_text)

    def set_num(self, text):
        self.num_text = text
        if self.color:
            self.num.set_markup(f'<span foreground="{self.color}" weight="bold">{text}</span>')
        else:
            self.num.set_text(text)

    def label(self):
        return self.name or self.auto_title

    def cwd(self):
        try:
            return os.readlink(f"/proc/{self.pid}/cwd")
        except Exception:
            return None

    def on_title(self, term):
        t = term.get_window_title()
        if t:
            self.auto_title = t
            if not self.name:
                self.title.set_text(t)
            self.update_recap()  # the hover text leads with the title

    def set_compact(self, on, active):
        """Narrow tabs: no ▾ (right-click has the menu), × only on the active tab, a shorter title."""
        self.more.set_visible(not on)
        self.close_btn.set_visible(not on or active)
        self.title.set_width_chars(1 if on else 4)
        self.edit.set_width_chars(1 if on else 4)
        self.inner.set_spacing(4 if on else 8)
        self.inner.set_margin_start(8 if on else 14)

    def on_tab_size(self, w, alloc):
        wide = alloc.width >= WORD_MIN_WIDTH
        if wide != self.wide:
            self.wide = wide
            GLib.idle_add(lambda: self.set_status(self.status) or False)  # not during allocation

    def set_status(self, status):
        if status:
            self.dot.set_markup(f'<span foreground="{STATUS_COLORS[status]}">●</span>')
            self.recap_dot.set_markup(f'<span foreground="{STATUS_COLORS[status]}" size="small">●</span>')
            self.recap_dot.set_tooltip_text(BADGE[status])
            self.badge.set_text(BADGE[status])
        self.dot.set_visible(bool(status) and not self.wide)
        self.recap_dot.set_visible(bool(status) and not self.app.single)
        self.badge.set_visible(bool(status) and self.wide)
        for w in (self.badge, ):
            ctx = w.get_style_context()
            for s in STATUSES:
                ctx.remove_class("b-" + s)
            if status:
                ctx.add_class("b-" + status)
        for w in (self.button, self):
            ctx = w.get_style_context()
            for s in STATUSES:
                ctx.remove_class("ct-" + s)
            if status:
                ctx.add_class("ct-" + status)

    def on_input(self, term, text, size):
        # Codex and other full-screen tools ask for focus and mouse reports, which reach us as
        # "input" too: leaving the pane, coming back or scrolling to read isn't typing, and must
        # not wipe the green "done" you haven't seen yet
        if TERMINAL_REPORT.fullmatch(text or ""):
            return
        self.last_in = time.monotonic()
        if self.gen == "done":
            self.gen = None  # you've typed since; the green "done" has been seen

    def on_output(self, *_):
        now = time.monotonic()
        if now - self.last_in > 0.7:  # ignore the echo of your own typing
            self.last_out = now

    def foreground(self):
        """True while a program (not the bare shell) is running in this tab."""
        try:
            return os.tcgetpgrp(self.term.get_pty().get_fd()) != self.pid
        except Exception:
            return False

    def detect(self):
        """Works for any tool: busy while a program's output keeps moving, done when it stops."""
        now = time.monotonic()
        fg = self.pid and self.foreground()
        active = now - self.last_out < 1.5
        if fg and active:
            if self.busy_since is None:
                self.busy_since = now
            if now - self.busy_since >= 1.0:  # short bursts (ls, a redraw) don't count
                self.gen = "working"
        else:
            if self.gen == "working":
                worked = now - (self.busy_since or now)
                self.gen = "done" if fg or worked >= 3 else None
                self.worked = worked
            self.busy_since = None

    def read_file(self):
        """Status written by a tool's hook; None if there is no file."""
        try:
            st = os.stat(self.status_file)
            if st.st_mtime_ns != self.mtime:
                self.mtime = st.st_mtime_ns
                with open(self.status_file) as f:
                    self.file_status = f.read(32).strip() or None
                sid = self.session_id()
                if sid != self.saved_sid:  # a new session: keep session.json up to date for a crash
                    self.saved_sid = sid
                    self.app.save_soon()
                if self.file_status == "turn-done":  # one-off "finished" event (Codex)
                    self.gen, self.busy_since, self.worked = "done", None, 99
                if self.file_status == "failed":  # the hook saved the error's kind beside it
                    try:
                        with open(self.status_file + ".error") as f:
                            self.error_kind = f.read(40).strip() or None
                    except Exception:
                        self.error_kind = None
        except FileNotFoundError:
            if self.mtime:
                self.resume = None  # the session ended (the hook cleared it)
            self.file_status, self.mtime = None, 0
        except Exception:
            pass
        return self.file_status if self.file_status in STATUSES else None

    def read_prompt(self):
        """Your last request, as saved by the Claude hook. True if it changed."""
        try:
            st = os.stat(self.status_file + ".prompt")
            if st.st_mtime_ns == self.prompt_mtime:
                return False
            self.prompt_mtime = st.st_mtime_ns
            with open(self.status_file + ".prompt") as f:
                text = secret_scan.redact(f.read(400).strip())[0]  # it's shown, and saved in session.json
            if text:
                self.last_prompt, self.prompt_time = text, st.st_mtime
                return True
        except Exception:
            pass
        return False

    def save_note(self):
        note = self.note_entry.get_text().strip() or None
        if note != self.note:
            self.note = note
            self.update_recap()
            self.app.save_soon()

    def update_recap(self):
        home = os.path.expanduser("~")
        cwd = self.cwd() or ""
        where = "~" + cwd[len(home):] if cwd == home or cwd.startswith(home + "/") else cwd
        esc = GLib.markup_escape_text
        short = where if len(where) <= 32 or self.recap_open else "…/" + "/".join(where.split("/")[-2:])  # leave room for the request
        parts = [f"<span alpha='60%'>{esc(short)}</span>"] if where else []
        if self.last_prompt:
            parts.append(f"you asked: <b>{esc(self.last_prompt)}</b> "
                         f"<span alpha='60%'>· {time_ago(self.prompt_time)}</span>")
        if self.usage:
            parts.append(f"<span alpha='60%'>{esc(self.usage)}</span>")
        self.recap.set_markup("   ".join(parts))
        tip = [self.label()]
        if self.name and self.auto_title not in (self.name, "shell"):
            tip.append(self.auto_title)  # your name hides the program's own title on the tab
        if where:
            tip.append(where)
        if self.last_prompt:
            tip.append(f"You asked ({time_ago(self.prompt_time)}): {self.last_prompt[:200]}")
        if self.usage:
            tip.append(f"Context: {self.usage.split()[0]} used")
        if self.note:
            tip.append(f"Note: {self.note}")
        self.button.set_tooltip_text("\n".join(tip))

    def poll(self):
        self.detect()
        self.recap_tick += 1
        if self.read_prompt() or self.recap_tick % 25 == 1:  # every ~10 s for folder and "x min ago"
            self.read_usage()
            self.update_recap()
        hooked = self.read_file()
        if hooked:
            self.gen = None  # a full hook (Claude) owns the status; drop detection meanwhile
        status = hooked or self.gen
        if hooked == "working" and time.monotonic() - max(self.last_out, self.last_in) > STUCK_S:
            status = "stuck"  # back to "working" as soon as anything shows again
        if status != self.status:
            self.status = status
            self.set_status(status)
            if self.read_usage():
                self.update_recap()
            # detected "done" only pings after real work, not after every short command
            if status == "done" and hooked == "done":
                GLib.timeout_add(1200, self.ping_done)  # once Claude has drawn its "Waiting for…" line
            elif status in ("waiting", "failed", "stuck") or (status == "done" and self.worked >= 5):
                self.app.notify(self, status)
            self.worked = 0

    def ping_done(self):
        """A session still waiting on background agents or shells isn't done: each one finishing
        wakes Claude for a short turn of its own, which shouldn't ping you. The last one does."""
        if self.status == "done" and not self.background_running():
            self.app.notify(self, "done")
        return False

    def background_running(self):
        """Claude shows "Waiting for 12 background agents to finish" while any are still going."""
        term, adj = self.term, self.term.get_vadjustment()
        top = int(adj.get_upper() - adj.get_page_size())  # the live screen, even if you scrolled up
        text = term.get_text_range_format(Vte.Format.TEXT, top, 0, top + term.get_row_count() - 1,
                                          term.get_column_count() - 1)[0] or ""
        return re.search(r"Waiting for \d+ background", text) is not None

    def session_agent(self):
        """Which tool recorded the session: "Codex" if its hook wrote .agent, else "Claude"."""
        try:
            with open(self.status_file + ".agent") as f:
                return "Codex" if f.read(20).strip() == "codex" else "Claude"
        except Exception:
            return "Codex" if self.resume and self.resume["agent"] == "codex" else "Claude"

    def session_id(self):
        """The Claude Code / Codex session running in this tab, as recorded by the hook."""
        try:
            with open(self.status_file + ".session") as f:
                sid = f.read(100).strip()
            return sid if re.fullmatch(SESSION_ID, sid) else None
        except Exception:
            return self.resume["id"] if self.resume else None

    def resume_info(self):
        """What to reopen this tab with next time: only while Claude or Codex is running in it."""
        sid, agent = self.session_id(), self.session_agent()
        if sid and self.running() == ("Codex" if agent == "Codex" else "Claude Code"):
            return {"agent": agent.lower(), "id": sid}
        return None

    def read_usage(self):
        """How full the session's context is, from the tool's own log. True if it changed."""
        sid, old = self.session_id(), self.usage
        if not sid:
            self.usage = None
            return old is not None
        codex = self.session_agent() == "Codex"
        path = self.usage_src[1] if self.usage_src and self.usage_src[0] == sid else None
        if not path:
            self.usage = None  # a new session: don't show the last one's number meanwhile
            home = os.path.expanduser("~")
            found = glob.glob(f"{home}/.codex/sessions/*/*/*/rollout-*-{sid}.jsonl" if codex
                              else f"{home}/.claude/projects/*/{sid}.jsonl")
            if not found:
                return self.usage != old  # not written yet; look again next time
            path = found[0]
        try:
            st = os.stat(path)
            if self.usage_src == (sid, path, st.st_mtime_ns):
                return False
            self.usage_src = (sid, path, st.st_mtime_ns)
            with open(path, "rb") as f:
                f.seek(max(0, st.st_size - 256 * 1024))  # the newest lines are enough
                lines = f.read().decode(errors="replace").splitlines()
        except Exception:
            return False
        for line in reversed(lines):
            try:
                d = json.loads(line)
                if codex:
                    info = d["payload"]["info"] if d.get("payload", {}).get("type") == "token_count" else None
                    if info and info.get("model_context_window"):
                        used = info["last_token_usage"]["total_tokens"] / info["model_context_window"]
                        self.usage = f"{min(100, round(used * 100))}% context"
                        break
                elif d.get("type") == "assistant" and not d.get("isSidechain"):
                    u = d["message"]["usage"]
                    n = u["input_tokens"] + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                    self.usage = (f"{n / 1e6:.1f}M" if n >= 1e6 else f"{round(n / 1000)}k") + " context"
                    break
            except Exception:
                continue
        return self.usage != old

    def wait_info(self):
        """Why Claude is waiting ("permission_prompt" or "elicitation_dialog") and when it said so."""
        try:
            with open(self.status_file + ".wait") as f:
                return f.read(40).strip(), os.fstat(f.fileno()).st_mtime_ns
        except Exception:
            return None, 0

    def approve(self, wait):
        """Approve from the pop-up: Enter picks Claude's highlighted "Yes". Only if that very prompt is
        still up, so a prompt you already answered can't send a half-typed line instead."""
        if self.read_file() == "waiting" and self.wait_info() == wait:
            self.term.feed_child(b"\r")

    def kill(self):
        for path in [self.status_file] + [self.status_file + x for x in
                                          (".session", ".prompt", ".error", ".agent", ".wait", ".hidden", ".allowed", ".asked")]:
            try:
                os.unlink(path)
            except Exception:
                pass
        if self.pid:
            try:
                os.kill(self.pid, signal.SIGHUP)
            except Exception:
                pass
            self.pid = None

    def toggle_recap(self):
        """Click the recap line: the whole line, wrapped; click again for one line."""
        self.recap_open = not self.recap_open
        self.recap.set_line_wrap(self.recap_open)
        self.recap.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        # capped at a few lines: unlimited wrapping in a narrow grid square made the window taller than the screen
        self.recap.set_lines(4 if self.recap_open else -1)
        self.update_recap()

    def on_pane_press(self, w, ev):
        if ev.button == 1:
            self.pane_press = (ev.x_root, ev.y_root)
            self.pane_dragged = False
            self.app.select(self)
        return False

    def on_pane_motion(self, w, ev):
        if not self.pane_press or not self.app.grid_mode:
            return False
        if abs(ev.x_root - self.pane_press[0]) + abs(ev.y_root - self.pane_press[1]) < 10:
            return False
        self.pane_dragged = True
        w.get_window().set_cursor(Gdk.Cursor.new_from_name(w.get_display(), "grabbing"))
        target = self.app.pane_at(ev.x_root, ev.y_root)
        target = target if target is not self else None
        if target is not self.drop_target:
            if self.drop_target:
                self.drop_target.get_style_context().remove_class("ct-drop")
            if target:
                target.get_style_context().add_class("ct-drop")
            self.drop_target = target
        return True

    def on_pane_release(self, w, ev):
        if not self.pane_press:
            return False
        self.pane_press = None
        if w.get_window():
            w.get_window().set_cursor(None)
        target, self.drop_target = self.drop_target, None
        if target:
            target.get_style_context().remove_class("ct-drop")
            self.app.swap(self, target)
        elif not self.pane_dragged:
            self.toggle_recap()
        return False

    def open_find(self):
        sel = self.term.get_text_selected(Vte.Format.TEXT) if self.term.get_has_selection() else None
        self.find_row.show()
        if sel and "\n" not in sel:
            self.find_entry.set_text(sel.strip())
        self.find_entry.grab_focus()
        self.find_entry.select_region(0, -1)

    def close_find(self):
        self.find_row.hide()
        self.term.search_set_regex(None, 0)
        self.term.unselect_all()
        self.term.grab_focus()

    def find(self, step, fresh=False):
        text = self.find_entry.get_text()
        if not text:
            self.term.search_set_regex(None, 0)
            self.find_info.set_text("")
            return
        flags = PCRE2_FLAGS | (0 if any(c.isupper() for c in text) else 0x8)  # caseless unless you type capitals
        self.term.search_set_regex(Vte.Regex.new_for_search(GLib.Regex.escape_string(text, -1), -1, flags), 0)
        self.term.search_set_wrap_around(True)
        if fresh:
            self.term.unselect_all()
        found = self.term.search_find_previous() if step < 0 or fresh else self.term.search_find_next()
        self.find_info.set_text("" if found else "not found")

    def on_find_key(self, w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.close_find(); return True
        if ev.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and ev.state & Gdk.ModifierType.SHIFT_MASK:
            self.find(-1); return True
        return False

    def running(self):
        """Name of the program running in this tab ("Claude Code", "npm"…), or None at a bare prompt."""
        if not (self.pid and self.foreground()):
            return None
        try:
            pg = os.tcgetpgrp(self.term.get_pty().get_fd())
            with open(f"/proc/{pg}/cmdline", "rb") as f:
                args = [os.path.basename(a.decode(errors="replace")) for a in f.read().split(b"\0") if a]
            for name, cmd in AGENTS:  # agents often run as "node …/claude", so look at every argument
                if cmd in args[:3]:
                    return name
            with open(f"/proc/{pg}/comm") as f:
                return f.read().strip() or "a program"
        except Exception:
            return "a program"

    def request_close(self):
        """Close from the X, middle-click, menu or Ctrl+Shift+W: ask first if something is running."""
        what = self.running()
        if what and not self.app.confirm(f"{what} is still running in “{self.label()}”.",
                                         "Closing the tab will stop it.", "Close tab"):
            return
        self.close()

    def close(self):
        self.kill()
        self.app.remove_tab(self)


class App(Gtk.Window):
    def __init__(self):
        super().__init__(title="SiteGoose Terminal")
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
        try:
            self.set_icon_from_file(ICON)
        except Exception:
            pass
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._tabs = []
        self.cur = None
        self.grid_mode = False
        self.single = True  # the view shows one tab (grid off, or the current tab is left out of it)
        self.scale = 1.0
        self.favourites = []  # folders you open often
        self.fav_colors = {}  # a favourite's tab colour: its tabs always open in it
        self.snippets = []  # saved text you paste often: [{"title": ..., "text": ...}]
        self.agents = installed_agents()
        self.show_recap = True  # the one-line recap above each terminal
        self.notify_on = self.sound_on = True  # pop-ups and sounds when a tab needs you or is done
        self.mask_on = True  # cover keys on screen
        self.resume_on = True  # reopen each tab's Claude / Codex conversation on restart
        self.update_on = True  # ask GitHub once a day whether a newer version is out
        self.update = None  # (tag, notes, page) of a newer release, once one is found
        self.default_agent = None  # what + opens: None = plain shell, else a command like "claude"
        self.closing = False  # set while the window is being destroyed
        self.greeted = False  # the goose banner shows once, in the first tab
        self.save_id = 0

        # tabs live in the title bar, like Tabby
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.props.spacing = 0
        self.strip = Gtk.Box(homogeneous=True, hexpand=True)  # tabs share the width equally
        self.strip.connect("size-allocate", lambda w, a: self.fit_tabs(a.width))
        self.compact = False  # tabs too narrow for their full contents (fit_tabs)
        self.full_tab_min = 0  # px a tab needs with everything showing
        self.add_btn = add = Gtk.Button.new_from_icon_name("list-add-symbolic", Gtk.IconSize.MENU)
        add.get_style_context().add_class("ct-add")
        add.connect("clicked", lambda *_: self.new_tab(cmd=self.default_agent))
        self.new_btn = Gtk.Button.new_from_icon_name("pan-down-symbolic", Gtk.IconSize.MENU)
        self.new_btn.get_style_context().add_class("ct-add")
        self.new_btn.get_style_context().add_class("ct-split")
        self.new_btn.set_tooltip_text("New tab with Claude, Codex… / choose what + opens")
        self.new_btn.connect("clicked", lambda *_: self.new_menu())
        self.fav_btn = Gtk.Button.new_from_icon_name("folder-symbolic", Gtk.IconSize.MENU)
        self.fav_btn.get_style_context().add_class("ct-add")
        self.fav_btn.set_tooltip_text("Favourite folders: open a new tab there")
        self.fav_btn.connect("clicked", lambda *_: self.fav_menu())
        self.snip_btn = Gtk.Button.new_from_icon_name("edit-paste-symbolic", Gtk.IconSize.MENU)
        self.snip_btn.get_style_context().add_class("ct-add")
        self.snip_btn.set_tooltip_text("Snippets: paste saved text into this tab")
        self.snip_btn.connect("clicked", lambda *_: self.snip_menu())
        self.grid_btn = Gtk.Button.new_from_icon_name("view-grid-symbolic", Gtk.IconSize.MENU)
        self.grid_btn.get_style_context().add_class("ct-add")
        self.grid_btn.set_tooltip_text("Show all tabs side by side (Ctrl+Shift+G)")
        self.grid_btn.connect("clicked", lambda *_: self.toggle_grid())
        # shown only once GitHub has a newer release (check_update)
        self.update_btn = Gtk.Button(label="Update")
        self.update_btn.get_style_context().add_class("ct-add")
        self.update_btn.get_style_context().add_class("ct-update")
        self.update_btn.connect("clicked", lambda *_: self.show_update())
        self.update_btn.set_no_show_all(True)
        bar = Gtk.Box(hexpand=True)
        logo = logo_pixbuf(20)
        if logo:
            img = Gtk.Image.new_from_pixbuf(logo)
            img.set_margin_start(10)
            img.set_margin_end(8)
            img.set_tooltip_text(f"SiteGoose Terminal {VERSION} · sitegoose.com")
            bar.pack_start(img, False, False, 0)
        bar.pack_start(self.strip, True, True, 0)
        bar.pack_start(add, False, False, 0)
        bar.pack_start(self.new_btn, False, False, 0)
        bar.pack_start(self.fav_btn, False, False, 0)
        bar.pack_start(self.snip_btn, False, False, 0)
        bar.pack_start(self.grid_btn, False, False, 0)
        bar.pack_start(self.update_btn, False, False, 0)
        grip = Gtk.Box()  # keeps the buttons off the window controls; the room goes to the tabs
        grip.set_size_request(8, -1)  # (right-drag anywhere moves the window)
        bar.pack_start(grip, False, False, 0)
        header.set_custom_title(bar)
        self.set_titlebar(header)

        # one tab at a time, or all tabs in resizable panes
        self.view = Gtk.Box()
        self.view.get_style_context().add_class("ct-grid")
        self.add(self.view)
        self.connect("key-press-event", self.on_key)
        # right-click + drag anywhere moves the window; a plain right-click still gets through
        self.rdrag = Gtk.GestureDrag.new(self)
        self.rdrag.set_button(3)
        self.rdrag.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.rdrag.connect("drag-update", self.on_rdrag)
        self.connect("focus-in-event", lambda *_: self.on_focus_in() or False)
        self.connect("delete-event", self.on_delete)
        self.connect("destroy", self.on_destroy)

        self.restore()
        self.show_all()
        GLib.timeout_add(POLL_MS, self.poll)
        GLib.timeout_add(AUTOSAVE_MS, self.autosave)
        GLib.timeout_add_seconds(15, lambda: self.check_update() and False)
        GLib.timeout_add_seconds(UPDATE_EVERY_S, self.check_update)

    # ---- updates ----

    def check_update(self):
        """Ask GitHub for the newest release, off the main thread. Nothing else is sent."""
        if self.update_on and not self.closing:
            def ask():
                try:
                    info = latest_release()
                except Exception:
                    return  # offline, GitHub down, no release yet: try again tomorrow
                GLib.idle_add(lambda: self.on_release(info) or False)
            threading.Thread(target=ask, daemon=True).start()
        return True

    def on_release(self, info):
        if self.closing:
            return
        tag = info[0]
        newer = version_tuple(tag) > version_tuple(VERSION)
        self.update = info if newer else None
        self.update_btn.set_visible(newer and self.update_on)
        if newer:
            self.update_btn.set_tooltip_text(f"SiteGoose Terminal {tag.lstrip('v')} is out (you have {VERSION}). "
                                             "Click to see what's new")

    def show_update(self):
        """What's new in the newer release, and one click to update this copy with git pull."""
        if not self.update:
            return
        tag, notes, page = self.update
        dlg = Gtk.Dialog(title=f"SiteGoose Terminal {tag.lstrip('v')}", transient_for=self, modal=True)
        dlg.set_default_size(560, 420)
        box = dlg.get_content_area()
        box.set_spacing(8)
        for side in ("start", "end", "top", "bottom"):
            getattr(box, f"set_margin_{side}")(12)
        head = Gtk.Label(xalign=0, wrap=True)
        head.set_markup(f"<b>Version {GLib.markup_escape_text(tag.lstrip('v'))} is out.</b> "
                        f"You have {VERSION}. What's new:")
        text = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD,
                            left_margin=6, right_margin=6, pixels_below_lines=4)
        buf = text.get_buffer()
        buf.insert_markup(buf.get_start_iter(), notes_markup(notes) or "See the release page.", -1)
        buf.place_cursor(buf.get_start_iter())  # open at the top of the notes
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.add(text)
        result = Gtk.Label(xalign=0, wrap=True, selectable=True)
        box.pack_start(head, False, False, 0)
        box.pack_start(scroll, True, True, 0)
        box.pack_start(result, False, False, 0)
        dlg.add_button("Later", Gtk.ResponseType.CLOSE)
        dlg.add_button("Open on GitHub", 1)
        git = os.path.isdir(os.path.join(HERE, ".git")) and shutil.which("git")
        update = dlg.add_button("Update now", Gtk.ResponseType.ACCEPT) if git else None

        def done(p, res):
            try:
                _, out, err = p.communicate_utf8_finish(res)
                ok = p.get_successful()
            except GLib.Error as e:
                ok, out, err = False, "", str(e)
            if ok:
                # the new version may add hooks; the installer is safe to rerun and keeps a backup
                spawn_quiet(["python3", os.path.join(HERE, "install-hooks.py")])
                result.set_markup("<b>Updated.</b> Close and reopen SiteGoose Terminal to start the new version, "
                                  "and restart running Claude Code / Codex sessions.")
                self.update_btn.hide()
            else:
                last = ((err or out or "").strip().splitlines() or ["unknown error"])[-1]
                result.set_text(f"Couldn't update: {last}\nTo update by hand: cd {HERE} && git pull")
                update.set_sensitive(True)

        def respond(d, r):
            if r == 1:
                Gtk.show_uri_on_window(self, page, Gdk.CURRENT_TIME)
            elif r == Gtk.ResponseType.ACCEPT:
                update.set_sensitive(False)
                result.set_text("Updating…")
                try:
                    p = Gio.Subprocess.new(["git", "-C", HERE, "pull", "--ff-only"],
                                           Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
                    p.communicate_utf8_async(None, None, done)
                except GLib.Error as e:
                    result.set_text(f"Couldn't update: {e.message}")
                    update.set_sensitive(True)
            else:
                d.destroy()
        dlg.connect("response", respond)
        dlg.show_all()

    def feedback(self):
        """A new GitHub issue in the browser, with this copy's version filled in. Nothing is sent from here."""
        body = urllib.parse.quote(f"\n\n---\nSiteGoose Terminal {VERSION}")
        Gtk.show_uri_on_window(self, f"https://github.com/{REPO}/issues/new?body={body}", Gdk.CURRENT_TIME)

    # ---- session ----

    def restore(self):
        data = read_session()
        # held until this window exits: a window opened meanwhile starts fresh and leaves the saved tabs alone
        self.session_lock = lock_file("window.lock", wait=False)
        self.load_settings(data)
        try:
            w, h = (int(v) for v in data.get("size"))
            self.set_default_size(min(max(w, 300), 10000), min(max(h, 200), 10000))
        except Exception:
            self.set_default_size(1100, 700)
        try:
            self.scale = min(3.0, max(0.5, float(data.get("scale", 1.0))))
        except Exception:
            pass
        tabs = data.get("tabs") if self.session_lock else None
        for t in tabs if isinstance(tabs, list) else []:
            if not isinstance(t, dict):
                continue
            cwd = t.get("cwd")
            if not (isinstance(cwd, str) and os.path.isdir(cwd)):
                cwd = os.path.expanduser("~")
            color = t.get("color")
            if color not in [c for _, c in TAB_COLORS]:
                color = None
            name = t.get("name")
            note = t.get("note")
            r = t.get("resume")
            if not (self.resume_on and isinstance(r, dict) and r.get("agent") in ("claude", "codex")
                    and re.fullmatch(SESSION_ID, str(r.get("id")))):
                r = None
            cmd = None
            if r:  # its Claude / Codex conversation comes back; quitting it leaves you in the shell
                tool = shlex.quote(AGENT_PATHS.get(r["agent"], r["agent"]))
                cmd = f"{tool} resume {r['id']}" if r["agent"] == "codex" else f"{tool} --resume {r['id']}"
            self.new_tab(cwd, inherit=False, name=name[:200] if isinstance(name, str) and name else None,
                         color=color, save=False, note=note[:300] if isinstance(note, str) and note else None,
                         recap=t.get("recap"), cmd=cmd, resume=r)
            self._tabs[-1].in_grid = t.get("grid", True) is not False
        if not self._tabs:
            self.new_tab(os.getcwd(), save=False, inherit=False)
        self.grid_mode = bool(self.session_lock and data.get("grid"))
        self.mark_grid_btn()
        cur = data.get("current", 0)
        if isinstance(cur, int) and 0 <= cur < len(self._tabs):
            self.cur = self._tabs[cur]
        self.layout()
        self.select(self.cur)

    def load_settings(self, data):
        """The settings all windows share: favourites, snippets, switches."""
        self.resume_on = data.get("resume_sessions", True) is not False
        self.mask_on = data.get("cover_keys", True) is not False
        favs = data.get("favourites")
        self.favourites = [f for f in favs if isinstance(f, str)][:50] if isinstance(favs, list) else []
        cols = data.get("favourite_colours")
        self.fav_colors = {f: c for f, c in cols.items() if f in self.favourites and c in [h for _, h in TAB_COLORS]} \
            if isinstance(cols, dict) else {}
        snips = data.get("snippets")
        self.snippets = [{"title": s["title"], "text": s["text"]} for s in snips
                         if isinstance(s, dict) and isinstance(s.get("title"), str) and isinstance(s.get("text"), str)
                         ][:100] if isinstance(snips, list) else []
        agent = data.get("new_tab_agent")
        self.default_agent = agent if agent in [c for _, c in self.agents] else None
        self.mark_add_btn()
        self.show_recap = data.get("recap", True) is not False
        self.notify_on = data.get("notifications", True) is not False
        self.sound_on = data.get("sounds", True) is not False
        self.update_on = data.get("update_check", True) is not False
        self.known_settings = self.settings()

    def settings(self):
        return json.loads(json.dumps({  # a copy, to compare with later
            "recap": self.show_recap,
            "notifications": self.notify_on, "sounds": self.sound_on, "update_check": self.update_on,
            "resume_sessions": self.resume_on, "cover_keys": self.mask_on,
            "favourites": self.favourites, "favourite_colours": self.fav_colors, "snippets": self.snippets,
            "new_tab_agent": self.default_agent,
        }))

    def sync_settings(self):
        """Pick up settings changed in another window."""
        if self.save_id or self.closing:
            return  # our own change isn't saved yet
        data = read_session()
        if any(k in data and data[k] != v for k, v in self.known_settings.items()):
            self.load_settings(data)
            for t in self._tabs:
                t.recap_row.set_visible(self.show_recap)
            self.update_btn.set_visible(bool(self.update) and self.update_on)

    def save(self):
        self.save_id = 0
        mine = self.settings()
        changed = {k: v for k, v in mine.items() if v != self.known_settings[k]}
        if not self.session_lock and not changed:
            return False  # an extra window: its tabs aren't saved
        lock = lock_file("save.lock", wait=True)  # one window at a time, e.g. when logout closes them all
        # only what changed here, so another window's favourites and snippets aren't undone
        data = {**mine, **read_session(), **changed}
        if self.session_lock:
            data.update(self.window_state())
        try:
            tmp = SESSION + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f, indent=1)
            os.replace(tmp, SESSION)
            self.known_settings = mine
        except Exception:
            pass
        if lock:
            lock.close()
        return False

    def window_state(self):
        w, h = self.get_size()
        return {
            "size": [w, h], "scale": self.scale, "grid": self.grid_mode,
            "current": self._tabs.index(self.cur) if self.cur in self._tabs else 0,
            "tabs": [{"name": t.name, "color": t.color, "cwd": t.cwd(), "note": t.note, "grid": t.in_grid,
                      "recap": {"prompt": t.last_prompt, "time": t.prompt_time}, "resume": t.resume_info()}
                     for t in self._tabs],
        }

    def save_soon(self):
        if not self.closing and not self.save_id:
            self.save_id = GLib.timeout_add(1000, self.save)

    def autosave(self):
        if self.closing:
            return False
        self.save()  # catches folder changes
        return True

    # ---- layout ----

    def tabs(self):
        return list(self._tabs)

    def current(self):
        return self.cur

    def chain(self, widgets, orient):
        """Nest widgets in Paneds so each gets an equal, draggable share."""
        if len(widgets) == 1:
            return widgets[0]
        p = Gtk.Paned(orientation=orient)
        # shrink=True: squares never add up to a minimum bigger than the screen (that froze the window size)
        p.pack1(widgets[0], True, True)
        p.pack2(self.chain(widgets[1:], orient), True, True)
        n = len(widgets)

        def first_size(p, alloc):
            if not getattr(p, "ct_sized", False):
                p.ct_sized = True
                size = alloc.width if orient == Gtk.Orientation.HORIZONTAL else alloc.height
                p.set_position(size // n)
        p.connect("size-allocate", first_size)
        return p

    def grid_tabs(self):
        return [t for t in self._tabs if t.in_grid]

    def set_in_grid(self, tab, on):
        """A tab left out of the grid opens on its own when you pick it; the others stay in the grid."""
        tab.in_grid = on
        if self.grid_mode:
            self.layout()
        self.save_soon()

    def layout(self):
        for t in self._tabs:
            parent = t.get_parent()
            if parent:
                parent.remove(t)
        for c in self.view.get_children():
            self.view.remove(c)
            c.destroy()  # old empty Paneds
        ctx = self.view.get_style_context()
        shown = self.grid_tabs()
        self.single = not (self.grid_mode and self.cur in shown and len(shown) > 1)
        if not self.single:
            ctx.add_class("on")
            cols = math.ceil(math.sqrt(len(shown)))
            rows = [shown[i:i + cols] for i in range(0, len(shown), cols)]
            root = self.chain([self.chain(r, Gtk.Orientation.HORIZONTAL) for r in rows],
                              Gtk.Orientation.VERTICAL)
        else:
            ctx.remove_class("on")
            root = self.cur
        if root:
            self.view.pack_start(root, True, True, 0)
        self.view.show_all()
        for t in self._tabs:
            t.set_status(t.status)  # the dot on the recap line shows in the grid only
            t.pane_close.set_visible(not self.single)

    def mark_grid_btn(self):
        ctx = self.grid_btn.get_style_context()
        (ctx.add_class if self.grid_mode else ctx.remove_class)("on")

    def toggle_grid(self):
        self.grid_mode = not self.grid_mode
        self.mark_grid_btn()
        self.layout()
        if self.cur:
            self.cur.term.grab_focus()
        self.save_soon()

    def select(self, tab, focus=True):
        if self.closing or tab not in self._tabs:
            return
        changed = tab is not self.cur
        self.cur = tab
        tab.pinged.clear()  # you're looking at it: its next "done" or "needs you" pings again
        if changed and (not self.grid_mode or self.single or not tab.in_grid):
            self.layout()  # in the grid, only a tab left out of it (or coming back from one) needs a new layout
        self.renumber()
        if focus:  # later, unless a double-click has started a rename meanwhile
            GLib.idle_add(lambda: tab.editing or tab.term.grab_focus() or False)

    def fit_tabs(self, width):
        """Switch tabs to compact a little before they hit their full minimum width, so the
        window can keep shrinking (it can never go below what the tabs ask for)."""
        if not self._tabs:
            return
        if not self.compact:
            self.full_tab_min = max(t.button.get_preferred_width()[0] for t in self._tabs)
        per = width / len(self._tabs)
        compact = per < self.full_tab_min + (24 if self.compact else 16)  # gap so it doesn't flicker
        if compact != self.compact:
            self.compact = compact
            # equal widths would make every tab as wide as the active one with its ×
            GLib.idle_add(lambda: self.strip.set_homogeneous(not compact) or self.renumber() or False)  # not during allocation

    def renumber(self):
        for i, t in enumerate(self._tabs):
            t.set_num(str(i + 1))
            t.set_compact(self.compact, t is self.cur)
            for w in (t.button, t):
                ctx = w.get_style_context()
                (ctx.add_class if t is self.cur else ctx.remove_class)("active")

    def new_tab(self, cwd=None, name=None, color=None, save=True, cmd=None, note=None, recap=None,
                inherit=True, resume=None):
        """inherit: a tab opened from the current one gets its colour (not restored/favourite tabs)."""
        if color is None and inherit and self.cur:
            color = self.cur.color
        if cmd in AGENT_PATHS:  # an AI tool: start it by full path (the shell still sets up node etc.)
            cmd = shlex.quote(AGENT_PATHS[cmd])
        cwd = cwd or (self.cur and self.cur.cwd())
        if not (cwd and os.path.isdir(cwd)):  # e.g. the folder was deleted: "/x (deleted)"
            cwd = os.path.expanduser("~")
        tab = Tab(self, cwd, name, color, greet=not self.greeted, cmd=cmd, note=note, recap=recap, resume=resume)
        tab.recap_row.set_visible(self.show_recap)
        self.greeted = True
        tab.show_all()
        self.strip.pack_start(tab.button, True, True, 0)
        self._tabs.append(tab)
        self.cur = tab
        self.renumber()
        if save:
            self.layout()
            self.select(tab)
            self.save_soon()

    def move_by(self, tab, step):
        i = self._tabs.index(tab) + step
        if 0 <= i < len(self._tabs):
            self._tabs.remove(tab)
            self._tabs.insert(i, tab)
            self.strip.reorder_child(tab.button, i)
            if self.grid_mode:
                self.layout()
            self.renumber()
            self.save_soon()

    def branch(self, tab, sid):
        """New tab with a fork of this tab's Claude Code or Codex session: same context, separate future."""
        if not sid:
            return
        # the copy sees agents that were started but never reported back, and may start the job again
        if tab.background_running() and not self.confirm(
                f"“{tab.label()}” still has background work running (agents or shells).",
                "A branch may start that work again. Branching after they finish is safer.", "Branch anyway"):
            return
        codex = tab.session_agent() == "Codex"
        base = re.sub(r"^\W+", "", tab.label()) or ("codex" if codex else "claude")  # drop Claude's spinner glyph
        self.new_tab(tab.cwd(), name=f"{base} (branch)"[:60], color=tab.color,
                     cmd=f"codex fork {sid}" if codex else f"claude --resume {sid} --fork-session")

    def fav_menu(self):
        """Favourite folders: click one to open a new tab there."""
        menu = Gtk.Menu()
        home = os.path.expanduser("~")

        def item(markup, fn, parent=menu, sensitive=True):
            it = Gtk.MenuItem()
            lbl = Gtk.Label(xalign=0)
            lbl.set_markup(markup)
            it.add(lbl)
            it.connect("activate", lambda *_: fn())
            it.set_sensitive(sensitive)
            parent.append(it)
            return it

        def short(path):
            return "~" + path[len(home):] if path == home or path.startswith(home + "/") else path

        def dot(hexc):
            return f'<span foreground="{hexc}">●</span>  ' if hexc else "○  "

        def fav_row(f, color, markup):
            """Click the folder: a shell there. Click a button beside it: that AI tool there."""
            it = Gtk.MenuItem()
            row = Gtk.Box(spacing=6)
            lbl = Gtk.Label(xalign=0)
            lbl.set_markup(markup)
            row.pack_start(lbl, True, True, 0)
            chips = []
            for label, cmd in self.agents:
                chip = Gtk.Label(label=label.split()[0])
                chip.get_style_context().add_class("ct-chip")
                chip.set_tooltip_text(f"Open with {label}")
                row.pack_start(chip, False, False, 0)
                chips.append((chip, cmd))
            it.add(row)
            it.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)

            def under(ev):
                for chip, cmd in chips:
                    x, _ = chip.translate_coordinates(it, 0, 0)
                    if x - 3 <= ev.x < x + chip.get_allocated_width() + 3:
                        return chip, cmd
                return None, None

            def mark(hit):
                for chip, _ in chips:
                    (chip.get_style_context().add_class if chip is hit else chip.get_style_context().remove_class)("on")

            def release(w, ev):
                if ev.button != 1:
                    return False
                _, cmd = under(ev)
                menu.popdown()
                self.new_tab(f, cmd=cmd, color=color, inherit=False)
                return True  # the click is handled here, so "activate" (kept for Enter) doesn't open a second tab

            it.connect("motion-notify-event", lambda w, ev: mark(under(ev)[0]) or False)
            it.connect("leave-notify-event", lambda *_: mark(None) or False)
            it.connect("button-release-event", release)
            it.connect("activate", lambda *_: self.new_tab(f, color=color, inherit=False))
            menu.append(it)

        for f in self.favourites:
            name = GLib.markup_escape_text(os.path.basename(f.rstrip("/")) or f)
            where = GLib.markup_escape_text(short(f))
            color = self.fav_colors.get(f)
            if os.path.isdir(f):
                fav_row(f, color, dot(color) + f"{name}   <span alpha='55%'>{where}</span>")
            else:
                item(dot(color) + f"{name}   <span alpha='55%'>{where}</span>  <i>(missing)</i>", lambda: None,
                     sensitive=False)
        if not self.favourites:
            item("<span alpha='55%'>No favourites yet</span>", lambda: None, sensitive=False)
        menu.append(Gtk.SeparatorMenuItem())
        cwd = self.cur.cwd() if self.cur else None
        item(f"Add this tab's folder  <span alpha='55%'>{GLib.markup_escape_text(short(cwd or ''))}</span>",
             lambda: self.add_favourite(cwd), sensitive=bool(cwd) and cwd not in self.favourites)
        if self.favourites:
            colours = Gtk.Menu()
            for f in self.favourites:
                pick = Gtk.Menu()
                for cname, hexc in TAB_COLORS + [("No colour", None)]:
                    item(dot(hexc) + cname, lambda f=f, c=hexc: self.set_fav_color(f, c), pick)
                item(dot(self.fav_colors.get(f)) + GLib.markup_escape_text(short(f)), lambda: None, colours) \
                    .set_submenu(pick)
            item("Colour", lambda: None).set_submenu(colours)
            remove = Gtk.Menu()
            for f in self.favourites:
                item(GLib.markup_escape_text(short(f)), lambda f=f: self.remove_favourite(f), remove)
            item("Remove", lambda: None).set_submenu(remove)
        menu.show_all()
        menu.attach_to_widget(self.fav_btn, None)
        menu.popup_at_widget(self.fav_btn, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None)

    def snip_menu(self):
        """Snippets: click one to paste it into the current tab (no Enter, so you can check it first).
        A popover, not a menu, so it stays open while you reorder with the arrows."""
        pop = Gtk.Popover(relative_to=self.snip_btn, position=Gtk.PositionType.BOTTOM)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        for side in ("start", "end", "top", "bottom"):
            getattr(box, f"set_margin_{side}")(8)
        pop.add(box)
        self.fill_snip_popover(pop, box)
        pop.popup()

    def fill_snip_popover(self, pop, box):
        for child in box.get_children():
            child.destroy()

        def refill(fn):
            def go(*_):
                fn()
                self.fill_snip_popover(pop, box)
            return go

        def then_close(fn):
            def go(*_):
                pop.popdown()
                fn()
            return go

        def icon(name, tip, cb, sensitive=True):
            b = Gtk.Button.new_from_icon_name(name, Gtk.IconSize.MENU)
            b.set_relief(Gtk.ReliefStyle.NONE)
            b.set_tooltip_text(tip)
            b.set_sensitive(sensitive)
            b.connect("clicked", cb)
            return b

        def flat(markup, cb, sensitive=True, tip=None):
            b = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
            lbl = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=40)
            lbl.set_markup(markup)
            b.add(lbl)
            b.set_sensitive(sensitive)
            if tip:
                b.set_tooltip_text(tip)
            b.connect("clicked", cb)
            return b

        # how it works, in small grey letters above the list
        hint = Gtk.Label(xalign=0)
        hint.set_markup("<small><span alpha='55%'>Click one, or press Ctrl+Shift+1…9, to paste it into this tab\n"
                        "(no Enter, so you can check it first). The arrows set the numbers.</span></small>")
        box.pack_start(hint, False, False, 4)
        n = len(self.snippets)
        for i, s in enumerate(self.snippets):  # the first nine paste with Ctrl+Shift+1…9, in this order
            keys = f"   <span alpha='55%'>Ctrl+Shift+{i + 1}</span>" if i < 9 else ""
            row = Gtk.Box(spacing=0)
            row.pack_start(flat(GLib.markup_escape_text(s["title"]) + keys,
                                then_close(lambda s=s: self.paste_snippet(s)), bool(self.cur), s["text"]),
                           True, True, 0)
            row.pack_start(icon("go-up-symbolic", "Move up", refill(lambda s=s: self.move_snippet(s, -1)), i > 0),
                           False, False, 0)
            row.pack_start(icon("go-down-symbolic", "Move down", refill(lambda s=s: self.move_snippet(s, 1)),
                                i < n - 1), False, False, 0)
            row.pack_start(icon("document-edit-symbolic", "Edit", then_close(lambda s=s: self.edit_snippet(s))),
                           False, False, 0)
            row.pack_start(icon("window-close-symbolic", "Remove", refill(lambda s=s: self.remove_snippet(s))),
                           False, False, 0)
            box.pack_start(row, False, False, 0)
        if not n:
            empty = Gtk.Label(xalign=0)
            empty.set_markup("<span alpha='55%'>No snippets yet</span>")
            box.pack_start(empty, False, False, 4)
        box.pack_start(Gtk.Separator(), False, False, 4)
        box.pack_start(flat("Add snippet…", then_close(lambda: self.edit_snippet(None))), False, False, 0)
        if n > 1:
            box.pack_start(flat("Sort A–Z", refill(self.sort_snippets)), False, False, 0)
        box.show_all()

    def paste_snippet(self, s):
        if self.cur:
            if not self.cur.paste_has_key(s["text"]):
                self.cur.term.paste_text(s["text"])
            self.cur.term.grab_focus()

    def set_mask(self, on):
        self.mask_on = on
        for t in self._tabs:
            t.masks_soon()
        self.save_soon()

    def set_git_check(self, hooks, on):
        try:
            set_git_check(hooks, on)
        except Exception as e:
            self.tell("Couldn't change this repo's git hooks.", str(e))

    def tell(self, title, detail):
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.INFO,
                                buttons=Gtk.ButtonsType.OK, text=title)
        dlg.format_secondary_text(detail)
        dlg.run()
        dlg.destroy()

    def save_key(self, value=None):
        """Ask for a name (and the key, if not given) and save it in the keyring. The name, or None."""
        dlg = Gtk.Dialog(title="Save a key in your keyring", transient_for=self, modal=True)
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("Save", Gtk.ResponseType.ACCEPT)
        dlg.set_default_response(Gtk.ResponseType.ACCEPT)
        dlg.set_default_size(420, -1)
        box = dlg.get_content_area()
        box.set_spacing(6)
        for side in ("start", "end", "top", "bottom"):
            getattr(box, f"set_margin_{side}")(12)
        name = Gtk.Entry(placeholder_text="Name, e.g. STRIPE_KEY", activates_default=True)
        secret = Gtk.Entry(placeholder_text="The key", visibility=False, activates_default=True,
                           input_purpose=Gtk.InputPurpose.PASSWORD)
        hint = Gtk.Label(label="The name is also the env variable commands get it as.", xalign=0, wrap=True)
        for w in [name] + ([] if value else [secret]) + [hint]:
            box.pack_start(w, False, False, 0)
        dlg.show_all()
        saved = None
        while dlg.run() == Gtk.ResponseType.ACCEPT:
            n, v = name.get_text().strip(), value or secret.get_text().strip()
            if not n or not v:
                continue
            try:
                if n in sitegoose_keys.names() and not self.confirm(f"{n} is already in your keyring.",
                                                                    "Saving replaces the key it has now.", "Replace"):
                    continue
                sitegoose_keys.save(n, v)
                saved = n
                break
            except Exception as e:
                hint.set_text(f"Not saved: {e}")
        dlg.destroy()
        return saved

    def show_keys(self):
        """The keys saved in the keyring (names only): add, remove, and how to use them."""
        dlg = Gtk.Dialog(title="Keys in your keyring", transient_for=self, modal=True)
        dlg.add_button("Add key…", Gtk.ResponseType.APPLY)
        dlg.add_button("Close", Gtk.ResponseType.CLOSE)
        dlg.set_default_size(460, -1)
        box = dlg.get_content_area()
        box.set_spacing(6)
        for side in ("start", "end", "top", "bottom"):
            getattr(box, f"set_margin_{side}")(12)
        hint = Gtk.Label(xalign=0, wrap=True, selectable=True)
        hint.set_markup("Commands, and AI tools, can use these without seeing them:\n"
                        "<tt>sitegoose-key run NAME -- your-command</tt>")
        box.pack_start(hint, False, False, 0)
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.pack_start(rows, False, False, 6)

        def fill():
            for child in rows.get_children():
                child.destroy()
            try:
                names, empty = sitegoose_keys.names(), "No keys saved yet"
            except Exception as e:
                names, empty = [], f"The keyring didn't answer: {e}"
            for n in names:
                row = Gtk.Box()
                row.pack_start(Gtk.Label(label=n, xalign=0), True, True, 0)
                b = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
                b.set_relief(Gtk.ReliefStyle.NONE)
                b.set_tooltip_text("Remove from the keyring")
                b.connect("clicked", lambda _, n=n: drop(n))
                row.pack_start(b, False, False, 0)
                rows.pack_start(row, False, False, 0)
            if not names:
                rows.pack_start(Gtk.Label(label=empty, xalign=0, wrap=True), False, False, 0)
            rows.show_all()

        def drop(n):
            if self.confirm(f"Remove {n} from your keyring?", "This can't be undone.", "Remove"):
                try:
                    sitegoose_keys.remove(n)
                except Exception as e:
                    self.tell("Not removed.", str(e))
                fill()

        fill()
        dlg.show_all()
        while dlg.run() == Gtk.ResponseType.APPLY:
            self.save_key()
            fill()
        dlg.destroy()

    def edit_snippet(self, s):
        """Add (s is None) or change a snippet: a title and the text to paste."""
        dlg = Gtk.Dialog(title="Edit snippet" if s else "Add snippet", transient_for=self, modal=True)
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("Save", Gtk.ResponseType.ACCEPT)
        dlg.set_default_response(Gtk.ResponseType.ACCEPT)
        dlg.set_default_size(460, -1)
        box = dlg.get_content_area()
        box.set_spacing(6)
        for side in ("start", "end", "top", "bottom"):
            getattr(box, f"set_margin_{side}")(12)
        title = Gtk.Entry(placeholder_text="Title, e.g. Push to GitHub", activates_default=True)
        title.set_text(s["title"] if s else "")
        text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, monospace=True)
        text.get_buffer().set_text(s["text"] if s else "")
        scroll = Gtk.ScrolledWindow(min_content_height=120)
        scroll.add(text)
        box.pack_start(Gtk.Label(label="Title", xalign=0), False, False, 0)
        box.pack_start(title, False, False, 0)
        box.pack_start(Gtk.Label(label="Text to paste", xalign=0), False, False, 0)
        box.pack_start(scroll, True, True, 0)
        dlg.show_all()
        while dlg.run() == Gtk.ResponseType.ACCEPT:
            buf = text.get_buffer()
            t = title.get_text().strip()
            body = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
            if not t or not body.strip():
                continue  # both are needed
            if s:
                s["title"], s["text"] = t, body
            else:
                self.snippets.append({"title": t, "text": body})
            self.save_soon()
            break
        dlg.destroy()

    def remove_snippet(self, s):
        if s in self.snippets:
            self.snippets.remove(s)
            self.save_soon()

    def move_snippet(self, s, step):
        i = self.snippets.index(s) + step
        if 0 <= i < len(self.snippets):
            self.snippets.remove(s)
            self.snippets.insert(i, s)
            self.save_soon()

    def sort_snippets(self):
        self.snippets.sort(key=lambda s: s["title"].casefold())
        self.save_soon()

    def set_show_recap(self, on):
        self.show_recap = on
        for t in self._tabs:
            t.recap_row.set_visible(on)
        self.save_soon()

    def agent_name(self, cmd):
        return next((n for n, c in self.agents if c == cmd), "Shell")

    def mark_add_btn(self):
        what = f"New {self.agent_name(self.default_agent)} tab" if self.default_agent else "New tab"
        self.add_btn.set_tooltip_text(f"{what} (Ctrl+Shift+T) · ▾ for more")

    def new_menu(self):
        """New tab with an AI tool already running, and the choice of what + opens."""
        menu = Gtk.Menu()

        def item(label, fn, parent=menu):
            it = Gtk.MenuItem(label=label)
            it.connect("activate", lambda *_: fn())
            parent.append(it)
            return it

        item("New shell tab", lambda: self.new_tab())
        for name, cmd in self.agents:
            item(f"New {name} tab", lambda cmd=cmd: self.new_tab(cmd=cmd))
        if not self.agents:
            item("No AI tools found (Claude Code, Codex, Gemini…)", lambda: None).set_sensitive(False)
        menu.append(Gtk.SeparatorMenuItem())
        sub = Gtk.Menu()
        group = None
        for name, cmd in [("Shell", None)] + self.agents:
            radio = Gtk.RadioMenuItem.new_with_label_from_widget(group, name)
            group = radio
            radio.set_active(cmd == self.default_agent)
            radio.connect("toggled", lambda r, cmd=cmd: r.get_active() and self.set_default_agent(cmd))
            sub.append(radio)
        item("+ opens", lambda: None).set_submenu(sub)
        menu.show_all()
        menu.attach_to_widget(self.new_btn, None)
        menu.popup_at_widget(self.new_btn, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None)

    def set_default_agent(self, cmd):
        self.default_agent = cmd
        self.mark_add_btn()
        self.save_soon()

    def add_favourite(self, path):
        if path and os.path.isdir(path) and path not in self.favourites:
            self.favourites.append(path)
            if self.cur and self.cur.color:  # it keeps the colour of the tab it was added from
                self.fav_colors[path] = self.cur.color
            self.save_soon()

    def set_fav_color(self, path, hexc):
        if hexc:
            self.fav_colors[path] = hexc
        else:
            self.fav_colors.pop(path, None)
        self.save_soon()

    def remove_favourite(self, path):
        if path in self.favourites:
            self.favourites.remove(path)
            self.fav_colors.pop(path, None)
            self.save_soon()

    def close_others(self, keep):
        others = [t for t in self._tabs if t is not keep]
        if self.confirm_running(others, "Close them"):
            for t in others:
                t.close()

    def confirm_running(self, tabs, action):
        """One question for several tabs; True if nothing is running or you said yes."""
        names = [n for n in (t.running() for t in tabs) if n]
        if not names:
            return True
        counts = {}
        for n in names:
            counts[n] = counts.get(n, 0) + 1
        what = ", ".join(f"{n} ×{c}" if c > 1 else n for n, c in counts.items())
        tabs_word = "tab still has a program" if len(names) == 1 else "tabs still have programs"
        return self.confirm(f"{len(names)} {tabs_word} running ({what}).",
                            "Closing will stop them.", action)

    def confirm(self, title, detail, action):
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                                buttons=Gtk.ButtonsType.NONE, text=title)
        dlg.format_secondary_text(detail)
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        ok = dlg.add_button(action, Gtk.ResponseType.ACCEPT)
        ok.get_style_context().add_class("destructive-action")
        dlg.set_default_response(Gtk.ResponseType.ACCEPT)  # Enter closes; Esc cancels
        ok.grab_focus()
        answer = dlg.run()
        dlg.destroy()
        return answer == Gtk.ResponseType.ACCEPT

    def on_delete(self, *_):
        """Window X / Alt+F4: ask if anything is running. (Logout and Ctrl+C don't ask.)"""
        return not self.confirm_running(self._tabs, "Close window")

    def pane_at(self, x_root, y_root):
        """The grid square under the pointer."""
        for t in self._tabs:
            win = t.get_window()
            if not (win and t.get_mapped()):
                continue
            _, ox, oy = win.get_origin()
            a = t.get_allocation()
            if ox + a.x <= x_root < ox + a.x + a.width and oy + a.y <= y_root < oy + a.y + a.height:
                return t
        return None

    def swap(self, a, b):
        i, j = self._tabs.index(a), self._tabs.index(b)
        self._tabs[i], self._tabs[j] = b, a
        self.strip.reorder_child(b.button, i)
        self.strip.reorder_child(a.button, j)
        if self.grid_mode:
            self.layout()
        self.renumber()
        self.save_soon()

    def drag_tab_to(self, tab, x_root):
        """Live reorder: put the dragged tab in the slot under the pointer."""
        try:
            _, ox, _ = self.strip.get_window().get_origin()
            a = self.strip.get_allocation()
            slot = int((x_root - ox - a.x) // max(1, a.width / len(self._tabs)))
        except Exception:
            return
        slot = min(max(slot, 0), len(self._tabs) - 1)
        if self._tabs.index(tab) == slot:
            return
        self._tabs.remove(tab)
        self._tabs.insert(slot, tab)
        self.strip.reorder_child(tab.button, slot)
        if self.grid_mode:
            self.layout()
        self.renumber()

    def remove_tab(self, tab):
        if self.closing or tab not in self._tabs:
            return
        i = self._tabs.index(tab)
        self._tabs.remove(tab)
        self.strip.remove(tab.button)
        if tab.get_parent():
            tab.get_parent().remove(tab)
        # free the terminal and close its pty, after any signal handler that got us here returns
        GLib.idle_add(lambda: (tab.button.destroy(), tab.destroy()) and False)
        if not self._tabs:
            self.destroy()
            return
        if tab is self.cur:
            self.cur = self._tabs[min(i, len(self._tabs) - 1)]
        self.layout()
        self.select(self.cur)
        self.save_soon()

    def on_rdrag(self, g, dx, dy):
        if abs(dx) < 8 and abs(dy) < 8:
            return
        ev = g.get_last_event(g.get_current_sequence())
        g.set_state(Gtk.EventSequenceState.CLAIMED)
        for t in self._tabs:
            t.rpress = t.term_rpress = False
        if ev:
            ok, xr, yr = ev.get_root_coords()
            self.begin_move_drag(3, int(xr), int(yr), ev.get_time())

    # ---- status ----

    def poll(self):
        if self.closing:
            return False
        for t in self._tabs:
            t.poll()
        return True

    def notify(self, tab, status):
        visible = tab is self.cur or self.grid_mode
        if self.is_active() and visible:
            return  # you're already looking at it
        if status in tab.pinged:
            return  # told you once already; again only after you've looked at the tab
        tab.pinged.add(status)
        text, sound = NOTIFY[status]
        if status == "failed":
            text = f"stopped: {ERROR_WORDS.get(tab.error_kind, 'an API error')}. Type to carry on"
        n = self._tabs.index(tab) + 1
        wait = tab.wait_info()
        # Approve only for a permission prompt; a question from Claude needs you to read it
        approve = status == "waiting" and wait[0] == "permission_prompt" and tab.session_agent() == "Claude"
        if self.notify_on:
            # clicking the pop-up brings this tab up and flashes it
            try:
                # debug output on, for the click's activation token (on_notify_reply)
                launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_PIPE
                                                      | Gio.SubprocessFlags.STDERR_PIPE)
                launcher.setenv("G_MESSAGES_DEBUG", "all", True)
                p = launcher.spawnv(["notify-send", "-a", "SiteGoose Terminal", "-i", "utilities-terminal",
                                     "-A", "default=Show tab"] + (["-A", "approve=Approve"] if approve else [])
                                    + [f"Tab {n}: {tab.label()}", f"Claude {text}"])
                p.communicate_utf8_async(None, None, lambda p, res: self.on_notify_reply(tab, p, res, wait))
            except GLib.Error:
                pass
        if self.sound_on:
            spawn_quiet(["canberra-gtk-play", "-i", sound])
        self.set_urgency_hint(True)  # the dock still highlights the window

    def on_focus_in(self):
        """Back at the window: every tab on screen counts as seen (in the grid, all its squares)."""
        self.set_urgency_hint(False)
        self.sync_settings()
        for t in (self.grid_tabs() if self.grid_mode else [self.cur]):
            if t:
                t.pinged.clear()

    def on_notify_reply(self, tab, p, res, wait):
        try:
            _, out, err = p.communicate_utf8_finish(res)
        except GLib.Error:
            return
        # its debug lines (switched on in notify) share stdout with the action name
        actions = (out or "").splitlines()
        if self.closing or tab not in self._tabs:
            return
        if "approve" in actions:
            tab.approve(wait)  # stays where you are
            return
        if "default" not in actions:
            return
        # On Wayland a window may only come to the front with the token from your click; notify-send
        # only reports it in its debug output. Without one (X11, older desktops) present() still works.
        token = re.search(r"Activation Token: (\S+)", (out or "") + (err or ""))
        if token:
            self.set_startup_id(token.group(1))
        self.present()
        self.select(tab)
        self.flash(tab)

    def flash(self, tab):
        """Light up a tab's square and button for a few seconds so you can see which one it was."""
        widgets = [tab, tab.button]
        for w in widgets:
            w.get_style_context().add_class("ct-flash")
        tab.flash_id = getattr(tab, "flash_id", 0) + 1
        fid = tab.flash_id

        def off():
            if getattr(tab, "flash_id", 0) == fid:
                for w in widgets:
                    w.get_style_context().remove_class("ct-flash")
            return False
        GLib.timeout_add(3000, off)

    # ---- keys ----

    def zoom(self, scale):
        self.scale = round(min(3.0, max(0.5, scale)), 2)
        for t in self._tabs:
            t.term.set_font_scale(self.scale)
        self.save_soon()

    def cycle(self, step):
        i = self._tabs.index(self.cur)
        self.select(self._tabs[(i + step) % len(self._tabs)])

    def on_key(self, w, ev):
        mods = ev.state & Gtk.accelerator_get_default_mod_mask()
        ctrl = Gdk.ModifierType.CONTROL_MASK
        cs = ctrl | Gdk.ModifierType.SHIFT_MASK
        k = Gdk.keyval_to_lower(ev.keyval)
        cur = self.current()
        if mods in (ctrl, cs):  # zoom, with or without Shift (Ctrl++ needs Shift on most layouts)
            if k in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                self.zoom(self.scale + 0.1); return True
            if k in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                self.zoom(self.scale - 0.1); return True
            if k in (Gdk.KEY_0, Gdk.KEY_KP_0):
                self.zoom(1.0); return True
        if mods == cs:
            # Ctrl+Shift+1…9 pastes that snippet; Shift turns the key into ! @ #…, so read the key itself
            _, plain, *_ = Gdk.Keymap.get_for_display(self.get_display()).translate_keyboard_state(
                ev.hardware_keycode, Gdk.ModifierType(0), ev.group)
            if Gdk.KEY_1 <= plain <= Gdk.KEY_9:
                i = plain - Gdk.KEY_1
                if i < len(self.snippets):
                    self.paste_snippet(self.snippets[i])
                return True
            if k == Gdk.KEY_t:
                self.new_tab(cmd=self.default_agent); return True
            if k == Gdk.KEY_a:  # new tab with your AI tool (the + choice, else the first installed)
                cmd = self.default_agent or (self.agents[0][1] if self.agents else None)
                self.new_tab(cmd=cmd); return True
            if k == Gdk.KEY_w and cur:
                cur.request_close(); return True
            if k == Gdk.KEY_g:
                self.toggle_grid(); return True
            if k == Gdk.KEY_c and cur:
                cur.term.copy_clipboard_format(Vte.Format.TEXT); return True
            if k == Gdk.KEY_v and cur:
                paste_clipboard(cur); return True
            if k == Gdk.KEY_f and cur:
                cur.open_find(); return True
            if k == Gdk.KEY_q:
                self.close(); return True  # goes through delete-event, so it asks if anything is running
            if k == Gdk.KEY_Page_Up and cur:
                self.move_by(cur, -1); return True
            if k == Gdk.KEY_Page_Down and cur:
                self.move_by(cur, 1); return True
        if mods == Gdk.ModifierType.SHIFT_MASK and k == Gdk.KEY_Insert and cur and cur.term.is_focus():
            text = Gtk.Clipboard.get(Gdk.SELECTION_PRIMARY).wait_for_text()  # what VTE pastes on Shift+Insert
            if text and cur.paste_has_key(text):
                return True
        if mods == 0 and k == Gdk.KEY_F11:
            if self.get_window().get_state() & Gdk.WindowState.FULLSCREEN:
                self.unfullscreen()
            else:
                self.fullscreen()
            return True
        # Ctrl+C copies when text is selected (and clears it, so the next one interrupts); else it goes to the program
        if mods == ctrl and k == Gdk.KEY_c and cur and cur.term.is_focus() and cur.term.get_has_selection():
            cur.term.copy_clipboard_format(Vte.Format.TEXT)
            cur.term.unselect_all(); return True
        if mods == ctrl and k == Gdk.KEY_v and cur and cur.term.is_focus():
            paste_clipboard(cur); return True
        if mods == ctrl and k == Gdk.KEY_w and cur:
            cur.request_close(); return True
        if mods == ctrl and k == Gdk.KEY_Tab:
            self.cycle(1); return True  # also keeps GTK's Ctrl+Tab focus move off the terminal
        if mods == cs and k in (Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Tab):  # Shift+Tab arrives as ISO_Left_Tab
            self.cycle(-1); return True
        if mods == ctrl:
            if k == Gdk.KEY_Page_Down:
                self.cycle(1); return True
            if k == Gdk.KEY_Page_Up:
                self.cycle(-1); return True
        if mods == Gdk.ModifierType.MOD1_MASK and Gdk.KEY_1 <= k <= Gdk.KEY_9:
            i = k - Gdk.KEY_1
            if i < len(self._tabs):
                self.select(self._tabs[i])
                return True
        return False

    def on_destroy(self, *_):
        # widgets are torn down after this; tab callbacks must not touch the layout
        if self.save_id:
            GLib.source_remove(self.save_id)
        self.save()  # before the shells go, so their folders are still readable
        self.closing = True
        for t in self._tabs:
            t.kill()
        Gtk.main_quit()


def main():
    try:  # the name System Monitor shows instead of "python3" (15 characters at most)
        import ctypes
        ctypes.CDLL(None).prctl(15, b"SiteGoose Term", 0, 0, 0)  # 15 = PR_SET_NAME
    except Exception:
        pass
    # matches sitegoose-terminal.desktop, so the dock shows the goose icon for this window
    GLib.set_prgname("sitegoose-terminal")
    GLib.set_application_name("SiteGoose Terminal")
    status_dir()
    app = App()
    # Ctrl+C, logout and shutdown close the window properly, so the session is saved
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda *_: app.destroy() or False)
    Gtk.main()


if __name__ == "__main__":
    main()
