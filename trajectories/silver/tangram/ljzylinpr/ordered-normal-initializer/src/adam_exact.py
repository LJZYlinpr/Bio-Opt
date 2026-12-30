"""CUDA fusion of the established FP32 foreach Adam step."""
import ctypes
from pathlib import Path
import struct
import torch

_dll = ctypes.CDLL(str(Path(__file__).resolve().with_name("libadam_exact.so")))
_launch = _dll.adam_step
_launch.argtypes = [ctypes.c_void_p] * 4 + [ctypes.c_uint] + [ctypes.c_float] * 3 + [ctypes.c_int, ctypes.c_void_p]
_launch.restype = ctypes.c_int


def float32(x):
    return struct.unpack("f", struct.pack("f", x))[0]


class ExactAdam:
    def __init__(self, parameters, lr, mode=0):
        self.param, = parameters
        assert self.param.is_cuda and self.param.is_contiguous()
        assert self.param.dtype == torch.float32 and self.param.numel() < 2**32
        self.mode = mode
        self.lr = lr
        self.epoch = 0
        self.avg = torch.zeros_like(self.param)
        self.var = torch.zeros_like(self.param)

    def zero_grad(self):
        self.param.grad = None

    def step(self):
        self.epoch += 1
        correction = (1 - 0.999 ** self.epoch) ** 0.5
        step = -self.lr / (1 - 0.9 ** self.epoch)
        grad = self.param.grad
        assert grad is not None and grad.is_contiguous()
        error = _launch(self.param.data_ptr(), self.avg.data_ptr(), self.var.data_ptr(),
                        grad.data_ptr(), grad.numel(), correction, step,
                        1.0 / float32(correction), self.mode,
                        torch.cuda.current_stream(grad.device).cuda_stream)
        if error:
            raise RuntimeError(f"CUDA Adam launcher failed: {error}")
