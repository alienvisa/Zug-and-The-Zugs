"""Carry changes between EVIL Rises and Zug and The Zugs, translating the names.

Runs in either repository. It reads the other one, replays each new commit here as one commit
on BRANCH, and opens a pull request. It never merges and never runs code from the other
repository. This file is identical in both repositories and is not translated.
"""

from difflib import SequenceMatcher
import os
from pathlib import Path
import re
import subprocess
import tempfile

BRANCH = "automation/parity"
ISSUE_TITLE = "Parity needs attention"
BOT = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
EVIL, ZUG = "alienvisa/EVIL-Rises", "alienvisa/Zug-and-The-Zugs"
# The last commit in each repository before parity tracking; their contents match.
BASELINE = {EVIL: "23087a9", ZUG: "ff29578"}
SKIP_FILE = "scripts/parity-skip.txt"
# Not carried over: these files know both names, or belong to one repository.
OWN = {"scripts/parity.py", "tests/test_parity.py", ".github/workflows/parity.yml", SKIP_FILE}
VERSION = re.compile(rb"(?m)^## Version: [0-9.]+")
TRAILER = re.compile(r"Parity-Source: (\S+)@([0-9a-f]{40})")
TO_ZUG = [(re.compile(a), b) for a, b in (
    (rb"Stay ticklin and stay evil\.", rb"Stay zuggin and zug zug."),
    (rb"EVILRises", rb"ZugAndTheZugs"), (rb"EVIL-Rises", rb"Zug-and-The-Zugs"),
    (rb"EVIL Rises", rb"Zug and The Zugs"), (rb"EVILRISES", rb"ZUGANDTHEZUGS"),
    (rb"evil-rises", rb"zug-and-the-zugs"), (rb"evilrises", rb"zugandthezugs"),
    (rb"/evil\b", rb"/zug"), (rb"\bEVIL\b", rb"Zug and The Zugs"),
    (rb"\bEVR([A-Z])", rb"ZUG\1"),
)]
# Used only for lines that changed in Zug; unchanged lines keep their EVIL spelling.
TO_EVIL = [(re.compile(a), b) for a, b in (
    (rb"Stay zuggin and zug zug\.", rb"Stay ticklin and stay evil."),
    (rb"ZugAndTheZugs", rb"EVILRises"), (rb"Zug-and-The-Zugs", rb"EVIL-Rises"),
    (rb"Zug and The Zugs", rb"EVIL Rises"), (rb"ZUGANDTHEZUGS", rb"EVILRISES"),
    (rb"zug-and-the-zugs", rb"evil-rises"), (rb"zugandthezugs", rb"evilrises"),
    (rb"/zug\b", rb"/evil"), (rb"\bZUG([A-Z])", rb"EVR\1"),
)]


def run(*args, env=None, data=None):
    result = subprocess.run(args, input=data, capture_output=True, env=env)
    if result.returncode:
        raise RuntimeError(f"{args[:3]} failed: {result.stderr.decode(errors='replace')}")
    return result.stdout


def git(*args, **options):
    return run("git", *args, **options).decode("utf-8", "replace").strip()


def gh(*args, **options):
    return run("gh", *args, **options).decode("utf-8", "replace").strip()


def replace(rules, data):
    if b"\0" in data:
        return data
    for pattern, value in rules:
        data = pattern.sub(value, data)
    return data


def blob(rev, path):
    result = subprocess.run(["git", "cat-file", "blob", f"{rev}:{path}"], capture_output=True)
    return result.stdout if result.returncode == 0 else None


class Side:
    """One repository's spelling. Comparisons happen in Zug spelling."""

    def __init__(self, repository):
        self.repository = repository
        self.evil = repository == EVIL
        self.toc = "EVILRises/EVILRises.toc" if self.evil else "ZugAndTheZugs/ZugAndTheZugs.toc"

    def common(self, data):
        return replace(TO_ZUG, data) if self.evil and data is not None else data

    def common_path(self, path):
        return replace(TO_ZUG, path.encode()).decode() if self.evil else path

    def local_path(self, path):
        return replace(TO_EVIL, path.encode()).decode() if self.evil else path

    def local(self, merged, current):
        """Spell `merged` (common) for this side, keeping `current`'s own unchanged lines."""
        if not self.evil or b"\0" in merged:
            return merged
        old = (current or b"").splitlines(keepends=True)
        new = merged.splitlines(keepends=True)
        matcher = SequenceMatcher(None, [replace(TO_ZUG, x) for x in old], new, autojunk=False)
        output = []
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            output += old[i1:i2] if tag == "equal" else [replace(TO_EVIL, x) for x in new[j1:j2]]
        return b"".join(output)


