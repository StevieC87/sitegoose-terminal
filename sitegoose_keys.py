#!/usr/bin/env python3
"""Keys kept in your system keyring, for commands (and AI tools) to use without seeing them.

  sitegoose-key add NAME                      save a key (asks for it; or pipe it in)
  sitegoose-key list                          names of the saved keys
  sitegoose-key run NAME [NAME…] -- command   run a command with those keys as env variables
  sitegoose-key remove NAME

There is no command that prints a key. When an AI tool runs it, or its output goes to a file or another
program, "run" also takes the key out of what the command prints.
"""
import getpass, os, re, subprocess, sys, threading

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
AI = ("CLAUDECODE", "GEMINI_CLI", "CODEX_CI", "CODEX_THREAD_ID", "CODEX_SANDBOX", "OPENCODE")


def lib():
    """libsecret and our schema; raises if it isn't installed (gir1.2-secret-1)."""
    import gi
    gi.require_version("Secret", "1")
    from gi.repository import Secret
    schema = Secret.Schema.new("com.sitegoose.terminal.key", Secret.SchemaFlags.NONE,
                               {"name": Secret.SchemaAttributeType.STRING})
    return Secret, schema


def available():
    try:
        lib()
        return True
    except Exception:
        return False


def names():
    Secret, schema = lib()
    items = Secret.password_search_sync(schema, {}, Secret.SearchFlags.ALL, None)
    return sorted({i.get_attributes().get("name", "") for i in items} - {""})


def save(name, value):
    if not NAME.fullmatch(name):
        raise ValueError("a name has only letters, digits and _, and doesn't start with a digit")
    Secret, schema = lib()
    if not Secret.password_store_sync(schema, {"name": name}, Secret.COLLECTION_DEFAULT,
                                      f"SiteGoose Terminal: {name}", value, None):
        raise RuntimeError("the keyring didn't save it")


def load(name):
    Secret, schema = lib()
    return Secret.password_lookup_sync(schema, {"name": name}, None)


def remove(name):
    Secret, schema = lib()
    return Secret.password_clear_sync(schema, {"name": name}, None)


def clean(src, dst, secrets):
    """Copy src to dst with the secrets taken out, also when one arrives in two pieces."""
    held = b""
    while True:
        part = os.read(src.fileno(), 65536)
        data = held + part
        for s, tag in secrets:
            data = data.replace(s, tag)
        keep = 0
        if part:  # hold back an end that could be the start of a secret
            keep = max((n for s, _ in secrets for n in range(1, min(len(s), len(data) + 1)) if data.endswith(s[:n])), default=0)
        held = data[len(data) - keep:]
        try:
            dst.write(data[:len(data) - keep])
            dst.flush()
        except BrokenPipeError:
            return
        if not part:
            return


def run(wanted, cmd):
    env = dict(os.environ)
    secrets = []
    for n in wanted:
        value = load(n)
        if value is None:
            sys.exit(f"sitegoose-key: no key saved as {n}. Save it with: sitegoose-key add {n}")
        env[n] = value
        if value:
            secrets.append((value.encode(), f"[hidden: {n}]".encode()))
    secrets.sort(key=lambda s: -len(s[0]))
    try:
        if sys.stdout.isatty() and sys.stderr.isatty() and not any(os.environ.get(a) for a in AI):
            os.execvpe(cmd[0], cmd, env)  # you, in your own shell: the command gets the terminal itself
        p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as e:
        sys.exit(f"sitegoose-key: can't run {cmd[0]}: {e.strerror}")
    pumps = [threading.Thread(target=clean, args=a) for a in
             ((p.stdout, sys.stdout.buffer, secrets), (p.stderr, sys.stderr.buffer, secrets))]
    for t in pumps:
        t.start()
    try:
        code = p.wait()
    except KeyboardInterrupt:
        code = p.wait()
    for t in pumps:
        t.join()
    sys.exit(code if code >= 0 else 128 - code)


def main():
    args = sys.argv[1:]
    try:
        if args == ["list"]:
            print("\n".join(names()) or "No keys saved yet. Add one with: sitegoose-key add NAME")
        elif len(args) == 2 and args[0] == "add":
            if not NAME.fullmatch(args[1]):
                sys.exit("sitegoose-key: a name has only letters, digits and _, and doesn't start with a digit")
            value = getpass.getpass(f"{args[1]}: ") if sys.stdin.isatty() else sys.stdin.read().rstrip("\n")
            if not value:
                sys.exit("sitegoose-key: nothing to save")
            save(args[1], value)
            print(f"Saved {args[1]} in your keyring.")
        elif len(args) == 2 and args[0] == "remove":
            print(f"Removed {args[1]}." if remove(args[1]) else f"No key saved as {args[1]}.")
        elif args[:1] == ["run"] and "--" in args and args.index("--") > 1 and args[args.index("--") + 1:]:
            i = args.index("--")
            run(args[1:i], args[i + 1:])
        else:
            print(__doc__.strip())
            sys.exit(0 if args in ([], ["help"], ["--help"], ["-h"]) else 2)
    except (ImportError, ValueError) as e:
        sys.exit(f"sitegoose-key: the keyring library is missing. Install it: sudo apt install gir1.2-secret-1 ({e})")
    except Exception as e:
        sys.exit(f"sitegoose-key: the keyring didn't answer: {e}")


if __name__ == "__main__":
    main()
