#!/usr/bin/env python3
"""Add (or with --remove, take out) the SiteGoose Terminal hooks for Claude Code, Codex, Gemini CLI and opencode.

Keeps all your other settings, backs files up first, and is safe to rerun.
The hook does nothing outside SiteGoose Terminal, so your other terminals are unaffected.
Also adds the sitegoose-key command. The app's Update button runs only this file, not install.sh.
--opencode adds the opencode plugin even if opencode has to download its plugin package first.
"""
import json, os, shlex, shutil, sys

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sitegoose-hook.sh")
GUARD = os.path.join(os.path.dirname(HOOK), "secret-guard.py")
CLAUDE = os.path.expanduser("~/.claude/settings.json")
CODEX = os.path.expanduser("~/.codex/config.toml")
CODEX_HOOKS = os.path.expanduser("~/.codex/hooks.json")
GEMINI = os.path.expanduser("~/.gemini/settings.json")
OPENCODE = os.path.expanduser("~/.config/opencode")
KEY_COMMAND = os.path.expanduser("~/.local/bin/sitegoose-key")
WANT = [("UserPromptSubmit", None, "working"), ("PostToolUse", None, "working"),
        ("Notification", "permission_prompt|elicitation_dialog", "waiting"),
        ("Stop", None, "done"), ("StopFailure", None, "failed"), ("SessionEnd", None, "clear")]
# Secret Guard: hides secret env variables, blocks reading secret files and takes keys out of what tools print.
# Timeouts: Claude and Codex count in seconds, Gemini in milliseconds
WANT_GUARD = [("SessionStart", None, 5), ("PreToolUse", "Bash|Monitor|Read|Grep|Write|Edit|MultiEdit|NotebookEdit|mcp__.*", 15),
              ("PostToolUse", "Bash|Monitor|Read|Grep|WebFetch|mcp__.*", 10), ("UserPromptSubmit", None, 5)]
CODEX_GUARD = [("SessionStart", None, 5), ("PreToolUse", "Bash|apply_patch|mcp__.*", 15),
               ("PostToolUse", "Bash|mcp__.*", 10), ("UserPromptSubmit", None, 5)]
GEMINI_GUARD = [("SessionStart", None, 5000),
                ("BeforeTool", "run_shell_command|read_file|read_many_files|grep_search|search_file_content|write_file|replace|mcp_.*", 15000),
                ("AfterTool", "run_shell_command|read_file|read_many_files|grep_search|search_file_content|web_fetch|mcp_.*", 10000),
                ("BeforeAgent", None, 5000)]
remove = "--remove" in sys.argv


def ours(h):
    return any(x in h.get("command", "") for x in ("sitegoose-hook.sh", "/secret-guard.py"))


def hook(command, matcher, timeout):
    g = {"hooks": [{"type": "command", "command": command, "timeout": timeout}]}
    if matcher:
        g["matcher"] = matcher
    return g


def edit_hooks(name, path, want):
    """Put our hooks (event, group) in a tool's JSON settings, after your own; any old ones of ours come out first,
    so a moved folder gets its hooks re-pointed instead of skipped."""
    if not os.path.isdir(os.path.dirname(path)):
        return print(f"{name}: {os.path.dirname(path)} not found, skipped")
    path = os.path.realpath(path)  # a linked settings file stays a link
    d = {}
    if os.path.exists(path):
        try:
            with open(path) as f:
                d = json.loads(f.read().strip() or "{}")
            assert isinstance(d, dict) and isinstance(d.get("hooks", {}), dict)
        except (ValueError, AssertionError):
            return print(f"{name}: can't read {path} as plain JSON - left it alone, so no hooks there")
    before = json.dumps(d)
    hooks = d.setdefault("hooks", {})
    for ev in list(hooks):
        if not isinstance(hooks[ev], list):
            continue  # a setting, not an event
        groups = [dict(g, hooks=[h for h in g.get("hooks", []) if not ours(h)]) for g in hooks[ev]]
        hooks[ev] = [g for g in groups if g["hooks"]]
        if not hooks[ev]:
            del hooks[ev]
    if not remove:
        for ev, group in want:
            hooks.setdefault(ev, []).append(group)
    if not hooks:
        del d["hooks"]
    if json.dumps(d) == before:
        return print(f"{name}: " + ("no hooks of ours" if remove else "hooks already set"))
    if os.path.exists(path):
        shutil.copy(path, path + ".bak-sitegoose")
    with open(path + ".tmp", "w") as f:
        json.dump(d, f, indent=2, ensure_ascii=False)
    if os.path.exists(path):
        shutil.copymode(path, path + ".tmp")
    os.replace(path + ".tmp", path)
    print(f"{name}:", "hooks removed" if remove else "hooks installed", f"(backup: {os.path.basename(path)}.bak-sitegoose)")