def merge(current, base, other):
    """Three-way merge; None stands for a missing file. Returns (clean, data)."""
    if current == other or base == other:
        return True, current
    if base == current:
        return True, other
    if None in (current, base, other) or any(b"\0" in x for x in (current, base, other)):
        return False, current
    with tempfile.TemporaryDirectory() as temp:
        names = []
        for name, data in (("current", current), ("base", base), ("other", other)):
            (Path(temp) / name).write_bytes(data)
            names.append(str(Path(temp) / name))
        result = subprocess.run(["git", "merge-file", "-p", *names], capture_output=True)
    return (True, result.stdout) if result.returncode == 0 else (False, current)


def trailers(revision, repository):
    return {sha for repo, sha in TRAILER.findall(git("log", "--format=%B", revision))
            if repo == repository}


def pending(source_rev, source, target_rev, target, skip=frozenset()):
    done = trailers(target_rev, source.repository) | skip
    commits = git("rev-list", "--first-parent", "--reverse",
                  f"{BASELINE[source.repository]}..{source_rev}").split()
    # A commit that came from the target in the first place must not bounce back.
    return [sha for sha in commits
            if sha not in done and not trailers(f"{sha}^..{sha}", target.repository)]


def changed_files(sha):
    names = run("git", "diff", "--no-renames", "--name-only", "-z", f"{sha}^", sha).decode()
    return [name for name in names.split("\0") if name and name not in OWN]


def subject_of(sha):
    subject, _, body = git("show", "-s", "--format=%s%x00%b", sha).partition("\0")
    if re.match(r"Merge pull request #\d+ from ", subject) and body.strip():
        subject = body.strip().splitlines()[0]
    breaking = re.search(r"^BREAKING[ -]CHANGE: \S", body, re.MULTILINE)
    # Issue numbers belong to the other repository.
    return re.sub(r"\s*\(#\d+\)$", "", subject), bool(breaking)


def apply(sha, source, target):
    """Apply one source commit to the working tree. Returns (conflicts, held workflow files)."""
    conflicts, held, writes = [], [], []
    for path in changed_files(sha):
        local = target.local_path(source.common_path(path))
        base, other = source.common(blob(f"{sha}^", path)), source.common(blob(sha, path))
        file = Path(local)
        if any(parent.is_symlink() for parent in (file, *file.parents)):
            conflicts.append(local)
            continue
        raw = file.read_bytes() if file.is_file() else None
        current = target.common(raw)
        mine = VERSION.search(current or b"")
        if path == source.toc and mine:
            # Each repository keeps its own version number.
            base, other = (x if x is None else VERSION.sub(mine[0], x) for x in (base, other))
        clean, merged = merge(current, base, other)
        if local.startswith(".github/workflows/"):
            # The workflow token may not push workflow files.
            if not clean or merged != current:
                held.append(local)
        elif not clean:
            conflicts.append(local)
        elif merged != current:
            writes.append((file, None if merged is None else target.local(merged, raw)))
    if not conflicts:
        for file, data in writes:
            if data is None:
                file.unlink()
            else:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(data)
    return conflicts, held


def commit(sha, source):
    subject, breaking = subject_of(sha)
    subject = replace(TO_ZUG if source.evil else TO_EVIL, subject.encode()).decode()
    message = f"{subject}\n\nParity-Source: {source.repository}@{sha}\n"
    if breaking:
        message += "BREAKING CHANGE: see the source commit\n"
    name, email = git("show", "-s", "--format=%an%x00%ae", sha).split("\0")
    env = {**os.environ, "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
           "GIT_COMMITTER_NAME": BOT, "GIT_COMMITTER_EMAIL": BOT_EMAIL}
    git("add", "-A")
    git("commit", "-q", "-F", "-", env=env, data=message.encode())
    return subject, breaking


def sync(source_rev, source, target):
    """Replay pending commits onto HEAD. Returns (applied, conflict, held)."""
    skip = set()
    if Path(SKIP_FILE).is_file():
        skip = set(re.findall(r"\b[0-9a-f]{40}\b", Path(SKIP_FILE).read_text(encoding="utf-8")))
    applied, held = [], []
    for sha in pending(source_rev, source, "HEAD", target, skip):
        conflicts, workflows = apply(sha, source, target)
        if conflicts:
            # Later commits may build on this one, so keep the order and stop.
            return applied, (sha, subject_of(sha)[0], conflicts), held
        if workflows:
            held.append((sha, subject_of(sha)[0], workflows))
        if git("status", "--porcelain"):
            applied.append((sha, *commit(sha, source)))
    return applied, None, held


def drift(source_rev, source, target_rev, target):
    """Files whose contents differ between the repositories, apart from names and versions."""
    def tree(rev, side):
        paths = run("git", "ls-tree", "-r", "-z", "--name-only", rev).decode().split("\0")
        files = {}
        for path in paths:
            if path and path not in OWN:
                data = side.common(blob(rev, path))
                files[side.common_path(path)] = (
                    VERSION.sub(b"", data) if path == side.toc else data)
        return files
    mine, theirs = tree(target_rev, target), tree(source_rev, source)
    return sorted(p for p in mine.keys() | theirs.keys() if mine.get(p) != theirs.get(p))


