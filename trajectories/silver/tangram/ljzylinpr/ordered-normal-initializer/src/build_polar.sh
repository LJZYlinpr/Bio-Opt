set -eu
g++ -std=c++14 -O3 -fopenmp -fPIC -shared -ffp-contract=off -fno-math-errno polar.cpp -o libpolar.so
