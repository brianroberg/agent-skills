"""Tests for ``skills/usage-counter/scripts/usage_mac_install.py``: the Mac's install script for
the hourly poster (AGENTS.md runbook rule: a dry run that prints exactly what will change, one
yes in the form of the plan's digest, then apply and verify).

macOS is not here: launchctl and security are fakes that record their arguments
(tests/usage_fakes.py), HOME is a temporary folder, and the receiver is a fake on localhost.
What only the Mac can show is listed in the skill's SKILL.md.
"""

import ast
import json
import os
import plistlib
import re
import subprocess
import sys

import pytest

from tests import usage_fakes as fakes
from tests.conftest import SKILLS_DIR

SCRIPTS = SKILLS_DIR / "usage-counter" / "scripts"
SCRIPT = SCRIPTS / "usage_mac_install.py"
TOKEN = "synthetic-install-token-" + "d" * 30
MACHINE = "test-mac"
LABEL = "local.usage-ledger.poster"
LIVE = ".local/share/agent-skills-live"
GIT_ENV = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
           "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}


def git(root, *argv):
    return subprocess.run(["git", "-C", str(root), *argv], check=True, capture_output=True, text=True,
                          env=GIT_ENV).stdout.strip()


def make_clone(root):
    """A synthetic clone of this repo on main holding the three scripts, as the live clone is."""
    scripts = root / "skills" / "usage-counter" / "scripts"
    scripts.mkdir(parents=True)
    for name in ("usage_poster.py", "usage_counter.py", "statusline_logger.py"):
        (scripts / name).write_bytes((SCRIPTS / name).read_bytes())
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "synthetic live clone")
    return scripts


class Rig:
    def __init__(self, tmp_path):
        self.home = tmp_path / "home"
        self.home.mkdir()
        self.live = self.home / LIVE
        self.scripts = make_clone(self.live)  # the installer's default --scripts-dir (review I8)
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.data = self.home / ".local" / "share" / "usage-ledger"
        self.outbox = self.data / "outbox"
        self.receiver = fakes.FakeReceiver(MACHINE, token=TOKEN)
        self.security = fakes.fake_security(self.bin, TOKEN, MACHINE)
        self.launchctl = fakes.fake_launchctl(self.bin)
        self.plist = self.home / "Library" / "LaunchAgents" / f"{LABEL}.plist"

    def args(self, *extra, url=None):
        return ["--machine", MACHINE, "--receiver", url or self.receiver.url, "--outbox", str(self.outbox),
                "--data-dir", str(self.data), "--python", "/usr/bin/python3", "--launchctl", str(self.launchctl),
                "--security", str(self.security), *extra]

    def run(self, *extra, stdin=None, url=None):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *self.args(*extra, url=url)], input=stdin,
                              capture_output=True, text=True, timeout=120, check=False,
                              env={"PATH": "/usr/bin:/bin", "HOME": str(self.home)})

    def digest(self, *extra, url=None):
        r = self.run(*extra, url=url)
        assert r.returncode == 0, r.stdout + r.stderr
        return re.search(r"Plan digest: ([0-9a-f]{12})", r.stdout).group(1)

    def files(self):
        """Every file under HOME, the synthetic live clone left out."""
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*")
                      if p.is_file() and not str(p.relative_to(self.home)).startswith(LIVE))


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    r.receiver.close()


# ── the dry run ──


def test_the_dry_run_prints_the_plan_and_changes_nothing(rig):
    r = rig.run()
    assert r.returncode == 0, r.stderr
    out = r.stdout
    assert "DRY RUN" in out and "nothing changed" in out
    for shown in (str(rig.plist), str(rig.outbox), str(rig.data), "Library/Logs/usage-ledger/poster.log",
                  "keychain item: service usage-receiver, account test-mac (found)",
                  "-H @-", "--data-binary @<file>", rig.receiver.url + "/v1/files",
                  "Authorization: Bearer <token>", f"launchctl bootstrap gui/{os.getuid()} {rig.plist}",
                  "<key>StartInterval</key>", "<integer>3600</integer>"):
        assert shown in out, shown
    assert TOKEN not in out + r.stderr
    assert rig.files() == [] and rig.receiver.requests == [] and fakes.calls(rig.bin, "launchctl") == []
    assert fakes.calls(rig.bin, "security") == [f"find-generic-password -s usage-receiver -a {MACHINE}"]  # no -w


