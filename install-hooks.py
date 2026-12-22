#!/usr/bin/env python3
"""Add (or with --remove, take out) the SiteGoose Terminal hooks for Claude Code and Codex.

Keeps all your other settings, backs files up first, and is safe to rerun.
The hook does nothing outside SiteGoose Terminal, so your other terminals are unaffected.
"""
import json, os, shlex, shutil, sys

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sitegoose-hook.sh")
GUARD = os.path.join(os.path.dirname(HOOK), "secret-guard.py")
CLAUDE = os.path.expanduser("~/.claude/settings.json")
CODEX = os.path.expanduser("~/.codex/config.toml")
WANT = [("UserPromptSubmit", None, "working"), ("PostToolUse", None, "working"),
        ("Notification", "permission_prompt|elicitation_dialog", "waiting"),
        ("Stop", None, "done"), ("StopFailure", None, "failed"), ("SessionEnd", None, "clear")]
# Secret Guard: hides secret env variables and blocks reading secret files
WANT_GUARD = [("SessionStart", None), ("PreToolUse", "Bash|Monitor|Read|Grep")]
remove = "--remove" in sys.argv


def ours(h):
    return any(x in h.get("command", "") for x in ("sitegoose-hook.sh", "/secret-guard.py"))


def claude():
    if not os.path.isdir(os.path.dirname(CLAUDE)):
        print("claude: ~/.claude not found, skipped")
        return
    d = json.load(open(CLAUDE)) if os.path.exists(CLAUDE) else {}
    if os.path.exists(CLAUDE):
        shutil.copy(CLAUDE, CLAUDE + ".bak-sitegoose")
    hooks = d.setdefault("hooks", {})
    # always take ours out first, so a moved folder gets its hooks re-pointed instead of skipped
    for ev in list(hooks):
        groups = [dict(g, hooks=[h for h in g.get("hooks", []) if not ours(h)]) for g in hooks[ev]]
        hooks[ev] = [g for g in groups if g["hooks"]]
        if not hooks[ev]:
            del hooks[ev]
    if not remove:
        for ev, matcher, arg in WANT:
            groups = hooks.setdefault(ev, [])
            g = {"hooks": [{"type": "command", "command": f"{shlex.quote(HOOK)} {arg}", "timeout": 3}]}
            if matcher:
                g["matcher"] = matcher
            groups.append(g)
        for ev, matcher in WANT_GUARD:
            g = {"hooks": [{"type": "command", "command": shlex.quote(GUARD), "timeout": 5}]}
            if matcher:
                g["matcher"] = matcher
            hooks.setdefault(ev, []).append(g)
    tmp = CLAUDE + ".tmp"
    json.dump(d, open(tmp, "w"), indent=2)
    os.replace(tmp, CLAUDE)
    print("claude:", "hooks removed" if remove else "hooks installed", "(backup: settings.json.bak-sitegoose)")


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


claude()
codex()
