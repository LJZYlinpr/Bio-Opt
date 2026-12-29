# CellGemma E4B | Reusing prefill for repeated sampling

**The same prompt batch was sampled ten times with different seeds.** On the 22 completed Perturb-ME groups, a low-memory Hugging Face reference spent 8,228.53 seconds in generation. The optimized path spent 3,441.76 seconds, a **2.39×** ratio. Both paths produced identical token arrays, post-generation CUDA random states and reconstructed expression arrays for all 220 pairs. The tested code is an archived experiment. This case does not establish safe deployment on shared GPUs.

[Paired measurements](evidence/pairs.csv) · [Coverage](evidence/coverage.csv) · [Verifier](verify.py) · [Implementation](implementation/) · [Scope and approval](REVIEW.md)

## What was measured

The queue covered two panels, ten targets in total, two expression decoder modes, four cell batches per target and mode, and ten independent draws per batch. Each 50-cell input was split into batches of 13, 13, 12 and 12. A group fixes the panel, target, mode and batch. A pair uses identical input tensors and one seed on both paths.

| Completed subset | Groups | Pairs | Cell draws per arm |
| --- | ---: | ---: | ---: |
| High, CHST13 | 8 | 80 | 1,000 |
| High, DMRTC2 | 8 | 80 | 1,000 |
| Low, RABGGTA | 6 | 60 | 760 |
| Total | 22 of 80 | 220 of 800 | 2,760 of 10,000 |

Only groups with a final receipt and all ten matched draws enter the totals. Of 462 saved requests, 440 qualified. The other 22 requests came from three unfinished groups. The scheduler favored shorter prompts under memory pressure. Completed batches contain 4,161–4,397 input positions with left padding. The longest planned input was 4,922. Partial coverage limits generalization.