def test_the_plist_runs_the_poster_hourly_with_absolute_paths_and_no_token(rig):
    out = rig.run().stdout
    xml = out[out.index("<?xml"):out.index("</plist>") + len("</plist>")]
    job = plistlib.loads(xml.encode())
    assert job["Label"] == LABEL and job["StartInterval"] == 3600 and job["RunAtLoad"] is True
    assert job["ProgramArguments"] == [
        "/usr/bin/python3", "-I", str(rig.scripts / "usage_poster.py"), "--machine", MACHINE, "--receiver",
        rig.receiver.url, "--outbox", str(rig.outbox), "--data-dir", str(rig.data)]
    paths = [a for a in job["ProgramArguments"] if "/" in a and not a.startswith("http")]
    assert paths and all(os.path.isabs(a) for a in paths)
    assert job["StandardOutPath"] == job["StandardErrorPath"] == str(rig.home / "Library/Logs/usage-ledger/poster.log")
    assert TOKEN not in xml


def test_the_token_file_route_is_named_in_the_job(rig):
    tf = rig.home / "receiver-token"
    out = rig.run("--token-file", str(tf)).stdout
    xml = out[out.index("<?xml"):out.index("</plist>") + len("</plist>")]
    assert plistlib.loads(xml.encode())["ProgramArguments"][-2:] == ["--token-file", str(tf)]
    assert f"token file: {tf} (not there yet)" in out


def test_a_missing_keychain_item_is_shown_and_says_how_to_add_it(rig):
    fakes.fake_security(rig.bin, None, MACHINE)
    r = rig.run()
    assert r.returncode == 0 and "(NOT FOUND" in r.stdout
    # review I2: the hint ends with a bare -w, so security prompts and the token is on no command line,
    # and it says the token is the one the receiver issued (a new random one would get a 401)
    hint = next(x for x in r.stdout.splitlines() if "security add-generic-password" in x)
    assert f"security add-generic-password -U -s usage-receiver -a {MACHINE} -w " in hint + " "
    assert "openssl" not in r.stdout and "the receiver issued" in r.stdout


def test_files_already_waiting_are_counted_and_another_machines_are_flagged(rig):
    rig.outbox.mkdir(parents=True)
    (rig.outbox / "20261203T150000.000Z-0000000a.jsonl").write_bytes(fakes.transfer_file(MACHINE))
    (rig.outbox / "20261203T150001.000Z-0000000b.jsonl").write_bytes(fakes.transfer_file("other-name"))
    out = rig.run().stdout
    assert "2 file(s) waiting in the outbox" in out
    assert "WARNING: 1 waiting file(s) name another machine (other-name)" in out


def test_the_job_runs_the_live_clone_and_the_dry_run_names_its_head(rig):
    # review I8, as the assistant answered for Brian on 2026-12-04: the live clone, on main
    head = git(rig.live, "rev-parse", "--short=12", "HEAD")
    out = rig.run().stdout
    assert f"Scripts:      {rig.scripts} (main at {head})" in out


def _not_clean(rig, tmp_path, state):
    if state == "on another branch":
        git(rig.live, "checkout", "-q", "-b", "feature")
        return rig.scripts
    if state == "with a changed tracked file":
        (rig.scripts / "usage_poster.py").write_text("# changed\n")
        return rig.scripts
    if state == "in the plugin cache, no checkout":
        cache = tmp_path / ".claude" / "plugins" / "cache" / "agent-skills" / "0.3.7" / "scripts"
        cache.mkdir(parents=True)
        for n in ("usage_poster.py", "usage_counter.py", "statusline_logger.py"):
            (cache / n).write_text("")
        return cache


