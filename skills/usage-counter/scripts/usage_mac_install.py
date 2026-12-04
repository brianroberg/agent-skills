#!/usr/bin/env python3
"""Install, or remove, the Mac's hourly usage poster as a launchd job.

    python3 usage_mac_install.py --machine NAME --receiver URL --outbox DIR --data-dir DIR
                                 [--token-file FILE [--token-stdin]] [--scripts-dir DIR]
                                 [--python /usr/bin/python3]
    ... the same, plus --apply --expect DIGEST
    python3 usage_mac_install.py --uninstall

The job runs the scripts in ``--scripts-dir``, by default the live clone's
(``~/.local/share/agent-skills-live/skills/usage-counter/scripts``): a clone of this repo that
stays on main, pulled to update the job. A folder that is not a clean checkout of main is refused.

With neither --apply nor --uninstall it is a dry run: it prints the job (the plist), the paths,
where the token is read from, the shape of each curl call (no token), and every command apply
would run, then a plan digest. It changes nothing; it asks the keychain whether the item exists
(``security`` without ``-w``, which does not read the secret) and asks git about the scripts
folder with its optional locks off, so the checkout's index is not rewritten.

``--apply --expect DIGEST`` (the digest the dry run printed: the one yes) checks that the plan
is still the same, then:

1. reads the token (the keychain item ``usage-receiver``/``<machine>``, or ``--token-file``; with
   ``--token-stdin``, the token given on stdin);
2. posts a test file, a header line with no records, and requires a 201 for exactly those bytes,
   stored under ``<machine>/`` (so the token is this machine's); a token from ``--token-stdin`` is
   saved to ``--token-file``, mode 0600, only then;
3. writes the plist to ``~/Library/LaunchAgents/local.usage-ledger.poster.plist``;
4. ``launchctl bootout`` of any earlier copy, ``launchctl bootstrap gui/<uid>`` (up to three
   tries a second apart, since bootout can return before launchd has let the old copy go), and
   ``launchctl print`` to check it is loaded. RunAtLoad runs the first hour's job at once.

If the test post fails, nothing is installed. ``--uninstall`` (no other argument needed) boots the
job out and removes the plist; it keeps the outbox, the data folder, the log folder and the token,
naming each as the plist named it, and prints how to remove the keychain item when the job used
one.

Standard library only, Python 3.9 or later. Exit: 0 done · 2 bad arguments · 3 a step failed or
timed out, or a dry-run check could not finish (it says which: the tool that timed out, or the
error and its path when the error names one; nothing after it ran) · 4 the plan differs from the
digest given.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import usage_counter as uc  # noqa: E402  FORMAT.md's version, for the test file's header
import usage_poster as up  # noqa: E402  the token rules and the post itself, shared with the job

LABEL = "local.usage-ledger.poster"
LIVE_CLONE = os.path.join("~", ".local", "share", "agent-skills-live")  # a clone that stays on main
DEFAULT_SCRIPTS = os.path.join(LIVE_CLONE, "skills", "usage-counter", "scripts")
SCRIPTS = ("usage_poster.py", "usage_counter.py", "statusline_logger.py")
INTERVAL = 3600
BOOTSTRAP_TRIES = 3


class Failed(Exception):
    """A step of apply failed; the message says which and what to check."""


# ---------------------------------------------------------------- the plan


def paths(args) -> dict:
    home = os.path.expanduser("~")
    return {
        "plist": os.path.join(home, "Library", "LaunchAgents", LABEL + ".plist"),
        "log": os.path.join(home, "Library", "Logs", "usage-ledger", "poster.log"),
        "poster": os.path.join(args.scripts_dir, "usage_poster.py"),
    }


def job(args, p: dict) -> dict:
    argv = [args.python, "-I", p["poster"], "--machine", args.machine, "--receiver", args.receiver,
            "--outbox", args.outbox, "--data-dir", args.data_dir]
    if args.token_file:
        argv += ["--token-file", args.token_file]
    return {"Label": LABEL, "ProgramArguments": argv, "StartInterval": INTERVAL, "RunAtLoad": True,
            "ProcessType": "Background", "StandardOutPath": p["log"], "StandardErrorPath": p["log"],
            "EnvironmentVariables": {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}}


def plist_text(args, p: dict) -> str:
    return plistlib.dumps(job(args, p), fmt=plistlib.FMT_XML, sort_keys=True).decode("utf-8")


def curl_shape(args) -> str:
    return ("/usr/bin/curl -q --noproxy '*' -sS --max-time %d --connect-timeout 15 -H @- -H 'Content-Type: application/x-ndjson' "
            "--data-binary @<file> -w '\\n%%{http_code}' %s/v1/files\n"
            "    with the line \"Authorization: Bearer <token>\" on curl's stdin, never on its command line"
            % (up.CURL_MAX_TIME, args.receiver.rstrip("/")))


def plan(args) -> str:
    """What apply will change and run. The digest is taken over this text only."""
    p = paths(args)
    uid = os.getuid()
    token = ("token file: %s, mode 0600%s" % (args.token_file, ", written from stdin" if args.token_stdin else "")
             if args.token_file else "keychain item: service %s, account %s" % (up.KEYCHAIN_SERVICE, args.machine))
    lines = [
        "Machine:      %s" % args.machine,
        "Receiver:     %s" % args.receiver,
        "Scripts:      %s (main at %s)" % (args.scripts_dir, args.scripts_head),
        "Outbox:       %s" % args.outbox,
        "Data folder:  %s (posted/, rejected/, spool/, sent-log.jsonl, poster.lock)" % args.data_dir,
        "Log:          %s" % p["log"],
        "Job:          %s, every %d s and at load" % (p["plist"], INTERVAL),
        "Token:        %s" % token,
        "Each post:    " + curl_shape(args),
        "",
        "Apply will:",
        "  1. post a test file (one header line, no records, producer usage-mac-install) and require a 201",
        "     for exactly its bytes, stored under %s/" % args.machine,
        "  2. write the plist below to %s" % p["plist"],
        "  3. launchctl bootout gui/%d/%s   (an earlier copy, if loaded)" % (uid, LABEL),
        "  4. launchctl bootstrap gui/%d %s" % (uid, p["plist"]),
        "  5. launchctl print gui/%d/%s   (to check it is loaded)" % (uid, LABEL),
        "",
        "The plist:",
        plist_text(args, p),
    ]
    return "\n".join(lines)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------- what is there now (not in the digest)


def token_status(args) -> str:
    if args.token_file:
        if os.path.exists(args.token_file):
            return "token file: %s (there)" % args.token_file
        return "token file: %s (not there yet%s)" % (
            args.token_file, "; --token-stdin will write it" if args.token_stdin else "")
    r = subprocess.run([args.security, "find-generic-password", "-s", up.KEYCHAIN_SERVICE, "-a", args.machine],
                       capture_output=True, text=True, check=False, timeout=60)
    item = "keychain item: service %s, account %s" % (up.KEYCHAIN_SERVICE, args.machine)
    if r.returncode == 0:
        return item + " (found)"
    return item + (" (NOT FOUND)\n    Add the token the receiver issued for %s first; security asks for it, so it is"
                   " on no command line:\n      security add-generic-password -U -s %s -a %s -w"
                   % (args.machine, up.KEYCHAIN_SERVICE, args.machine))


def waiting_status(args) -> list:
    if not os.path.isdir(args.outbox):
        return ["Outbox:       not there yet; apply creates it"]
    names = up.waiting(os.listdir(args.outbox))
    others = {}
    for n in names:
        try:
            with open(os.path.join(args.outbox, n), encoding="utf-8") as fh:
                m = json.loads(fh.readline()).get("machine")
        except (OSError, ValueError, AttributeError):
            m = "(unreadable header)"
        if m != args.machine:
            others[m] = others.get(m, 0) + 1
    out = ["Waiting:      %d file(s) waiting in the outbox; the job posts them at its first run" % len(names)]
    if others:
        out.append("WARNING: %d waiting file(s) name another machine (%s); the ledger refuses them under %s"
                   % (sum(others.values()), ", ".join(sorted(str(k) for k in others)), args.machine))
    return out


def checkout_head(scripts_dir: str) -> tuple:
    """(the head commit, None) when scripts_dir is in a git checkout on main with no change to a
    tracked file, else (None, why). The job runs whatever is checked out there each hour, so only
    the live clone, which stays on main, is taken; its head goes into the plan and the digest."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")  # git status would otherwise rewrite the index

    def git(*argv):
        return subprocess.run(["git", "-C", scripts_dir] + list(argv), capture_output=True, text=True,
                              check=False, timeout=60, env=env)
    try:
        branch = git("rev-parse", "--abbrev-ref", "HEAD")
        if branch.returncode != 0:
            return None, "it is not in a git checkout"
        if branch.stdout.strip() != "main":
            return None, "its checkout is on %s, not main" % (branch.stdout.strip() or "no branch")
        changed = git("status", "--porcelain", "--untracked-files=no")
        if changed.returncode != 0 or changed.stdout.strip():
            return None, "its checkout has changes to tracked files"
        head = git("rev-parse", "--short=12", "HEAD")
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, "git could not check it (%s)" % e.__class__.__name__
    if head.returncode != 0 or not head.stdout.strip():
        return None, "git could not read its head"
    return head.stdout.strip(), None