The comparison used shared RTX 4090 D GPUs, PyTorch 2.6.0+cu124, Transformers 5.13.0, BF16, SDPA, evaluation mode and CPU per-layer embedding lookup. The [model revision](https://huggingface.co/google/cellgemma-e4b/tree/6212145e0131d3744171739ea5232afc6aaa7c76) is pinned by [16 file digests](evidence/model.sha256). Sampling used temperature 0.7, top-k 64, top-p 0.95, the original stop tokens and 384 generated positions per row. The input flags original and adapted refer to expression reconstruction. Each appears on both inference paths.

The [reference](implementation/offloaded_reference.py) runs Hugging Face decoding, repeats prefill on each request and shares the same compact sliding cache and layer-wise weight schedule as the candidate on a cache miss. The [candidate](implementation/accelerator_v4.py) also reuses prefill and changes single-token decoding. Avoid applying this ratio to an unmodified, fully GPU-resident deployment. A native-path spot check matched one 12-cell draw across GPUs and did not yield a matched timing comparison.

Timing uses synchronized wall time around generation, including candidate activation, cleanup, captures, sampling and prefill transfers within this interval. It excludes model loading, prompt preparation, expression reconstruction, file writes, scoring, scheduler waits and interrupted work. The two arms ran in blocks of ten draws with the starting arm alternating by group. Eleven completed groups started with each arm. The ratios below divide summed reference seconds by summed candidate seconds. Subsets overlap.

| Subset | Pairs | Reference seconds | Candidate seconds | Ratio |
| --- | ---: | ---: | ---: | ---: |
| All completed groups | 220 | 8,228.53 | 3,441.76 | **2.39×** |
| Same process and GPU | 189 | 7,050.07 | 2,898.51 | 2.43× |
| Excluding pilot target CHST13 | 140 | 5,347.89 | 2,167.14 | 2.47× |
| Snapshot hits | 195 | 7,314.19 | 2,723.67 | 2.69× |
| Misses including three extra after restarts | 25 | 914.35 | 718.09 | 1.27× |

The candidate won 217 of 220 pairs. All three losses were misses. Group ratios ranged from 1.71× to 3.29×. Seventeen pairs crossed devices and another fourteen crossed processes on the same device. Shared load, restarts, order and reuse make the observations dependent. The hit and miss subsets describe the measured workload and cannot isolate each mechanism's contribution.

## How the design changed

1. **Move the timing boundary into the model.** A [CPU postprocessing trial](evidence/postprocessing.txt) sped up stable integer allocation by 2.06× but improved the separate fresh-process workflow by only 1.16×. The project lead redirected the study to embedded LLM inference. CPU savings are excluded from the Gold result.
2. **Separate prompt work from sampling.** On [ten short K562 requests](evidence/prefill.txt), retaining the prefix reduced prefill time from 9.44 to 1.81 seconds. Decoding took 14.91 versus 15.28 seconds. This localized the remaining cost to repeated single-token work.
3. **Measure graph replay with probes disabled.** A grouped series of [decode experiments](evidence/decode.txt) started with eight graph segments around seven dynamic global attention calls (A), moved projections into adjacent graphs (B), then reserved global KV capacity with a logical length (C). C showed 1.60× with per-step logits export and only 1.02× in ordinary generation. We dropped the instrumented estimate. D grouped the four queries sharing each KV head at a single token position. Two uninstrumented single-cell requests took 40.76 versus 32.17 seconds. These are development comparisons only.
4. **Preserve the actual batch and independent random draws.** The [batch decoder](implementation/accelerator_v2.py) retains 511 sliding positions and slices global KV to the current logical length. The [snapshot](implementation/accelerator_v3.py) forks cache metadata and logits for each compatible request. Every draw still runs its own sampler. The key includes tensor contents, shape, strides, dtype and device. Changed tokens force a miss. [CPU checks](evidence/snapshot_cpu.txt) and [small GPU checks](evidence/offload_gpu.txt) covered invalidation, cleanup and changing batches.
5. **Fit the long prompts.** Under memory pressure the low-memory implementation restores full decoder weights after layer-wise prefill. Moving weights changes addresses, so the implementation discards old CUDA graph plans first. The baseline pays this prefill cost on every draw. The candidate pays it on misses. A [four-pair audit](evidence/audit.csv) matched 1,536 stepwise logits digests. A separate [four-pair pilot](evidence/pilot.csv) with probes off took 139.37 versus 74.79 seconds. Some pilot inputs and seeds recur in the main comparison. Neither pilot adds rows to the Gold totals.
6. **Retain a live reference.** A replay of an earlier run with the original code diverged from historical expression files. Those files lacked tokens and logits. Across the 220 pairs, 20,342,351 reference entries differed from historical values, including possible rounding differences. All 38,490,960 paired expression values matched the newly executed reference byte for byte. Historical reproducibility remains unresolved. No full VCC6 or biological accuracy claim is made.

## Verify the archived result

From this directory, use Python 3.10 or newer.

```bash
python3 verify.py
```

This standard-library check verifies the evidence hashes, group membership, seeds, arm digests, step counts, totals and timing ratios. The CSV stores SHA-256 over the output bytes for each arm. The audit digest hashes the concatenated binary SHA-256 digests of the 384 ordered logits tensors per request. Only the audit stored stepwise logits digests. Public digests allow comparison of recorded claims without exposing samples.

Authorized reviewers with the original run archive can also run the following command with NumPy installed.

```bash
python3 verify.py --private /path/to/extracted/real
```

This reads the saved token and expression arrays, checks their dimensions and digests, compares bytes and verifies the pilot logits chains. The private archive is identified as `artifact:cellgemma-e4b-perturb-me-20261229-v4`. Contact the BioOpt maintainer through the repository for an authorized audit. Access depends on data permissions. The public package contains no model weights, prompts or raw cell outputs.

## Transfer conditions and fallback

Use the [implementation notes](implementation/README.md) to inspect the experiment. Before any transfer, change one input token under an identical shape and require a miss. Reuse the same input with a different seed and require a hit with fresh sampling. Compare both draws separately against the reference, including full tokens, RNG and downstream arrays. Measure the first request separately. A workload with no repeats can lose time on capture and copying.

The original queue stopped during a shared GPU incident. The final watchdog records ended while three workers were active. A host restart followed. The fault's cause remains unresolved. This case provides no concurrency, driver stability or deployment assurance. The conservative fallback is a fresh process using the original model without the experimental wrappers.
