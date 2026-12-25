#!/usr/bin/env python3
"""Finds keys, tokens and passwords in text. Used by Secret Guard's hooks, the app and the git check.

As a command it checks what git is about to commit or push:
  secret_scan.py --staged [--all]    staged changes (--all: every change, as after git add -A)
  secret_scan.py --push              commits no remote has yet (or, as a pre-push hook, the ones being pushed)
It prints where a key is and what kind, never the key itself.
"""
import hashlib, json, math, os, re, subprocess, sys, time

# ---- env variables ----
SECRET_NAME = re.compile(
    r"(^|_)(\w*KEY|\w*TOKEN|\w*SECRET|\w*PASSWORD|PASSWD|PASSPHRASE|PASS|PGPASSWORD|CREDENTIALS?|DSN)(_|$)"
    r"|(^|_)(DATABASE|DB|REDIS|MONGO(DB)?|POSTGRES(QL)?|MYSQL|AMQP|RABBITMQ)_UR[IL]$", re.I)
SECRET_VALUE = re.compile(
    r"^[a-z][a-z0-9+.-]*://[^/\s:@]*:[^/\s@]+@"  # a URL with a password in it
    r"|^(sk-|sk_live_|sk_test_|rk_live_|whsec_|gh[pousr]_|github_pat_|glpat-|xox[abps]-|AKIA|AIza)\w", re.I)
OWN = {"CLAUDE_CODE_MESSAGING_TOKEN"}  # Claude Code sets this itself, for its own commands
SAMPLE = re.compile(r"\.(example|sample|template|dist|defaults?)$|\.(example|sample|template)\.", re.I)


def not_secret(name, value):
    """A switch, a limit (MAX_TOKEN=4096) or the path of a key file isn't itself a secret."""
    if re.fullmatch(r"true|false|yes|no|on|off", value, re.I):
        return True
    if value.isdigit():
        return bool(re.search(r"(^|_)(MAX|MIN|NUM|LIMIT|COUNT|TTL|EXPIRY|EXPIRES|SIZE|LENGTH|TIMEOUT)(_|$)", name, re.I))
    if value.startswith(("/", "~")):  # base64 keys can start with / too, so it has to look like a real path
        return bool(re.search(r"_(PATH|FILE|DIR)$|^GOOGLE_APPLICATION_CREDENTIALS$", name, re.I)
                    or os.path.exists(os.path.expanduser(value)))
    return False


def secret_vars(env, keep=()):
    out = []
    for name, value in env.items():
        if name in keep or name in OWN or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            continue
        if SECRET_VALUE.search(value):
            out.append(name)
        elif SECRET_NAME.search(name) and value and not not_secret(name, value):
            out.append(name)
    return sorted(out)


