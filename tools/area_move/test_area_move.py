#!/usr/bin/env python3
"""Tests for area_move.py. Run them with SASE's own Python:

    "$(head -1 "$(which sase)" | cut -c3-)" tools/area_move/test_area_move.py [PART_OF_NAME]

Each test builds a home folder with a registered `gtd` project and local bare repos.
A fake `ssh` serves both owners from the same repos, as GitHub's redirects do, and
nothing here can reach the network. The code that decides is SASE's own.
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOOL = Path(__file__).resolve().with_name("area_move.py")
KEY = "gh_bbugyi200__gtd"
SIDECARS = ("agents", "attachments-private", "beads", "plans", "research")

FAKE_SSH = """\
#!/bin/sh
for last; do :; done
repo=$(printf %s "$last" | sed -E "s/^[^']*'([^/]*\\/)?([^']*)'$/\\2/")
case "$last" in
  git-upload-pack*) exec git-upload-pack "$FAKE_GITHUB/$repo" ;;
  git-receive-pack*) exec git-receive-pack "$FAKE_GITHUB/$repo" ;;
esac
exit 1
"""

FAKE_SASE = '#!/bin/sh\necho "$@" >> "$HOME/sase-calls"\n[ ! -e "$HOME/sase-fails" ]\n'

FAKE_GH = """\
import fcntl, json, os, re, sys
path = os.environ["GH_STATE"]
lock = open(path + ".lock", "w")
fcntl.flock(lock, fcntl.LOCK_EX)
state = json.load(open(path))
url, args = sys.argv[2], sys.argv[3:]
state["calls"].append([url, *args])

def reply(value):
    json.dump(state, open(path, "w"))
    print(json.dumps(value))
    sys.exit(0)

def missing():
    json.dump(state, open(path, "w"))
    sys.exit("gh: Not Found (HTTP 404)")

def public(repo):
    return {k: repo[k] for k in ("id", "full_name", "visibility", "default_branch")}

def find(full_name):
    full_name = state["redirects"].get(full_name, full_name)
    return next((r for r in state["repos"] if r["full_name"] == full_name), None)

if match := re.fullmatch(r"repositories/(\\d+)", url):
    repo = next((r for r in state["repos"] if r["id"] == int(match[1])), None)
    reply(public(repo)) if repo else missing()
match = re.fullmatch(r"repos/([^/]+/[^/?]+)(?:/([^?]*))?(?:\\?(.*))?", url)
repo, rest = find(match[1]), match[2] or ""
if repo is None:
    missing()
if rest == "transfer":
    new = args[-1].removeprefix("new_owner=") + "/" + repo["full_name"].split("/")[1]
    if repo["full_name"] not in state.get("ignore", []):
        state["redirects"].pop(new, None)
        state["redirects"][repo["full_name"]] = new
        repo["full_name"] = new
    if state.get("lose_reply"):
        json.dump(state, open(path, "w"))
        sys.exit("gh: connection reset")
    reply({})
if rest == "branches":
    reply([{"name": k, "commit": {"sha": v}} for k, v in repo["branches"].items()])
if rest == "pulls":
    reply([])
if rest.startswith("compare/"):
    reply({"status": state.get("compare", "ahead")})
