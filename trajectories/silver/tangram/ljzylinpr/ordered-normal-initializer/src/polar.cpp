#include <cmath>
#include <algorithm>
#include <vector>
#include <cstring>
// Each accepted pair consumes two uniforms, in the same order as RandomState.normal(0,1).
extern "C" int polar(const double *u, float* out, float* scratch, int size) {
    constexpr int chunk=32768;
    int count=(size+chunk-1)/chunk;
    std::vector<int> len(count),off(count);
    #pragma omp parallel for num_threads(4) schedule(static)
    for(int k=0;k<count;++k){
        int b=chunk*k, n=0;
        for(int i=b;i<std::min(size,b+chunk);i+=2){
            double x=2.0*u[i]-1.0,y=2.0*u[i+1]-1.0;
            double r=x*x+y*y;
            if (r>=1 || r==0) continue;
            double f=std::sqrt(-2.0*std::log(r)/r);
            scratch[b+n++]=float(y*f);
            scratch[b+n++]=float(x*f);
        }
        len[k]=n;
    }
    int used=0;
    for(int k=0;k<count;k++){off[k]=used;used+=len[k];}
    #pragma omp parallel for num_threads(4) schedule(static)
    for(int k=0;k<count;++k)
        std::memcpy(out+off[k],scratch+chunk*k,len[k]*sizeof(float));
    return used;
}
