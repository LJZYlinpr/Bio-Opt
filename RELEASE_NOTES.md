# BioOpt v0.2.0

BioOpt v0.2.0 brings the combined reproduce–observe–audit–exercise–retrieve–optimize workflow, the paired benchmark engine, six offline Skill packages, and a scoped knowledge index.

## Included evidence

- **Gold:** one expert-led SpatialZ expression-synthesis case. Three reported MERFISH generation cases matched the listed coordinates, labels, descriptor blocks, and expression arrays. The 3.94× result applies to the recorded in-memory scope and settings.
- **Silver:** five cases independently reviewed on 2026-12-28: Bioframe I01, SciPy N02, scikit-bio D03, Scanpy R02, and Squidpy nhood_R2. Each record states its exact versions, inputs, measured gates, fallback conditions, and negative results.
- **Shared replay:** the five Silver reports, recalculation tables, source mapping, and portable strict-function replay are under the [campaign archive](trajectories/campaigns/omics-depth-20261228/silver/README.md). Frozen reviewer source snapshots are kept byte-for-byte in the [source snapshot archive](trajectories/campaigns/omics-depth-20261228/silver/review/source-snapshot.md); the original SHA manifest is retained for recheck after extraction.
- **Watcher R5:** adds source-backed monotonic CPU, storage, TCP, and GPU-board busy accounting with conservative treatment of missing or conflicting coverage. It leaves collection cadence and resource thresholds unchanged. The [coverage guide](docs/watch-coverage.md) distinguishes measured lower bounds from unavailable resource evidence.

## Validation scope

The strict archive check accepts exactly one Gold and five Silver records. The catalog and portable knowledge index include only those accepted cases; rejected and inconclusive steps appear separately as counterexamples. The shared replay validates the listed function contracts on its portable fixtures and does not recalculate historical performance.

The independent evaluations are scoped technical reviews, not guarantees for arbitrary inputs, versions, hardware, calling patterns, or concurrency. A recorded fallback or negative case is part of the evidence and must be respected. See each linked case report before transferring a change.

The regression run passed 124 product tests. Five existing Studio sandbox tests failed because the main host could not create a `bwrap` isolation environment; Studio sandbox compatibility is therefore unverified. The optional Studio runner requires Linux bubblewrap and permission to create its sandbox.

For a source checkout, start with the bilingual [README](README.md) and the full [new-repository tutorial](docs/new-repository.md).
