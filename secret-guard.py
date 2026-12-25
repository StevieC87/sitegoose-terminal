#!/usr/bin/env python3
"""Secret Guard: a hook for Claude Code, Codex, Gemini CLI and opencode that keeps keys and passwords
out of the AI's view. The first argument says which tool runs it (none: Claude Code).

Session start: secret-looking env variables are unset for the commands the AI runs.
Before a tool: reading .env files, private keys and login files is blocked, and so is committing a key.
After a tool:  keys in its output are replaced by a tag before the AI sees them.
Your message:  one with a key in it is stopped (opencode: sent without the key); send it again to send it anyway.
Only acts inside SiteGoose Terminal, and only while Secret Guard is on (tab menu).
It stops accidental leaks. It is not a sandbox: a script the AI runs can still read these files.
"""
import fnmatch, glob, json, os, re, shlex, subprocess, sys, time

from secret_scan import (SAMPLE, TAG, find, known_values, mark, marked, redact, scan_push, scan_staged, secret_vars)

CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                      "sitegoose-terminal", "guard.json")
MARK = "# sitegoose secret guard"

# ---- secret files ----
HOME = os.path.expanduser("~")
SECRET_FILES = ("*.env", ".env.*", "*.env.local", "*.env.production", ".envrc", "*.pem", "*.key", "*.p12", "*.pfx",
                "*.jks", "*.keystore", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".netrc", ".pgpass", ".pypirc",
                ".git-credentials", ".bash_history", ".zsh_history", ".psql_history", ".mysql_history", ".credentials.json", "credentials.json", "service-account*.json")
SECRET_PATHS = [os.path.join(HOME, p) for p in (
    ".ssh", ".aws", ".gnupg", ".npmrc", ".kube/config", ".docker/config.json", ".config/gh/hosts.yml",
    ".config/stripe/config.toml", ".codex/auth.json")]
SSH_PUBLIC = ("config", "known_hosts", "known_hosts.old", "authorized_keys")


def secret_path(path, cwd):
    """The file this names if it's one to hide, else None."""
    path = os.path.expanduser(re.sub(r"^\$(HOME\b|\{HOME\})", "~", path))
    full = os.path.normpath(os.path.join(cwd, path))
    for p in {full, os.path.realpath(full)}:  # a link to a secret file is one too
        base = os.path.basename(p)
        if base.endswith(".pub") or SAMPLE.search(base):
            continue
        if re.fullmatch(r"/proc/[^/]+/environ", p):
            return full
        if any(fnmatch.fnmatchcase(base, pat) for pat in SECRET_FILES) and not os.path.isdir(p):
            if base.endswith(".key") and not os.path.exists(p):
                continue  # more likely code, e.g. jq .data.key
            return full
        for s in SECRET_PATHS:
            if p == s and os.path.isdir(p):
                continue  # listing the folder shows names only
            if (p == s or p.startswith(s + "/")) and not (s.endswith("/.ssh") and base in SSH_PUBLIC):
                return full
    return None


def braces(word):
    """a{b,c} -> ab, ac (at most a few hundred)"""
    done, todo = [], [word]
    while todo and len(done) < 200:
        w = todo.pop()
        m = re.search(r"\{([^{}]*,[^{}]*)\}", w)
        if m:
            todo += [w[:m.start()] + part + w[m.end():] for part in m.group(1).split(",")[:20]]
        else:
            done.append(w)
    return done


def secret_in(token, cwd):
    """A secret file in one word of a command: a path, a glob, @file, --opt=file or rev:file."""
    for t in {x for w in braces(token) for x in (w, w.lstrip("@"), w.split("=", 1)[-1], w.split(":", 1)[-1])}:
        if not t or re.search(r"\s", t):
            continue
        hit = secret_path(t, cwd)
        if hit:
            return hit
        if re.search(r"[*?\[]", t):
            for f in glob.glob(os.path.join(cwd, os.path.expanduser(t)))[:500]:
                hit = secret_path(f, cwd)
                if hit:
                    return hit
    return None


