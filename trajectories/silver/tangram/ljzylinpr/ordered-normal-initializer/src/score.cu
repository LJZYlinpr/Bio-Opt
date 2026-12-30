#include <cuda_runtime.h>
// Only the contiguous FP32 cells path with a constant target. No change to reduction trees.
template <int PHASE>
__global__ void kernel(float *out, const float *x, const float *y, const float *den,
                       const float *raw, const float *h, const float *g,
                       const int n, const int k) {
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=n) return;
    const int j=i%k;
    float d=den[j], a=x[i], b=y[i];
    if(PHASE==0){
        out[i]=__fmul_rn(__fdiv_rn(a,d),b);
    } else {
        float v=__fmul_rn(g[j],b);
        if(PHASE==1) out[i]=__fmul_rn(-v,__fdiv_rn(__fdiv_rn(a,d),d));
        else {
            float scaled=raw[j]==0.f ? 0.f : __fdiv_rn(a,raw[j]);
            out[i]=__fadd_rn(__fdiv_rn(v,d),__fmul_rn(h[j],scaled));
        }
    }
}
extern "C" int run(int mode,float *o,float *x,float *y,float *d,float *r,float *h,float *g,int n,int k,cudaStream_t s){
    int b=(n+255)/256;
    if(mode==0)kernel<0><<<b,256,0,s>>>(o,x,y,d,r,h,g,n,k);
    else if(mode==1)kernel<1><<<b,256,0,s>>>(o,x,y,d,r,h,g,n,k);
    else kernel<2><<<b,256,0,s>>>(o,x,y,d,r,h,g,n,k);
    return int(cudaGetLastError());
}
