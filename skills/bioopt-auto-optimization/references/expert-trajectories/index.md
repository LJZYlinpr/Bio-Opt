# Expert decision index

This index points to decisions inside the single expert-led Gold record in this release. Each decision is scoped to the recorded SpatialZ implementation, inputs, and validation.

| Observable signal | Decision to test | Condition to check first | Reference |
| --- | --- | --- | --- |
| A dense score matrix is produced but the consumer reads only spatially eligible pairs | Score only eligible pairs | Membership and ordering must be independent of omitted scores | [Gold bottleneck evidence](../../../../trajectories/gold/spatialz/ljzylinpr/expression-synthesis/README.md#bottleneck-evidence) |
| A weighted sampler runs once per scalar output | Move the loop into compiled or batched execution | Match draw order, empty rows, ties, and the resulting random state | [Gold optimization attempts](../../../../trajectories/gold/spatialz/ljzylinpr/expression-synthesis/README.md#optimization-attempts) |
| A proposed per-type spatial tree returns donors excluded by the original global query | Reject the change or reproduce the original candidate set | Compare donor membership and random draw consumption, including empty rows | [Recorded counterexample](../../../../trajectories/gold/spatialz/ljzylinpr/expression-synthesis/README.md#optimization-attempts) |
| Independent units alternate between GPU and CPU stages | Overlap stages and checkpoint at unit boundaries | Verify dependencies, stable unit identity, and bounded buffering | [Gold layer handoff](../../../../trajectories/gold/spatialz/ljzylinpr/expression-synthesis/README.md#optimization-attempts) |

Use the case report to establish whether the current workload matches these conditions. The index is not a claim that any decision transfers to arbitrary inputs or callers.