# ---------------------------------------------------------------- apply


def token_from_stdin(path: str) -> str:
    """The token given on stdin, checked, and not yet saved: it is saved once the test post takes it.
    At a terminal it is asked for with no echo, so it is not on the screen or in the scrollback."""
    if sys.stdin.isatty():
        token = getpass.getpass("The token the receiver issued for this machine (not shown): ").strip()
    else:
        token = sys.stdin.readline().strip()
    why = up.token_problem(token)
    if why:
        raise Failed("the token on stdin is not usable: %s" % why)
    if os.path.exists(path):
        with open(path, encoding="ascii", errors="replace") as fh:
            same = fh.read().strip() == token
        if not same:
            raise Failed("%s already holds a different token; it is left as it is" % path)
    return token


def check_saved_token_file(args) -> None:
    """A token file already there is the one the job will read: it must pass the job's own check
    (a file you own, mode 0600 or tighter) before anything is installed."""
    if os.path.exists(args.token_file):
        token, why = up.read_token(args)
        if token is None:
            raise Failed("%s; nothing installed" % why)


def save_token(path: str, token: str) -> bool:
    """Write the token to path, mode 0600, unless it is already there. True when it wrote."""
    if os.path.exists(path):  # token_from_stdin found the same token there
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as fh:
        fh.write(token + "\n")
    return True