def claude():
    edit_hooks("claude", CLAUDE, [(ev, hook(f"{shlex.quote(HOOK)} {arg}", m, 3)) for ev, m, arg in WANT]
               + [(ev, hook(shlex.quote(GUARD), m, t)) for ev, m, t in WANT_GUARD])


def codex_guard():
    edit_hooks("codex secret guard", CODEX_HOOKS, [(ev, hook(shlex.quote(GUARD) + " codex", m, t)) for ev, m, t in CODEX_GUARD])
    if not remove and os.path.isdir(os.path.dirname(CODEX_HOOKS)):
        print("codex: IMPORTANT: Codex skips new hooks until you trust them. Start codex, type /hooks and trust the secret-guard ones")


def gemini():
    edit_hooks("gemini", GEMINI, [(ev, hook(shlex.quote(GUARD) + " gemini", m, t)) for ev, m, t in GEMINI_GUARD])


def opencode():
    plugin = os.path.join(OPENCODE, "plugins", "sitegoose-secret-guard.js")
    if remove:
        if os.path.exists(plugin):
            os.unlink(plugin)
            print("opencode: plugin removed")
        return
    if not os.path.isdir(OPENCODE):
        return print("opencode: ~/.config/opencode not found, skipped")
    # with its first plugin, opencode downloads a package at startup, which can take long or hang: only on request
    if not (os.path.exists(plugin) or "--opencode" in sys.argv
            or os.path.isdir(os.path.join(OPENCODE, "node_modules", "@opencode-ai", "plugin"))):
        return print(f"opencode: to add Secret Guard, run: python3 {shlex.quote(os.path.abspath(__file__))} --opencode "
                     "(opencode then downloads its plugin package once)")
    os.makedirs(os.path.dirname(plugin), exist_ok=True)
    source = os.path.join(os.path.dirname(HOOK), "opencode-guard.js")
    with open(plugin, "w") as f:
        f.write(f"export {{ SiteGooseSecretGuard }} from {json.dumps(source)}\n")
    print("opencode: plugin installed")


def codex():
    # Codex runs the hook when a turn finishes; it adds a JSON argument, which the hook ignores
    if not os.path.isdir(os.path.dirname(CODEX)):
        print("codex: ~/.codex not found, skipped")
        return
    text = open(CODEX).read() if os.path.exists(CODEX) else ""
    lines = text.splitlines(keepends=True)
    mine = [l for l in lines if l.startswith("notify") and "sitegoose-hook.sh" in l]
    if remove:
        if mine:
            shutil.copy(CODEX, CODEX + ".bak-sitegoose")
            open(CODEX, "w").write("".join(l for l in lines if l not in mine))
            print("codex: notify removed")
        return
    want = f'notify = ["{HOOK}", "turn-done"]\n'
    if mine == [want]:
        print("codex: already set")
    elif mine:
        # folder was moved: point the existing line at the new place
        shutil.copy(CODEX, CODEX + ".bak-sitegoose")
        open(CODEX, "w").write("".join(want if l in mine else l for l in lines))
        print("codex: notify updated to", HOOK)
    elif any(l.startswith("notify") for l in lines):
        print("codex: you already have a notify = line in", CODEX, "- left it alone")
    else:
        if text:
            shutil.copy(CODEX, CODEX + ".bak-sitegoose")
        # a top-level key must come before any [table]
        open(CODEX, "w").write(want + text)
        print("codex: notify added (backup: config.toml.bak-sitegoose)")


def key_command():
    """sitegoose-key: use keys from your keyring in commands without showing them."""
    target = os.path.join(os.path.dirname(HOOK), "sitegoose_keys.py")
    link = os.path.islink(KEY_COMMAND) and os.path.basename(os.readlink(KEY_COMMAND)) == "sitegoose_keys.py"  # ours
    if remove:
        if link:
            os.unlink(KEY_COMMAND)
            print("keys: sitegoose-key command removed")
        return
    if os.path.lexists(KEY_COMMAND) and not link:
        return print(f"keys: {KEY_COMMAND} is something else - left it alone")
    os.makedirs(os.path.dirname(KEY_COMMAND), exist_ok=True)
    if link:
        os.unlink(KEY_COMMAND)
    os.symlink(target, KEY_COMMAND)
    print("keys: sitegoose-key command ready (~/.local/bin)")


key_command()
claude()
codex()
codex_guard()
gemini()
opencode()
