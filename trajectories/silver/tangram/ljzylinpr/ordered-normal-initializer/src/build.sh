set -eu
/usr/local/cuda-12.8/bin/nvcc -O3 -arch=sm_70 --fmad=false --prec-div=true -Xcompiler -fPIC --shared score.cu -o score.so