@pytest.mark.parametrize("state", ["on another branch", "with a changed tracked file", "in the plugin cache, no checkout"])
def test_a_scripts_folder_that_is_not_a_clean_checkout_of_main_is_refused(rig, tmp_path, state):
    scripts = _not_clean(rig, tmp_path, state)
    r = rig.run("--scripts-dir", str(scripts))
    assert r.returncode == 2 and "clean checkout of main" in r.stderr and rig.files() == []


def test_an_untracked_file_in_the_live_clone_is_not_a_change(rig):
    (rig.scripts / "__pycache__").mkdir()
    (rig.scripts / "__pycache__" / "x.pyc").write_bytes(b"")
    assert rig.run().returncode == 0


def test_the_dry_run_does_not_rewrite_the_live_clones_git_index(rig):
    # round-2 finding R2I4 (a regression from I8): git status refreshes the index's cached times
    index = rig.live / ".git" / "index"
    os.utime(index, (1, 1))
    touched = rig.scripts / "usage_poster.py"
    os.utime(touched, (touched.stat().st_atime, touched.stat().st_mtime + 10))
    assert rig.run().returncode == 0
    assert index.stat().st_mtime == 1


def test_a_pull_between_the_dry_run_and_apply_changes_the_digest(rig):
    d = rig.digest()
    (rig.live / "README.md").write_text("a newer main\n")
    git(rig.live, "add", "-A")
    git(rig.live, "commit", "-q", "-m", "newer")
    assert rig.run("--apply", "--expect", d).returncode == 4 and not rig.plist.exists()


def test_a_scripts_folder_without_the_scripts_is_refused(rig, tmp_path):
    r = rig.run("--scripts-dir", str(tmp_path))
    assert r.returncode == 2 and "usage_poster.py" in r.stderr


@pytest.mark.parametrize("bad", [["--outbox", "relative/outbox"], ["--machine", "bad name"],
                                 ["--receiver", "not-a-url"], ["--apply"], ["--apply", "--uninstall"]])
def test_bad_arguments_exit_2_and_change_nothing(rig, bad):
    r = rig.run(*bad)
    assert r.returncode == 2 and rig.files() == []


# ── apply ──


def test_the_dry_run_refuses_plain_http_off_the_tailnet_and_takes_https(rig):
    # review P4: http only to loopback, *.ts.net or 100.64.0.0/10
    r = rig.run(url="http://192.168.1.10:8000")
    assert r.returncode == 2 and "https://" in r.stderr and rig.files() == []
    assert rig.run(url="https://receiver.example.com").returncode == 0
    assert rig.run(url="http://100.100.1.2:8000").returncode == 0


def test_apply_with_another_digest_changes_nothing(rig):
    r = rig.run("--apply", "--expect", "000000000000")
    assert r.returncode == 4 and "dry run again" in r.stdout + r.stderr
    assert rig.files() == [] and rig.receiver.requests == [] and fakes.calls(rig.bin, "launchctl") == []


def _changed(rig, tmp_path, what):
    """(the dry run's extra arguments, apply's) differing in one argument the job depends on."""
    if what == "--scripts-dir":
        return [], ["--scripts-dir", str(make_clone(tmp_path / "other-clone"))]
    if what == "--token-file":
        return [], ["--token-file", str(rig.home / "token")]
    return [], [what, {"--receiver": rig.receiver.url + "/other", "--outbox": str(rig.data / "elsewhere"),
                       "--data-dir": str(rig.home / "other-data"), "--python": "/usr/local/bin/python3"}[what]]


