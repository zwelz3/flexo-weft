# Design

flexo-weft mirrors a Weft project's git history into Flexo MMS, one way. It is the tier 1
mirror of Weft decision 0001, built outside Weft's package as Weft decision 0015 requires.
Git stays the record and the only place edits are reviewed; Flexo holds a queryable,
versioned copy that tools such as Kotar can read.

## Architecture

```mermaid
flowchart LR
  subgraph checkout[git checkout]
    T[weft.toml + *.sysml at a commit]
    G[gitignored generated/*.sysml<br/>working tree only]
  end
  subgraph fw[flexo-weft]
    S[sources.py<br/>Weft's own readers<br/>R2.4 source names]
    C[convert.py<br/>patched sysmlv2 bindings<br/>full or compact JSON]
    D[delta against the digests<br/>of the branch head]
    R[(record in the git dir<br/>git commit to Flexo commit)]
  end
  subgraph flexo[local Flexo stack]
    A[flexo-sysmlv2<br/>SysML v2 API :9083]
    L[layer 1 :9080]
    F[(Fuseki /ds :9030)]
    X[CORS front :9084]
  end
  K[Kotar in a browser]
  T --> S
  G --> S
  S --> C --> D --> A --> L --> F
  D <--> R
  K -- sysmlv2.flexo.connections --> X --> A
```

| Module | Role |
|---|---|
| `sources.py` | Reads a project's sources at a commit or in the working tree, named as Weft names them. The only module that imports Weft. |
| `convert.py` | Runs the toolkit over the sources (`full` or `compact` JSON), digests elements, and computes the change between two states. |
| `client.py` | Standard-library HTTP client for the SysML v2 API and SPARQL. |
| `record.py` | The local record: which git commit each Flexo commit mirrors, and the element digests of each branch head. |
| `mirror.py` | `init`, `push`, `sync`, `watch`. |
| `verify.py` | Reads a mirrored commit back through the API and through layer 1's SPARQL endpoint and compares it with the local conversion and with Weft's element IRIs. |
| `cli.py` | The `flexo-weft` command. |

