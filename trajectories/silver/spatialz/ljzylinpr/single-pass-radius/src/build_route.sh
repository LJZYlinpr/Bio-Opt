set -e
/usr/local/cuda-12.8/bin/nvcc -O3 -arch=sm_70 --fmad=false -Xcompiler -fPIC --shared routed.cu -o routed.so