def title_for(applied):
    if len(applied) == 1:
        return applied[0][1]
    if any(breaking or re.match(r"\w+(?:\([^()]*\))?!: ", subject)
           for _, subject, breaking in applied):
        kind = "feat!"
    elif any(re.match(r"feat(?:\([^()]*\))?: ", subject) for _, subject, _ in applied):
        kind = "feat"
    else:
        kind = "fix"
    return f"{kind}: sync {len(applied)} changes from the sister addon"


def line(source, sha, subject):
    quoted = subject.replace("`", "'")
    return f"- `{quoted}` (https://github.com/{source.repository}/commit/{sha})"


def update_issue(body):
    number = gh("issue", "list", "--state", "open", "--author", "app/github-actions", "--json",
                "number,title", "--jq", f'[.[] | select(.title == "{ISSUE_TITLE}")][0].number // empty')
    if body and number:
        gh("issue", "edit", number, "--body-file", "-", data=body.encode())
    elif body:
        gh("issue", "create", "--title", ISSUE_TITLE, "--body-file", "-", data=body.encode())
    elif number:
        gh("issue", "close", number, "--comment", "Parity is restored.")


def update_pr(applied, source, warnings):
    number = gh("pr", "list", "--head", BRANCH, "--state", "open", "--json", "number",
                "--jq", ".[0].number // empty")
    if not applied:
        return
    remote = f"refs/remotes/origin/{BRANCH}"
    exists = bool(git("for-each-ref", remote))
    if number and exists:
        committers = git("log", "--format=%cn", f"origin/main..{remote}").splitlines()
        if any(name != BOT for name in committers):
            warnings.append(f"Someone edited `{BRANCH}`, so it was left alone. "
                            "Merge or close its pull request.")
            return
    tree, main = git("rev-parse", "HEAD^{tree}"), git("rev-parse", "origin/main")
    if not exists or git("rev-parse", f"{remote}^{{tree}}") != tree \
            or git("merge-base", "origin/main", remote) != main:
        git("push", "--force", "origin", f"HEAD:refs/heads/{BRANCH}")
    body = "\n".join([
        f"Changes from https://github.com/{source.repository}, with names translated:", "",
        *(line(source, sha, subject) for sha, subject, _ in applied), "",
        "Approve the CI run before merging. Keep the `Parity-Source` lines in the commit message. "
        f"To refuse a change for good, add its full commit hash to `{SKIP_FILE}` on main.",
    ])
    if number:
        gh("pr", "edit", number, "--title", title_for(applied), "--body-file", "-",
           data=body.encode())
    else:
        gh("pr", "create", "--base", "main", "--head", BRANCH, "--title", title_for(applied),
           "--body-file", "-", data=body.encode())


def main():
    target = Side(os.environ["GITHUB_REPOSITORY"])
    source = Side(ZUG if target.evil else EVIL)
    rev = "refs/parity/main"
    git("fetch", "--no-tags", f"https://github.com/{source.repository}.git",
        f"+refs/heads/main:{rev}")
    git("fetch", "--no-tags", "origin", "+refs/heads/*:refs/remotes/origin/*")
    git("checkout", "-q", "--detach", "origin/main")

    waiting = {source.common_path(path) for sha in pending(rev, source, "HEAD", target)
               for path in changed_files(sha)}
    waiting |= {target.common_path(path) for sha in pending("HEAD", target, rev, source)
                for path in changed_files(sha)}
    different = drift(rev, source, "HEAD", target)
    unexplained = [path for path in different if path not in waiting]

    applied, conflict, held = sync(rev, source, target)
    warnings = []
    if conflict:
        sha, subject, files = conflict
        warnings.append(
            "This change conflicts and blocks later ones. Port it by hand with the line "
            f"`Parity-Source: {source.repository}@{sha}` in the commit message:\n"
            + "\n".join([line(source, sha, subject), *(f"  - `{f}`" for f in files)]))
    for sha, subject, files in held:
        warnings.append("Workflow files must be ported by hand:\n" + "\n".join(
            [line(source, sha, subject), *(f"  - `{f}`" for f in files)]))
    if unexplained:
        warnings.append("These files differ with no change waiting to sync:\n"
                        + "\n".join(f"- `{path}`" for path in unexplained))
    update_pr(applied, source, warnings)
    update_issue("\n\n".join(warnings))
    report = "\n\n".join([f"## Parity with {source.repository}",
                          f"{len(applied)} changes to bring in.",
                          f"{len(different)} files currently differ.", *warnings])
    print(report)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write(report + "\n")


if __name__ == "__main__":
    main()
