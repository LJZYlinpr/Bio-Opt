# Maintainer decision · 29 December 2026

The BioOpt maintainer directed the move from postprocessing to the embedded LLM, requested mechanism-level iteration, and required a real workload with output fidelity as the acceptance test. The maintainer reviewed the reported comparison, asked explicitly whether the real task preserved results while getting faster, and approved Gold inclusion and publication for the completed evidence. This document records that decision and its limits. It does not claim an independent human rerun or a line-by-line code review.

Codex and two GPT-6.2 Sol agents designed, implemented and tested the candidates, collected measurements and checked the comparison. The human decisions concerned the optimization target, the required evidence and the final acceptance. Agent work included choosing the cache and attention mechanisms. The project used BioOpt v0.2.0 at revision `689d7a3b573576a24ff03bedd5c7dc85c501afde`. The queue allowed up to three shared GPU workers.

**Approved claim.** For the 22 completed groups, synchronized generation took 8,228.53 seconds with the low-memory reference and 3,441.76 seconds with V4. On 220 matched requests, all 1,059,840 token positions, post-generation CUDA RNG digests and 38,490,960 expression entries matched. The owner approved this scoped study after reviewing the outcome. The raw output arrays were checked again during archival.

**Outside the approval.** The other 58 groups, general deployment of the code, GPU fault attribution, native resident-model speedup, historical equivalence, full end-to-end timing, downstream VCC6 equivalence and predictive accuracy are unverified. The 22 saved requests outside complete groups have no effect on admission. No benchmark was resumed for publication.
