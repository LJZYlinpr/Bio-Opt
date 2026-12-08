# Expert optimization decision index

Start with a measured symptom or a code path in the current task. Select the closest decision by mechanism and data dependency. Open its linked section for the original evidence, constraints, and pilot. The algorithm names identify the source of each decision.

| Observable signal | Decision to test | Condition to check first | Reference |
| --- | --- | --- | --- |
| A dense matrix is produced, but its consumer reads only a small subset | Score only eligible pairs | Membership and ordering are determined independently of the omitted scores | [SpatialZ Gold · trace the data flow](README.md#1-trace-the-data-flow-to-find-redundant-work) and [counterexample](README.md#2-test-the-donor-rule-directly) |
| An interpreter calls a weighted sampler once per scalar output | Move the loop into compiled or batched execution | Match which inputs consume draws and how draws are assigned, including empty and tied cases | [SpatialZ Gold · sampling](README.md#3-address-redundant-arithmetic-and-interpreter-overhead) |
| Independent units alternate between GPU and CPU stages | Overlap stages and checkpoint at the unit boundary | Verify dependencies, stable unit identity, and bounded buffering | [SpatialZ Gold · layer handoff](README.md#5-change-the-execution-structure-for-a-full-reconstruction) |
| GPU memory is available, queued units exist, and activity has gaps | Compare bounded next-unit staging with concurrent GPU compute | Verify that preparation is independent and determine whether GPU kernels or the CPU handoff limits throughput | [GPU staging guide](../gpu-memory-staging.md) and [SpatialZ case](spatialz-sliced-ot.md#1-distinguish-gpu-concurrency-from-preparation-overlap) |
| An iterative solver rebuilds maps from fixed weights or metadata as its state changes | Cache only the invariant part of the operator | Identify every dependency and compare the forward result and gradients | [ABCA-1 follow-up · invariant maps](spatialz-sliced-ot.md#2-cache-the-weight-dependent-maps) |
| A permutation is used immediately to gather sorted values | Use the sorted values returned by the equivalent sort | Check permutation consumers, ties, and gradient assignment | [ABCA-1 follow-up · sorted values](spatialz-sliced-ot.md#3-use-the-sorted-values-directly) |
| A table repeats the same values along a batch or projection axis | Keep one column and use a broadcast view | Compare all columns and check whether consumers materialize or mutate the view | [ABCA-1 follow-up · shared storage](spatialz-sliced-ot.md#4-share-identical-tables-across-lanes) |

For each selected decision, record the matching observation, any unverified condition, and the smallest experiment that could reject the change. If a pilot differs from the baseline, use the first differing intermediate to find the relevant counterexample or validation step. At review, cite the source comparison and its timing boundary. Re-establish correctness and measure benefit in the current task.

The SpatialZ expression-synthesis decisions come from the approved [Gold archive](https://github.com/LJZYlinpr/Bio-Opt/tree/v0.1.0/trajectories/gold/spatialz-expression-synthesis). The ABCA-1 sliced OT follow-up records human-directed questions and promotion decisions with Agent implementation and measured outcomes. Its review scope and exactness checks are stated in the case.