# ---- commands ----
# programs that take a secret file without printing it
HARMLESS = {"ls", "test", "[", "[[", "stat", "rm", "chmod", "chown", "touch", "mkdir", "echo", "printf", "cd", "find",
            "du", "ssh", "scp", "sftp", "rsync", "ssh-add", "ssh-keygen", "source", ".", "docker", "docker-compose",
            "podman", "npm", "npx", "pnpm", "yarn", "bun", "gh", "wc", "file", "export", "realpath", "dirname", "basename"}
GIT_SHOWS = {"show", "diff", "cat-file", "blame", "log", "grep", "stash", "archive"}
INTERPRETERS = re.compile(r"^(python[\d.]*|node|deno|perl|ruby|php)$")
SHELLS = {"bash", "sh", "zsh", "dash", "eval"}
WRAPPERS = {"sudo", "env", "command", "time", "nohup", "nice", "xargs", "exec", "builtin", "timeout", "then", "do",
            "else", "if", "while", "until", "!", "{", "(", "$("}
# commands whose output is a secret, or a program's whole environment
PRINTS_SECRET = re.compile(
    r"^(gh auth (token|status\b.*(\s-t\b|--show-token))|aws configure (get \S*(secret|token|key)|export-credentials)"
    r"|aws secretsmanager get-secret-value|gcloud auth (\S+ )?print-\S*token|secret-tool lookup|pass show|op read"
    r"|kubectl get secrets?\b.*(-o|--output)|heroku config\b|vault (read|kv get)"
    r"|(docker compose|docker-compose|podman compose)\b.*\sconfig(?!.*--(services|images|volumes|quiet|no-interpolate))\b"
    r"|(docker|podman)\b.*\s(exec|run)\s.*\s(env|printenv)$|(docker|podman) (container )?inspect\b(?!.*(-f|--format))"
    r"|ps\s+(-\S+\s+)*[axuw]*e[axuw]*$)", re.I)
DUMPS_ENV = {"env", "printenv", "set", "declare", "typeset"}
CODE_DUMPS_ENV = re.compile(r"(log|dir|print|stringify|dumps|puts|p|dict)\s*\(?\s*(process\.env|os\.environ|ENV)\s*[),;]?")
IN_CODE = re.compile(r"""["'`]([^"'`\s]+)["'`]""")  # quoted words in a one-line script


HEREDOC = re.compile(r"(?<!<)<<(?!<)-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n(.*?)^[ \t]*\2[ \t]*(?=$|\))", re.S | re.M)


def substitutions(cmd, quotes=True):
    """The command with each $(…) and `…` taken out, and the commands that were in them."""
    out, inner, i, single, double = [], [], 0, False, False
    while i < len(cmd):
        c = cmd[i]
        if c == "\\" and not single:
            out.append(cmd[i:i + 2])
            i += 2
            continue
        if quotes and c == "'" and not double:
            single = not single
        elif quotes and c == '"' and not single:
            double = not double
        elif not single and c == "`" and "`" in cmd[i + 1:]:
            end = cmd.index("`", i + 1)
            inner.append(cmd[i + 1:end])
            i = end + 1
            out.append("_")
            continue
        elif not single and cmd.startswith("$(", i):
            depth, end = 1, i + 2
            while end < len(cmd) and depth:
                depth += {"(": 1, ")": -1}.get(cmd[end], 0)
                end += 1
            inner.append(cmd[i + 2:end - 1 if not depth else end])
            i = end
            out.append("_")
            continue
        out.append(c)
        i += 1
    return "".join(out), inner


def segments(cmd):
    """The simple commands in a command line, as word lists."""
    cmd = cmd.replace("\\\n", " ").replace("\n", " ; ")
    lex = shlex.shlex(cmd, posix=True, punctuation_chars="();<>|&")
    lex.whitespace_split, lex.commenters = True, ""
    out = [[]]
    for w in lex:
        if re.fullmatch(r"[();|&]+|[<>]\(", w):
            out.append([])
        else:
            out[-1].append(w)
    return [s for s in out if s]