reply(public(repo))
"""


class Home:
    """A throwaway machine with one area, `gtd`, and one other project."""

    def __init__(self, base: Path) -> None:
        # The space is the one macOS has in ~/Library/Application Support.
        self.home = base / "home dir"
        self.github = base / "github"
        self.bin = base / "bin"
        for path in (self.home, self.github, self.bin):
            path.mkdir()
        for name, text in (("ssh", FAKE_SSH), ("sase", FAKE_SASE)):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)
        self.root = self.home / "Application Support" / "workspaces"
        (self.home / ".gitconfig").write_text(
            "[user]\n\tname = T\n\temail = t@example.com\n[init]\n\tdefaultBranch = main\n"
        )
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "SASE_WORKSPACE_ROOT": str(self.root),
            "FAKE_GITHUB": str(self.github),
            "GIT_SSH_COMMAND": f"'{self.bin / 'ssh'}'",
            "GIT_ALLOW_PROTOCOL": "ssh:file",
            "GIT_CONFIG_NOSYSTEM": "1",
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self.projects = self.home / ".sase" / "projects"
        self.primary = self.home / "projects" / "github" / "bbugyi200" / "gtd"
        self.other = self.home / "projects" / "github" / "acme" / "tool"
        self.old = self.root / "bbugyi200" / "gtd"
        self.new = self.root / "bugyi-life" / "gtd"

        for name in ("gtd", *(f"gtd--{role}" for role in SIDECARS), "tool"):
            self.git("init", "-q", "--bare", str(self.github / f"{name}.git"))
            seed = base / "seed"
            self.git("init", "-q", str(seed))
            (seed / "file.txt").write_text(f"{name}\n")
            if name in ("gtd", "tool"):
                (seed / ".gitignore").write_text("/sase/repos/\n/.sase/\n")
                (seed / "sase").mkdir()
                (seed / "sase" / "sase.yml").write_text("is_sase_managed: true\n")
            self.git("add", "-A", cwd=seed)
            self.git("commit", "-qm", "seed", cwd=seed)
            self.git("push", "-q", str(self.github / f"{name}.git"), "main", cwd=seed)
            shutil.rmtree(seed)

        self.clone("bbugyi200/gtd", self.primary)
        self.clone("acme/tool", self.other)
        self.project(KEY, "gtd", self.primary)
        self.project("gh_acme__tool", "tool", self.other)
        write(
            self.primary / ".sase" / "sdd-store.json",
            {
                "schema_version": 3,
                "storage": "sidecar_repos",
                "provider": "github",
                "host": "github.com",
                "discovery": "found",
                "probed_at": "2026-12-27T14:24:30Z",
                "sidecars": {
                    role: {
                        "repo": f"bbugyi200/gtd--{role}",
                        "remote_url": f"git@github.com:bbugyi200/gtd--{role}.git",
                    }
                    for role in SIDECARS
                },
            },
        )
        for role in ("beads", "plans", "research"):
            self.clone(f"bbugyi200/gtd--{role}", self.primary / "sase/repos" / role)
        for role in ("agents", "beads", "plans"):
            self.clone(f"bbugyi200/gtd--{role}", self.projects / KEY / "repos" / role)
        self.store = self.projects / KEY / "repos" / "attachments-private"
        self.clone("bbugyi200/gtd--attachments-private", self.store, "--bare")
        self.workspaces("bbugyi200/gtd", self.primary, self.old, (10, 11))
        self.workspaces("acme/tool", self.other, self.root / "acme" / "tool", (10,))
        for num in (10, 11):
            for role in ("beads", "plans"):
                where = self.old / f"gtd_{num}" / "sase/repos" / role
                self.clone(f"bbugyi200/gtd--{role}", where)
        external = self.root / "acme/tool/tool_10/sase/repos/external"
        self.by_project = external / "projects" / "gtd"
        self.by_ref = external / "gh" / "bbugyi200" / "gtd--research"
        self.clone("bbugyi200/gtd", self.by_project)
        self.clone("bbugyi200/gtd--research", self.by_ref)

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def clone(self, repo: str, where: Path, *args: str) -> None:
        where.parent.mkdir(parents=True, exist_ok=True)
        self.git("clone", "-q", *args, f"git@github.com:{repo}.git", str(where))

    def project(self, key: str, name: str, primary: Path, extra: str = "") -> None:
        path = self.projects / key / f"{key}.sase"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{extra}\n\nWORKSPACE_DIR: {primary}/\nPROJECT_NAME: {name}\n")

    def workspaces(
        self, key: str, primary: Path, root: Path, nums: tuple[int, ...]
    ) -> None:
        def entry(path: Path, kind: str, role: str) -> dict[str, object]:
            return {
                "checkout_dir": f"{path}/" if kind == "git-clone" else str(path),
                "materialization": kind,
                "role": role,
                "created_at": 1.0,
                "last_used_at": time.time(),
                "pinned": kind == "primary",
                "generation": 0,
            }

        rows = {"0": entry(primary, "primary", "primary")}
        for num in nums:
            checkout = root / f"{primary.name}_{num}"
            self.clone(key, checkout)
            rows[str(num)] = entry(checkout, "git-clone", "claim")
            write(
                checkout / ".sase" / "checkout.json",
                {
                    "primary_workspace_dir": str(primary),
                    "project_key": key,
                    "project_name": primary.name,
                    "registry_path": str(root / "registry.json"),
                    "schema_version": 1,
                    "workspace_num": num,
                },
            )
        write(
            root / "registry.json",
            {
                "schema_version": 1,
                "project_key": key,
                "primary_workspace_dir": str(primary),
                "workspaces": rows,
            },
        )

    def run(
        self, *args: str, code: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        start = [sys.executable, "-c", code] if code else [sys.executable, str(TOOL)]
        return subprocess.run(
            [*start, *args], env=self.env, capture_output=True, text=True
        )

    def tool(self, command: str, *args: str) -> subprocess.CompletedProcess[str]:
        if command == "rollback" or "--apply" in args:
            args = ("--sase", str(self.bin / "sase"), "--timeout", "0", *args)
        return self.run(command, "gtd", *args)

    def origin(self, clone: Path) -> str:
        return self.git("config", "remote.origin.url", cwd=clone)

    def snapshot(self) -> dict[str, str]:
        """Read everything a switch may change."""
        found = {}
        for top in (self.primary, self.other, self.root, self.projects):
            for folder, dirs, files in os.walk(top):
                for name in files:
                    path = Path(folder) / name
                    if name in ("registry.json", "checkout.json", "sdd-store.json") or (
                        name == "config"
                        and (folder.endswith(".git") or "HEAD" in files)
                    ):
                        found[str(path)] = path.read_text()
                dirs[:] = [d for d in dirs if d not in ("objects", "hooks", "refs")]
        for path in (self.root / "bbugyi200" / "gtd", self.root / "bugyi-life" / "gtd"):
            found[f"kind {path}"] = f"{path.is_symlink()} {path.is_dir()}"
        return found


def write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True))


class Case(unittest.TestCase):
    def setUp(self) -> None:
        base = Path(tempfile.mkdtemp(prefix="area-move-"))
        self.addCleanup(shutil.rmtree, base)
        self.base = Path(os.path.realpath(base))

    def passes(self, done: subprocess.CompletedProcess[str], code: int = 0) -> str:
        self.assertEqual(done.returncode, code, f"\n{done.stdout}\n{done.stderr}")
        return done.stdout + done.stderr


class SwitchTest(Case):
    def setUp(self) -> None:
        super().setUp()
        self.home = Home(self.base)

    def test_preview_changes_nothing(self) -> None:
        before = self.home.snapshot()
        out = self.passes(self.home.tool("switch"))
        self.assertIn(
            "SUMMARY gtd: preview only, 15 clones to repoint, 0 problems", out
        )
        self.assertEqual(self.home.snapshot(), before)
        self.assertFalse((self.home.home / "sase-calls").exists())

    def test_switch_keeps_workspaces_work_and_identity(self) -> None:
        home = self.home
        work = home.old / "gtd_10"
        (work / "file.txt").write_text("stashed\n")
        home.git("stash", "push", "-qm", "only copy", cwd=work)
        (work / "file.txt").write_text("uncommitted\n")
        (work / "untracked.txt").write_text("new\n")
        home.git("branch", "local-only", cwd=work)
        listing = (
            "import sys, json; from sase.workspace_provider.inventory import *; "
            + (
                "print(sorted((r.workspace_num, r.exists) for r in "
                "collect_workspace_inventory(project='gtd').records))"
            )
        )
        listed = self.passes(home.run(code=listing))
        self.assertIn("(11, True)", listed)

        out = self.passes(home.tool("switch", "--apply"))
        self.assertIn("0 at the wrong owner, 1 left alone, 0 newly broken", out)
        self.assertEqual(self.passes(home.run(code=listing)), listed)

        moved = home.new / "gtd_10"
        self.assertTrue(home.old.is_symlink())
        self.assertTrue(work.samefile(moved))
        self.assertEqual((moved / "file.txt").read_text(), "uncommitted\n")
        self.assertEqual((moved / "untracked.txt").read_text(), "new\n")
        self.assertEqual(home.git("show", "stash@{0}:file.txt", cwd=moved), "stashed")
        self.assertIn("local-only", home.git("branch", cwd=moved))
        registry = (home.new / "registry.json").read_text()
        self.assertNotIn("bbugyi200/gtd/", registry)
        self.assertIn('"project_key": "bugyi-life/gtd"', registry)

        self.assertEqual(
            home.origin(home.by_project), "git@github.com:bugyi-life/gtd.git"
        )
        self.assertEqual(
            home.origin(home.by_ref), "git@github.com:bbugyi200/gtd--research.git"
        )
        self.assertEqual(
            home.origin(home.store),
            "git@github.com:bugyi-life/gtd--attachments-private.git",
        )
        store = (home.primary / ".sase" / "sdd-store.json").read_text()
        self.assertNotIn("bbugyi200", store)
        self.assertIn("2026-12-27T14:24:30Z", store)
        self.assertEqual((home.home / "sase-calls").read_text(), "scheduler restart\n")

        home.git("stash", "-q", cwd=moved)
        home.git("commit", "-q", "--allow-empty", "-m", "after", cwd=moved)
        home.git("push", "-q", "origin", "HEAD:main", cwd=moved)

    def test_push_urls_extra_remotes_and_url_forms(self) -> None:
        home, clone = self.home, self.home.old / "gtd_11" / "sase/repos/plans"
        push = "ssh://git@github.com/bbugyi200/gtd--plans.git"
        home.git("config", "--add", "remote.origin.pushurl", push, cwd=clone)
        others = {
            "web": "https://github.com/bbugyi200/gtd--plans",
            "nut": "git@github.com:bbugyi200/nut.git",
            "near": "git@github.com:bbugyi200/gtd--plans-old.git",
        }
        for name, url in others.items():
            home.git("remote", "add", name, url, cwd=clone)
        self.passes(home.tool("switch", "--apply"))

        def url(key: str) -> str:
            return home.git("config", key, cwd=clone)

        self.assertEqual(
            url("remote.origin.pushurl"), push.replace("bbugyi200", "bugyi-life")
        )
        self.assertEqual(
            url("remote.web.url"), "https://github.com/bugyi-life/gtd--plans"
        )
        self.assertEqual(url("remote.nut.url"), others["nut"])
        self.assertEqual(url("remote.near.url"), others["near"])

    def restored(self, before: dict[str, str]) -> None:
        after = self.home.snapshot()
        # Paths recorded while the switch was in place still work through this link.
        self.assertTrue(
            self.home.new.is_symlink() and self.home.new.samefile(self.home.old)
        )
        link = f"kind {self.home.new}"
        self.assertEqual(set(after), set(before))
        for path in set(before) - {link}:
            same = json.loads if path.endswith(".json") else str
            self.assertEqual(same(after[path]), same(before[path]), path)

    def test_rollback_restores_everything(self) -> None:
        before = self.home.snapshot()
        self.passes(self.home.tool("switch", "--apply"))
        self.assertNotEqual(self.home.snapshot(), before)
        self.passes(self.home.tool("rollback"))
        self.restored(before)
        self.assertIn(
            "no switch to roll back", self.passes(self.home.tool("rollback"), 2)
        )
        # A later switch starts from a new backup.
        self.passes(self.home.tool("switch", "--apply"))

    def test_switch_twice_is_harmless(self) -> None:
        self.passes(self.home.tool("switch", "--apply"))
        before = self.home.snapshot()
        self.passes(self.home.tool("switch", "--apply"))
        self.assertEqual(self.home.snapshot(), before)

    def interrupt(self, where: str) -> None:
        """Kill a switch just as it reaches one step."""
        code = "\n".join(
            (
                "import os, sys",
                f"sys.path.insert(0, {str(TOOL.parent)!r})",
                "import area_move",
                "def die(*args, **kwargs):",
                "    os._exit(9)",
                where,
                "sys.exit(area_move.main())",
            )
        )
        done = self.home.run(
            *("switch", "gtd", "--apply", "--timeout", "0"),
            *("--sase", str(self.home.bin / "sase")),
            code=code,
        )
        self.passes(done, 9)

    STEPS = {
        "backup": "area_move.Area.move_folder = die",
        "link": "area_move.Path.symlink_to = die",
        "registry": "area_move.Area.update_registry = die",
        "first remote": "area_move.set_url = die",
        "later remotes": (
            "real, calls = area_move.set_url, []\n"
            "def third(*args):\n"
            "    calls.append(args)\n"
            "    die() if len(calls) > 3 else real(*args)\n"
            "area_move.set_url = third"
        ),
        "store": "area_move.Area.update_store = die",
        "check": "area_move.fresh_check = die",
    }

    def finish_after(self, step: str) -> None:
        self.interrupt(self.STEPS[step])
        self.passes(self.home.tool("switch", "--apply"))
        self.passes(self.home.tool("check"))

    def roll_back_after(self, step: str) -> None:
        before = self.home.snapshot()
        self.interrupt(self.STEPS[step])
        self.passes(self.home.tool("rollback"))
        self.restored(before)

    def test_failed_scheduler_restart_is_retried(self) -> None:
        flag = self.home.home / "sase-fails"
        flag.touch()
        self.assertIn(
            "did not restart", self.passes(self.home.tool("switch", "--apply"), 1)
        )
        flag.unlink()
        self.passes(self.home.tool("switch", "--apply"))

    def busy(self, reason: str) -> None:
        before = self.home.snapshot()
        out = self.passes(self.home.tool("switch", "--apply"), 75)
        self.assertIn(reason, out)
        self.assertEqual(self.home.snapshot(), before)
        self.assertFalse((self.home.home / "sase-calls").exists())

    def test_gives_up_while_a_workspace_is_in_use(self) -> None:
        claim = f"RUNNING:\n  #10 | {os.getpid()} | ace(run)-1 | {KEY} | 20261229130929"
        self.home.project(KEY, "gtd", self.home.primary, claim)
        self.busy("workspace #10 is in use")

    def test_gives_up_while_pages_are_waiting_to_publish(self) -> None:
        outbox = self.home.projects / KEY / "agents-publication-outbox.json"
        write(outbox, {"schema_version": 8, "items": [{"created_at": time.time()}]})
        self.busy("1 agent pages are waiting to publish")

    def test_gives_up_while_the_publisher_works(self) -> None:
        lock = self.home.projects / KEY / "repos/agents/.git/sase-agents-sync.lock"
        with open(lock, "w") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            self.busy("SASE is publishing right now")

    def test_waiting_agents_and_stuck_pages_do_not_block(self) -> None:
        claim = f"RUNNING:\n  #0 | {os.getpid()} | ace(run)-1 | {KEY} | 20261229130929"
        self.home.project(KEY, "gtd", self.home.primary, claim)
        outbox = self.home.projects / KEY / "agents-publication-outbox.json"
        write(
            outbox, {"schema_version": 8, "items": [{"created_at": time.time() - 7200}]}
        )
        self.passes(self.home.tool("switch", "--apply"))

    def test_workspace_held_for_an_approval_still_resolves(self) -> None:
        gone = subprocess.Popen(["true"])
        gone.wait()
        claim = f"RUNNING:\n  #10 | {gone.pid} | ace-gate | {KEY} | 20261229130929"
        self.home.project(KEY, "gtd", self.home.primary, claim)
        # The finished agent recorded this path, and the approval looks it up.
        path = str(self.home.old / "gtd_10")
        code = textwrap.dedent(
            f"""\
            from sase.workspace_provider.lookup import resolve_consistent_workspace_pair
            from sase.workspace_provider.push_guard import require_push_identity
            from sase.running_field import get_claimed_workspaces, get_workspace_directory
            print(resolve_consistent_workspace_pair({str(self.home.primary)!r}, {path!r}, 0))
            require_push_identity({path!r})
            spec = {str(self.home.projects / KEY / (KEY + ".sase"))!r}
            print([claim.workspace_num for claim in get_claimed_workspaces(spec)])
            print(get_workspace_directory({KEY!r}, 10))
            """
        )
        self.passes(self.home.run(code=code))
        self.passes(self.home.tool("switch", "--apply"))
        pair, claims, folder = self.passes(self.home.run(code=code)).splitlines()[-3:]
        self.assertIn("gtd_10', 10)", pair)
        self.assertEqual(claims, "[10]")
        self.assertTrue(Path(folder).samefile(self.home.new / "gtd_10"))

    def refused(self, reason: str, *args: str) -> None:
        before = self.home.snapshot()
        self.assertIn(
            reason, self.passes(self.home.tool("switch", "--apply", *args), 2)
        )
        self.assertIn(reason, self.passes(self.home.tool("switch", *args), 2))
        self.assertEqual(self.home.snapshot(), before)

    def test_refuses_a_clone_it_cannot_classify(self) -> None:
        stray = self.home.other.parent / "stray"
        self.home.clone("bbugyi200/gtd--plans", stray)
        self.refused("cannot classify")
        self.passes(self.home.tool("switch", "--apply", "--leave", str(stray)))
        self.assertIn("bbugyi200", self.home.origin(stray))

    def test_refuses_a_new_folder_with_workspaces(self) -> None:
        (self.home.new / "gtd_10").mkdir(parents=True)
        self.refused("already holds workspaces")

    def test_replaces_an_empty_new_folder(self) -> None:
        write(self.home.new / "registry.json", {"workspaces": {"0": {}}})
        self.passes(self.home.tool("switch", "--apply"))
        self.assertTrue((self.home.new / "gtd_10").is_dir())

    def test_refuses_a_conflicting_projects_entry(self) -> None:
        config = self.home.home / ".config" / "sase" / "sase.yml"
        config.parent.mkdir(parents=True)
        config.write_text("projects:\n  gtd:\n    repo: gh:bbugyi200/gtd\n")
        self.refused("the `projects:` entry gtd still names bbugyi200")
        config.write_text("projects:\n  gtd:\n    repo: gh:bugyi-life/gtd\n")
        self.passes(self.home.tool("switch", "--apply"))

    def test_leaves_a_disabled_project_alone(self) -> None:
        key = "gh_bbugyi200__gtd-old"
        gone = self.home.primary.with_name("gtd-old")
        self.home.project(key, "gtd-old", gone, "PROJECT_STATE: disabled")
        hidden = self.home.projects / key / "repos" / "plans"
        self.home.clone("bbugyi200/gtd--plans", hidden)
        self.assertIn(
            "disabled project", self.passes(self.home.tool("switch", "--apply"))
        )
        self.assertIn("bbugyi200", self.home.origin(hidden))

    def test_area_without_workspaces(self) -> None:
        shutil.rmtree(self.home.old)
        self.passes(self.home.tool("switch", "--apply"))
        self.assertFalse(self.home.new.exists())

    def test_check_finds_a_clone_left_behind(self) -> None:
        self.passes(self.home.tool("switch", "--apply"))
        clone = self.home.new / "gtd_11"
        url = "git@github.com:bbugyi200/gtd.git"
        self.home.git("config", "remote.origin.url", url, cwd=clone)
        out = self.passes(self.home.tool("check"), 1)
        self.assertIn("still names bbugyi200", out)
        self.assertIn("SASE refuses pushes", out)


for _step in SwitchTest.STEPS:
    for _verb in ("finish", "roll_back"):

        def _test(self: SwitchTest, verb: str = _verb, step: str = _step) -> None:
            getattr(self, f"{verb}_after")(step)

        _name = f"test_{_verb}_after_stopping_at_{_step.replace(' ', '_')}"
        setattr(SwitchTest, _name, _test)


class GitHubTest(Case):
    def setUp(self) -> None:
        super().setUp()
        self.state = self.base / "gh.json"
        names = ["gtd", *(f"gtd--{role}" for role in SIDECARS)]
        repos = [
            {
                "id": 100 + index,
                "full_name": f"bbugyi200/{name}",
                "visibility": "private",
                "default_branch": "main",
                "branches": {"main": f"{index:040d}"},
            }
            for index, name in enumerate(names)
        ]
        self.save({"repos": repos, "redirects": {}, "calls": []})
        script = self.base / "fake_gh.py"
        script.write_text(FAKE_GH)
        self.gh = self.base / "gh"
        self.gh.write_text(
            f"#!/bin/sh\nexec '{sys.executable}' -I -S '{script}' \"$@\"\n"
        )
        self.gh.chmod(0o755)

    def save(self, state: dict) -> None:
        self.state.write_text(json.dumps(state))

    def load(self) -> dict:
        return json.loads(self.state.read_text())

    def change(self, **values: object) -> None:
        self.save({**self.load(), **values})

    def run_tool(self, command: str, *args: str) -> subprocess.CompletedProcess[str]:
        if command == "transfer":
            args = ("--poll-interval", "0", "--poll-timeout", "0", *args)
        env = {**os.environ, "HOME": str(self.base), "GH_STATE": str(self.state)}
        return subprocess.run(
            [sys.executable, str(TOOL), command, "--gh", str(self.gh), *args],
            env=env,
            capture_output=True,
            text=True,
        )

    def transfers(self) -> int:
        return sum("transfer" in call[0] for call in self.load()["calls"])

    def test_record_transfer_compare_and_back(self) -> None:
        self.assertIn("6 private", self.passes(self.run_tool("record", "gtd")))
        self.assertIn(
            "already recorded", self.passes(self.run_tool("record", "gtd"), 2)
        )
        self.passes(self.run_tool("compare", "gtd"))
        self.passes(self.run_tool("compare", "gtd", "--moved"), 1)
        self.passes(self.run_tool("transfer", "gtd", "--dry-run"))
        self.assertEqual(self.transfers(), 0)
        self.passes(self.run_tool("transfer", "gtd"))
        self.assertEqual(self.transfers(), 6)
        out = self.passes(self.run_tool("compare", "gtd", "--moved"))
        self.assertIn("6 at bugyi-life, 0 at bbugyi200, 0 with problems", out)
        self.passes(self.run_tool("transfer", "gtd"))
        self.assertEqual(self.transfers(), 6)
        self.assertIn(
            "already belongs",
            self.passes(self.run_tool("record", "gtd", "--replace"), 1),
        )
        self.passes(self.run_tool("transfer", "gtd", "--back"))
        self.assertIn("6 at bbugyi200", self.passes(self.run_tool("compare", "gtd")))

    def test_transfer_needs_a_record_and_a_free_name(self) -> None:
        self.assertIn(
            "run `record` first", self.passes(self.run_tool("transfer", "gtd"), 2)
        )
        self.passes(self.run_tool("record", "gtd"))
        state = self.load()
        clash = {**state["repos"][0], "id": 999, "full_name": "bugyi-life/gtd--plans"}
        self.change(repos=[*state["repos"], clash])
        self.assertIn(
            "is a different repo", self.passes(self.run_tool("transfer", "gtd"), 2)
        )
        self.assertEqual(self.transfers(), 0)

    def test_lost_reply_is_looked_up_and_not_resent(self) -> None:
        self.passes(self.run_tool("record", "gtd"))
        self.change(lose_reply=True)
        self.passes(self.run_tool("transfer", "gtd"))
        self.assertEqual(self.transfers(), 6)

    def test_transfer_stops_at_the_first_repo_that_does_not_move(self) -> None:
        self.passes(self.run_tool("record", "gtd"))
        self.change(ignore=["bbugyi200/gtd--agents"])
        self.assertIn("Stopped", self.passes(self.run_tool("transfer", "gtd"), 1))
        self.assertEqual(self.transfers(), 2)
        self.change(ignore=[])
        self.passes(self.run_tool("transfer", "gtd"))
        self.assertEqual(self.transfers(), 7)

    def test_compare_finds_each_kind_of_damage(self) -> None:
        self.passes(self.run_tool("record", "gtd"))
        self.passes(self.run_tool("transfer", "gtd"))
        good = self.load()

        def damage(expected: str, **values: object) -> None:
            self.save({**json.loads(json.dumps(good)), **values})
            self.assertIn(expected, self.passes(self.run_tool("compare", "gtd"), 1))

        def repos(**values: object) -> list[dict]:
            return [{**good["repos"][0], **values}, *good["repos"][1:]]

        damage("visibility changed", repos=repos(visibility="public"))
        damage("branch main is gone", repos=repos(branches={}))
        damage(
            "lost recorded commits",
            repos=repos(branches={"main": "f"}),
            compare="diverged",
        )
        damage("does not redirect", redirects={})
        squatter = {**good["repos"][0], "id": 999, "full_name": "bbugyi200/gtd"}
        rest = {k: v for k, v in good["redirects"].items() if k != "bbugyi200/gtd"}
        damage(
            "STOP: a different repo", repos=[*good["repos"], squatter], redirects=rest
        )

        self.save({**good, "repos": repos(branches={"main": "f", "new": "e"})})
        self.passes(self.run_tool("compare", "gtd"))

    def test_dev_cannot_go_back(self) -> None:
        self.assertIn(
            "forward", self.passes(self.run_tool("transfer", "dev", "--back"), 2)
        )


def run_all(workers: int, match: str) -> int:
    """Run each test in its own process, because most of the time goes to waiting."""
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules["__main__"])
    names = [test.id().removeprefix("__main__.") for group in suite for test in group]
    names = [name for name in names if match in name]

    def run(name: str) -> tuple[str, subprocess.CompletedProcess[str]]:
        command = [sys.executable, __file__, name]
        return name, subprocess.run(command, capture_output=True, text=True)

    failed = 0
    with ThreadPoolExecutor(workers) as pool:
        for name, done in pool.map(run, names):
            print("ok  " if done.returncode == 0 else "FAIL", name, flush=True)
            if done.returncode != 0:
                failed += 1
                print(done.stderr)
    print(f"{len(names)} tests, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    if sys.argv[1:2] and "." in sys.argv[1]:
        unittest.main()
    sys.exit(run_all(workers=6, match="".join(sys.argv[1:2])))
