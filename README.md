# Rattle contract review

A file in Rattle's zlib example promises that refilling a bit reader leaves at least 56 bits available. That file is a Git symlink. Edit the promise in the file it points to and a diff scoped to the example comes back empty.

This little Python tool reads both revisions from Git, follows tracked source-file links and prints the actual clause that moved, appeared or disappeared. It also shows spec and lemma edits alongside the changed file list. It grew out of a question from LakBud about what a human should read when reviewing a Rattle change. [Upstream discussion](https://github.com/anthropics/rattle/issues/24)

## Try the 56-bit example

You'll need Git and Python 3.10+ on Linux or macOS. From this repository, with a local checkout of Rattle at `../rattle`, run:

```sh
python3 replay.py ../rattle
```

The replay reads upstream commit `3237c1496bb7566637d2bacf51c67d8c984d4e56`. It counts the clauses in two examples, then copies one source link and its target into a temporary repo. In the second fixture commit it deletes one postcondition from the target. Your checkout stays clean.

```text
Plain Git diff scoped to zlib: 0 paths

modified  rattle/examples/zlib/common/src/bits.rt  [Rattle source]
  base -> ../../../../third_party/fdeflate/examples/zlib/common/src/bits.rt
  head -> ../../../../third_party/fdeflate/examples/zlib/common/src/bits.rt
- L24  refill
-   ensures full { 56 ≤ result.count }

Changed paths in scope: 1
```

The edit is deliberate. The upstream source still has the lower bound. An unrestricted Git diff shows the target edit as usual. [Original postcondition](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/third_party/fdeflate/examples/zlib/common/src/bits.rt#L19-L25)

## Review a commit

```sh
python3 review.py --repo ../rattle map HEAD rattle/examples/exprc
python3 review.py --repo ../rattle diff BASE HEAD rattle/examples/zlib
python3 -m unittest -v
```

Replace `BASE` and `HEAD` with two revisions available in your checkout. The last argument is a literal repository-relative path. Use a single file to narrow the output. The tool reads committed blobs even if your working tree has local edits. There's no compiler bootstrap or package install.

- **Map** lists tracked paths in the selected scope and prints explicit `requires`, `ensures` and `always` blocks in Rattle source. Line numbers refer to the resolved source. The nearest preceding `fn` name is a navigation hint.
- **Diff** shows removed and added clause text with old and new line numbers. It also prints full text diffs for AnTT files under `specs/` and `lemmas/`. It lists other changed paths, including proof, implementation and build files. Renames appear as an addition and a deletion.
- **Links** to source files resolve inside each commit, including chains of file links. A changed target shows up under the alias. A missing target, a cycle, a link outside the repository or a path through a directory symlink stops the scan with an error.

## Snapshot

| Upstream example | .rt paths | requires | ensures | always | Clauses behind file links |
| --- | ---: | ---: | ---: | ---: | ---: |
| exprc | 8 | 8 | 37 | 0 | 0 |
| zlib | 54 | 310 | 335 | 6 | 169 across 8 paths |

Counts are per logical source path at the pinned commit. A clause is an explicit block in the source. One block can express several conditions or generate multiple proof obligations.

## What still needs a human

Read the changed clause together with its function signature, attributes and imported definitions. A field type, an alias, a crate-wide `#![total]` or an imported definition can change the meaning of the same text. The scanner tracks file links, but does not traverse module imports, expand macros or resolve names. Same-named methods can have the same display label. Edits outside the selected path are visible only through the file links it follows.

Use the full Git diff to see every implementation change. Use Rattle and AnTT for an actual proof verdict. This independent companion reads source and records where to look. [Rattle threat model](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/THREAT_MODEL.md)

Licensed under Apache-2.0.