def options(args, name):
    """Values of --name=x and --name x."""
    return [a.split("=", 1)[1] for a in args if a.startswith(name + "=")] + \
           [b for a, b in zip(args, args[1:]) if a == name]


def recursive_grep(prog, args, cwd):
    """grep -r over a folder prints matches from its .env files too."""
    if prog == "git" and "grep" in args:  # looks in tracked files only
        dirs = args[args.index("--") + 1:] if "--" in args else []
        out = subprocess.run(["git", "ls-files", "-z", "--", *dirs], text=True, timeout=2, cwd=cwd, capture_output=True)
        return next((h for h in (secret_path(f, cwd) for f in out.stdout.split("\0") if f) if h), None)
    if prog == "rg" and any(re.match(r"--hidden|--no-ignore|-\w*(\.|uu)", a) for a in args):
        hits = list(folder_secrets(["."], cwd))[:500]
        shown = hits if any(re.match(r"--no-ignore|-\w*uu", a) for a in args) else not_ignored(hits, cwd)
        return None if any(".env" in g for g in options(args, "--glob") + options(args, "-g")) else next(iter(shown), None)
    if prog not in ("grep", "egrep", "fgrep") or not any(re.match(r"-[a-zA-Z]*[rR]|--recursive", a) for a in args):
        return None
    if any(re.match(r"-[a-zA-Z]*[lLcq]|--files-with|--count|--quiet", a) for a in args):
        return None  # names or counts only
    skip, only, skip_dirs = (options(args, "--" + o) for o in ("exclude", "include", "exclude-dir"))
    words = [a for n, a in enumerate(args) if not a.startswith("-")
             and not (n and args[n - 1] in ("--exclude", "--include", "--exclude-dir"))]
    for hit in folder_secrets(words[1:] or ["."], cwd, skip_dirs):
        base = os.path.basename(hit)
        if not any(fnmatch.fnmatch(base, x) for x in skip) and (not only or any(fnmatch.fnmatch(base, x) for x in only)):
            return hit
    return None


def folder_secrets(dirs, cwd, skip_dirs=()):
    """Secret files in these folders and their subfolders (stops after 2 s in a huge tree)."""
    end = time.monotonic() + 2
    skip_dirs = [".git", "node_modules", *skip_dirs]
    for d in dirs:
        for root, subs, files in os.walk(os.path.join(cwd, os.path.expanduser(d))):
            if time.monotonic() > end:
                return
            subs[:] = [x for x in subs if not any(fnmatch.fnmatch(x, p) for p in skip_dirs)]
            for f in files:
                hit = secret_path(os.path.join(root, f), cwd)
                if hit and not os.path.islink(hit):  # searches don't follow links
                    yield hit


def find_secret(args, cwd):
    """A secret file that find would hand to another command."""
    named = False
    for n, a in enumerate(args[:-1]):
        if a in ("-name", "-iname", "-path", "-wholename"):
            named = True
            if n and args[n - 1] in ("!", "-not"):
                continue
            hit = secret_path(args[n + 1].replace("*", ""), cwd) or secret_in(args[n + 1], cwd)
            if hit:
                return hit
        named = named or a in ("-regex", "-iregex")
    if named:
        return None
    dirs = []
    for a in args:
        if a.startswith(("-", "!", "(")):
            break
        dirs.append(a)
    return next(folder_secrets(dirs or ["."], cwd), None)


def names_secret(cmd, cwd):
    """A secret file whose name this command prints (find, ls, echo), for another command to open."""
    try:
        segs = segments(cmd)
    except ValueError:
        return None
    for words in segs:
        if words[0] == "find":
            hit = find_secret(words[1:], cwd)
        elif words[0] in ("ls", "echo", "printf"):
            hit = next((h for h in (secret_in(w, cwd) for w in words[1:]) if h), None)
        else:
            continue
        if hit:
            return hit
    return None


