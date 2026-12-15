# Learning Path parser PR check

`.github/workflows/learning-path-parser.yml` runs on every `pull_request`, with
no branch/path filters or `needs` dependencies. It also supports manual dispatch.
The job uses an independent GitHub-hosted `ubuntu-24.04` runner and the existing
locked Python 3.13 dependencies, selecting only the `parser` dependency group.
It requires no secrets and performs no embedding, chunk-file or vector-store writes.

## Source and invocation

CI uses a shallow sparse checkout of the public
`ArmDeveloperEcosystem/arm-learning-paths` `production` branch, retaining
`/content/**/*.md` and `/layouts/shortcodes/comparison-results-table.html`.
These are exactly the source paths read by production's archive reader. The pinned
checkout action uses `blob:none` filtering for sparse checkouts, avoiding unrelated
media. The checkout's exact `git rev-parse HEAD` SHA is passed to the checker and
recorded in its report. The production `Repository` indexes those source bytes.
Both acquisition paths share production's presence validation: the snapshot must
contain published Learning Path and Install Guide pages. Curated CSV sources from
another family cannot make an incomplete snapshot pass.

To reproduce CI locally, from the repository root:

```sh
git clone --depth 1 --filter=blob:none --no-checkout --branch production \
  https://github.com/ArmDeveloperEcosystem/arm-learning-paths.git learn-content
git -C learn-content sparse-checkout set --no-cone \
  '/content/**/*.md' '/layouts/shortcodes/comparison-results-table.html'
git -C learn-content checkout
content_revision=$(git -C learn-content rev-parse HEAD)
cd embedding-generation
uv sync --locked --only-group parser
uv run --locked --only-group parser python acquisition/check_learning_paths.py \
  --content-root ../learn-content --content-revision "$content_revision" \
  --report parser-report.json
```

To reproduce an older snapshot, fetch and check out the reported SHA in the content
repository before running the checker. Always pass that checkout's actual HEAD SHA.
Without the two content arguments, the checker also supports the production
`acquire_repository("learning_paths", session)` archive acquisition path; set
`LEARN_LEARNING_PATHS_REF=<reported SHA>` to pin that mode. Publication filtering
uses the current UTC time, as production does.

The check selects production `Repository.discovered_sources()` (published LP
roots and Install Guides), plus repository-backed `URL` and `Transcript Source URL`
entries in `vector-db-sources.csv`. It uses the production URL normalizer and
canonical/alias lookup. Rows with retired/unpublished primary repository URLs are
omitted in full, including their transcripts, as in production reconciliation.
Missing transcript sources still fail for retained rows. Courses and Insights
use a different public-HTML acquisition path and are outside this repository check.

Each selected source goes through `Repository.documents(url)`, the same method
called by `LearnSources.documents()` during ingestion. This includes nested pages,
Hugo shortcodes, frontmatter rendering and the shared HTML parser. Already parsed
scopes are skipped. Bodyless pages are allowed. Success means the parser completed;
the check makes no assertions about particular content or parsed output.

Parse failures return a nonzero exit code and include the source URL, selected
source file paths and exception. Unknown-shortcode errors include the exact file
and shortcode name. Other scopes are still attempted. Acquisition/index failures
also fail the job; the production acquisition log records the resolved SHA before
indexing. Reports are retained as the `learning-path-parser` Actions artifact and
displayed in the job summary, including on failure when a report was produced.

## Timing and acceptance evidence

The report separates:

- `acquisition_and_index_seconds`: reading source files, frontmatter parsing and
  publication/URL indexing. In archive mode this also includes revision resolution
  and archive download. In CI's sparse-checkout mode, the separate acquisition step
  and its Git setup time must be included when evaluating total job duration.
- `parser_seconds`: selected source document parsing, including scope traversal.
- `command_seconds`: the checker from its entry point, including acquisition and
  source selection; interpreter startup/import time is outside this measurement.
- `pages_selected`, `pages_parsed`, source URL and document counts. Failed scopes
  can have parsed some pages before raising; `pages_parsed` counts complete scopes
  only. Documents may overlap when independently curated scopes overlap.

The workflow summary additionally measures elapsed time from its first step
through the summary, including checkout and dependency setup. This is **not** the
complete job time: use the completed Actions job's `startedAt`/`completedAt` for
setup, all steps, artifact upload and post-job cleanup. Use the workflow attempt's
`startedAt` and job `startedAt` to account for scheduling delay. A rerun's original
creation timestamp includes human delay and is not a runner-contention measure.

Baseline observations retrieved on 2026-12-15 (successful first-attempt PR runs):