@pytest.mark.parametrize("what", ["--receiver", "--outbox", "--data-dir", "--token-file", "--scripts-dir", "--python"])
def test_the_digest_binds_every_argument_the_job_depends_on(rig, tmp_path, what):
    # review I1: a dry run with one value, then apply with another, must be refused (exit 4)
    dry, applied = _changed(rig, tmp_path, what)
    d = rig.digest(*dry)
    argv = rig.args(*applied, "--apply", "--expect", d)
    if what == "--receiver":  # rig.args puts its own --receiver first; argparse keeps the last one
        argv = [a if a != rig.receiver.url else rig.receiver.url + "/other" for a in rig.args("--apply", "--expect", d)]
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), *argv], capture_output=True, text=True, timeout=120,
                       check=False, env={"PATH": "/usr/bin:/bin", "HOME": str(rig.home)})
    assert r.returncode == 4, r.stdout + r.stderr
    assert rig.receiver.requests == [] and fakes.calls(rig.bin, "launchctl") == [] and not rig.plist.exists()


def test_apply_posts_a_test_file_then_installs_and_verifies_the_job(rig):
    d = rig.digest()
    r = rig.run("--apply", "--expect", d)
    assert r.returncode == 0, r.stdout + r.stderr
    (req,) = rig.receiver.requests
    head = json.loads(req["body"].decode().splitlines()[0])
    assert head["kind"] == "header" and head["records"] == 0 and head["producer"] == "usage-mac-install"
    assert head["machine"] == MACHINE and req["auth"] == f"Bearer {TOKEN}"
    assert "test post: 201, stored as test-mac/" in r.stdout
    uid = os.getuid()
    assert fakes.calls(rig.bin, "launchctl") == [f"bootout gui/{uid}/{LABEL}", f"bootstrap gui/{uid} {rig.plist}",
                                                 f"print gui/{uid}/{LABEL}"]
    assert plistlib.loads(rig.plist.read_bytes())["Label"] == LABEL
    assert (rig.plist.stat().st_mode & 0o777) == 0o644
    assert rig.outbox.is_dir() and (rig.home / "Library/Logs/usage-ledger").is_dir()
    assert not [f for f in rig.files() if ".install-test" in f or f.startswith(str(rig.outbox))]
    assert TOKEN not in r.stdout + r.stderr


@pytest.mark.parametrize("script,expect", [([401], "401"), ([503], "503"),
                                           ([(201, {"stored": "test-mac/x.jsonl", "sha256": "0" * 64})], "SHA-256"),
                                           ([(201, {"stored": "other/x.jsonl"})], "another machine")])
def test_a_failed_test_post_installs_nothing(rig, script, expect):
    d = rig.digest()
    rig.receiver.script = list(script)
    if script == [(201, {"stored": "other/x.jsonl"})]:
        rig.receiver.script = []
        rig.receiver.machine = "other"
    r = rig.run("--apply", "--expect", d)
    assert r.returncode == 3 and expect in r.stdout + r.stderr
    assert TOKEN not in r.stdout + r.stderr  # review P6
    assert not [f for f in rig.files() if "LaunchAgents" in f] and fakes.calls(rig.bin, "launchctl") == []


def test_an_unreachable_receiver_installs_nothing(rig):
    url = "http://127.0.0.1:9"
    d = rig.digest(url=url)
    r = rig.run("--apply", "--expect", d, url=url)
    assert r.returncode == 3 and not rig.plist.exists()


def test_apply_without_a_token_installs_nothing(rig):
    fakes.fake_security(rig.bin, None, MACHINE)
    d = rig.digest()
    r = rig.run("--apply", "--expect", d)
    assert r.returncode == 3 and "keychain" in r.stdout + r.stderr and not rig.plist.exists()
    assert rig.receiver.requests == []


def test_a_failed_bootstrap_is_reported(rig):
    fakes.fake_launchctl(rig.bin, fail_on="bootstrap")
    d = rig.digest()
    r = rig.run("--apply", "--expect", d)
    assert r.returncode == 3 and "bootstrap" in r.stdout + r.stderr


