# SpatialZ optimization and reproduction
> Historical context only: this material is outside the six approved BioOpt v0.2.0 trajectories and was not validated for this release.


The [SpatialZ Gold trajectory](../../trajectories/gold/spatialz/ljzylinpr/expression-synthesis/README.md) documents the paper-associated optimization of upstream `syn_mode="default"` and the three A100 MERFISH comparison cases. The [pinned study reproduction](https://github.com/Nirvana-shen/3D-ST-Benchmark/tree/79833dcfb687007e96e252ad43b8d6d7e955f87c/spatialz_acceleration) bundles the original tutorial inputs and build instructions.

The later [four-V100 ABCA-1 sliced OT experiment](https://github.com/LJZYlinpr/Bio-Opt/blob/7c2777911fec969ec124874d61e41db28ab67596/skills/bioopt-auto-optimization/references/expert-trajectories/spatialz-sliced-ot.md) also ran default mode. Its archived cache module is tied to the frozen CUDA runner used for the full reconstruction. See the trajectory for the matched timing and fidelity scope.

| File or directory | Purpose |
|---|---|
| [original/SpatialZ.py](original/SpatialZ.py) | Original SpatialZ implementation. See the [source manifest](original/SOURCE_MANIFEST.json) for the pinned commit and SHA-256 and the [MIT license](original/LICENSE) for terms. |
| [original/requirements.txt](original/requirements.txt) | Python dependencies for the original workflow. |
| [optimized/cpu.py](optimized/cpu.py) and [optimized/sample.cpp](optimized/sample.cpp) | Candidate-only cosine scores and sampling in C++ with OpenMP. The code queries the XY tree over all reference cells, then filters by type. Uniform random numbers are prepared in the original query and gene order. |
| [optimized/geometry.py](optimized/geometry.py), [optimized/full_pair.py](optimized/full_pair.py), and [optimized/layers.py](optimized/layers.py) | Geometry and layer-by-layer generation for the ABCA-1 workflow. The production run needs measured slices, a queue, and compute resources. |
| [optimized/queue_pool.py](optimized/queue_pool.py) and [optimized/watch_volume.py](optimized/watch_volume.py) | Queue dispatch and monitoring for full-volume reconstruction. |
| [reproduce_official.py](reproduce_official.py) and [verify_reproduction.py](verify_reproduction.py) | Three-case reference versus optimized benchmark and output verification. |
| [benchmark_merfish_12.py](benchmark_merfish_12.py) | Paired benchmark with batched MENDER for 12 MERFISH target layers. The release scripts expose the input and output paths and return a failure exit code when verification fails. |
| [run_exact_merfish.py](run_exact_merfish.py) | Original and streaming MERFISH runs that include per-layer H5AD output and the final merged H5AD. |
| [verify_exact_h5ad.py](verify_exact_h5ad.py) | Compares the files, datasets, attributes, dtypes, and stored values in two H5AD output directories. |
| [evidence/](evidence/) | The A100 three-case benchmark, two V100 12-layer paired runs, and the three-layer streaming verification record. |

## Reproduce the later 12-layer MERFISH benchmark

Prepare the five `merfish_*_paste.h5ad` files from the [upstream tutorial](https://github.com/senlin-lin/SpatialZ/tree/e1b5ed01e933729149e08399febca08db16ced14). The historical environment used Python 3.10. Install the Python dependencies and a CUDA-enabled PyTorch build for your device. The default expression mode requires MENDER.

```sh
cd algorithms/SpatialZ
g++ -O3 -fPIC -shared -fopenmp optimized/sample.cpp -o optimized/sample.so
python benchmark_merfish_12.py --input-dir /path/to/merfish --out /path/to/new-run
```

The three A100 core generation cases took **157.229 seconds before and 39.943 seconds after optimization**. XY coordinates, cell types, MENDER descriptors, and expression matched. The two subsequent V100 pairs took **1804.282 to 214.889 seconds** and **1742.078 to 200.323 seconds**. They compared coordinates, labels, and expression across 12 target layers, with NumPy seed 42 reset before each layer. The V100 results cover generation, with final merge, writing, and plotting measured separately. [Benchmark records](evidence/)

## Compare the original and streaming H5AD workflows

Use the same Python environment, five official MERFISH inputs, and one physical GPU for both runs. The default target is three generated layers for each of the four adjacent slice pairs. Set the same `--pairs` and `--layers` on both commands to run a smaller comparison.

```sh
cd algorithms/SpatialZ
export CUDA_VISIBLE_DEVICES=GPU-your-device-uuid
export OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4
mkdir -p /path/to/new-run
g++ -O3 -fPIC -shared -fopenmp optimized/gather_expression.cpp \
  -o /path/to/new-run/gather_expression.so
export SPATIALZ_EXACT_KERNEL=/path/to/new-run/gather_expression.so

python run_exact_merfish.py --mode original --pairs 2 --layers 2 \
  --data-dir /path/to/merfish --out /path/to/new-run/original
python run_exact_merfish.py --mode stream --pairs 2 --layers 2 --jobs 2 \
  --host-budget-mib 8192 --host-per-job-mib 3072 \
  --gpu-budget-mib 4096 --gpu-per-job-mib 1024 \
  --data-dir /path/to/merfish --out /path/to/new-run/stream
python verify_exact_h5ad.py --baseline /path/to/new-run/original \
  --candidate /path/to/new-run/stream
```

The streaming runner keeps the original spatial neighbor and score calculations. It groups the original NumPy random draws by cell and uses C++ to gather expression values for dense float inputs. It caps the MENDER pool at three workers for the three slices supplied to each call and writes each layer before moving to the next. For matching dense float32 shards, it assembles the merged expression matrix in blocks and uses the legacy AnnData metadata merge. Other layouts use the legacy merge.

The C++ gather is optional. Leave `SPATIALZ_EXACT_KERNEL` unset to use NumPy indexing with the same weighted sampling.

The default resets NumPy to seed 42 before each generated layer in both arms. To compare a continuous NumPy stream starting from seed 42, pass `--rng continuous` to both arms and use one pair worker. Choose pair reservations from measured peaks for the workload. Parallel admission is limited by the requested job count, the host and GPU budgets, and free memory at startup. Each run writes a receipt with generation, merge, and total elapsed times. The H5AD comparison checks stored floating point values bit for bit, including descriptors and metadata where saved.