The stack (`scripts/flexo-up.sh`) runs the reference deployment of
Open-MBEE/flexo-mms-sysmlv2's `docker-compose/docker-compose.yml` without Docker: Fuseki
4.6.1 (`atomgraph/fuseki:4.6`), `openmbee/flexo-mms-layer1-service:v0.3.1` and
`openmbee/flexo-sysmlv2:v0.2.1`, each from the jars `scripts/fetch-images.sh` extracts
from the images, on OpenJDK 21 from conda-forge. The auth service and the store service
of the full deployment are not needed: layer 1 verifies HS256 tokens against a configured
secret, and the store service only holds large patch strings layer 1 can also keep in the
quadstore. `flexo-up.sh` makes the secret, mints a token for `user01` in `super_admins`
(the claims of the reference deployment's token), and hands it to the SysML v2 service
as its default `Authorization`, so local clients need none.

## Identity and naming rules

| Thing | Rule | Why |
|---|---|---|
| Source name | The file's path relative to the project root, `/`-separated, read as UTF-8 without a byte order mark and with LF line ends. Read through `weft.refs.sources_at` (commit) and `weft.versions.working_tree_sources` (working tree). | Weft SPEC R2.4. The toolkit derives an element's id from its source name (Weft OQ2, spike M2), so any other naming gives different ids. |
| Profile | Added under its packaged name (`weft/library/WeftProfile.sysml`, from `weft.profile.source()`) when the `[model]` table says `profile = true`. | The same sources Weft converts. |
| Generated sources | Files matching an `untracked` pattern (`generated/*.sysml` for sewol) are read from the working tree and named like the others. At a commit they are added beside the commit's files; each record entry lists them under `untracked`. | They are gitignored, so no commit holds them; `tools/weft.sh` and the workbench add them through a scratch index. |
| Toolkit | The `sysmlv2` bindings Weft redistributes in its release (`0.13.0+weft.8`: the pinned commit of decision 0002 with the patch series of decision 0011), scheme 2 ids (the default `graph_format`). | Decision 0015: ids match Weft's only with Weft's toolkit build. |
| Element id | The toolkit's `@id`, unchanged. Flexo stores it as `urn:sysmlv2:element:<id>`; Weft mints `{base}element/<id>` (or `{base}requirement/<short name>` for a requirement with a declared short name). | Verified: every mirrored id equals the id at the end of Weft's element IRI (README, Results). |
| Project id | `[flexo] project` in `flexo-weft.toml`, else the path of `[project] base` as an id (`https://example.org/sewol/models/` gives `sewol-models`). | Stable, readable, and unique per Weft project base. |
| Branch id | The git branch name with every run of characters outside `[A-Za-z0-9_-]` replaced by `-` (`wb/sandbox` gives `wb-sandbox`). | Flexo ids allow only those characters. Two git branches that differ only in those characters collide; none do in the tested repositories. |
| Commit | One git commit, one Flexo commit on the branch; the description is `git <sha> <subject>`. A commit that changes no element makes no Flexo commit and is recorded against the branch's current head. | Flexo refuses an empty commit (HTTP 500). flexo-sysmlv2 v0.2.1 drops the description, so the record is the mapping. |

## How a commit is sent

1. Read the sources at the commit, convert, digest every element (BLAKE2b of the sorted-key JSON).
2. If the record holds the digests of the branch head and the branch's head in Flexo is
   the commit those digests describe, send only the change: each added or changed element
   as a `DataVersion` with the element as payload, each removed element with a `null`
   payload.
3. Otherwise send the whole state with `replace=true`, which replaces the branch's
   content (a model load in layer 1). This covers the first commit on a branch and a
   branch someone else moved.
4. Record the Flexo commit and save the new digests.

`push` refuses a commit that does not descend from the branch's last mirrored commit
(`--force` overrides), so a branch's Flexo history never goes backward. `sync` walks
`git rev-list --first-parent --reverse` of the branch; commits off the first-parent line
(the inside of a merged branch) are mirrored only to their own branch. A commit that
changes no file under the project root is recorded without converting. `watch` polls the
modification times of the sources (and the index) and sends the working tree to a
separate branch (`live`), started at the head of the checked-out branch's mirror, so
viewers see unsaved edits without them reaching the branch that mirrors git.

## The open points of decision 0015, and the provisional defaults

Decision 0015 leaves points 1 and 2 to the maintainer. flexo-weft implements one choice
for each so that it runs; each is easy to change.

**1. Which graphs the extension mirrors.** Default: only the SysML v2 API JSON of each
commit, through the SysML v2 API. Weft's derived graphs (the normative graph and the
projection) are not committed to Flexo. Reasons: the SysML v2 service takes API JSON and
nothing else; the derived graphs are Weft's contract and Weft rebuilds them from the same
commit at tier 0; and committing them would need a second layer 1 repository per project
with its own branches kept in step. If the maintainer wants them in Flexo, the natural
place is a layer 1 repository beside the SysML v2 project (`<project>-graphs`), loaded
with `PUT .../branches/{b}/graph` per commit, which `client.py` can do with the token the
stack mints.

**2. How the extension obtains the conversion.** Default: the extension installs Weft
(`mdd-weft`) and the patched bindings Weft's release redistributes (decision 0011,
revised 2026-12-17), and calls Weft's own readers (`weft.refs.sources_at`,
`weft.versions.model_at`, `weft.versions.working_tree_sources`, `weft.profile.source`,
`weft.standard_library.resolve`) and the bindings' `Session.from_sources(...).to_full_json()`,
as `weft.toolkit.export_texts` does. It neither repeats the build of decision 0011 nor
waits for a new interface. The cost is that these are Weft's internal functions, not a
stated interface: `sources.py` isolates them, and a Weft release that changes them breaks
only that module. The record for the maintainer: if Weft states an interface that returns
a commit's API JSON (for example `weft export-json REF`), `sources.py` and `convert.py`
collapse into one call and the mirror inherits Weft's tests of R2.4.

**3. Whether the Flexo report is filed.** Settled by the maintainer; nothing here depends on it.