def test_post(args, token: str) -> str:
    now = time.time()
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now)) + ".%03dZ" % (int(now * 1000) % 1000)
    head = {"kind": "header", "format": uc.FORMAT_VERSION, "producer": "usage-mac-install", "producer_version": 1,
            "machine": args.machine, "sent_utc": stamp, "run_utc": stamp, "part": 1, "parts": 1, "records": 0}
    body = (json.dumps(head, separators=(",", ":")) + "\n").encode("ascii")
    folder = tempfile.mkdtemp(prefix=".install-test-", dir=args.data_dir)
    path = os.path.join(folder, "test.jsonl")
    try:
        with open(path, "wb") as fh:
            fh.write(body)
        status, answer = up.post(path, args.receiver, token, args.curl)
    finally:
        for p in (path, folder):
            try:
                os.unlink(p) if p == path else os.rmdir(p)
            except OSError:
                pass
    if status != 201:
        raise Failed("test post: HTTP %d%s; nothing installed" % (
            status, " (no answer: is the receiver reachable from here?)" if status == 0 else ""))
    stored = answer.get("stored") if isinstance(answer, dict) else None
    if not isinstance(stored, str) or not stored.startswith(args.machine + "/"):
        raise Failed("test post: 201, but stored under another machine (%s): this token is not %s's; nothing "
                     "installed" % (str(stored).split("/")[0], args.machine))
    if answer.get("sha256") != hashlib.sha256(body).hexdigest():
        raise Failed("test post: 201, but the SHA-256 in the answer is not the file's; nothing installed")
    return stored