def test_a_bootstrap_that_fails_while_the_old_copy_is_still_going_is_tried_again(rig):
    """On a reinstall, bootout returns before launchd has let the old job go, and a bootstrap at
    once can fail; it is tried again after a second."""
    fakes.write_exe(rig.launchctl, f"""
printf '%s\\n' "$*" >> "{rig.bin}/launchctl.calls"
if [ "$1" = bootstrap ] && [ ! -e "{rig.bin}/bootstrap.once" ]; then touch "{rig.bin}/bootstrap.once"; exit 5; fi
exit 0
""")
    r = rig.run("--apply", "--expect", rig.digest())
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c.split()[0] for c in fakes.calls(rig.bin, "launchctl")] == ["bootout", "bootstrap", "bootstrap", "print"]


def test_the_token_can_come_from_stdin_into_a_0600_file(rig):
    tf = rig.home / ".local" / "share" / "usage-ledger" / "receiver-token"
    d = rig.digest("--token-file", str(tf), "--token-stdin")
    r = rig.run("--token-file", str(tf), "--token-stdin", "--apply", "--expect", d, stdin=TOKEN + "\n")
    assert r.returncode == 0, r.stdout + r.stderr
    assert tf.read_text() == TOKEN + "\n" and (tf.stat().st_mode & 0o777) == 0o600
    assert TOKEN not in r.stdout + r.stderr


def test_a_token_from_stdin_never_replaces_a_different_saved_one(rig):
    tf = rig.home / "receiver-token"
    tf.write_text("synthetic-other-token-" + "e" * 30 + "\n")
    tf.chmod(0o600)
    d = rig.digest("--token-file", str(tf), "--token-stdin")
    r = rig.run("--token-file", str(tf), "--token-stdin", "--apply", "--expect", d, stdin=TOKEN + "\n")
    assert r.returncode == 3 and "already holds a different token" in r.stdout
    assert tf.read_text().startswith("synthetic-other-token-") and not rig.plist.exists() and not rig.receiver.requests


def test_a_token_from_stdin_is_saved_only_once_the_test_post_takes_it(rig):
    # review I4: a wrong token used to be saved before the test post, and its 401 then left a file
    # that refused the right token on the next try
    tf = rig.home / "receiver-token"
    d = rig.digest("--token-file", str(tf), "--token-stdin")
    wrong = "synthetic-wrong-token-" + "a" * 30
    r = rig.run("--token-file", str(tf), "--token-stdin", "--apply", "--expect", d, stdin=wrong + "\n")
    assert r.returncode == 3 and "401" in r.stdout and not tf.exists() and not rig.plist.exists()
    r = rig.run("--token-file", str(tf), "--token-stdin", "--apply", "--expect", d, stdin=TOKEN + "\n")
    assert r.returncode == 0, r.stdout + r.stderr
    assert tf.read_text() == TOKEN + "\n" and (tf.stat().st_mode & 0o777) == 0o600


