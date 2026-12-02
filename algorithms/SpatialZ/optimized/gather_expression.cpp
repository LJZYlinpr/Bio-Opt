#include <cstdint>

template <typename Value>
void gather(const Value* reference, const std::int64_t* donors, float* output,
            std::int64_t rows, std::int64_t genes, int threads) {
    #pragma omp parallel for num_threads(threads) schedule(static)
    for (std::int64_t row = 0; row < rows; ++row) {
        const auto offset = row * genes;
        for (std::int64_t gene = 0; gene < genes; ++gene) {
            output[offset + gene] = static_cast<float>(
                reference[donors[offset + gene] * genes + gene]);
        }
    }
}

extern "C" void gather_f32(const float* reference, const std::int64_t* donors,
                           float* output, std::int64_t rows, std::int64_t genes, int threads) {
    gather(reference, donors, output, rows, genes, threads);
}

extern "C" void gather_f64(const double* reference, const std::int64_t* donors,
                           float* output, std::int64_t rows, std::int64_t genes, int threads) {
    gather(reference, donors, output, rows, genes, threads);
}
