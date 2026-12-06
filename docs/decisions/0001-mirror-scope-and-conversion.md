# 0001. The mirror commits the API JSON and converts through Weft

- Status: proposed
- Date: 2026-12-06
- Settles: open points 1 and 2 of Weft decision [0015](https://github.com/zwelz3/weft/blob/main/docs/decisions/0015-flexo-mirror-extension.md)

## Context

Weft decision 0015 makes the Flexo MMS mirror an optional extension in a separate repository and leaves two interface questions to the maintainer.

1. Which graphs the extension mirrors. Weft decision 0001 commits the SysML v2 API JSON of each git commit to Flexo at tier 1. No record states whether Weft's derived graphs (the normative graph and the planned projection) are also committed.
2. How the extension obtains the conversion. A mirrored element's identifier matches Weft's only when the conversion uses the toolkit build of Weft decision 0011 and the source names of Weft R2.4 (each file's path relative to the project root, with `/` separators, read with LF line ends). Weft states no interface that returns a commit's API JSON under those conditions.

flexo-mms-sysmlv2 derives its own RDF from the API JSON it receives. It types each element with one class in `https://www.omg.org/spec/SysML#` and mints `urn:sysmlv2:element:<id>` on every deployment ([Weft's report to its maintainers](https://github.com/zwelz3/weft/blob/main/docs/outreach/flexo-sysmlv2-rdf.md)). Weft's normative graph types each element with OMG's metaclass `$id` and mints element IRIs under the project's base. The two graphs describe the same model with different IRIs.

## Decision

Proposed for the maintainer's acceptance.

1. The mirror commits the SysML v2 API JSON of each git commit, and nothing else. Weft's derived graphs are not committed to Flexo. A Flexo user queries the RDF that flexo-mms-sysmlv2 derives. A Weft user queries Weft's graph from the checkout. Mirroring Weft's graph is reconsidered when a consumer needs it in Flexo.
2. Weft exposes the conversion, and the mirror calls it. Weft states, as a requirement with an acceptance test, a function and a command that return a commit's SysML v2 API JSON. The conversion uses the toolkit build Weft pins and R2.4's source names. The mirror pins Weft by commit and calls that interface. It does not build the toolkit or name sources itself.

## Consequences

Element identifiers in Flexo match the identifiers in Weft's element IRIs for every commit the mirror converts, because one implementation produces both.

A change to Weft's toolkit build or source naming reaches the mirror when its Weft pin moves, and not before.

Weft gains one requirement and its test (a change to Weft, per rule 9 of [AGENTS.md](../../AGENTS.md)). The interface is tier 0: it needs no network and no Flexo.

Flexo holds two RDF views of the model only if the mirror later commits Weft's graph. Until then, the differences listed in Weft's graph contract (Differences from Flexo's RDF) describe how a Flexo user's queries differ from a Weft user's.

## Alternatives considered

The mirror also commits Weft's normative graph, in a named graph beside the API JSON. Flexo would then hold both RDF views of each commit. No consumer has asked for Weft's graph in Flexo, and the second view doubles what a Flexo user has to tell apart.

The mirror repeats the toolkit build and R2.4's naming itself. It needs no change to Weft. Two implementations of the same naming rules drift, and an identifier mismatch between Flexo and Weft would surface only as missing links.
