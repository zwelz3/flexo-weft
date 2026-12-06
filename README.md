# flexo-weft

flexo-weft is the optional Flexo MMS mirror for [Weft](https://github.com/zwelz3/weft). Weft's decision [0015](https://github.com/zwelz3/weft/blob/main/docs/decisions/0015-flexo-mirror-extension.md) places the mirror in this repository and keeps it out of Weft's package.

A Weft project keeps its SysML v2 textual notation in git, and git is the record (Weft decision [0001](https://github.com/zwelz3/weft/blob/main/docs/decisions/0001-git-is-the-record.md)). At tier 1 of that decision, a CI step converts each commit to SysML v2 API JSON and commits it to Flexo MMS, so Flexo holds a one-way mirror of the project's git history. Nothing in Flexo returns to git.

The repository holds no code. Its first record, [docs/decisions/0001-mirror-scope-and-conversion.md](docs/decisions/0001-mirror-scope-and-conversion.md), proposes which graphs the mirror commits and how it obtains the conversion. Work is tracked in this repository's issues.

The name follows the Open-MBEE convention for tools that connect to Flexo (`flexo-<tool>`, as in `flexo-sysml-toolkit` and `flexo-change-adapter`). The repository is not part of the Open-MBEE organization.

## License

Apache-2.0. See [LICENSE](LICENSE).
