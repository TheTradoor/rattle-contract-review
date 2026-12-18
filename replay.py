"""Replay the zlib example using the exact upstream revision and a temporary Git repo."""
import argparse
import collections
import os
from pathlib import Path
import subprocess
import tempfile

import review

UPSTREAM = "3237c1496bb7566637d2bacf51c67d8c984d4e56"
ZLIB = "rattle/examples/zlib"
ALIAS = ZLIB + "/common/src/bits.rt"


def verify_counts(repo):
    for scope, expected in [
        ("rattle/examples/exprc", (8, 45, 0, 0)),
        (ZLIB, (54, 651, 8, 169)),
    ]:
        tree = review.files(repo, UPSTREAM, scope)
        paths = [(path, entry) for path, entry in tree.items() if path.endswith(".rt")]
        kinds = collections.Counter()
        linked_count = 0
        for _, entry in paths:
            extracted = review.clauses(review.read_source(repo, entry))
            kinds.update(c.text.split()[0] for c in extracted)
            if entry.links:
                linked_count += len(extracted)
        result = len(paths), sum(kinds.values()), sum(bool(e.links) for _, e in paths), linked_count
        print(f"{scope}: {result[0]} paths, {result[1]} clauses, "
              f"{result[2]} linked paths with {result[3]} clauses")
        if result != expected:
            raise ValueError(f"unexpected inventory: {result}, expected {expected}")


def replay(repo):
    link = os.fsdecode(review.git(repo, "cat-file", "blob", UPSTREAM + ":" + ALIAS))
    clause = "        ensures full { 56 ≤ result.count }\n"
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        alias = root / ALIAS
        target = (alias.parent / link).resolve()
        relative = target.relative_to(root).as_posix()
        original = review.git(repo, "cat-file", "blob", UPSTREAM + ":" + relative)
        if original.count(clause.encode()) != 1:
            raise ValueError("the selected postcondition did not match exactly once")
        alias.parent.mkdir(parents=True)
        target.parent.mkdir(parents=True)
        alias.symlink_to(link)
        target.write_bytes(original)
        review.git(root, "init", "-q")
        for step in ("baseline", "remove refill postcondition"):
            if step != "baseline":
                target.write_bytes(original.replace(clause.encode(), b""))
            review.git(root, "add", "-A")
            review.git(root, "-c", "user.name=Review fixture", "-c",
                       "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
                       "commit", "-qm", step)
        direct = review.git(root, "diff", "--name-only", "HEAD^", "HEAD", "--", ZLIB)
        if direct:
            raise ValueError("the fixture unexpectedly changed a path under zlib")
        print("\nPlain Git diff scoped to zlib: 0 paths")
        left = review.files(root, review.revision(root, "HEAD^"), ZLIB)
        right = review.files(root, review.revision(root, "HEAD"), ZLIB)
        lost = set(c.key() for c in review.clauses(review.read_source(root, left[ALIAS])))
        lost.difference_update(c.key() for c in review.clauses(review.read_source(root, right[ALIAS])))
        if lost != {("refill", clause.strip())}:
            raise ValueError(f"unexpected removed clauses: {lost}")
        review.changes(root, left, right)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", help="local checkout of anthropics/rattle containing the pinned commit")
    args = parser.parse_args()
    try:
        verify_counts(args.repo)
        replay(args.repo)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"replay: {exc}\n")