def not_ignored(hits, cwd):
    """Without the files git ignores."""
    if not hits:
        return []
    ignored = subprocess.run(["git", "check-ignore", "--stdin"], input="\n".join(hits), text=True, timeout=2,
                             cwd=cwd, capture_output=True).stdout.splitlines()
    return [h for h in hits if h not in ignored]


def check_command(cmd, cwd, depth=0):
    """The secret file a command would show, or None."""
    if depth > 5:  # nobody nests this deep by accident: any mention of a secret file counts
        return next((h for h in (secret_in(w, cwd) for w in re.split(r"[\s;|&()<>'\"`$]+", cmd)) if h), None)
    # text fed in with << is data, unless a shell or interpreter runs it
    for m in HEREDOC.finditer(cmd):
        line, body = cmd[cmd.rfind("\n", 0, m.start()) + 1:m.start()], m.group(4)
        runs = [os.path.basename(w) for w in re.split(r"[\s;|&()]+", line)]
        inner = [] if m.group(1) else substitutions(body, quotes=False)[1]
        if SHELLS & set(runs):
            inner.append(body)
        hits = [check_command(c, cwd, depth + 1) for c in inner]
        if any(INTERPRETERS.match(w) for w in runs):
            hits += [secret_in(w, cwd) for w in IN_CODE.findall(body)]
        for hit in hits:
            if hit:
                return hit
    cmd = HEREDOC.sub(r"\3\n", cmd)
    cmd, inner = substitutions(cmd)
    named = None  # a secret file whose name $(…) puts into the command, as in cat $(find . -name .env)
    for c in inner:
        hit = check_command(c, cwd, depth + 1)
        if hit:
            return hit
        named = named or names_secret(c, cwd)
    try:
        segs = segments(cmd)
    except ValueError:  # quotes that don't pair up for shlex: fall back to plain words
        segs = [s.split() for s in re.split(r"[;|&\n]+", cmd) if s.strip()]
    piped = None  # a secret file that an earlier find, ls or echo passes on to xargs or a loop
    loaded = None  # a .env file sourced into this shell
    values = {}  # F=.env; cat $F
    for words in segs:
        for w in words:
            m = re.fullmatch(r"([A-Za-z_]\w*)=(.+)", w)
            if m and secret_in(m.group(2), cwd):
                values[m.group(1)] = m.group(2)
        if words[0] == "for" and "in" in words:
            for w in words[3:]:
                if secret_in(w, cwd):
                    values[words[1]] = w
        if values:
            words = [re.sub(r"\$\{?(\w+)\}?", lambda m: values.get(m.group(1), m.group(0)), w) for w in words]
        if loaded:
            text = " ".join(words)
            bare = [w for w in words if w not in WRAPPERS - {"env"}]
            if (bare and bare[0] in DUMPS_ENV and not (bare[0] in ("env", "set") and len(bare) > 1)) \
                    or bare[:2] == ["export", "-p"] or CODE_DUMPS_ENV.search(text):
                return loaded
            if bare and bare[0] in ("echo", "printf") and \
                    set(re.findall(r"\$\{?(\w+)", text)) & set(variable_names(loaded)):
                return loaded
        if piped and words[0] == "xargs":
            to = [w for w in words[1:] if not re.fullmatch(r"-.*|\d+|\{\}", w)]
            if to and os.path.basename(to[0]) not in HARMLESS - {"echo", "printf"}:
                return piped
        # what comes after > is written, what comes after < is read
        rest, i = [], 0
        while i < len(words):
            if re.fullmatch(r"[<>&|]+", words[i]) and i + 1 < len(words):
                if words[i].startswith("<"):
                    hit = secret_in(words[i + 1], cwd)
                    if hit:
                        return hit
                i += 2
                continue
            rest.append(words[i])
            i += 1
        if piped and words[0] == "while" and "read" in words:
            values[words[-1]] = piped
        if rest and rest[0] == "for":
            continue
        while rest and (rest[0] in WRAPPERS or re.match(r"[A-Za-z_]\w*=", rest[0])
                        or re.fullmatch(r"-\w+|\d+[smh]?", rest[0])):
            rest.pop(0)
        if not rest:
            continue
        prog, args = os.path.basename(rest[0]) or rest[0], rest[1:]
        if PRINTS_SECRET.search(" ".join([prog] + args)):
            return "the output of " + " ".join([prog] + args)[:80]
        if named and prog not in HARMLESS and any("_" == a for a in args):
            return named
        if prog in ("source", ".") and args:
            loaded = secret_in(args[0], cwd) or loaded
        if prog in ("ls", "echo", "printf"):
            piped = names_secret(" ".join(shlex.quote(w) for w in [prog] + args), cwd) or piped
        if prog == "cd" and args:
            cwd = os.path.normpath(os.path.join(cwd, os.path.expanduser(args[0])))
            continue
        if prog in SHELLS:
            for a in args:
                hit = check_command(a, cwd, depth + 1) if re.search(r"\s", a) else None
                if hit:
                    return hit
        if INTERPRETERS.match(prog):  # python script.py --env-file .env is fine, python -c "open('.env')" isn't
            for a in args:
                for w in IN_CODE.findall(a):
                    hit = secret_in(w, cwd)
                    if hit:
                        return hit
            text = " ".join(args)
            if CODE_DUMPS_ENV.search(text) and re.search(r"dotenv|--env-file", text):
                return "every variable of a loaded .env file"
            reads = prog in ("perl", "ruby") and any(re.match(r"-\w*[np]", a) for a in args)
            if reads or args[:1] == ["-m"] and args[1:2] and args[1] in ("json.tool", "base64", "tokenize"):
                hit = next((h for h in (secret_in(a, cwd) for a in args) if h), None)
                if hit:
                    return hit
            continue
        hit = recursive_grep(prog, args, cwd)
        if hit:
            return hit
        if prog == "find":
            run = next((n for n, a in enumerate(args) if a.startswith(("-exec", "-ok"))), None)
            if run is not None or any(w[0] in ("xargs", "while") for w in segs):
                piped = find_secret(args if run is None else args[:run], cwd)
                if piped and run is not None and os.path.basename(args[run + 1:run + 2][0] if args[run + 1:] else "") \
                        not in HARMLESS:
                    return piped
            continue
        if prog in HARMLESS:
            continue
        if prog in ("grep", "egrep", "fgrep", "rg") and any(re.match(r"-[a-zA-Z]*[lLcq]|--files-with|--count|--quiet", a)
                                                            for a in args):
            continue
        if prog == "git" and not GIT_SHOWS & set(args):
            continue
        if prog in ("cp", "mv", "ln", "install"):
            args = args[:-1]  # copying onto a secret file is fine, copying one elsewhere isn't
        if prog in ("grep", "egrep", "fgrep", "rg", "sed", "awk", "jq", "yq") and not any(a in ("-e", "-f") for a in args):
            words = [a for a in args if not a.startswith("-")]
            args = words[1:]  # the first word is what to look for, not a file
        if prog == "sed" and any(re.match(r"-\w*i|--in-place", a) for a in rest[1:]):
            continue  # edits the file, prints nothing
        for n, a in enumerate(args):
            if a.startswith(("--env-file", "--exclude")) or (n and args[n - 1] in ("--env-file", "--exclude")):
                continue
            hit = secret_in(a, cwd)
            if hit:
                return hit
    return None


