"""Use the V4 prefill weight schedule with untouched Hugging Face decoding."""
import contextlib
import functools

import torch
from transformers.cache_utils import DynamicCache
from accelerator_v2 import Accelerator as Decoder
from accelerator_v4 import Accelerator as Offloaded


class Reference(Offloaded):
    """Run ordinary generate() while moving weights only during prompt forward."""
    @contextlib.contextmanager
    def active(self):
        if self._active or self._group:
            raise RuntimeError('Reference contexts must be exclusive')
        model = self.model
        original = model.forward
        previous = model.__dict__.get('forward')

        @functools.wraps(original)
        def run(*args, **kw):
            ids, cache = kw.get('input_ids'), kw.get('past_key_values')
            if (not args and ids is not None and ids.ndim == 2 and ids.size(1) >= 512
                    and type(cache) is DynamicCache and cache.get_seq_length() == 0
                    and not getattr(cache, 'offloading', False)
                    and not model.training and torch.is_inference_mode_enabled()
                    and torch.cuda.current_stream() == self.stream):
                def materialize(**inputs):
                    return self.low_memory_prefill(original, inputs)
                return Decoder.prefill(self, materialize, kw)
            return original(*args, **kw)

        self._active = True
        try:
            model.forward = run
            yield
        finally:
            if previous is None:
                del model.forward
            else:
                model.forward = previous
            self._active = False
