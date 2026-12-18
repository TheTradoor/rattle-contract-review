"""Read source-level Rattle contracts from local Git objects. Python 3.10+."""
import argparse
import bisect
import difflib
import json
import os
import posixpath
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


@dataclass(frozen=True)
class Clause:
    function: str
    text: str
    line: int

    def key(self):
        return self.function, self.text


def scanner():
    override = os.environ.get("RATTLE_CONTRACT_SCAN")
    directory = Path(__file__).resolve().parent
    candidates = [Path(override)] if override else [
        directory / "bazel-bin/contract_scan", directory / "out/contract_scan",
    ]
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.resolve()
    raise ValueError("build the Rattle scanner first (see README), or set RATTLE_CONTRACT_SCAN")


def clauses(source):
    data = source.encode("utf-8")
    run = subprocess.run([scanner()], input=data, capture_output=True)
    if run.returncode:
        detail = run.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(detail or f"Rattle scanner exited with {run.returncode}")
    found = []
    newlines = [i for i, byte in enumerate(data) if byte == 10]
    for row in run.stdout.splitlines():
        try:
            name, size, start, end = map(int, row.split())
            if not (0 <= name <= name + size <= start < end <= len(data)) or (size == 0 and name != 0):
                raise ValueError("invalid span")
            owner = data[name:name + size].decode("utf-8") if size else "<file>"
            clause = data[start:end].decode("utf-8")
        except ValueError as exc:
            raise ValueError(f"invalid range from Rattle scanner: {row!r}") from exc
        found.append(Clause(owner, clause, bisect.bisect_left(newlines, start) + 1))
    return found


def git(repo, *args):
    run = subprocess.run(["git", "-C", repo, "--literal-pathspecs", *args],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if run.returncode:
        raise ValueError(os.fsdecode(run.stderr).strip())
    return run.stdout


def revision(repo, ref):
    return git(repo, "rev-parse", "--verify", "--end-of-options",
               ref + "^{commit}").decode().strip()


def tree_entries(data):
    for record in data.split(b"\0"):
        if record:
            head, path = record.split(b"\t", 1)
            mode, _, oid = head.decode().split()
            yield os.fsdecode(path), (mode, oid)


@dataclass(frozen=True)
class Entry:
    mode: str
    oid: str
    links: tuple


def resolve(repo, commit, path, mode, oid):
    links = []
    seen = set()
    is_source = path.endswith((".rt", ".antt"))
    while mode == "120000" and is_source:
        target = os.fsdecode(git(repo, "cat-file", "blob", oid))
        if path in seen:
            raise ValueError(f"symlink cycle at {path}")
        seen.add(path)
        links.append((path, target))
        path = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
        if path == ".." or path.startswith(("/", "../")):
            raise ValueError(f"symlink leaves repository: {links[-1][0]}")
        found = dict(tree_entries(git(repo, "ls-tree", "-z", "--full-tree", commit, "--", path)))
        if path not in found:
            raise ValueError(f"missing tracked symlink target: {path}")
        mode, oid = found[path]
        if mode not in {"100644", "100755", "120000"}:
            raise ValueError(f"expected a source file at {path}")
    return Entry(mode, oid, tuple(links))


def files(repo, commit, scope):
    listing = git(repo, "ls-tree", "-rz", "--full-tree", commit, "--", scope)
    return {path: resolve(repo, commit, path, *entry)
            for path, entry in tree_entries(listing)}


def category(path):
    parts = PurePosixPath(path).parts
    if path.endswith(".rt"):
        return "Rattle source"
    if path.endswith(".antt"):
        if "specs" in parts or "lemmas" in parts:
            return "spec or lemma"
        if "proofs" in parts:
            return "proof"
        return "other AnTT"
    return "other file"


def read_source(repo, entry):
    if entry is None or entry.mode not in {"100644", "100755"}:
        return ""
    return git(repo, "cat-file", "blob", entry.oid).decode("utf-8")


def label(path):
    return json.dumps(path, ensure_ascii=False) if not path.isprintable() else path


def print_clause(prefix, clause):
    print(f"{prefix} L{clause.line}  {clause.function}")
    for line in clause.text.splitlines():
        print(f"{prefix}   {line}")


def link_note(entry):
    if not entry or not entry.links:
        return ""
    return " -> " + " -> ".join(label(target) for _, target in entry.links)


def inventory(repo, tree):
    total = 0
    rt_files = 0
    for path, entry in sorted(tree.items()):
        role = category(path)
        if role == "Rattle source" and entry.mode.startswith("100"):
            try:
                result = clauses(read_source(repo, entry))
            except ValueError as exc:
                raise ValueError(f"{path}: {exc}") from exc
            rt_files += 1
            total += len(result)
            print(f"{label(path)}{link_note(entry)}  [{len(result)} clauses]")
            for item in result:
                print_clause(" ", item)
        else:
            print(f"{label(path)}{link_note(entry)}  [{role}]")
    print(f"Total: {total} clauses across {rt_files} .rt paths")


def changes(repo, old, new):
    count = 0
    for path in sorted(old.keys() | new.keys()):
        before, after = old.get(path), new.get(path)
        if before == after:
            continue
        count += 1
        status = "added" if before is None else "deleted" if after is None else "modified"
        role = category(path)
        print(f"\n{status}  {label(path)}  [{role}]")
        if link_note(before) or link_note(after):
            print("  base" + (link_note(before) or " (direct or absent)"))
            print("  head" + (link_note(after) or " (direct or absent)"))
        if role not in {"Rattle source", "spec or lemma"}:
            continue
        try:
            left, right = read_source(repo, before), read_source(repo, after)
            if role == "spec or lemma":
                print("".join(difflib.unified_diff(left.splitlines(True), right.splitlines(True),
                                                    "base", "head")), end="")
                continue
            a, b = clauses(left), clauses(right)
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        matcher = difflib.SequenceMatcher(None, [c.key() for c in a], [c.key() for c in b],
                                          autojunk=False)
        edits = [op for op in matcher.get_opcodes() if op[0] != "equal"]
        if not edits:
            print("  Extracted clauses match. Review the file diff for other edits.")
        for _, i, j, k, m in edits:
            for item in a[i:j]:
                print_clause("-", item)
            for item in b[k:m]:
                print_clause("+", item)
    print(f"\nChanged paths in scope: {count}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="path to the Git repository")
    sub = parser.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("map", help="list source clauses and other files")
    scan.add_argument("ref")
    diff = sub.add_parser("diff", help="compare source clauses and list every changed path in scope")
    diff.add_argument("base")
    diff.add_argument("head")
    for p in (scan, diff):
        p.add_argument("scope", help="literal path relative to the repository root, or .")
    args = parser.parse_args(argv)
    try:
        path = PurePosixPath(args.scope)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("scope must be relative to the repository root")
        refs = [args.ref] if args.command == "map" else [args.base, args.head]
        commits = [revision(args.repo, ref) for ref in refs]
        trees = [files(args.repo, sha, str(path)) for sha in commits]
        if not any(trees):
            raise ValueError("scope matched no tracked files in the selected revision(s)")
        print("Revision:", " -> ".join(commits))
        if args.command == "map":
            inventory(args.repo, trees[0])
        else:
            changes(args.repo, *trees)
        return 0
    except (ValueError, OSError) as exc:
        print(f"review: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
