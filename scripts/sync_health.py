"""Read-only DRAGON drift report and commit-bound publication preflight."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import shutil

STATES = {"LOCAL_ONLY", "PRIVATE_ONLY", "READY_TO_SYNC", "SYNC_BLOCKED",
          "REMOTE_VERIFIED", "MERGED"}
PRIVATE = re.compile(
    r"(^|/)(\.env(?:\..*)?|\.ssh|credentials?|cookies?|daily-runs|editions|"
    r"acceptance|memory|investigations|research|evidence|evaluations|capsules|"
    r"node_modules|__pycache__)(/|$)|\.(body|response\.json|log|zip|db|sqlite3?|"
    r"pem|key|enc|fernet|pfx|har|pdf|epub|bak)$", re.I)


def git(*args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "--no-replace-objects", *args],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}).decode("utf8").rstrip("\n")


def counts(left, right):
    return list(map(int, git("rev-list", "--left-right", "--count",
                             left + "..." + right).split()))


def inventory(records):
    branches = {}
    refs = git("for-each-ref", "--format=%(refname:short) %(objectname) %(upstream:short)",
               "refs/heads").splitlines()
    remotes = set(git("for-each-ref", "--format=%(refname:short)", "refs/remotes").splitlines())
    local = git("rev-list", "--branches", "--not", "--remotes=origin").splitlines()
    for row in refs:
        name, sha, upstream = row.split(" ")
        expected = "origin/" + name
        branches[name] = {
            "sha": sha, "upstream": upstream or None,
            "tracking": "missing" if upstream not in remotes else
                        "correct" if upstream == expected else "unexpected",
            "ahead_behind": counts(sha, upstream) if upstream in remotes else None,
            "local_only": int(git("rev-list", "--count", sha, "--not", "--remotes=origin")),
        }
    worktrees = []
    for entry in git("worktree", "list", "--porcelain", "-z").split("\0\0"):
        if not entry:
            continue
        fields = dict(line.partition(" ")[::2] for line in entry.split("\0") if line)
        root = fields["worktree"]
        available = Path(root, ".git").exists()
        dirty = []
        if available:
            dirty = [p[3:] for p in git("-C", root, "status", "--porcelain", "-z",
                                       "--no-renames", "-uall").split("\0") if p]
        worktrees.append({"path": root, "available": available, "head": fields.get("HEAD"),
                          "branch": fields.get("branch", "detached"), "dirty": len(dirty),
                          "implementation": [p for p in dirty if not PRIVATE.search(p)]})
    pending = []
    for record in records:
        state, sha = record["state"], record["sha"]
        name = record["branch"]
        if state not in STATES or not re.fullmatch("[0-9a-f]{40}", sha):
            raise ValueError("Invalid milestone")
        target = "origin/main" if state == "MERGED" else "origin/" + name
        verified = (target in remotes and record.get("verified_sha") == sha
                    and counts(sha, target)[0] == 0)
        if state == "PRIVATE_ONLY" and record.get("reason"):
            continue
        if state not in ("MERGED", "REMOTE_VERIFIED") or not verified:
            pending.append(name)
    return {"local_commits": local, "branches": branches, "worktrees": worktrees, "unverified_milestones": pending,
            "main_vs_origin": counts("main", "origin/main")
            if "main" in branches and "origin/main" in remotes else None}


def gate(receipt, base, head, branch, changes, dirty):
    issues = []
    if not receipt or receipt.get("sha") != head or receipt.get("branch") != branch:
        issues.append("UNVERIFIED_HEAD")
    if receipt.get("base") != base or base == head:
        issues.append("BASE_CHANGED_OR_EMPTY")
    if not branch.startswith(("codex/", "fix/")) or dirty:
        issues.append("BRANCH_OR_WORKTREE")
    for check in ("regression", "secret_scan", "privacy_review", "authorization"):
        if receipt.get(check) != "PASS":
            issues.append(check.upper())
    if not changes or sorted(receipt.get("paths", [])) != sorted(changes):
        issues.append("ALLOWLIST_MISMATCH")
    if any(PRIVATE.search(path) for path in changes):
        issues.append("RESTRICTED_PATH")
    return issues


def remote_matches(remote, base, branch, previous, head):
    expected = [base + "\trefs/heads/main"]
    if previous is not None:
        if (not re.fullmatch("[0-9a-f]{40}", previous) or previous == head
                or counts(base, previous)[0] or counts(previous, head)[0]):
            return False
        expected.append(previous + "\trefs/heads/" + branch)
    return sorted(remote.splitlines()) == sorted(expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--gate", type=Path, help="private review receipt; checks origin/main live")
    args = parser.parse_args()
    records = json.loads(args.ledger.read_text(encoding="utf8")) if args.ledger else []
    result = inventory(records)
    head, base = git("rev-parse", "HEAD"), git("rev-parse", "refs/remotes/origin/main")
    branch = git("branch", "--show-current")
    paths = set(git("log", "--format=", "--name-only", "--no-renames", "-m", "-z",
                    base + ".." + head).split("\0")) - {""}
    receipt = json.loads(args.gate.read_text(encoding="utf8")) if args.gate else {}
    issues = gate(receipt, base, head, branch, paths, git("status", "--porcelain", "-uall"))
    if counts(base, head)[0]:
        issues.append("DIVERGED_FROM_MAIN")
    if args.gate:
        if not args.ledger or not any(
                r["branch"] == branch and r["sha"] == head and r["state"] == "READY_TO_SYNC"
                for r in records):
            issues.append("MILESTONE_NOT_READY")
        scanner = shutil.which("gitleaks")
        if not scanner or subprocess.run(
            [scanner, "git", "--redact", "--log-opts=" + base + ".." + head, "."],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ).returncode:
            issues.append("SCAN_FAILED_OR_MISSING")
        url = git("remote", "get-url", "--push", "origin")
        if not re.fullmatch(r"(https://github\.com/|git@github\.com:)Dragon0WaTTyler/DRAGON-JOURAL-WITH-NO-SHIT-(\.git)?", url, re.I):
            issues.append("DESTINATION")
        else:
            remote = git("ls-remote", "--heads", url, "refs/heads/main", "refs/heads/" + branch)
            if not remote_matches(remote, base, branch, receipt.get("previous_remote"), head):
                issues.append("REMOTE_CHANGED_OR_BRANCH_EXISTS")
    if git("rev-parse", "--is-shallow-repository") == "true":
        issues.append("INCOMPLETE_HISTORY")
    if git("rev-parse", "HEAD") != head:
        issues.append("HEAD_CHANGED")
    result.update(head=head, branch=branch, base=base, blockers=issues,
                  ledger_provided=bool(args.ledger), changed_paths=len(paths))
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(branch, head, "main vs origin", result["main_vs_origin"])
        for name, data in result["branches"].items():
            print(name, data["tracking"], "ahead/behind", data["ahead_behind"],
                  "local-only", data["local_only"])
        for row in result["worktrees"]:
            if row["dirty"] or not row["available"]:
                print(row["branch"], row["path"], "dirty", row["dirty"],
                      "implementation", len(row["implementation"]), "available", row["available"])
        print("Unverified milestones", result["unverified_milestones"] if args.ledger else "ledger missing")
        print("Publication", issues or "review receipt matches")
    return int(bool(args.gate and issues))


if __name__ == "__main__":
    raise SystemExit(main())
