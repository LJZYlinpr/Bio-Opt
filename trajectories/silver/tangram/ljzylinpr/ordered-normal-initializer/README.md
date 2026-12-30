# Tangram with ordered parallel normal initialization

[Earlier full comparison](../abca1-147-section-prefetch/README.md) · [ABCA-1 V100 history](../../../../abca1-v100.md)

**Across two pairs of sections, summed mean time fell from 83.90 s with B to 78.01 s with D (7.03% less time).** First-section preparation fell from 13.37 to 7.46 s. Training changed only from 69.11 to 69.03 s. Independent Silver review is pending.

| Group | Order | A (s) | B (s) | D (s) | B to D reduction |
| --- | --- | ---: | ---: | ---: | ---: |
| 015 and 010 | ABDDBA | 25.47 | 23.52 | 22.19 | 5.65% |
| 041 and 012 | DBAABD | 61.93 | 60.38 | 55.82 | 7.56% |

## Optimization decisions

[A](src/fast.py) already shares tensors, caches normalized targets and overlaps preparation with training and projection. [B](src/candidate_score.py) adds a [fused prediction cosine calculation](src/fused.py). The [gate](gate.json) retained the score and gradient digests and a one-step check of loss, gradients, parameters and Adam moments for 010 and 041. The synthetic edge case was slower with fusion. The benefit depends on shape and memory layout.

Watcher timing exposed the wait for the first matrix. Preparing the second section overlaps training, so its full duration would overstate the possible gain. [D](src/next_score.py) replaces only the draw immediately after seeding. [The Python wrapper](src/polar.py) obtains the same NumPy MT19937 uniforms. [Four CPU threads](src/polar.cpp) transform disjoint pairs, keep accepted pairs in order and combine the blocks by prefix offsets. NumPy generates the remaining tail. A library called polar.so would mask the Python module, so the build produces libpolar.so.

This requires a fresh legacy NumPy random state without a cached Gaussian, the same draw order, the same FP32 output and compatible compiler and math library behavior. Check matrix bits and subsequent state across seeds and sizes before reuse. Preserve the original path for other random generators and call sites. [Length probes](polar_check.json) include odd sizes, a block boundary and both representative large shapes.

## Scope and verification

ABCA-1 reference by target sizes were 2,048 by 16,894 for 015, 2,048 by 12,677 for 010, 6,144 by 18,811 for 041 and 2,048 by 13,806 for 012. Each section used cells mode, seed 42, FP32, TF32 disabled for matrix multiplication and 1,000 epochs. Each pair used one resident process on a Tesla V100-SXM2 32 GB and 10 logical CPUs. The timer covers first preparation through CPU projection and validation of both sections, including prefetch. Startup, warmup and writing full H5AD files were excluded. The total adds two unrounded group means, each from two runs per arm. The small repeat count limits inference about variability.

All 24 section results matched both historical official and prefetch references. The eight fields cover mapping, projection to 1,122 genes, training history, reference IDs, spatial IDs, training and projection gene axes, and the held-out Pearson scalar. The public digest hashes each entire fingerprint object as sorted compact JSON. Matching the prior outputs does not establish biological accuracy or performance on other sections.

Sampled CPU use was 103.48 and 103.34 core-seconds, consistent with shortened waiting at similar total CPU cost. Logical reads increased from 118.23 to 136.61 MiB. The 0.5 s Watcher samples estimate whole-board GPU activity. Some process SM counters were missing. Zero visible TCP endpoints cannot rule out short connections or kernel filesystem traffic.

## Inspect or repeat

Run `python3 check.py` here to check the [manifest](trajectory.json) against [individual timings and output hashes](measurements.json). The checker recomputes the reported gains from the archived evidence. For the CPU comparison, use the [BioOpt Watcher revision](https://github.com/LJZYlinpr/Bio-Opt/tree/f0323dfba9ba96d8e709de3d22bf636af33e62f4), the recorded NumPy environment, g++ with OpenMP and a four-logical-CPU allocation.

```sh
export CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1
(cd src && sh build_polar.sh)
python3 src/experiment.py base base.json
python3 src/experiment.py fast fast.json
cmp base.json fast.json
python3 src/experiment.py wrong wrong.json
if cmp -s base.json wrong.json; then exit 1; fi
diff -u src/candidate_score.py src/next_score.py || test "$?" = 1
```

The CPU run generated four matrices of 2,048 by 12,677 with seeds 42, 7, 104 and 131 in each process. Four alternating pairs matched for every FP32 matrix and subsequent RNG state. Including startup and fingerprint generation, median times were 9.18 and 5.15 s and median paired reduction was 44.16%. Deliberately changing the last element failed validation on the first pair despite a shorter runtime. These measurements exclude loading sections, training and projection.

The two score files preserve the exact dynamically generated sources. Their runner supplies `fused` to both module namespaces and `polar` to D before calling `choose("share+cache")`. The full GPU comparison also requires the pinned CUDA kernels, the prefetch driver, original section inputs and historical fingerprints. The source here supports inspection and isolated replay. The maintainer can coordinate access to the restricted full workload and receipts by trajectory ID on the review PR. No sample matrices or identifiers are distributed.
