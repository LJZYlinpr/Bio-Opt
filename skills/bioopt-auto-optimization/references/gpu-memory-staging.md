# GPU memory staging and serialized compute

Use this guide when a workload has a queue of independent units, GPU memory headroom, or visible gaps between device work. The decision is whether to stage the next unit while one unit computes, admit another GPU compute task, or keep the existing schedule. The goal is lower end-to-end time with verified outputs, not a high memory-use percentage.

## Separate memory capacity from compute capacity

- Free VRAM shows that an allocation may fit. It does not show that GPU execution resources are idle or that another compute process will improve throughput.
- Device-wide utilization is a sampled activity measure, not SM occupancy or a complete kernel profile. Combine it with process-level memory, stage timings, transfer waits, and, when needed, a kernel profiler.
- Distinguish the stages that can be scheduled independently: input read, CPU preprocessing, host-to-device transfer, numerical compute, device-to-host transfer, output writing, and merge.
- Identify whether gaps occur inside a unit or between units. Prefetch can hide preparation or transfer time; it cannot make a small or under-occupied kernel use more compute resources.

## Compare scheduling candidates

Keep the input set, unit order, scientific settings, device assignment, CPU budget, and output checks fixed. Use a representative batch large enough to include transitions and a meaningful tail.

| Candidate | Per-GPU schedule | Question answered |
|---|---|---|
| Just-in-time baseline | One active compute task; prepare its input when the GPU worker requests it. | What does the current end-to-end schedule cost? |
| Bounded lookahead | Keep one active compute task and prepare the next independent unit. Transfer the next unit to the device too when the dependency and memory checks allow it. | Can preparation or transfer overlap with useful compute without kernel contention? |
| Concurrent compute | Run two GPU compute tasks at once on a device, subject to the measured memory budget. | Does extra kernel concurrency improve whole-batch throughput, or does it slow both tasks and the tail? |

If preparation overlap and device transfer need to be distinguished, add a CPU-preparation-only arm. Avoid comparing only one fast unit: record whole-batch wall time, completed units per unit time, and the slowest or last units. Rotate arm order or use matched devices to reduce order and shared-host effects.

## Bound the staged working set

Treat spare VRAM as a bounded queue for data and metadata, not as a target to fill. Start with a one-unit lookahead. Increase its depth only if a paired batch test shows a benefit and the worst-case device footprint remains safe.

- Estimate the live compute footprint, including model state, optimizer state, activations, temporary workspaces, and allocator reservations. Add the staged next input and transfer buffers, then retain explicit headroom for fragmentation, other processes, and shape variation.
- Prefer staging the next unit's input and metadata. Do not allocate a second full training context merely to raise memory use unless that context is required by a tested schedule.
- Apply backpressure when the budget is reached. Never let preparation workers queue unbounded device tensors.
- If transfers overlap compute, use pinned host buffers when appropriate and coordinate a separate copy stream with explicit events. Do not reuse or overwrite a buffer until its transfer and consumer have completed.
- Preserve per-unit identity, random seeds, and output order. Prefetch must not advance shared random state or alter stateful computation for the active unit.

Do not infer a useful memory target such as 80% or 90% from a low memory trace. The correct bound depends on the largest unit and the actual active compute context.

## Instrument the critical path

For every unit, record its ID, device, input size, stage start and end times, transfer bytes, compute time, output time, and completion state. Sample each card at a consistent interval and retain process identities.

Report per-device used, allocated, and reserved memory where available; per-process memory; device-wide activity; CPU use and host memory; and end-to-end throughput. Label card-wide metrics as such. Note that a process can start or finish between samples, so align telemetry with stage logs rather than treating each sample as a complete accounting of task work.

Compare the active-unit interval with transitions. If GPU gaps overlap CPU preparation or copies, lookahead is a candidate. If kernels themselves are small or long-running but do not saturate execution, investigate their shape and profile before assuming another process or more VRAM will help.

## Promote only measured schedules

Keep a candidate only if it passes the frozen scientific checks and improves repeated whole-batch performance under the declared resource budget. Include setup, preparation, transfers, synchronization, output writing, and merge when they belong to the intended workflow. Report per-unit and tail behavior so a faster average does not hide stragglers.

- Prefer bounded lookahead when it reduces preparation or transfer gaps and concurrent compute gives mixed or worse batch results.
- Prefer concurrent compute only when repeated matched batches improve throughput without unacceptable tail growth, output changes, or memory risk.
- Retain the baseline when the difference is within run variability, when only a local kernel improves, or when the candidate consumes headroom without reducing end-to-end time.

## Evidence lineage

The [SpatialZ ABCA-1 follow-up](expert-trajectories/spatialz-sliced-ot.md#1-distinguish-gpu-concurrency-from-preparation-overlap) motivated this general decision pattern: it compared one device compute slot, preparation overlap, and two simultaneous compute slots, then selected the schedule with one compute slot and preparation overlap for that tested workload. Its measured outcome is specific to that algorithm and run; it is a reference for experiment design, not a universal speedup claim.
