#!/usr/bin/env python3
"""Move SASE area repos from the bbugyi200 account to the bugyi-life organization.

On GitHub (run where `gh` has the admin:org scope):

    area_move.py record [AREA ...]     save IDs, visibility and branch heads
    area_move.py transfer AREA         move one area's repos, one at a time
    area_move.py compare [AREA ...]    check live repos and old-name redirects

On each machine, with that machine's SASE Python (first line of `which sase`):

    area_move.py switch AREA           show the planned local changes
    area_move.py switch AREA --apply   make them, once the area is idle
    area_move.py check AREA            look for clones left behind or broken
    area_move.py rollback AREA         undo a switch

Run `switch --apply` and `rollback` from the area's checkout under
`sase agent hold run -T 3h -- ...`, so no new agent starts meanwhile. Both can be
rerun after an interruption. Neither touches files, branches or stashes.

Records and backups stay in ~/.local/state/area-move/ on this machine.

Exit codes: 0 fine, 1 a check failed, 2 refused with nothing changed, 75 still busy.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

OLD, NEW = "bbugyi200", "bugyi-life"
_ROLES = ("agents", "attachments-private", "beads", "plans", "research")
ROLES = {area: _ROLES for area in ("gtd", "body", "cash", "job", "love", "fleet")}
ROLES["dev"] = (*_ROLES, "attachments")

FAILED, REFUSED, BUSY = 1, 2, 75
POLL_SECONDS = 10.0
# Older requests are stuck, not in progress. They survive a switch unchanged.
FRESH_PUBLICATION_SECONDS = 30 * 60


class Refused(Exception):
    """Something is not as expected. Nothing was changed."""


class StillBusy(Exception):
    """The area did not go idle in time. Nothing was changed."""


def repo_names(area: str) -> list[str]:
    return [area, *(f"{area}--{role}" for role in ROLES[area])]


def state_dir() -> Path:
    path = Path.home() / ".local" / "state" / "area-move"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def now() -> str:
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_atomic(path: Path, text: str) -> None:
    """Replace *path* in one step, keeping its permissions."""
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, mode)
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise


def write_json(path: Path, value: Any) -> None:
    write_atomic(path, json.dumps(value, indent=2, sort_keys=True) + "\n")


# --- GitHub -----------------------------------------------------------------


class GhError(Exception):
    pass


class GitHub:
    def __init__(self, binary: str) -> None:
        self.binary = binary

    def api(self, path: str, *args: str) -> Any:
        """Return the reply, or None for a 404."""
        done = subprocess.run(
            [self.binary, "api", path, *args], capture_output=True, text=True
        )
        if done.returncode == 0:
            return json.loads(done.stdout) if done.stdout.strip() else {}
        if "HTTP 404" in done.stderr:
            return None
        raise GhError(f"{path}: {done.stderr.strip() or 'gh failed'}")

    def pages(self, path: str) -> list[Any]:
        rows: list[Any] = []
        for page in range(1, 1000):
            batch = self.api(f"{path}?per_page=100&page={page}") or []
            rows += batch
            if len(batch) < 100:
                break
        return rows

    def heads(self, full_name: str) -> dict[str, str]:
        rows = self.pages(f"repos/{full_name}/branches")
        return {row["name"]: row["commit"]["sha"] for row in rows}


def owner_of(repo: dict[str, Any]) -> str:
    return repo["full_name"].split("/", 1)[0]


def record_path() -> Path:
    return state_dir() / "record.json"


def load_record() -> dict[str, Any]:
    try:
        return json.loads(record_path().read_text())["repos"]
    except FileNotFoundError:
        return {}


def recorded(areas: list[str]) -> dict[str, dict[str, Any]]:
    record = load_record()
    names = [name for area in areas for name in repo_names(area)]
    missing = [name for name in names if name not in record]
    if missing:
        raise Refused(f"no record for {', '.join(missing)}; run `record` first")
    return {name: record[name] for name in names}


def cmd_record(args: argparse.Namespace) -> int:
    gh = GitHub(args.gh)
    record = load_record()
    names = [name for area in args.areas or ROLES for name in repo_names(area)]
    again = [name for name in names if name in record]
    if again and not args.replace:
        raise Refused(f"already recorded: {', '.join(again)} (use --replace)")

    def look(name: str) -> tuple[str, dict[str, Any] | None, list[str]]:
        repo = gh.api(f"repos/{OLD}/{name}")
        if repo is None:
            return name, None, ["not found"]
        if owner_of(repo) != OLD:
            return name, None, [f"already belongs to {owner_of(repo)}"]
        problems = []
        if gh.api(f"repos/{NEW}/{name}") is not None:
            problems.append(f"{NEW}/{name} already exists")
        pulls = gh.api(f"repos/{OLD}/{name}/pulls?state=open&per_page=1")
        if pulls:
            problems.append("has an open pull request")
        return (
            name,
            {
                "id": repo["id"],
                "owner": OLD,
                "visibility": repo["visibility"],
                "default_branch": repo["default_branch"],
                "branches": gh.heads(f"{OLD}/{name}"),
                "recorded_at": now(),
            },
            problems,
        )

    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(look, names))
    failed = False
    for name, entry, problems in rows:
        for problem in problems:
            print(f"PROBLEM {name}: {problem}")
            failed = True
        if entry is not None:
            record[name] = entry
    write_json(record_path(), {"version": 1, "repos": record})
    seen = Counter(entry["visibility"] for _, entry, _ in rows if entry)
    print(
        f"SUMMARY recorded {sum(seen.values())} of {len(names)} repos: "
        + ", ".join(f"{count} {kind}" for kind, count in sorted(seen.items()))
    )
    return FAILED if failed else 0


def compare_repo(gh: GitHub, name: str, was: dict[str, Any]) -> tuple[str, list[str]]:
    """Return the current owner and every difference from the record."""
    repo = gh.api(f"repositories/{was['id']}")
    if repo is None:
        return "", ["its recorded ID no longer resolves"]
    owner, problems = owner_of(repo), []
    if owner not in (OLD, NEW) or repo["full_name"] != f"{owner}/{name}":
        problems.append(f"is now called {repo['full_name']}")
    for key in ("visibility", "default_branch"):
        if repo[key] != was[key]:
            problems.append(f"{key} changed from {was[key]} to {repo[key]}")
    at_old_name = gh.api(f"repos/{OLD}/{name}")
    if at_old_name is None:
        problems.append("its old name does not redirect")
    elif at_old_name["id"] != was["id"]:
        problems.append("STOP: a different repo now exists at its old name")
    heads = gh.heads(repo["full_name"])
    for branch, sha in was["branches"].items():
        head = heads.get(branch)
        if head is None:
            problems.append(f"branch {branch} is gone")
        elif head != sha:
            diff = gh.api(f"repos/{repo['full_name']}/compare/{sha}...{head}")
            if not diff or diff.get("status") != "ahead":
                problems.append(f"branch {branch} lost recorded commits")
    return owner, problems


def cmd_compare(args: argparse.Namespace) -> int:
    gh = GitHub(args.gh)
    record = recorded(args.areas or list(ROLES))
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(lambda item: compare_repo(gh, *item), record.items()))
    failed = 0
    for name, (owner, problems) in zip(record, rows, strict=True):
        if args.moved and owner != NEW:
            problems.append(f"has not moved to {NEW}")
        failed += bool(problems)
        for problem in problems:
            print(f"PROBLEM {name}: {problem}")
    owners = Counter(owner for owner, _ in rows)
    print(
        f"SUMMARY compared {len(rows)} repos: {owners[NEW]} at {NEW}, "
        f"{owners[OLD]} at {OLD}, {failed} with problems"
    )
    return FAILED if failed else 0


def cmd_transfer(args: argparse.Namespace) -> int:
    gh = GitHub(args.gh)
    source, target = (NEW, OLD) if args.back else (OLD, NEW)
    if args.back and args.area == "dev":
        raise Refused("dev's busy public names may be retired; fix problems forward")
    record = recorded([args.area])

    # Check every repo before sending the first request.
    pending = []
    for name, was in record.items():
        repo = gh.api(f"repositories/{was['id']}")
        if repo is None:
            raise Refused(f"{name}: its recorded ID no longer resolves")
        there = gh.api(f"repos/{target}/{name}")
        if there is not None and there["id"] != was["id"]:
            raise Refused(f"{target}/{name} is a different repo")
        if repo["full_name"] == f"{target}/{name}":
            print(f"{name}: already at {target}")
        elif repo["full_name"] == f"{source}/{name}":
            pending.append(name)
        else:
            raise Refused(f"{name} is now called {repo['full_name']}")

    for name in pending:
        if args.dry_run:
            print(f"{name}: would move from {source} to {target}")
            continue
        was = record[name]
        problem = ""
        try:
            sent = gh.api(
                f"repos/{source}/{name}/transfer",
                *("-X", "POST", "-f", f"new_owner={target}"),
            )
            problem = "GitHub answered 404" if sent is None else ""
        except GhError as exc:
            problem = str(exc)
        # The reply can be lost after GitHub accepted it, so the ID decides.
        deadline = time.monotonic() + (30 if problem else args.poll_timeout)
        while True:
            with contextlib.suppress(GhError):
                repo = gh.api(f"repositories/{was['id']}")
                if repo and repo["full_name"] == f"{target}/{name}":
                    break
            if time.monotonic() >= deadline:
                print(f"PROBLEM {name}: not at {target} yet. {problem}".rstrip())
                print("Stopped. Look it up with `compare` before running this again.")
                return FAILED
            time.sleep(args.poll_interval)
        if repo["visibility"] != was["visibility"]:
            print(f"PROBLEM {name}: is now {repo['visibility']}. Stopped.")
            return FAILED
        print(f"{name}: moved to {target}")
    count = 0 if args.dry_run else len(pending)
    print(f"SUMMARY {args.area}: moved {count}, total {len(record)}")
    return 0


# --- Local clones -----------------------------------------------------------

_REMOTE = re.compile(
    r"(?P<host>(?:[^@/\s]+@)?github\.com:|(?:ssh|https?|git)://(?:[^@/\s]+@)?"
    r"github\.com(?::\d+)?/)(?P<owner>[^/\s]+)/(?P<name>[^/\s]+?)(?P<end>(?:\.git)?/?)",
    re.IGNORECASE,
)


def rename_url(url: str, area: str, source: str, target: str) -> str | None:
    """Return *url* under *target* when it names one of the area's *source* repos."""
    match = _REMOTE.fullmatch(url)
    if (
        match is None
        or match["owner"].casefold() != source
        or match["name"].casefold() not in repo_names(area)
    ):
        return None
    return f"{match['host']}{target}/{match['name']}{match['end']}"


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def git_config_path(clone: Path) -> Path | None:
    dot_git = clone / ".git"
    if dot_git.is_dir():
        return dot_git / "config"
    if not dot_git.is_file():
        # SASE keeps attachment stores as bare repos, with the config at the top.
        bare = (clone / "HEAD").is_file() and (clone / "objects").is_dir()
        return clone / "config" if bare else None
    done = git(
        "-C", str(clone), "rev-parse", "--path-format=absolute", "--git-common-dir"
    )
    return Path(done.stdout.strip()) / "config" if done.returncode == 0 else None