def launchctl(args, *argv) -> int:
    return subprocess.run([args.launchctl] + list(argv), capture_output=True, text=True, check=False,
                          timeout=60).returncode


def apply(args) -> None:
    p = paths(args)
    if args.token_stdin:
        token = token_from_stdin(args.token_file)
        check_saved_token_file(args)
    else:
        token, why = up.read_token(args)
        if token is None:
            raise Failed("no token: %s; nothing installed" % why)
    for d in (args.outbox, args.data_dir, os.path.dirname(p["log"]), os.path.dirname(p["plist"])):
        os.makedirs(d, exist_ok=True)
    print("test post: 201, stored as %s" % test_post(args, token))
    if args.token_stdin and save_token(args.token_file, token):
        print("saved the token to %s, mode 0600" % args.token_file)
    tmp = p["plist"] + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(plist_text(args, p))
    os.chmod(tmp, 0o644)
    os.replace(tmp, p["plist"])
    print("wrote %s" % p["plist"])
    domain = "gui/%d" % os.getuid()
    launchctl(args, "bootout", "%s/%s" % (domain, LABEL))
    # bootout can return before launchd has let an old copy go, and a bootstrap at once then fails:
    # try again after a second, three tries in all.
    for attempt in range(BOOTSTRAP_TRIES):
        if launchctl(args, "bootstrap", domain, p["plist"]) == 0:
            break
        if attempt + 1 < BOOTSTRAP_TRIES:
            time.sleep(1)
    else:
        raise Failed("launchctl bootstrap %s %s failed; the plist is written, the job is not loaded" % (domain,
                                                                                                       p["plist"]))
    if launchctl(args, "print", "%s/%s" % (domain, LABEL)) != 0:
        raise Failed("launchctl print %s/%s did not find the job after bootstrap" % (domain, LABEL))
    print("loaded %s/%s; its first run starts now, then every hour. Log: %s" % (domain, LABEL, p["log"]))


def installed_arguments(plist: str) -> dict:
    """The job's --option values that are strings, as its plist names them; empty when the plist is
    missing, unreadable or not the shape this installer writes. Uninstall goes on either way."""
    try:
        with open(plist, "rb") as fh:
            argv = plistlib.load(fh).get("ProgramArguments", [])
        if not isinstance(argv, list):
            return {}
    except Exception:  # noqa: BLE001  a malformed plist (ExpatError, a wrong type) must not stop the uninstall
        return {}
    return {a: v for a, v in zip(argv, argv[1:]) if isinstance(a, str) and a.startswith("--") and isinstance(v, str)}


def uninstall(args) -> None:
    p = paths(args)
    named = installed_arguments(p["plist"])
    domain = "gui/%d" % os.getuid()
    rc = launchctl(args, "bootout", "%s/%s" % (domain, LABEL))
    print("launchctl bootout %s/%s: %s" % (domain, LABEL, "done" if rc == 0 else
                                           "exit %d (it was not loaded, or launchctl failed)" % rc))
    if os.path.exists(p["plist"]):
        os.unlink(p["plist"])
        print("removed %s" % p["plist"])
    kept = [named.get("--outbox") or args.outbox, named.get("--data-dir") or args.data_dir, os.path.dirname(p["log"])]
    print("kept: %s" % ", ".join(k for k in kept if k))
    token_file = named.get("--token-file") or args.token_file
    machine = named.get("--machine") or args.machine
    if token_file:
        print("kept the token file %s; delete it to remove the token" % token_file)
    elif machine:
        print("To remove the keychain item:")
        print("  security delete-generic-password -s %s -a %s" % (up.KEYCHAIN_SERVICE, machine))


