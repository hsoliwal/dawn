# Tint Benchmark

The `tint_benchmark` executable measures the cost of translating shaders from WGSL to each backend language.
The benchmark uses [Google Benchmark](https://github.com/google/benchmark). This fork builds it with native CMake.

## Benchmark inputs

Shaders used for benchmarking can be provided as either WGSL or SPIR-V.
The shaders are embedded in the binary at build time in order to avoid runtime dependencies.
A [Python script](../../src/tint/cmd/bench/generate_benchmark_inputs.py) is used to generate a header file that contains all of the benchmark shaders, and the macros that register benchmarks with the Google Benchmark harness.

SPIR-V shaders are converted to WGSL as an offline step using Tint.
The generated WGSL files are checked in; the script's `wgsl --check-stale <tint>`
subcommand checks whether they are up to date.

The script lists the paths to all of the benchmark shaders, which are either in the end-to-end test directory (`test/tint/benchmark/`) or provided as external shaders in `third_party/benchmark_shaders/`.

## Adding benchmarks

Files that end with `_bench.cc` are automatically included in the benchmark binary.
To benchmark a component of Tint against the benchmark shaders, define a function that performs the benchmarking and then register it with the `TINT_BENCHMARK_PROGRAMS` macro.
For example, the SPIR-V backend benchmark code is in [`src/tint/lang/spirv/writer/writer_bench.cc`](../../src/tint/lang/spirv/writer/writer_bench.cc).

Other parts of Tint can be benchmarked independently from the benchmark shader corpus by registering the benchmark function with the `BENCHMARK` macro.

## Running native benchmarks

Configure and build with the desired shader writer options and
`TINT_BUILD_BENCHMARKS=ON`:

```sh
cmake -S . -B out/bench -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DDAWN_FETCH_DEPENDENCIES=ON -DTINT_BUILD_BENCHMARKS=ON
cmake --build out/bench --target tint_cmd_bench_bench_cmd
out/bench/tint_benchmark --benchmark_list_tests
out/bench/tint_benchmark --benchmark_filter='<pattern>'
```

Use the corresponding executable path on your platform. Google Benchmark
can export machine-readable results, for example with
`--benchmark_out=results.json --benchmark_out_format=json`.
Compare the same benchmark, shader input, compiler, build options and
hardware conditions; a successful benchmark run is not GPU qualification.