def _installer_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("usage_mac_install_inproc", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_a_token_typed_at_a_terminal_is_asked_for_without_echo(tmp_path, monkeypatch):
    # review I5: on a terminal, readline() showed no prompt and echoed the pasted token
    import io
    m = _installer_module()

    class Terminal(io.StringIO):
        def isatty(self):
            return True

    asked = []
    monkeypatch.setattr(m.sys, "stdin", Terminal(""))
    monkeypatch.setattr("getpass.getpass", lambda prompt="": asked.append(prompt) or TOKEN)
    assert m.token_from_stdin(str(tmp_path / "receiver-token")) == TOKEN
    assert asked and "token" in asked[0].lower()


def test_token_stdin_with_an_existing_file_open_to_others_is_refused_before_the_test_post(rig):
    # review R2I1 (a regression from I4): the same token in a 0644 file skipped read_token's mode
    # check, so the install succeeded and the job then refused the file every hour
    tf = rig.home / "receiver-token"
    tf.write_text(TOKEN + "\n")
    tf.chmod(0o644)
    d = rig.digest("--token-file", str(tf), "--token-stdin")
    r = rig.run("--token-file", str(tf), "--token-stdin", "--apply", "--expect", d, stdin=TOKEN + "\n")
    assert r.returncode == 3 and "0600" in r.stdout and "saved" not in r.stdout
    assert not rig.plist.exists() and rig.receiver.requests == []


def test_token_stdin_with_the_same_token_already_saved_says_nothing_was_saved(rig):
    tf = rig.home / "receiver-token"
    tf.write_text(TOKEN + "\n")
    tf.chmod(0o600)
    d = rig.digest("--token-file", str(tf), "--token-stdin")
    r = rig.run("--token-file", str(tf), "--token-stdin", "--apply", "--expect", d, stdin=TOKEN + "\n")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "saved the token" not in r.stdout and TOKEN not in r.stdout + r.stderr


def test_token_stdin_needs_a_token_file(rig):
    assert rig.run("--token-stdin").returncode == 2


# ── uninstall ──


def test_uninstall_boots_the_job_out_and_removes_the_plist_keeping_the_data(rig):
    rig.run("--apply", "--expect", rig.digest())
    (rig.outbox / "20261203T150000.000Z-0000000a.jsonl").write_bytes(fakes.transfer_file(MACHINE))
    r = rig.run("--uninstall")
    assert r.returncode == 0, r.stdout + r.stderr
    assert fakes.calls(rig.bin, "launchctl")[-1] == f"bootout gui/{os.getuid()}/{LABEL}"
    assert not rig.plist.exists() and (rig.outbox / "20261203T150000.000Z-0000000a.jsonl").exists()
    assert "security delete-generic-password -s usage-receiver -a test-mac" in r.stdout


def test_uninstall_when_nothing_is_installed_succeeds(rig):
    fakes.fake_launchctl(rig.bin, fail_on="bootout")
    assert rig.run("--uninstall").returncode == 0


def _uninstall_only(rig):
    """--uninstall with none of the install arguments (review I6)."""
    return subprocess.run([sys.executable, "-I", str(SCRIPT), "--uninstall", "--launchctl", str(rig.launchctl)],
                          capture_output=True, text=True, timeout=120, check=False,
                          env={"PATH": "/usr/bin:/bin", "HOME": str(rig.home)})


def test_uninstall_needs_no_install_arguments_and_names_what_the_job_used(rig):
    # review I6: the kept paths come from the plist, not from what is typed now
    assert rig.run("--apply", "--expect", rig.digest()).returncode == 0
    r = _uninstall_only(rig)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not rig.plist.exists()
    assert str(rig.outbox) in r.stdout and str(rig.data) in r.stdout
    assert str(rig.home / "Library/Logs/usage-ledger") in r.stdout
    assert f"security delete-generic-password -s usage-receiver -a {MACHINE}" in r.stdout


def test_uninstall_of_a_token_file_install_keeps_the_file_and_names_no_keychain_item(rig):
    tf = rig.home / "receiver-token"
    tf.write_text(TOKEN + "\n")
    tf.chmod(0o600)
    assert rig.run("--token-file", str(tf), "--apply", "--expect", rig.digest("--token-file", str(tf))).returncode == 0
    r = _uninstall_only(rig)
    assert r.returncode == 0 and str(tf) in r.stdout and "keychain" not in r.stdout and tf.exists()


@pytest.mark.parametrize("shape", ["truncated", "arguments an integer", "arguments a dict", "a true for a path"])
def test_uninstall_boots_the_job_out_and_removes_a_malformed_plist(rig, shape):
    # round-2 finding R2I2 (a regression from I6): a bad plist raised before bootout
    rig.plist.parent.mkdir(parents=True)
    good = {"Label": LABEL, "ProgramArguments": ["/usr/bin/python3", "-I", "/x/usage_poster.py", "--machine", MACHINE]}
    if shape == "truncated":
        rig.plist.write_bytes(plistlib.dumps(good)[:60])
    else:
        args = {"arguments an integer": 7, "arguments a dict": {"--outbox": "/x"},
                "a true for a path": ["/usr/bin/python3", "--token-file", True]}[shape]
        rig.plist.write_bytes(plistlib.dumps(dict(good, ProgramArguments=args)))
    r = _uninstall_only(rig)
    assert r.returncode == 0, r.stdout + r.stderr
    assert fakes.calls(rig.bin, "launchctl") == [f"bootout gui/{os.getuid()}/{LABEL}"] and not rig.plist.exists()
    assert "True" not in r.stdout


def test_uninstall_reports_the_bootout_exit_code(rig):
    fakes.fake_launchctl(rig.bin, fail_on="bootout")
    r = _uninstall_only(rig)
    assert r.returncode == 0 and "exit 1" in r.stdout


@pytest.mark.parametrize("error,shown", [
    (subprocess.TimeoutExpired(["/bin/launchctl", "bootstrap"], 60), "launchctl"),
    (PermissionError(13, "Permission denied", "/synthetic/LaunchAgents/x.plist"), "/synthetic/LaunchAgents/x.plist"),
])
def test_a_step_that_times_out_or_cannot_write_exits_3_naming_it(rig, monkeypatch, capsys, error, shown):
    # review I7: TimeoutExpired escaped as a traceback (exit 1), and an OSError lost its path
    monkeypatch.setenv("HOME", str(rig.home))
    m = _installer_module()
    d = m.digest(m.plan(m.parse_args(rig.args())))

    def fail(args):
        raise error

    monkeypatch.setattr(m, "apply", fail)
    assert m.main(rig.args("--apply", "--expect", d)) == 3
    assert shown in capsys.readouterr().out


def test_a_dry_run_whose_keychain_check_times_out_exits_3(rig, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(rig.home))
    m = _installer_module()

    def hang(args):
        raise subprocess.TimeoutExpired(["/usr/bin/security", "find-generic-password"], 60)

    monkeypatch.setattr(m, "token_status", hang)
    assert m.main(rig.args()) == 3
    assert "security" in capsys.readouterr().out


def test_an_uninstall_whose_launchctl_times_out_exits_3_naming_it(rig, monkeypatch, capsys):
    # round-2 finding R2I3: I7's handling stopped short of uninstall
    monkeypatch.setenv("HOME", str(rig.home))
    m = _installer_module()

    def hang(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))

    monkeypatch.setattr(m.subprocess, "run", hang)
    assert m.main(["--uninstall", "--launchctl", "/bin/launchctl"]) == 3
    assert "launchctl did not finish" in capsys.readouterr().out