def check_git(cmd, cwd):
    """The keys a git commit or push in this command would put into the repo: ["file:line: kind"]."""
    if not re.search(r"\bgit\b[^\n]*\b(commit|push)\b", cmd):
        return []
    try:
        segs = segments(HEREDOC.sub(r"\3\n", cmd))
    except ValueError:
        segs = [s.split() for s in re.split(r"[;|&\n]+", cmd) if s.strip()]
    found, added = [], False
    for words in segs:
        while words and (words[0] in WRAPPERS or re.match(r"[A-Za-z_]\w*=|\d+[smh]?$", words[0])):
            words = words[1:]
        if words[:1] == ["cd"] and len(words) > 1:
            cwd = os.path.normpath(os.path.join(cwd, os.path.expanduser(words[1])))
        if not words or os.path.basename(words[0]) != "git":
            continue
        where, args = cwd, words[1:]
        while args and args[0].startswith("-"):  # git -C folder -c name=value …
            if args[0] == "-C" and len(args) > 1:
                where = os.path.normpath(os.path.join(where, os.path.expanduser(args[1])))
            args = args[2:] if args[0] in ("-C", "-c") else args[1:]
        try:
            if args[:1] == ["add"]:
                added = True  # not staged yet while we look, so look at every change
            elif args[:1] == ["commit"]:
                # commit -a, or commit file.py: takes changes that aren't staged
                paths = any(re.match(r"-[a-zA-Z]*a|--all|--include|--only|--$", a)
                            or os.path.exists(os.path.join(where, a)) for a in args[1:])
                found += scan_staged(where, added or paths)
            elif args[:1] == ["push"]:
                found += scan_push(where)
        except (subprocess.SubprocessError, OSError):
            pass  # not a repo, or too big to check in time: not a reason to stop work
    return list(dict.fromkeys(found))