Further defaults this repository chose:

| Point | Default | Alternative |
|---|---|---|
| JSON form | `full`: the JSON Weft's normative graph is derived from, so Flexo holds exactly Weft's elements. | `compact` (`--json compact`): the same ids, no implied elements or derived properties, about a seventh of the size, for large models on a small server. |
| Adopting a head | `push` reads the branch head back before a whole commit and records it, without committing, when it already holds exactly the converted state. | Always load (simpler, but a lost answer on a large model costs another full load). The read costs seconds on small models and about 2 minutes on sewol. |
| Quadstore | Fuseki TDB2 on disk (`FLEXO_STORE=tdb2`). | `FLEXO_STORE=mem`, the reference deployment's in-memory dataset: no disk writes (not timed here); a restart loses the mirror, which `flexo-weft sync` rebuilds from git. |
| The record | In the checkout's git directory (`<git common dir>/flexo-weft/`), never committed. | `--record-dir` for CI, which caches the directory between runs. A server-side record (triples on the layer 1 repository) would let any runner recover it; not built. |
| Git tags | Not mirrored. Decision 0001 maps git tags to Flexo locks. | A `push --tag` that creates a SysML v2 tag at the mirrored commit; left out because every lock makes layer 1 keep a snapshot of the whole model. |
| Browser access | A CORS front (`scripts/flexo-cors-proxy.py`, port 9084), because flexo-sysmlv2 v0.2.1 sends no CORS headers. | flexo-sysmlv2 after v0.2.1 has `FLEXO_CORS_ALLOWED_ORIGINS`; with an image that carries it, the front is not needed. |

## What Flexo does with the JSON (measured on this stack)

These are properties of flexo-sysmlv2 v0.2.1 and layer 1 v0.3.1 that a reader of the
mirror meets; the mirror does not change them.

- Element IRIs are `urn:sysmlv2:element:<id>` on every project (Weft OQ7). A SPARQL
  consumer joins Weft's graph to Flexo's by the id after `element/`.
- Each element's `rdf:type` is its most specific metaclass only, in
  `https://www.omg.org/spec/SysML#`. The metaclass hierarchy graph that `cluster.trig`
  seeds is not visible to a query against a commit, so `?x a/rdfs:subClassOf* sysml:Feature`
  finds only elements typed `Feature` itself.
- Array values are kept twice: unordered triples and a JSON string under
  `urn:sysmlv2:annotation:json:<key>`; JSON `null` becomes `rdf:nil`.
- The API reads back exactly what was written: on every model mirrored here, every element
  read back equals the converted element key by key (integers come back as integers).
- `previousCommit` is always `null` (the code that fills it is commented out in v0.2.1),
  so a client cannot walk a branch's history; Kotar's History tab shows only branch heads.
- flexo-sysmlv2 names a project's default branch `Initial` whatever name the request
  gives; branches created later keep their name. Kotar's History tab shows that name.
- `.../commits/{id}/changes` answers 501; Kotar asks for it (`HEAD`) on each commit it opens.
- Kotar first asks for elements as `application/vnd.sysmlv2.s2c+cbor`, gets 406, and
  retries as JSON.
- A commit costs about 40 to 70 seconds on TDB2 for `models/weft` (27,278 elements) even
  when it changes two elements, because layer 1 rewrites the branch's state; most of that
  is Fuseki.
- A whole commit of 163,690 elements (sewol, 9.4 million triples) took 55 minutes in
  layer 1. flexo-sysmlv2 gives up on a layer 1 request after `FLEXO_DEFAULT_TIMEOUT`
  seconds (default 1800) and answers 500 while layer 1 goes on and commits. `flexo-up.sh`
  sets 4 hours, and `push` adopts a branch head that already holds exactly the converted
  state (`mirror.holds`, compared after read-back), so a retry after a lost answer costs
  one read instead of another load.
- flexo-sysmlv2 builds a commit's whole element list in memory: reading those 163,690
  elements failed with a 12 GB heap and took 133 s with 24 GB (`FLEXO_SYSMLV2_HEAP`).