def remote_urls(config: Path) -> list[tuple[str, str]]:
    done = git(
        *("config", "--file", str(config), "-z"),
        *("--get-regexp", r"^remote\..*\.(url|pushurl)$"),
    )
    if done.returncode not in (0, 1):
        raise Refused(f"cannot read {config}: {done.stderr.strip()}")
    rows = [row.split("\n", 1) for row in done.stdout.split("\0") if row]
    return [(key, value) for key, value in rows]


def set_url(config: Path, key: str, old: str, new: str) -> None:
    for attempt in range(10):
        done = git(
            *("config", "--file", str(config), "--fixed-value"),
            *("--replace-all", key, new, old),
        )
        if done.returncode == 0:
            return
        if "lock" not in done.stderr:
            break
        time.sleep(0.2 * (attempt + 1))
    raise RuntimeError(f"cannot update {config}: {done.stderr.strip()}")


@dataclasses.dataclass
class Clone:
    path: Path
    config: Path
    urls: list[tuple[str, str]]
    kind: str  # "switch", "leave" or "unknown"
    why: str


def subdirs(path: Path) -> list[Path]:
    try:
        return sorted(child for child in path.iterdir() if child.is_dir())
    except (FileNotFoundError, NotADirectoryError):
        return []


class Area:
    """One area's local layout, seen while moving from *source* to *target*."""

    def __init__(self, area: str, source: str, target: str) -> None:
        from sase.core.paths import sase_projects_dir
        from sase.core.project_lifecycle_facade import list_project_records
        from sase.workspace_provider.store import managed_workspace_root

        self.name, self.source, self.target = area, source, target
        self.key = f"gh_{OLD}__{area}"  # The project key never changes.
        self.projects_dir = Path(sase_projects_dir())
        self.records = list_project_records(self.projects_dir, "all", include_home=True)
        record = next((r for r in self.records if r.project_name == self.key), None)
        if record is None or not record.workspace_dir:
            raise Refused(f"{area} is not registered on this machine as {self.key}")
        self.project_file = Path(record.project_file)
        self.primary = Path(record.workspace_dir)
        self.managed = Path(managed_workspace_root())
        self.source_root = self.managed / source / area
        self.target_root = self.managed / target / area
        self.hidden = self.projects_dir / self.key / "repos"

    def canonical(self, path: Path) -> str:
        """Name a path the same way before and after the folder moves."""
        real = Path(os.path.realpath(path))
        old = Path(os.path.realpath(self.managed)) / OLD / self.name
        new = Path(os.path.realpath(self.managed)) / NEW / self.name
        return (
            str(new / real.relative_to(old)) if real.is_relative_to(old) else str(real)
        )

    def current(self, canonical: str) -> Path:
        """Undo canonical() for the layout on disk right now."""
        new = Path(os.path.realpath(self.managed)) / NEW / self.name
        path = Path(canonical)
        if path.is_relative_to(new) and not path.exists():
            return new.parents[1] / OLD / self.name / path.relative_to(new)
        return path

    def move_url(self, url: str) -> str | None:
        return rename_url(url, self.name, self.source, self.target)

    def edits(self, clone: Clone) -> list[tuple[str, str, str]]:
        moved = ((key, url, self.move_url(url)) for key, url in clone.urls)
        return [(key, url, new) for key, url, new in moved if new]

    def clones(self, leave: list[str]) -> list[Clone]:
        """Find every clone that names one of the area's repos, under either owner."""
        found: list[Clone] = []
        seen: set[str] = set()
        allowed = {os.path.realpath(path) for path in leave}

        def visit(path: Path, kind: str, why: str, depth: int = 0) -> None:
            real = os.path.realpath(path)
            if real in seen or depth > 8 or not path.is_dir():
                return
            seen.add(real)
            if real in allowed:
                kind, why = "leave", "named with --leave"
            config = git_config_path(path)
            if config is not None and config.is_file():
                urls = remote_urls(config)
                if any(
                    rename_url(url, self.name, owner, owner)
                    for _, url in urls
                    for owner in (OLD, NEW)
                ):
                    found.append(Clone(Path(real), config, urls, kind, why))
            repos = path / "sase" / "repos"
            for child in subdirs(repos):
                if child.name == "linked":
                    for linked in subdirs(child):
                        if kind == "leave":
                            visit(linked, kind, why, depth + 1)
                        else:
                            visit(linked, "unknown", "a linked clone", depth + 1)
                elif child.name == "external":
                    for space in subdirs(child):
                        if space.name == "projects":
                            for clone in subdirs(space):
                                visit(
                                    clone, "switch", "opened by project name", depth + 1
                                )
                            continue
                        for owner in subdirs(space):
                            for clone in subdirs(owner):
                                name = f"{space.name}:{owner.name}/{clone.name}"
                                visit(clone, "leave", f"opened as {name}", depth + 1)
                else:
                    visit(child, kind, why, depth + 1)

        visit(self.primary, "switch", "primary checkout")
        for root in (self.source_root, self.target_root):
            for checkout in subdirs(root):
                visit(checkout, "switch", "workspace")
        for clone in subdirs(self.hidden):
            visit(clone, "switch", "hidden sidecar")

        # Everything else that names the area belongs to some other project.
        by_primary = {}
        for record in self.records:
            kind, why = "unknown", f"belongs to project {record.project_name}"
            if record.state == "disabled":
                kind, why = (
                    "leave",
                    f"belongs to disabled project {record.project_name}",
                )
            for clone in subdirs(self.projects_dir / record.project_name / "repos"):
                visit(clone, kind, why)
            if record.workspace_dir:
                by_primary[os.path.realpath(record.workspace_dir)] = (kind, why)
                visit(Path(record.workspace_dir), kind, why)
        for folder in (
            d for top in subdirs(self.managed) for d in (top, *subdirs(top))
        ):
            for checkout in subdirs(folder):
                marker = read_json(checkout / ".sase" / "checkout.json") or {}
                primary = os.path.realpath(marker.get("primary_workspace_dir") or "/")
                visit(
                    checkout,
                    *by_primary.get(primary, ("unknown", "an unknown workspace")),
                )
        for parent in {Path(primary).parent for primary in by_primary}:
            for checkout in subdirs(parent):
                if (checkout / ".git").exists():
                    visit(checkout, "unknown", "not a SASE checkout")
        for project in subdirs(self.projects_dir):
            for clone in subdirs(project / "repos"):
                visit(clone, "unknown", "an unregistered project's clone")
        return found

    def registry(self) -> tuple[Path, dict[str, Any]] | None:
        for root in (self.source_root, self.target_root):
            value = read_json(root / "registry.json")
            if value is not None:
                return root / "registry.json", value
        return None

    def problems(self, clones: list[Clone]) -> list[str]:
        """List every reason not to start."""
        from sase._linked_repo_config import resolution_config
        from sase.config._sources import load_project_config
        from sase.sdd.store import read_sdd_store_record
        from sase.workspace_provider.store import WorkspaceStore

        problems = [
            f"cannot classify {clone.path}: {clone.why}"
            for clone in clones
            if clone.kind == "unknown"
        ]
        try:
            store = WorkspaceStore(
                str(self.primary), config=resolution_config(str(self.primary), None)
            )
            if Path(store.root_dir) not in (self.source_root, self.target_root):
                problems.append(f"SASE keeps its workspaces in {store.root_dir}")
            read_sdd_store_record(self.primary)
        except Exception as exc:
            problems.append(f"SASE cannot read the primary checkout: {exc}")

        source, target = self.source_root, self.target_root
        if source.is_symlink() and not same(source, target):
            problems.append(f"{source} links somewhere else")
        elif source.is_dir() and not source.is_symlink():
            if target.is_symlink():
                if not same(source, target):
                    problems.append(f"{target} links somewhere else")
            elif target.exists() and not is_placeholder(target):
                problems.append(f"{target} already holds workspaces or other files")
        found = self.registry()
        if found is None and any(map(subdirs, (source, target))):
            problems.append("the workspace registry is missing or unreadable")
        for num, entry in (found[1].get("workspaces", {}) if found else {}).items():
            if num != "0" and not self._in_roots(entry.get("checkout_dir", "")):
                problems.append(f"workspace #{num} is outside the area's folder")

        specs = load_project_config()[0].get("projects") or {}
        for name, spec in specs.items():
            repo = spec.get("repo", "") if isinstance(spec, dict) else ""
            slug = re.sub(r"(\.git)?/?$", "", repo.casefold())
            slug = re.split(r"[:/]", slug)[-2:]
            if slug == [self.source, self.name]:
                problems.append(
                    f"the `projects:` entry {name} still names {self.source}"
                )
            elif name.casefold() == self.name and slug != [self.target, self.name]:
                problems.append(f"the `projects:` entry {name} names another repo")
        return problems

    def _in_roots(self, checkout: str) -> bool:
        return any(
            Path(checkout).is_relative_to(root)
            for root in (self.source_root, self.target_root)
        )

    def busy(self) -> list[str]:
        """List what must finish first. Agents still waiting to start are fine."""
        from sase.agent.running_listing import list_running_agents
        from sase.agent.status_buckets import PRE_RUN_WAIT_STATUSES
        from sase.core.agent_launch_claims import list_workspace_claims_from_content

        reasons = []
        for row in list_running_agents(index_freshness="revalidate"):
            if row.project not in (self.key, self.name):
                continue
            if row.status in PRE_RUN_WAIT_STATUSES:
                continue
            # A finished agent whose approval is still open keeps its dead PID.
            if row.status in ("HIJACKED", "STARTING") or alive(row.pid):
                reasons.append(f"agent {row.name} is {row.status}")
        content = self.project_file.read_text(encoding="utf-8")
        for claim in list_workspace_claims_from_content(content):
            if claim.workspace_num and alive(claim.pid):
                reasons.append(f"workspace #{claim.workspace_num} is in use")

        project = self.projects_dir / self.key
        for path in (project / "agent_publication").glob("hints.claimed.*.jsonl"):
            pid = path.name.split(".")[2]
            if pid.isdigit() and alive(int(pid)):
                reasons.append("agent pages are being published")
        cutoff = time.time() - FRESH_PUBLICATION_SECONDS
        outbox = read_json(project / "agents-publication-outbox.json") or {}
        fresh = [
            item
            for item in outbox.get("items", [])
            if not (item.get("quarantined") or item.get("terminal"))
            and not item.get("parked_reason")
            and item.get("created_at", 0) > cutoff
        ]
        if fresh:
            reasons.append(f"{len(fresh)} agent pages are waiting to publish")
        return reasons

    @contextlib.contextmanager
    def locks(self) -> Iterator[bool]:
        """Keep SASE's publisher and workspace registry still. Yields False if taken."""
        from sase.agents_sync.git_sync import bounded_agents_lock

        with contextlib.ExitStack() as stack:
            agents = self.hidden / "agents" / ".git"
            if agents.is_dir():
                lock = bounded_agents_lock(
                    agents / "sase-agents-sync.lock", 5, operation="area-move"
                )
                if not stack.enter_context(lock):
                    yield False
                    return
            # The lock follows the file when its folder is renamed.
            for root in (self.source_root, self.target_root):
                if not root.is_dir() or root.is_symlink():
                    continue
                stream = stack.enter_context(open(root / "registry.json.lock", "a"))
                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    yield False
                    return
            yield True

    # The steps below each do nothing when their work is already done.

    def move_folder(self, displaced: Path) -> None:
        source, target = self.source_root, self.target_root
        if source.is_dir() and not source.is_symlink():
            if target.is_symlink():
                target.unlink()
            elif target.exists():
                shutil.move(target, displaced)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.rename(source, target)
        if target.is_dir() and not os.path.lexists(source):
            source.parent.mkdir(parents=True, exist_ok=True)
            source.symlink_to(Path("..") / self.target / self.name)

    def _move_path(self, value: str) -> str:
        old, new = str(self.source_root), str(self.target_root)
        return (
            new + value[len(old) :]
            if value == old or value.startswith(old + "/")
            else value
        )

    def update_registry(self) -> None:
        old_key, new_key = f"{self.source}/{self.name}", f"{self.target}/{self.name}"
        path = self.target_root / "registry.json"
        registry = read_json(path)
        if registry is not None:
            for entry in registry.get("workspaces", {}).values():
                entry["checkout_dir"] = self._move_path(entry["checkout_dir"])
            registry["project_key"] = new_key
            write_json(path, registry)
        for checkout in subdirs(self.target_root):
            path = checkout / ".sase" / "checkout.json"
            marker = read_json(path)
            if marker is None or marker.get("project_key") not in (old_key, new_key):
                continue
            marker["project_key"] = new_key
            marker["registry_path"] = self._move_path(marker["registry_path"])
            write_json(path, marker)

    def update_store(self, write: bool) -> bool:
        """Update sdd-store.json through SASE. Returns whether it needed to change."""
        from sase.sdd.store import read_sdd_store_record, write_sdd_store_record

        def moved(item: Any) -> Any:
            repo, url = item.repo, item.remote_url
            owner, _, name = (repo or "").partition("/")
            if owner.casefold() == self.source and name in repo_names(self.name):
                repo = f"{self.target}/{name}"
            return dataclasses.replace(
                item, repo=repo, remote_url=url and (self.move_url(url) or url)
            )

        record = read_sdd_store_record(self.primary)
        if record is None:
            return False
        sidecars = {role: moved(item) for role, item in record.sidecars.items()}
        updated = dataclasses.replace(moved(record), sidecars=sidecars)
        if updated == record:
            return False
        if write:
            write_sdd_store_record(self.primary, updated)
        return True


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def same(left: Path, right: Path) -> bool:
    return os.path.realpath(left) == os.path.realpath(right)