def test_the_test_post_header_carries_the_counters_format_version(rig):
    # round-2 finding R2C8: the installer's test file is the third producer of FORMAT.md headers
    import importlib.util
    spec = importlib.util.spec_from_file_location("usage_counter_for_format", SCRIPTS / "usage_counter.py")
    uc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(uc)
    assert rig.run("--apply", "--expect", rig.digest()).returncode == 0
    head = json.loads(rig.receiver.requests[0]["body"].decode().splitlines()[0])
    assert head["format"] == uc.FORMAT_VERSION and head["producer"] == "usage-mac-install"


def test_what_failed_names_the_tool_or_the_path_and_never_the_commands_arguments():
    # round-2 finding R2D1: pins the docstring's "never a token" (it prints the tool's name only)
    m = _installer_module()
    said = m.what_failed(subprocess.TimeoutExpired(["/usr/bin/curl", "-H", "Authorization: Bearer " + TOKEN], 150))
    assert said == "curl did not finish within 150 s" and TOKEN not in said
    assert m.what_failed(PermissionError(13, "denied", "/synthetic/x.plist")) == "PermissionError on /synthetic/x.plist"
    assert m.what_failed(OSError(28, "No space left on device")) == "OSError"  # no path to name


def test_installer_is_python_39_syntax_and_standard_library_only():
    src = SCRIPT.read_text()
    tree = ast.parse(src, feature_version=(3, 9))
    assert "from __future__ import annotations" in src
    for node in ast.walk(tree):
        names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                 else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
        for n in names:
            assert n.split(".")[0] in sys.stdlib_module_names or n in ("__future__", "usage_poster", "usage_counter"), n
    for bad in ("fromisoformat", "datetime.UTC", "strict="):
        assert bad not in src, bad
