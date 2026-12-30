# flexo-weft

A one-way mirror of a [Weft](https://github.com/zwelz3/weft) project's git history into
[Flexo MMS](https://github.com/Open-MBEE/flexo-mms-layer1-service), through the standard
SysML v2 API that [flexo-mms-sysmlv2](https://github.com/Open-MBEE/flexo-mms-sysmlv2)
serves. Each git commit becomes one Flexo commit holding the model as SysML v2 API JSON,
with the same element identifiers as Weft's element IRIs. Tools that speak the SysML v2
API, such as Kotar, can then read the model Weft edits as a live, versioned model instead
of a git clone.

This is the optional tier 1 mirror of Weft decision 0001, built outside Weft's package as
Weft decision 0015 requires. Git stays the record. Nothing flows from Flexo back to git
(tier 2 is out of plan), and Flexo is never the authoritative store. Weft carries no Flexo
code. The design, the identity rules and the provisional answers to decision 0015's open
points are in [docs/DESIGN.md](docs/DESIGN.md).

## Contents

- `src/flexo_weft/`: the mirror (`flexo-weft` command).
- `scripts/fetch-images.sh`: pulls the Flexo images from Docker Hub without Docker and extracts the jars.
- `scripts/flexo-up.sh`, `scripts/flexo-down.sh`, `scripts/flexo-health.sh`: the local stack.
- `scripts/flexo-cors-proxy.py`: the CORS front browser clients go through.
- `scripts/kotar-check.py`: opens a mirrored commit in Kotar, headless.
- `stack/`: the reference deployment's `cluster.trig` seed and a quieter logback configuration.
- `tests/`: unit tests, and an integration test that runs against the local stack and skips when it is down.

## Setup

[pixi](https://pixi.sh) installs Python 3.12, OpenJDK 21 (conda-forge), Weft 0.0.6
(`mdd-weft`) and the toolkit bindings Weft redistributes (`sysmlv2 0.13.0+weft.8`, the
pinned toolkit with Weft's patch series), from Weft's v0.0.6 release assets:

```sh
pixi install
pixi run fetch          # scripts/fetch-images.sh: about 100 MB from Docker Hub
```

The conversion also needs the SysML standard library at the commit Weft pins: set
`WEFT_SYSML_LIBRARY`, pass `--library`, or run `weft library install`.

## The local Flexo stack

```sh
scripts/flexo-up.sh              # start what is not running; idempotent; ends with a health check
scripts/flexo-up.sh --status
scripts/flexo-health.sh
scripts/flexo-down.sh            # stop by recorded PID; keeps the data
scripts/flexo-down.sh --wipe     # also delete the Fuseki database
```

| Service | Port | From |
|---|---|---|
| Apache Jena Fuseki 4.6.1, dataset `/ds` | 9030 | `atomgraph/fuseki:4.6`, the quadstore of the reference compose file |
| Flexo MMS layer 1 | 9080 | `openmbee/flexo-mms-layer1-service:v0.3.1` |
| Flexo SysML v2 API | 9083 | `openmbee/flexo-sysmlv2:v0.2.1` |
| CORS front (`/sysmlv2/`, `/mms/`) | 9084 | `scripts/flexo-cors-proxy.py` |

Each service runs from its extracted jar on the pixi environment's JDK. PID files, logs,
the Fuseki database, the JWT secret and a token minted from it are under `state/`
(gitignored). Layer 1 verifies HS256 tokens against that secret, so no auth service runs;
the SysML v2 service sends the token for any request without one, so local clients need
no token. `flexo-up.sh` loads `stack/cluster.trig` into a new database and creates the org
`sysmlv2`. Settings: `FLEXO_HEAP` (default `6g` per JVM), `FLEXO_SYSMLV2_HEAP` (default
`FLEXO_HEAP`; a 160,000-element commit needs 24g to read back), `FLEXO_TIMEOUT` (seconds
the SysML v2 service waits for layer 1, default 14400), `FLEXO_STORE` (`tdb2`, the
default, on disk; or `mem`, in memory as in the reference compose file), the `FLEXO_*_PORT`
variables, and `FLEXO_STATE`. Every service listens on 127.0.0.1 only, because the SysML
v2 service and the CORS front act with the stack's token for any caller.

## Commands

Run from a Weft project (a directory with `weft.toml`) or pass `-C DIR`. Settings come from
the command line, then the environment (`FLEXO_WEFT_URL`, `FLEXO_WEFT_TOKEN`), then the
`[flexo]` table of a `flexo-weft.toml` beside `weft.toml`:

```toml
[flexo]
url = "http://127.0.0.1:9083"      # the SysML v2 API
project = "sewol-models"           # default: the path of [project] base
name = "Sewol mission engineering model"
json = "full"                      # or "compact"
untracked = ["generated/*.sysml"]  # gitignored sources, read from the working tree
live-branch = "live"
token-file = "~/.config/flexo/token"
```

| Command | What it does |
|---|---|
| `flexo-weft init [--branch B]` | Creates the Flexo project and its default branch (default: the checked-out git branch). |
| `flexo-weft push [REF] [--branch B] [--force]` | Mirrors one commit (default `HEAD`) to the Flexo branch named after its git branch. A commit already mirrored is skipped; one that does not descend from the branch's last mirrored commit is refused without `--force`. Records git commit to Flexo commit. |
| `flexo-weft sync [BRANCH] [--since REV] [--limit N]` | Mirrors every first-parent commit of the branch not yet mirrored, oldest first. A commit that changes nothing under the project root is recorded without converting. |
| `flexo-weft watch [--branch live] [--start B] [--interval S] [--once]` | Mirrors the working tree, on each change, to a separate branch (default `live`) started at the head of the mirrored git branch, for viewers. |
| `flexo-weft status` | The project, the Flexo branches and heads, what the record holds, and how many commits of the checked-out branch are not mirrored. |
| `flexo-weft verify [REF] [--sample N] [--layer1 URL --layer1-token-file F]` | Reads a mirrored commit back through the API (and SPARQL on layer 1) and compares it with the local conversion and with Weft's element IRIs. `--sample 0` compares every element. |
| `flexo-weft convert [REF] [--working-tree] [-o FILE]` | Writes the JSON a push would send, without Flexo. |

Options every command takes: `--url`, `--flexo-project`, `--token`, `--token-file`,
`--library`, `--json full|compact`, `--untracked PATTERN` (repeatable), `--root`,
`--sources PATTERN` and `--profile/--no-profile` (Weft's own `--root`, `--sources` and
`--profile`, for a project whose `weft.toml` has no `[model]` table), and `--record-dir`
(default: `flexo-weft/` in the checkout's git directory).

Examples:

```sh
# Weft's own model
cd /workspace/models/weft && flexo-weft init && flexo-weft push

# fprime-comccsds is derived with the repository root as the project root
cd /workspace/models/fprime-comccsds
flexo-weft push --root /workspace --sources 'models/fprime-comccsds/*.sysml' --profile

# sewol-proto's mission engineering model, with its gitignored generated sources
cd docs/mission_engineering/model
flexo-weft init --untracked 'generated/*.sysml'
flexo-weft sync --untracked 'generated/*.sysml' --since HEAD~5
flexo-weft watch --untracked 'generated/*.sysml'
```

## Kotar

Kotar connects to a Flexo server through a `sysmlv2.flexo.connections` entry. With the
stack up, add one through Kotar's Manage Flexo Connections (or in `settings.json`):

```json
"sysmlv2.flexo.connections": [
  { "name": "Local Flexo (flexo-weft)", "kind": "sysmlv2", "url": "http://127.0.0.1:9084/sysmlv2" }
]
```

The URL is the CORS front, not port 9083: Kotar's page is cross-origin isolated
(`Cross-Origin-Embedder-Policy: require-corp`), so it can read another origin only when the
answer carries CORS headers, and flexo-sysmlv2 v0.2.1 sends none. No token is needed
locally. A `kind: "mms"` entry at `http://127.0.0.1:9084/mms` reaches layer 1 with the
stack's token. What Kotar does with the connection is in Results below;
`scripts/kotar-check.py` repeats it headless.

## Security of the local stack

Every service listens on 127.0.0.1 only. The SysML v2 service and the CORS front send the
stack's administrator token for any request that carries none, so anything that can reach
those ports can change the mirror. The CORS front therefore serves only pages from this
machine (`127.0.0.1`, `localhost`, `[::1]` or a `*.localhost` name, any port) and refuses
a request whose `Origin` names another site with 403; add a site with `--origin` or allow
all with `--any-origin`. The SysML v2 service on 9083 sends no CORS headers, so a page on
another site cannot read it or send it the JSON requests it accepts. The mirror holds only
what git holds and `flexo-weft sync` rebuilds it, but do not expose these ports beyond
the machine.

## Tests

```sh
pixi run test                    # unit tests; the integration test runs when the stack is up
pixi run pytest -m "not integration"
```

The unit tests cover the R2.4 naming (relative `/` names, LF, no byte order mark, the
same ids from two checkout locations), untracked sources at a commit and in the working
tree, the delta and the change list, read-back comparison, identifiers and the record. The
integration test creates a throwaway project on the local stack, pushes, checks that a
second push is skipped, reads every element back and compares it, syncs two more commits
(one that changes the model, one that does not), checks the refusal of a commit that does
not descend from the last one, and runs `watch --once` to a `live` branch.

## Results

Measured on this container (24 cores, 78 GB) with the stack on TDB2, `FLEXO_HEAP=12g`
and, for sewol, `FLEXO_SYSMLV2_HEAP=24g`. "Flexo" is the time of the commit request;
"verify" reads the commit back through the API and compares every element (`--sample 0`
for fprime-comccsds and sewol, 500 sampled for the others) and runs the SPARQL checks.

| Model | Elements (full JSON) | Convert | First commit (whole) | Read-back | Result |
|---|---|---|---|---|---|
| `models/profile-corpus` | 1,949 | 1.0 s | 18 s | 1.1 s | identical; ids equal Weft's IRIs |
| `models/fprime-comccsds` (`--root /workspace --profile`) | 3,368 | 1.3 s | 34 s | 2.7 s | all 3,368 identical |
| `models/weft` | 27,278 | 4.7 s | 207 s | 13 s | identical; ids equal Weft's IRIs |
| sewol-proto `wb/sandbox`, `docs/mission_engineering/model` with `generated/*.sysml` | 163,690 (105,946 compact) | 19 s | 3,302 s (55 min) | 113 s | all 163,690 identical; 9.4 million triples; ids equal Weft's IRIs (451 requirements minted by short name) |

`sync` of the last five commits of `models/weft` (branch `hist`): the first sent whole
(26,960 elements, 89 s), then deltas of 1,505, 827 and 1,202 elements (67, 57 and 65 s)
and of 2 elements (44 s). The cost of a commit is set by the size of the model more than
by the size of the change, because layer 1 rewrites the branch's state on each commit.

The sewol model is past what this stack handles comfortably:

- Its first commit took 55 minutes in layer 1, longer than flexo-sysmlv2's default
  30-minute request timeout (`FLEXO_DEFAULT_TIMEOUT=1800`), so the first `push` failed with
  `HTTP 500 Request timeout has expired [url=.../branches/wb-sandbox/graph,
  request_timeout=1800000 ms]` while layer 1 went on and finished the load. `flexo-up.sh`
  now sets the timeout to 4 hours (`FLEXO_TIMEOUT`), and `push` adopts a branch head that
  already holds exactly the converted state (compared after read-back) instead of loading
  the model again; the retry adopted the commit in 175 s.
- With a 12 GB heap, flexo-sysmlv2 failed (HTTP 500 after 353 s, heap full, no message
  logged) to answer `GET .../commits/{id}/elements` for that commit; with 24 GB it
  answered in 133 s.
- The Fuseki database grew to about 24 GB for the four projects.

For a model this size the options are `--json compact` (a seventh of the bytes),
`FLEXO_STORE=mem`, or a Flexo deployment sized for it.

**Kotar** (served with `python -m workbench.kotar --checkout <sandbox> --port 9090`,
a fresh Chromium profile, the connection above):

- Manage Flexo Connections accepted the connection; Test connection and Set active worked.
- The project list showed the mirrored projects; the History tab showed each branch head
  but no earlier commits, because flexo-sysmlv2 answers every commit with
  `previousCommit: null`.
- Inspect elements on the head of `weft-weft` read `GET .../commits/{id}/elements` and
  showed the snapshot view of the model. Kotar first asked for
  `application/vnd.sysmlv2.s2c+cbor`, got 406, and retried as JSON; its `HEAD .../commits/{id}/changes`
  got 501, which it tolerated.
- On `sewol-models` (`scripts/kotar-check.py --project sewol-models --branch wb-sandbox`),
  Kotar listed the project and its head commit and sent Inspect elements: the 406 answer to
  the CBOR request took 104 s (flexo-sysmlv2 builds the whole answer before it checks the
  media type) and the JSON answer, 308 MB, arrived after 97 s, but the snapshot view had not
  appeared 15 minutes later. Kotar reads a model of that size from a git checkout, not
  through a whole-commit `GET .../elements`.

## Differences from Weft's graph

The mirror holds the same elements as Weft's normative graph, by the same ids. It is not
the same graph:

| | Weft | Flexo (flexo-sysmlv2 v0.2.1, layer 1 v0.3.1) |
|---|---|---|
| Element IRI | `{base}element/<id>`, or `{base}requirement/<short name>` | `urn:sysmlv2:element:<id>` on every project |
| Types | Every metaclass the element is, through the vocabulary | The most specific metaclass only; the hierarchy that `cluster.trig` seeds is not visible from a commit's query endpoint, so `rdfs:subClassOf*` finds nothing |
| Arrays | Ordered where the metamodel says so | Unordered triples, plus the whole array as a JSON string under `urn:sysmlv2:annotation:json:<key>` |
| History | git | One Flexo commit per git commit; `previousCommit` is always `null`, and the commit description is dropped, so the git-to-Flexo mapping lives in the mirror's record |
| Derived graphs (projection, conformance) | Built by Weft | Not mirrored (decision 0015 open point 1; see DESIGN.md) |

Flexo also stores a JSON `null` as `rdf:nil` and a number as `xsd:decimal` (the API
returns integers as integers).

A SPARQL consumer joins the two by the id: the last path segment of a Weft element IRI is
the id after `urn:sysmlv2:element:`. verify checks this with Weft's own minting
(`weft.normative.element_iris`) on every model above: every element IRI of the form
`element/<id>` ends in the mirrored id (`element_iris_not_ending_in_the_mirrored_id` is 0).
A requirement with a declared short name is minted as `requirement/<short name>`, so a
join for those goes through Weft's minting (7 of profile-corpus's 1,949 elements).

## License

Apache-2.0, like Weft. `stack/cluster.trig` is copied unchanged from
Open-MBEE/flexo-mms-sysmlv2 (Apache-2.0). The Flexo images and Kotar are fetched, not
redistributed; Kotar is proprietary and used under its own license agreement.
