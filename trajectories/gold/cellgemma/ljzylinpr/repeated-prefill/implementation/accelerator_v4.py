"""Low-memory prefill experiment. The V3 snapshot and replay code is unchanged."""
import gc
import time

import torch
from accelerator_v3 import Accelerator as SnapshotDecoder


class Accelerator(SnapshotDecoder):
    """Use a CPU mirror of frozen decoder blocks during cache-miss prefills only."""
    def __init__(self, model, *, grouped=True, compact=True):
        super().__init__(model, grouped=grouped, compact=compact)
        if not compact:
            raise ValueError('Low-memory prefill requires compact=True')
        self.host = None
        self.offloads = 0
        self.offload_seconds = 0.

    def prefill(self, forward, kw):
        def materialize(**args):
            return self.low_memory_prefill(forward, args)
        return super().prefill(materialize, kw)

    def low_memory_prefill(self, forward, kw):
        layers = self.model.model.layers
        device = self.stream.device
        if self.session is not None or self.slabs:
            raise RuntimeError('Prefill requires a released prior request')
        if self.host is None:
            self.host = [{k: v.detach().to('cpu', copy=True)
                          for k, v in layer.state_dict().items()} for layer in layers]
        # The old CUDA graphs contain the previous weight addresses. Release their
        # pools before changing any pointers, and capture again after restoration.
        self.plans.clear()
        gc.collect()
        handles = []
        started = time.perf_counter()
        try:
            for layer, state in zip(layers, self.host):
                layer.load_state_dict(state, assign=True)
            torch.cuda.empty_cache()

            def upload(layer, args):
                layer.to(device)

            for layer, state in zip(layers, self.host):
                def evict(module, args, output, host=state):
                    module.load_state_dict(host, assign=True)
                handles.append(layer.register_forward_pre_hook(upload))
                handles.append(layer.register_forward_hook(evict))
            return forward(**kw)
        finally:
            for h in handles:
                h.remove()
            # A failed prefill must leave the model usable for a subsequent request.
            torch.cuda.empty_cache()
            layers.to(device)
            self.offloads += 1
            self.offload_seconds += time.perf_counter() - started