# ---------------------------------------------------------------- main


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="usage_mac_install.py", description=__doc__.split("\n")[0])
    ap.add_argument("--machine")
    ap.add_argument("--receiver")
    ap.add_argument("--outbox")
    ap.add_argument("--data-dir")
    ap.add_argument("--token-file")
    ap.add_argument("--token-stdin", action="store_true")
    ap.add_argument("--scripts-dir", default=DEFAULT_SCRIPTS)
    ap.add_argument("--python", default="/usr/bin/python3")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--expect")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--curl", default="/usr/bin/curl")
    ap.add_argument("--security", default="/usr/bin/security")
    ap.add_argument("--launchctl", default="/bin/launchctl")
    args = ap.parse_args(argv)
    for name in ("outbox", "data_dir", "token_file", "scripts_dir", "python"):
        v = getattr(args, name)
        if v is not None:
            v = os.path.expanduser(v)
            if not os.path.isabs(v):
                ap.error("--%s must be an absolute path (or start with ~)" % name.replace("_", "-"))
            setattr(args, name, os.path.normpath(v))
    needed = [o for o in ("machine", "receiver", "outbox", "data_dir") if getattr(args, o) is None]
    if needed and not args.uninstall:
        ap.error("needed: %s" % ", ".join("--" + o.replace("_", "-") for o in needed))
    if args.machine is not None and not up.MACHINE_RE.match(args.machine):
        ap.error("--machine must be 1 to 31 letters, digits, '_' or '-', starting with a letter or digit")
    why = up.receiver_problem(args.receiver) if args.receiver is not None else None
    if why:
        ap.error(why)
    if args.apply and args.uninstall:
        ap.error("--apply and --uninstall do not go together")
    if args.apply and not args.expect:
        ap.error("--apply needs --expect <the digest the dry run printed>")
    if args.token_stdin and not args.token_file:
        ap.error("--token-stdin needs --token-file, the file it writes")
    missing = [s for s in SCRIPTS if not os.path.isfile(os.path.join(args.scripts_dir, s))]
    if missing and not args.uninstall:
        ap.error("the scripts folder %s lacks %s" % (args.scripts_dir, ", ".join(missing)))
    args.scripts_head = None
    if not args.uninstall:
        args.scripts_head, why = checkout_head(args.scripts_dir)
        if why:
            ap.error("the scripts folder %s must be a clean checkout of main (the live clone, %s): %s"
                     % (args.scripts_dir, LIVE_CLONE, why))
    return args


def what_failed(e: Exception) -> str:
    """A failed step in a line: the tool that timed out (its name only, never the command's
    arguments, so never a token), or the error and its path when the error names one."""
    if isinstance(e, subprocess.TimeoutExpired):
        cmd = e.cmd if isinstance(e.cmd, (list, tuple)) else [e.cmd]
        return "%s did not finish within %s s" % (os.path.basename(str(cmd[0])), e.timeout)
    name = getattr(e, "filename", None)
    return e.__class__.__name__ + (" on %s" % name if name else "")


def main(argv=None) -> int:
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if args.uninstall:
        try:
            uninstall(args)
        except (OSError, subprocess.TimeoutExpired) as e:
            print("usage-mac-install: a step failed: %s" % what_failed(e))
            return 3
        return 0
    text = plan(args)
    d = digest(text)
    if not args.apply:
        print("usage-ledger Mac install: DRY RUN, nothing changed\n")
        print(text)
        print("Now:")
        try:
            print("  " + token_status(args))
            for line in waiting_status(args):
                print("  " + line)
        except (OSError, subprocess.TimeoutExpired) as e:
            print("usage-mac-install: a check could not finish: %s; no digest given" % what_failed(e))
            return 3
        print("\nPlan digest: %s" % d)
        print("To apply, run the same command with: --apply --expect %s" % d)
        return 0
    if args.expect != d:
        print("The plan is not the one with digest %s (it is %s): run the dry run again and read it." % (args.expect,
                                                                                                         d))
        return 4
    try:
        apply(args)
    except Failed as e:
        print("usage-mac-install: %s" % e)
        return 3
    except (OSError, subprocess.TimeoutExpired) as e:
        print("usage-mac-install: a step failed: %s" % what_failed(e))
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