def is_placeholder(root: Path) -> bool:
    """Tell whether SASE made this folder without putting a workspace in it."""
    names = {child.name for child in root.iterdir()}
    registry = read_json(root / "registry.json") or {}
    return names <= {"registry.json", "registry.json.lock"} and set(
        registry.get("workspaces", {})
    ) <= {"0"}


def alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


# --- Asking SASE, in a fresh process because SASE caches remotes --------------


def ask(question: str, value: Any) -> Any:
    done = subprocess.run(
        [sys.executable, os.path.abspath(__file__), "_ask", question],
        input=json.dumps(value),
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        raise RuntimeError(f"SASE check failed: {done.stderr.strip()[-2000:]}")
    return json.loads(done.stdout.splitlines()[-1])


def cmd_ask(args: argparse.Namespace) -> int:
    from sase._linked_repo_env import scrub_linked_repo_env

    value = json.load(sys.stdin)
    # The caller's own linked repos would otherwise decide what SASE expects.
    scrub_linked_repo_env(os.environ)
    if args.question == "identity":
        from sase.repo_inventory import repo_inventory_session
        from sase.workspace_provider.push_guard import require_push_identity

        answer: Any = {}
        with repo_inventory_session():
            for path in value:
                try:
                    require_push_identity(path)
                    answer[path] = None
                except Exception as exc:
                    answer[path] = str(exc)
    else:
        from sase.workspace_provider.inventory import collect_workspace_inventory

        inventory = collect_workspace_inventory(project=value)
        answer = sorted(r.workspace_num for r in inventory.records if r.exists)
    print(json.dumps(answer))
    return 0


def identity(area: Area, clones: list[Clone]) -> dict[str, str | None]:
    answer = ask("identity", [str(clone.path) for clone in clones])
    return {area.canonical(Path(path)): error for path, error in answer.items()}


# --- The journal: what a switch changed, and the originals --------------------


class Journal:
    def __init__(self, area: str) -> None:
        self.dir = state_dir() / "switch" / area
        self.path = self.dir / "journal.json"
        self.data = read_json(self.path)
        if self.data is None and self.path.exists():
            raise Refused(f"cannot read {self.path}")

    @property
    def status(self) -> str:
        return self.data["status"] if self.data else "none"

    def save(self, status: str) -> None:
        assert self.data is not None
        self.data["status"] = status
        self.data["updated_at"] = now()
        write_json(self.path, self.data)

    def backup(self, area: Area, clones: list[Clone]) -> None:
        """Copy originals, never replacing a copy from an earlier attempt."""
        if self.status == "rolled back":
            stamp = now().replace(":", "")
            self.dir.rename(self.dir.with_name(f"{area.name}.{stamp}"))
            self.data = None
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.data is None:
            self.data = {
                "version": 1,
                "area": area.name,
                "started_at": now(),
                "workspaces": ask("workspaces", area.key),
                "clones": {},
                "files": {},
            }
        files = {area.canonical(clone.config): clone.config for clone in clones}
        found = area.registry()
        if found:
            files[area.canonical(found[0])] = found[0]
            for checkout in subdirs(found[0].parent):
                marker = checkout / ".sase" / "checkout.json"
                files[area.canonical(marker)] = marker
        store = area.primary / ".sase" / "sdd-store.json"
        files[area.canonical(store)] = store
        for name, path in files.items():
            if name in self.data["files"] or not path.is_file():
                continue
            copy = f"{len(self.data['files']):04d}-{path.name}"
            shutil.copy2(path, self.dir / copy)
            self.data["files"][name] = copy
        new = [c for c in clones if area.canonical(c.path) not in self.data["clones"]]
        if new:
            self.data["clones"].update(identity(area, new))


def look(area: Area, leave: list[str]) -> list[Clone]:
    clones = area.clones(leave)
    problems = area.problems(clones)
    if problems:
        raise Refused("\n".join(problems))
    return clones


def convert(area: Area, journal: Journal, args: argparse.Namespace, words: str) -> int:
    """Wait for the area to go idle, then move it from source to target."""
    look(area, args.leave)
    deadline = time.monotonic() + args.timeout * 60
    said: list[str] = []
    while True:
        reasons = area.busy()
        if not reasons:
            with area.locks() as locked:
                # Something may have started before the locks were ours.
                reasons = area.busy() if locked else ["SASE is publishing right now"]
                if not reasons:
                    clones = look(area, args.leave)
                    journal.backup(area, clones)
                    journal.save(words)
                    area.move_folder(journal.dir / f"displaced-{int(time.time())}")
                    area.update_registry()
                    # The folder may have moved, so look again. Primary comes first.
                    clones = [c for c in area.clones(args.leave) if c.kind == "switch"]
                    for clone in clones:
                        for key, old, new in area.edits(clone):
                            set_url(clone.config, key, old, new)
                    area.update_store(write=True)
                    break
        if reasons != said:
            print("Waiting: " + "; ".join(reasons), flush=True)
            said = reasons
        if time.monotonic() >= deadline:
            raise StillBusy(f"{area.name} is still busy")
        time.sleep(min(POLL_SECONDS, max(deadline - time.monotonic(), 0.1)))

    # The scheduler remembers old remotes.
    done = subprocess.run(
        [args.sase, "scheduler", "restart"], capture_output=True, text=True
    )
    if done.returncode != 0:
        print(f"PROBLEM the scheduler did not restart: {done.stderr.strip()}")
        print("Run this command again to finish.")
        return FAILED
    return 0


def inspect(area: Area, journal: Journal, leave: list[str]) -> int:
    """Check that the area is fully at *target*. Prints paths, then a safe summary."""
    before = journal.data or {"clones": {}, "workspaces": []}
    clones = area.clones(leave)
    problems = [
        f"cannot classify {clone.path}: {clone.why}"
        for clone in clones
        if clone.kind == "unknown"
    ]
    stale = [c for c in clones if c.kind == "switch" and area.edits(c)]
    problems += [f"still names {area.source}: {clone.path}" for clone in stale]
    broken = already = 0
    for path, error in identity(area, clones).items():
        if error is None:
            continue
        if before["clones"].get(path):
            already += 1
            print(f"note: SASE refused pushes from here before too: {path}")
        else:
            broken += 1
            problems.append(f"SASE refuses pushes from {path}: {error}")
    left = [clone for clone in clones if clone.kind == "leave"]
    for clone in left:
        print(f"note: left alone, {clone.why}: {clone.path}")

    listed = ask("workspaces", area.key)
    lost = sorted(set(before["workspaces"]) - set(listed))
    if lost:
        problems.append(f"workspaces no longer listed: {lost}")
    linked = same(area.source_root, area.target_root)
    if journal.data and area.target_root.is_dir() and not linked:
        problems.append(f"{area.source_root} does not link to {area.target_root}")
    if area.source_root.is_dir() and not area.source_root.is_symlink():
        problems.append(f"{area.source_root} has not moved")
    if area.update_store(write=False):
        problems.append(f"sdd-store.json still names {area.source}")
    word = "newly broken" if journal.data else "broken"
    for problem in problems:
        print(f"PROBLEM {problem}")
    print(
        f"SUMMARY {area.name}: {len(clones)} clones, {len(stale)} at the wrong owner, "
        f"{len(left)} left alone, {broken} {word}, {already} already broken, "
        f"{len(listed)} workspaces, {len(problems)} problems"
    )
    return FAILED if problems else 0


def fresh_check(args: argparse.Namespace, owner: str) -> int:
    command = [sys.executable, os.path.abspath(__file__), "check", args.area]
    for path in args.leave:
        command += ["--leave", path]
    return subprocess.run([*command, "--owner", owner]).returncode


def cmd_check(args: argparse.Namespace) -> int:
    source, target = (OLD, NEW) if args.owner == NEW else (NEW, OLD)
    return inspect(Area(args.area, source, target), Journal(args.area), args.leave)


def cmd_switch(args: argparse.Namespace) -> int:
    area = Area(args.area, OLD, NEW)
    journal = Journal(args.area)
    if journal.status == "rolling back":
        raise Refused("a rollback was interrupted; run `rollback` again first")
    if args.apply:
        code = convert(area, journal, args, "switching")
        if code == 0:
            code = fresh_check(args, NEW)
        if code == 0:
            journal.save("switched")
        return code

    clones = area.clones(args.leave)
    problems = area.problems(clones)
    source, target = area.source_root, area.target_root
    if source.is_dir() and not source.is_symlink():
        print(f"move {len(subdirs(source))} workspaces: {source} -> {target}")
    count = 0
    for clone in clones:
        if clone.kind == "leave":
            print(f"leave ({clone.why}): {clone.path}")
        elif edits := area.edits(clone):
            count += 1
            print(f"repoint ({clone.why}): {clone.path}")
            for key, old, new in edits:
                print(f"    {key}: {old} -> {new}")
    if not problems and area.update_store(write=False):
        print(f"update {area.primary / '.sase' / 'sdd-store.json'}")
    for reason in area.busy():
        print(f"would wait: {reason}")
    for problem in problems:
        print(f"PROBLEM {problem}")
    print(
        f"SUMMARY {area.name}: preview only, {count} clones to repoint, "
        f"{len(problems)} problems, journal: {journal.status}"
    )
    return REFUSED if problems else 0


def cmd_rollback(args: argparse.Namespace) -> int:
    journal = Journal(args.area)
    if journal.status in ("none", "rolled back"):
        raise Refused("there is no switch to roll back")
    area = Area(args.area, NEW, OLD)
    code = convert(area, journal, args, "rolling back")
    if code == 0:
        code = fresh_check(args, OLD)
    # The backup decides whether every remote is back to what it was.
    assert journal.data is not None
    for name, copy in journal.data["files"].items():
        path = area.current(name)
        if path.name != "config" or not path.is_file():
            continue
        urls = remote_urls(path)
        saved = remote_urls(journal.dir / copy)
        # A clone made after the switch was saved with the new owner in its URL.
        if urls not in (
            saved,
            [(key, area.move_url(url) or url) for key, url in saved],
        ):
            print(
                f"PROBLEM remotes differ from the backup {journal.dir / copy}: {path}"
            )
            code = FAILED
    if code == 0:
        journal.save("rolled back")
    return code


# --- Command line -------------------------------------------------------------


def area_name(value: str) -> str:
    if value not in ROLES:
        raise argparse.ArgumentTypeError(f"choose from {', '.join(ROLES)}")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    areas = list(ROLES)

    github, local, waits = [argparse.ArgumentParser(add_help=False) for _ in range(3)]
    github.add_argument("--gh", default="gh", help="gh binary")
    local.add_argument("area", choices=areas)
    local.add_argument(
        "--leave",
        action="append",
        default=[],
        metavar="PATH",
        help="leave this clone alone (repeatable)",
    )
    waits.add_argument(
        "--timeout",
        type=float,
        default=150,
        metavar="MINUTES",
        help="give up if the area stays busy this long (default: 150)",
    )
    sase = Path(sys.executable).with_name("sase")
    waits.add_argument(
        "--sase", default=str(sase) if sase.exists() else "sase", help="sase binary"
    )

    def github_command(name: str, run: Any, summary: str) -> argparse.ArgumentParser:
        command = commands.add_parser(
            name, help=summary, description=summary, parents=[github]
        )
        command.set_defaults(run=run)
        return command

    command = github_command("record", cmd_record, "Save the repos' starting state.")
    command.add_argument("areas", nargs="*", type=area_name, metavar="AREA")
    command.add_argument("--replace", action="store_true", help="record again")
    command = github_command(
        "compare", cmd_compare, "Check live repos against the record."
    )
    command.add_argument("areas", nargs="*", type=area_name, metavar="AREA")
    command.add_argument(
        "--moved", action="store_true", help="fail if one has not moved"
    )
    command = github_command(
        "transfer", cmd_transfer, "Move one area's repos on GitHub."
    )
    command.add_argument("area", choices=areas)
    command.add_argument("--back", action="store_true", help=f"return them to {OLD}")
    command.add_argument("--dry-run", action="store_true", help="send nothing")
    command.add_argument("--poll-timeout", type=float, default=180, metavar="SECONDS")
    command.add_argument("--poll-interval", type=float, default=2, metavar="SECONDS")

    for name, run, summary, parents in (
        ("switch", cmd_switch, "Point local clones at the new owner.", [local, waits]),
        ("rollback", cmd_rollback, "Undo a switch from its backup.", [local, waits]),
        ("check", cmd_check, "Look for clones left behind or broken.", [local]),
    ):
        command = commands.add_parser(
            name, help=summary, description=summary, parents=parents
        )
        command.set_defaults(run=run)
        if name == "switch":
            command.add_argument(
                "--apply", action="store_true", help="make the changes"
            )
        if name == "check":
            command.add_argument(
                "--owner",
                choices=(NEW, OLD),
                default=NEW,
                help=f"the owner clones should name (default: {NEW})",
            )
    command = commands.add_parser("_ask")
    command.add_argument("question", choices=("identity", "workspaces"))
    command.set_defaults(run=cmd_ask)

    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except Refused as exc:
        for line in str(exc).splitlines():
            print(f"REFUSED {line}", file=sys.stderr)
        return REFUSED
    except StillBusy as exc:
        print(f"GAVE UP {exc}; nothing was changed", file=sys.stderr)
        return BUSY
    except GhError as exc:
        print(f"PROBLEM GitHub: {exc}", file=sys.stderr)
        return FAILED
    except (OSError, RuntimeError, shutil.Error) as exc:
        print(f"PROBLEM stopped partway: {exc}", file=sys.stderr)
        print("Run the same command again to finish, or `rollback`.", file=sys.stderr)
        return FAILED


if __name__ == "__main__":
    sys.exit(main())