| Run | Longest integration job | Full job duration | Workflow start to job completion |
| --- | --- | ---: | ---: |
| [Dec 7](https://github.com/arm/mcp/actions/runs/47859041232) | `ubuntu-24.04-arm` | 257 s | 264 s |
| [Dec 10](https://github.com/arm/mcp/actions/runs/48650074930) | `ubuntu-24.04` | 293 s | 297 s |

The [Dec 10 knowledge-base unit job](https://github.com/arm/mcp/actions/runs/48650075017)
took 48 s. Integration testing is the baseline comparison target in these sampled
PR runs. These historical observations are context, not evidence that the new job
meets the performance requirement.

Local verification on 2026-12-15 used macOS arm64, Python 3.13.15 and uv 0.13.4
already installed, with a fresh dependency cache/environment and fresh sparse
checkout. Content SHA: `c6a399a91e2446862c9a00503796a4d67d8d3ff1`.

| Local phase | Duration |
| --- | ---: |
| Locked parser dependency setup (12 packages) | 0.77 s |
| Content clone, sparse checkout and SHA lookup | 5.64 s |
| Checker process including interpreter/imports | 13.19 s |
| Total of these local phases | 19.61 s |
| Document parser within checker | 10.01 s |

All 3,530 selected pages from 669 source URLs parsed successfully (3,005 nonempty
documents). The sparse checkout contained all 3,695 Markdown sources selected by
the production archive reader at this SHA; the optional comparison-table template
was absent at this revision. The initial archive-based local run was interrupted
after 310 seconds, during document parsing. Its phase durations were not captured;
do not treat it as a completed timing run. None of these local numbers is a CI
result or includes GitHub runner scheduling, action setup, artifacts or cleanup.

**CI performance acceptance remains pending.** Before claiming completion:

1. Run the new workflow alongside all existing checks on representative PR
   revisions, including cold and warm dependency-cache runs. Record PR/code SHA,
   content SHA, runner image, cache state, workflow attempt and workload.
2. Collect the parser artifact and full job timestamps for all workflows on the
   same revision. For example, `gh run view RUN_ID --repo arm/mcp --json
   jobs,startedAt,url` returns the job and step timestamps. Compare actual finish
   times, not just the parser duration or workflow summary elapsed time.
3. Confirm the parser finishes before the longest existing check. Compare all
   checks' start delays and latest completion against comparable baseline runs
   without the job. Parallel declarations alone do not prove absence of runner
   contention. Do not treat fork approval or manual rerun delays as execution time.
4. If total PR completion increases, record the cause and remeasure after an
   adjustment. The production archive streams media bytes even though only source
   files are retained; this can dominate acquisition. Possible follow-up work is
   an immutable content-SHA cache. This check already uses a source-only checkout
   after the initial archive-based local run exceeded five minutes; the parser
   itself took about ten seconds on the same content revision. Source-only
   acquisition shared with production would be a separate pipeline improvement.
   For contention, address runner capacity/class. Do not hide the delay with a
   serial dependency, a stale content snapshot or a parser-only stopwatch.

## Existing-test review

Reviewed `tests/test_learn_repository.py`, `tests/test_generate_chunks.py`, the
source-metadata tests and the existing knowledge-base/integration workflows.
No standalone LP checks were found that assert only parse success for live content.
**Removed tests: 0; removed test lines: 0.** The nine new test functions (18 cases) cover corpus
selection, the exit/report contract, unsupported-shortcode failure, acquisition
failure, empty coverage and the sparse-checkout path (including its shortcode
template), plus file-specific frontmatter/publication errors in the production
parser. Additional regressions cover missing/unpublished required content families,
discarded primary rows with missing or unparseable transcripts, and continued
transcript validation for retained rows. Net testing-code change: 176 added lines.

Retained coverage is distinct from successful parsing:

| Tests | Behavior that a corpus parse cannot prove |
| --- | --- |
| Shortcodes, including `fullscreen-iframe` | Correct text, links, code types, surrounding prose and rejection of missing attributes |
| Frontmatter, heading and routing tests | Correct anchors, FAQs, URL casing, aliases and publication rules |
| Acquisition/reconciliation tests | Safe archive handling, snapshot reuse, missing-source behavior and preservation of previous outputs |
| Chunk/context/metadata tests | Chunk contents, citations, course order, deduplication and filter inheritance |
| Non-LP parser and retrieval tests | Other source formats, retrieval/vector behavior and server integration |

The new job adds coverage of newly published source syntax on each PR. Existing
semantic regression tests remain deterministic and useful even if the live corpus
no longer contains a particular construct. No reduction in test code is claimed.