# ---- keys in text ----
# every pattern starts at a fixed word, so a huge one-line file can't make it crawl
KINDS = [(kind, re.compile(p)) for kind, p in (
    ("private key", r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY(?: BLOCK)?-----[^-]{20,}(?:-----END [A-Z ]{0,30}PRIVATE KEY(?: BLOCK)?-----)?"),
    ("Anthropic key", r"\bsk-ant-[\w-]{20,}"),
    ("OpenAI-style key", r"\bsk-[A-Za-z0-9_-]{20,}"),
    ("Stripe key", r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,}"),
    ("webhook secret", r"\bwhsec_[A-Za-z0-9+/=]{24,}"),
    ("GitHub token", r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_\w{40,})"),
    ("GitLab token", r"\bglpat-[\w-]{20,}"),
    ("Slack token", r"\bxox[abeprs]-[\w-]{10,}|https://hooks\.slack\.com/services/T\w+/B\w+/\w{20,}"),
    ("AWS key ID", r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    ("Google API key", r"\bAIza[\w-]{35}"),
    ("npm token", r"\bnpm_[A-Za-z0-9]{36}\b"),
    ("PyPI token", r"\bpypi-[\w-]{50,}"),
    ("Hugging Face token", r"\bhf_[A-Za-z0-9]{30,}"),
    ("Groq key", r"\bgsk_[A-Za-z0-9]{40,}"),
    ("xAI key", r"\bxai-[A-Za-z0-9]{40,}"),
    ("SendGrid key", r"\bSG\.[\w-]{16,}\.[\w-]{16,}"),
    ("DigitalOcean token", r"\bdo[opr]_v1_[a-f0-9]{64}"),
    ("Shopify token", r"\bshp(?:at|ca|pa|ss)_[a-fA-F0-9]{32}"),
    ("Telegram bot token", r"\b\d{8,10}:AA[\w-]{33}\b"),
    ("age key", r"\bAGE-SECRET-KEY-1[A-Z0-9]{50,}"),
    ("login token", r"\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{20,}"),
    ("bearer token", r"(?i:\bauthorization[\"']?\s{0,3}[:=]\s{0,3}[\"']?(?:bearer|basic|token)\s{1,3})([\w.~+/=-]{16,})"),
    ("password in a URL", r"://[^\s/:@\"'`]{0,100}:([^\s/@\"'`]{6,200})@[\w\[]"),
)]
# NAME=value, "name": "value", name: value. What comes before the name is looked at in find()
ASSIGN = re.compile(
    r"(?i:((?:api|secret|access|private|auth|encryption|signing|master|service|account|app|license)[_-]?key|token|secret"
    r"|password|passwd|passphrase))[\"']?(\s{0,8}(?::=|=>|[:=])\s{0,3})(?:\"([^\"\n]{8,300})\"|'([^'\n]{8,300})'"
    r"|([^\s\"'`,;<>(){}\[\]&|]{8,300}))")
NOT_KEYS = re.compile(r"(public|publishable|next|page|cursor|continuation|sync|csrf|xsrf|design|max|min|cache|sort)[\w-]*$", re.I)
PLACEHOLDER = re.compile(r"example|placeholder|change_?me|dummy|xxxx|\*{3}|\.{3}|…|your[_-]|redacted|hidden|<|\$\{|\{\{|0{8}|1234567", re.I)
CODE = re.compile(r"\$|%\(|^[A-Za-z_]\w*([.\[]\w+)+|^[a-z]+://|^(~|\.{0,2})/")  # a variable, a.b.c, a link or a path


def entropy(s):
    return -sum(n / len(s) * math.log2(n / len(s)) for n in map(s.count, set(s))) if s else 0


def random_looking(s):
    return bool(re.search(r"\d", s) and re.search(r"[A-Za-z]", s) and entropy(s) >= 2.8 and not PLACEHOLDER.search(s))


def find(text, known=None):
    """[(start, end, kind)] of the secrets in the text, in order, not overlapping.
    known: {value: name} of secrets to look for as they are, e.g. the ones in your env variables."""
    hits = []
    for value, name in (known or {}).items():
        i = text.find(value)
        while i >= 0:
            hits.append((i, i + len(value), name))
            i = text.find(value, i + len(value))
    for kind, pattern in KINDS:
        for m in pattern.finditer(text):
            g = 1 if pattern.groups else 0
            s = m.group(g)
            if kind == "private key":
                if len(re.sub(r"\\n|\s", "", s)) < 80 or "..." in s:
                    continue
            elif kind == "password in a URL":
                user = text[m.start() + 3:m.start(1) - 1]
                if PLACEHOLDER.search(s) or CODE.search(s) or s == user or s.lower() in ("password", "postgres"):
                    continue
            elif not random_looking(s) and not (kind == "Slack token" and not PLACEHOLDER.search(s)):
                continue
            hits.append((m.start(g), m.end(g), kind))
    for m in ASSIGN.finditer(text):
        g = next(n for n in (3, 4, 5) if m.group(n) is not None)
        s, word = m.group(g), m.group(1).lower()
        if NOT_KEYS.search(text[max(0, m.start() - 40):m.start()]) or CODE.search(s) or not random_looking(s):
            continue
        password = word.startswith("pass")
        if " " in s or len(s) < (8 if password else 16):
            continue
        if g == 5 and " " in m.group(2) and len(s) < 20:
            continue  # unquoted, with spaces: more likely code than a value
        hits.append((m.start(g), m.end(g), "password" if password else "secret " + word if "key" in word else word))
    out = []
    for h in sorted(hits, key=lambda h: (h[0], -h[1])):
        if not out or h[0] >= out[-1][1]:
            out.append(h)
        elif h[1] > out[-1][1]:
            out[-1] = (out[-1][0], h[1], out[-1][2])
    return out


def tag(kind):
    return f"[hidden by Secret Guard: {kind}]"


TAG = re.compile(re.escape(tag("@")).replace("@", r"[\w .-]+"))


def redact(text, known=None):
    """(the text with its secrets replaced by a tag, the kinds that were in it)"""
    out, at, kinds = [], 0, []
    for start, end, kind in find(text, known):
        out += [text[at:start], tag(kind)]
        at = end
        kinds.append(kind)
    return ("".join(out) + text[at:], kinds) if kinds else (text, [])


def env_file(text):
    """The variables in the text of a .env file."""
    out = {}
    for m in re.finditer(r"^[ \t]*(?:export[ \t]+)?([A-Za-z_]\w*)[ \t]*=[ \t]*(\"[^\"\n]*\"|'[^'\n]*'|[^\n]*)", text, re.M):
        v = m.group(2).strip()
        out[m.group(1)] = v[1:-1] if v[:1] in ("'", '"') and v[-1:] == v[:1] else re.sub(r"\s+#.*$", "", v)
    return out


def known_values(env, cwd, keep=()):
    """{value: name} of the secrets in these env variables and in the project's .env files, so that a script
    printing one is caught whatever it looks like. Short and plain words are left out: they'd match anywhere."""
    sources, folder = [env], os.path.abspath(cwd or ".")
    for _ in range(4):  # this folder and up to the top of the project
        try:
            names = [f for f in os.listdir(folder) if (f == ".env" or f.startswith(".env.")) and not SAMPLE.search(f)]
        except OSError:
            names = []
        for f in names[:10]:
            try:
                with open(os.path.join(folder, f), errors="replace") as h:
                    sources.append(env_file(h.read(200000)))
            except OSError:
                pass
        up = os.path.dirname(folder)
        if os.path.exists(os.path.join(folder, ".git")) or up == folder:
            break
        folder = up
    out = {}
    for src in sources:
        for name in secret_vars(src, keep):
            if len(src[name]) >= 8 and random_looking(src[name]):
                out.setdefault(src[name], name)
    return out


# ---- keys you chose to send anyway ----
def digest(secret):
    return hashlib.sha256(secret.encode()).hexdigest()[:24]


def read_marks(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def mark(path, secrets):
    """Remember these secrets for this tab, as hashes. status file + ".allowed" (send) or ".asked" (warned about)."""
    d = read_marks(path)
    d.update({digest(s): time.time() for s in secrets})
    with open(os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(d, f)
    os.replace(path + ".tmp", path)


def marked(path, secrets, within=None):
    d = read_marks(path)
    return all(digest(s) in d and (within is None or time.time() - d[digest(s)] < within) for s in secrets)


# ---- git ----
def git(args, cwd, timeout=8):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=timeout).stdout.decode(errors="replace")


def scan_diff(diff):
    """["file:line: kind"] for the secrets in a diff's added lines."""
    files, name, n, header = {}, None, 0, False
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            name, header = None, True
        elif header and line.startswith("+++ "):
            name = line[4:].strip().strip('"')
            name = None if name == "/dev/null" else re.sub(r"^b/", "", name)
        elif line.startswith("@@"):
            m = re.match(r"@@ -\S+ \+(\d+)", line)
            n, header = int(m.group(1)) if m else 0, False
        elif name and not header and line.startswith("+"):
            files.setdefault(name, []).append((n, line[1:]))
            n += 1
    out = []
    for name, lines in files.items():
        text = "\n".join(t for _, t in lines)
        found = [(text.count("\n", 0, start), kind) for start, _, kind in find(text)]
        base = os.path.basename(name)
        if (base == ".env" or base.startswith(".env.")) and not SAMPLE.search(base):
            values = env_file(text)
            found += [(0, "value of " + v) for v in secret_vars(values) if not PLACEHOLDER.search(values[v])]
        out += [f"{name}:{lines[i][0]}: {kind}" for i, kind in found]
    return list(dict.fromkeys(out))


DIFF = ["-c", "core.quotepath=off", "diff", "-U0", "--no-color", "--no-ext-diff", "--no-textconv",
        "--src-prefix=a/", "--dst-prefix=b/"]


def scan_staged(cwd, everything=False):
    found = scan_diff(git([*DIFF, "--cached"], cwd))
    if everything:
        found += scan_diff(git(DIFF, cwd))
        top = git(["rev-parse", "--show-toplevel"], cwd).strip() or cwd
        for f in git(["ls-files", "-z", "--others", "--exclude-standard"], top).split("\0")[:2000]:
            p = os.path.join(top, f)
            if f and os.path.isfile(p) and os.path.getsize(p) < 1_000_000:
                with open(p, errors="replace") as h:
                    body = h.read()
                if "\0" not in body:
                    found += scan_diff(f"diff --git \n+++ b/{f}\n@@ -0,0 +1 @@\n" + "\n".join("+" + l for l in body.split("\n")))
    return list(dict.fromkeys(found))


def scan_push(cwd, revs=("HEAD", "--not", "--remotes")):
    log = ["-c", "core.quotepath=off", "log", "-p", "--format=", *DIFF[3:]]
    return scan_diff(git([*log, *revs, "--"], cwd, 10))


def main():
    try:
        check()
    except (subprocess.SubprocessError, OSError) as e:  # e.g. a huge first push: not a reason to stop your work
        print(f"Secret Guard couldn't check this for keys ({type(e).__name__}), so it went ahead unchecked.", file=sys.stderr)


def check():
    cwd = os.getcwd()
    if "--staged" in sys.argv:
        found, verb = scan_staged(cwd, "--all" in sys.argv), "commit"
    elif "--push" in sys.argv:
        verb, found = "push", []
        refs = [] if sys.stdin.isatty() else [l.split() for l in sys.stdin.read().splitlines()]
        for r in refs:
            if len(r) == 4 and r[1].strip("0"):  # git's pre-push lines: local ref, its commit, remote ref, its commit
                known = r[3].strip("0") and git(["cat-file", "-t", r[3]], cwd).strip()
                found += scan_push(cwd, [r[1], "--not", *([r[3]] if known else []), "--remotes"])
        if not refs:
            found = scan_push(cwd)
    else:
        return print(__doc__.strip())
    if found:
        print(f"Secret Guard stopped this {verb}: it contains what looks like keys or passwords.", file=sys.stderr)
        for f in found[:20]:
            print("  " + f, file=sys.stderr)
        print(f"Take them out (a key already pushed should be replaced). Not real keys? git {verb} --no-verify",
              file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
