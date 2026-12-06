# Working rules

Invariants for any session on this repository. Read [README.md](README.md), the records in [docs/decisions/](docs/decisions/), and Weft's decision [0015](https://github.com/zwelz3/weft/blob/main/docs/decisions/0015-flexo-mirror-extension.md) before proposing a design change. Work is tracked in this repository's issues. Project status for the OpenMBEE Workshop 2027 stays in [zwelz3/weft#32](https://github.com/zwelz3/weft/issues/32).

## Invariants

1. **Git is the record, and the mirror is one-way.** The mirror commits to Flexo MMS what git holds and reads nothing back into git. Two-way synchronization and Flexo as the authoritative store are out of scope (Weft decision 0015).

2. **Element identifiers come from Weft's conversion.** A mirrored element's identifier matches the identifier in Weft's element IRI only when the conversion uses the toolkit build of Weft's decision 0011 and the source names of Weft's R2.4. This repository does not reimplement either (decision 0001 here, once accepted).

3. **IRIs are minted only into namespaces their owner controls.** The mirror mints no IRI in Weft's project namespaces. It writes no link from Weft's graph to an identifier in a shared namespace such as `urn:sysmlv2:element:`.

4. **Dependencies off PyPI are pinned by commit.** Weft, sysml-toolkit, and any Flexo client resolved from source are pinned by commit hash in the repository.

5. **No credentials in the repository.** Flexo endpoints and tokens come from the environment of the CI step that runs the mirror.

6. **The repository is licensed under Apache-2.0.** Every dependency that ships with the mirror is checked for compatibility before packaging.

7. **A record written before the work is a plan.** Changelog entries are written at release time, from what shipped.

8. **Pull requests are reviewed, then merged by request.** Work reaches `main` through a pull request on a branch of this repository. A pull request merges with a merge commit pinned to the head it was reviewed at, only when CI is green on that head and the maintainer has asked for the merge.

9. **Changes the mirror needs in a dependency go to the dependency.** A change to Weft is a pull request on [zwelz3/weft](https://github.com/zwelz3/weft). A change to Flexo MMS is a report or pull request on the Open-MBEE repository, filed by the maintainer.

## Style

Draft documents with the `better-language-skill` skill when it is available. Otherwise: American English spelling. Section headings are sentences or noun phrases. No em-dashes for sentence flow. State material impersonally in documentation. Do not estimate work in calendar time. One claim per sentence. No hedging, filler, or rhetorical questions. Lists only for parallel items; argument stays in prose.
