#include <cuda_runtime.h>
#include <cstdint>

// Fuse the existing foreach FP32 update with explicit rounding at the
// boundaries of the unfused operations. bias corrections are computed on CPU.
template <bool Reciprocal, bool Fused>
__global__ void update(float* p, float* m, float* v, const float* grad,
                       unsigned n, float bc, float step, float inv) {
    unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n) return;
    float const g = grad[i];
    float const old_m = m[i];
    float const new_m = __fmaf_rn(0.1f, __fsub_rn(g, old_m), old_m);
    float const decay = __fmul_rn(0.999f, v[i]);
    float const g2 = __fmul_rn(g, g);
    float const new_v = __fmaf_rn(0.001f, g2, decay);
    float const root = __fsqrt_rn(new_v);
    float const scaled = Reciprocal ? __fmul_rn(root, inv) : __fdiv_rn(root, bc);
    float const denom = __fadd_rn(scaled, 1e-8f);
    float const division = __fdiv_rn(new_m, denom);
    float const value = Fused ? __fmaf_rn(step, division, p[i])
                             : __fadd_rn(p[i], __fmul_rn(step, division));
    p[i] = value;
    m[i] = new_m;
    v[i] = new_v;
}

extern "C" int adam_step(
    float* p, float* m, float* v, const float* grad, unsigned n,
    float bc, float step, float inv, int mode, cudaStream_t stream) {
    unsigned const threads = 256;
    unsigned const blocks = (n + threads - 1) / threads;
    switch (mode) {
        case 0: update<false, true><<<blocks, threads, 0, stream>>>(p,m,v,grad,n,bc,step,inv); break;
        case 1: update<true, true><<<blocks, threads, 0, stream>>>(p,m,v,grad,n,bc,step,inv); break;
        case 2: update<false, false><<<blocks, threads, 0, stream>>>(p,m,v,grad,n,bc,step,inv); break;
        case 3: update<true, false><<<blocks, threads, 0, stream>>>(p,m,v,grad,n,bc,step,inv); break;
        default: return -1;
    }
    return static_cast<int>(cudaGetLastError());
}
