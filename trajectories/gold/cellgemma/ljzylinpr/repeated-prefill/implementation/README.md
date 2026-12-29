# Frozen experimental code

The four inference modules are the files identified by every completed group receipt. Use the checksums in the [manifest](../trajectory.json). The modules use model internals specific to the recorded environment. The offline evidence verifier imports none of them.

| File | Role |
| --- | --- |
| [accelerator_v2.py](accelerator_v2.py) | Sliding-window storage, grouped attention, graph plans and dynamic KV lengths |
| [accelerator_v3.py](accelerator_v3.py) | Per-batch prefill snapshot, exact input keys and request-local cache state |
| [accelerator_v4.py](accelerator_v4.py) | Low-memory layer staging and graph invalidation |
| [offloaded_reference.py](offloaded_reference.py) | Matched prefill schedule followed by standard single-token decoding |

## Execution contract

The worker loaded the frozen E4B model in BF16 with SDPA. It kept the per-layer embedding table on CPU and returned its lookup result to the input device. It used left padding, no additional special tokens, a fresh dynamic cache, a dedicated non-default CUDA stream and inference mode. Each call used the same seeded tokenizer batch and generation arguments as its counterpart.

Both wrappers used compact sliding caches. The two arms ran separately. The worker cleared graph plans between arms, shared a read-only CPU mirror of weights, and scoped one candidate prefill group to ten draws. For each reference call it entered the reference context around generation. For each candidate call it entered the accelerator context within the group. The timer started after synchronization and ended after exit and synchronization. No graph or snapshot was restored from a prior process.

The fixed shape rule groups eight query heads into two sets of four only for one query position with compatible masks. Each remaining generation step must use seven grouped attention calls. An unsupported layout, changed model, unknown configuration, failed check or resource incident requires leaving the experiment and using the original code in a fresh process. Avoid concurrent access, training, beam search and external cache mutation.

## Diagnostic fixtures

The small-model fixtures read only a local model configuration at `../model/config.json` relative to this directory. They construct reduced models with random weights. The configuration and the original inputs are not distributed. With a locally authorized copy of the pinned configuration and the recorded libraries, the CPU fixture can be run from this directory with `python3 snapshot_cpu.py`. The archived CUDA fixture used `offload_gpu.py --groups --compact` on a separate test device. It is outside the offline verification path. A successful reduced-model check cannot establish production safety.

See [the paired evidence](../README.md) for the actual workload and the interruption. None of these modules is installed into BioOpt's runtime or invoked by the packaged skills.
