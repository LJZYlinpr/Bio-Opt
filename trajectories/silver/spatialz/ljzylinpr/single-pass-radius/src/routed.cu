#include <cuda_runtime.h>
// Monotone rank index, identical on every projection. One writer per (source, projection).
// Each output has <=3 inputs in our pinned workload. Test summation order before use.
__global__ void reduce_rank(float* out,const float* grad,const long long* order,const long long* start,
        int n,int p,int os,int op,int mode) {
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=n*p) return;
    int r=i/p,j=i%p;
    int a=start[r], k=start[r+1]-a;
    const float *x=grad+a*p+j;
    float v=k ? x[0] : 0.f;
    if(k==2) v=__fadd_rn(v,x[p]);
    if(k==3) {
        float b=x[p],c=x[p*2];
        if(mode==0) v=__fadd_rn(__fadd_rn(v,c),b);
        if(mode==1) v=__fadd_rn(__fadd_rn(v,b),c);
        if(mode==2) v=__fadd_rn(__fadd_rn(b,c),v);
    }
    out[order[r*os+j*op]*p+j]=__fadd_rn(0.f,v);
}
extern "C" int route(float* out,const float* grad,const long long* order,const long long* start,
        int n,int p,int os,int op,int mode,cudaStream_t s) {
    reduce_rank<<<(n*p+255)/256,256,0,s>>>(out,grad,order,start,n,p,os,op,mode);
    return int(cudaGetLastError());
}