# each tool's own names for running a command, reading, searching and writing
TOOLS = {"run_shell_command": "Bash", "bash": "Bash", "shell": "Bash", "read_file": "Read", "read": "Read",
         "grep_search": "Grep", "search_file_content": "Grep", "grep": "Grep", "write_file": "Write", "replace": "Write",
         "write": "Write", "edit": "Write", "patch": "Write", "apply_patch": "Write", "Edit": "Write",
         "MultiEdit": "Write", "NotebookEdit": "Write"}


def same_names(tool, args, cwd):
    """A tool call in Claude Code's terms: (tool, arguments, folder)."""
    cwd = os.path.normpath(os.path.join(cwd, str((tool == "run_shell_command" and args.get("dir_path")) or args.get("workdir") or "")))
    kind = TOOLS.get(tool, tool)
    if kind == "Read" and "file_path" not in args:
        args = {"file_path": args.get("filePath") or args.get("path") or args.get("absolute_path")}
    elif kind == "Grep" and tool != "Grep":
        args = {"path": args.get("dir_path") or args.get("path"), "glob": args.get("include_pattern") or args.get("include"),
                "output_mode": "files_with_matches" if args.get("names_only") else "content"}
    return kind, args, cwd


def strings(value):
    """Every text in a tool's arguments or result."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from strings(v)


def check_tool(tool, args, cwd):
    if tool == "read_many_files":
        inc = args.get("include") or args.get("paths") or []
        return next((h for h in (secret_in(str(p), cwd) for p in (inc if isinstance(inc, list) else [inc])) if h), None)
    if re.match(r"mcp_", tool or "") and not re.search(r"write|edit|create|delete|move|save|update", tool, re.I):
        paths = [v for k, v in args.items() if re.fullmatch(r"(file_?)?(path|name)s?|files?", k, re.I)]
        return next((h for h in (secret_path(p, cwd) for p in strings(paths) if len(p) < 1000 and "\n" not in p) if h), None)
    if tool in ("Bash", "Monitor"):
        return check_command(str(args.get("command") or ""), cwd)
    if tool == "Read":
        return secret_path(str(args.get("file_path") or ""), cwd)
    if tool == "Grep":
        path = str(args.get("path") or ".")
        hit = secret_path(path, cwd)
        if hit or args.get("output_mode") != "content":
            return hit
        g = str(args.get("glob") or "")
        globs = [os.path.basename(x) for x in braces(g.lstrip("!"))] if g else ["*"]
        hits = [h for h in folder_secrets([path], cwd)
                if any(fnmatch.fnmatch(os.path.basename(h), x) for x in globs) != g.startswith("!")][:500]
        top = os.path.join(cwd, path)
        return next(iter(not_ignored(hits, top if os.path.isdir(top) else cwd)), None)  # Grep skips ignored files
    return None


def variable_names(path):
    """NAMES in a .env file, never the values, so Claude can still write code that uses them."""
    if ".env" not in os.path.basename(path):
        return []
    try:
        with open(path, errors="replace") as f:
            names = re.findall(r"^[ \t]*(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)[ \t]*=", f.read(200000), re.M)
        return list(dict.fromkeys(names))[:100]
    except OSError:
        return []


# ---- hook ----
def config():
    try:
        with open(CONFIG) as f:
            d = json.load(f)
        keep = d.get("keep")
        return d.get("on") is not False, [k for k in keep if isinstance(k, str)] if isinstance(keep, list) else []
    except Exception:
        return True, []


def session_start(agent, on, keep):
    names = secret_vars(os.environ, keep) if on else []
    path = os.environ.get("CLAUDE_ENV_FILE") if agent == "claude" else None  # the others: see before_tool()
    if path:
        try:
            with open(path) as f:
                lines = [l for l in f.read().splitlines() if MARK not in l]
        except OSError:
            lines = []
        if names:
            lines.append(f"unset {' '.join(names)}  {MARK}")
        with open(path, "w") as f:
            f.write("".join(l + "\n" for l in lines))
    # names only, for the tab menu
    with open(tab_file() + ".hidden", "w") as f:
        f.write("\n".join(names))
    if agent == "opencode":  # its plugin empties them
        say(hide=names)


def tab_file():
    return os.path.join(os.environ["SITEGOOSE_TAB_DIR"], os.environ["SITEGOOSE_TAB_ID"])


def say(**d):
    print(json.dumps(d))


def before_tool(agent, ev, keep):
    raw = ev.get("tool_input") or {}
    cwd = ev.get("cwd") or os.getcwd()
    why = None
    try:
        tool, args, cwd = same_names(ev.get("tool_name"), raw, cwd)
        if tool == "Write":
            new = [v for k, v in args.items() if k not in ("old_string", "oldString")]
            if agent == "codex":  # a patch: only its new lines
                new = ["\n".join(l for l in t.split("\n") if l.startswith("+")) for t in strings(new)]
            if any(TAG.search(t) for t in strings(new)):
                why = "Secret Guard (SiteGoose Terminal) blocked this: the text has Secret Guard's tag where the file has " \
                      "a real key, so writing it would destroy the key. Change only the other lines, or ask the user."
        else:
            hit = check_tool(tool, args, cwd)
            if hit:
                why = blocked(hit)
            elif tool == "Bash":
                keys = check_git(str(args.get("command") or ""), cwd)
                if keys:
                    why = "Secret Guard (SiteGoose Terminal) blocked this: it would commit or push what looks like keys or " \
                          "passwords: " + "; ".join(keys[:10]) + ". Take them out first, e.g. read them from an env variable. " \
                          "If they aren't real, ask the user to run the git command themselves."
    except Exception as e:  # a check that broke isn't a pass
        why = blocked(f"something it couldn't check ({type(e).__name__})")
    if why:
        if agent == "gemini":
            return say(decision="deny", reason=why)
        return say(hookSpecificOutput={"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": why})
    if tool == "Bash" and agent in ("codex", "gemini"):
        # these have no env file for a session, so each command starts by dropping the variables
        names = secret_vars(os.environ, keep)
        if names and args.get("command"):
            # Codex can't read a plain "unset" when it checks your rules, and would skip them; "builtin unset" it can
            drop = ("builtin " if agent == "codex" else "") + "unset " + " ".join(names)
            new = {**raw, "command": f"{drop}; {args['command']}"}
            if agent == "gemini":
                say(hookSpecificOutput={"hookEventName": "BeforeTool", "tool_input": new})
            else:
                say(hookSpecificOutput={"hookEventName": "PreToolUse", "permissionDecision": "allow", "updatedInput": new})


def blocked(hit):
    names = variable_names(hit)
    why = f"Secret Guard (SiteGoose Terminal) blocked this: it would show {hit}, which can hold keys or passwords. " \
          "Don't look for another way to read it."
    if names:
        why += " Its variables, values hidden: " + ", ".join(names) + "."
    return why + " If this only searches a folder, leave that file out of the search." \
        " If the contents are really needed, ask the user: they can turn Secret Guard off in the tab's menu."


NOTE = "Secret Guard (SiteGoose Terminal) replaced {} in this output with a tag. The real value is still in place: " \
       "don't write the tag into a file, and don't look for another way to read it."


def after_tool(agent, ev, keep):
    known = known_values(os.environ, ev.get("cwd"), keep)
    kinds = []

    def clean(v):
        if isinstance(v, str):
            text, found = redact(v, known)
            kinds.extend(found)
            return text
        if isinstance(v, dict):
            picture = v.get("type") in ("image", "audio", "base64") or "base64" in v  # changing its data would break it
            return {k: x if picture and k in ("base64", "data") else clean(x) for k, x in v.items()}
        return [clean(x) for x in v] if isinstance(v, list) else v

    out = ev.get("tool_response")
    if agent == "gemini" and isinstance(out, dict):
        out = out.get("llmContent")  # what the model gets; the rest is for the screen
    out = clean(out)
    if not kinds:
        return
    note = NOTE.format(", ".join(dict.fromkeys(kinds)))
    if agent == "claude":
        return say(hookSpecificOutput={"hookEventName": "PostToolUse", "updatedToolOutput": out, "additionalContext": note})
    if isinstance(out, dict) and isinstance(out.get("text"), str):
        out = out["text"]
    text = (out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)) + "\n\n" + note
    say(decision="deny" if agent == "gemini" else "block", reason=text)


def prompt(agent, ev, keep):
    text = str(ev.get("prompt") or "")
    hits = find(text, known_values(os.environ, ev.get("cwd"), keep))
    f = tab_file()
    new = [(s, e, k) for s, e, k in hits if not marked(f + ".allowed", [text[s:e]])]
    if not new:
        return
    values = [text[s:e] for s, e, _ in new]
    if marked(f + ".asked", values, within=600):  # you saw the warning and sent it again
        return mark(f + ".allowed", values)
    mark(f + ".asked", values)
    kinds = ", ".join(dict.fromkeys(k for _, _, k in new))
    if agent == "opencode":  # it can't say why a message was stopped, so its plugin sends it without the key
        for s, e, k in reversed(new):
            text = text[:s] + f"[{k} left out by Secret Guard; send the message again to include it]" + text[e:]
        return say(prompt=text)
    say(decision="deny" if agent == "gemini" else "block",
        reason=f"Secret Guard stopped this message: it has what looks like a key or password in it ({kinds}), and it would "
               "go to the AI provider. Nothing was sent. Take it out, or send the same message again to send it anyway.")
    sys.stdout.flush()
    if agent == "claude":  # the status hook runs beside this one and says "working"; nothing is, and no Stop will follow
        time.sleep(0.4)
        try:
            os.unlink(f)
        except OSError:
            pass


EVENTS = {"BeforeTool": "PreToolUse", "AfterTool": "PostToolUse", "BeforeAgent": "UserPromptSubmit"}  # Gemini's names


def main():
    if not (os.environ.get("SITEGOOSE_TAB_ID") and os.environ.get("SITEGOOSE_TAB_DIR")):
        return
    agent = sys.argv[1] if len(sys.argv) > 1 else "claude"
    ev = json.load(sys.stdin)
    on, keep = config()
    event = EVENTS.get(ev.get("hook_event_name"), ev.get("hook_event_name"))
    if event == "SessionStart":
        return session_start(agent, on, keep)
    if on and event == "PreToolUse":
        before_tool(agent, ev, keep)
    elif on and event == "PostToolUse":
        after_tool(agent, ev, keep)
    elif on and event == "UserPromptSubmit":
        prompt(agent, ev, keep)


if __name__ == "__main__":
    main()
