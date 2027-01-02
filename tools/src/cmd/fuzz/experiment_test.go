// Copyright 2026 The Dawn & Tint Authors
//
// Redistribution and use in source and binary forms, with or without
// modification, are permitted provided that the following conditions are met:
//
//  1. Redistributions of source code must retain the above copyright notice, this
//     list of conditions and the following disclaimer.
//
//  2. Redistributions in binary form must reproduce the above copyright notice,
//     this list of conditions and the following disclaimer in the documentation
//     and/or other materials provided with the distribution.
//
//  3. Neither the name of the copyright holder nor the names of its
//     contributors may be used to endorse or promote products derived from
//     this software without specific prior written permission.
//
// THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
// AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
// IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
// DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
// FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
// DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
// SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
// CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
// OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
// OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

package main

import (
	"context"
	"path/filepath"
	"testing"

	"dawn.googlesource.com/dawn/tools/src/execwrapper"
	"dawn.googlesource.com/dawn/tools/src/fileutils"
	"dawn.googlesource.com/dawn/tools/src/oswrapper"
	"github.com/stretchr/testify/require"
)

func TestIsCrashArtifactName(t *testing.T) {
	tests := []struct {
		name string
		want bool
	}{
		{"crash-da39a3ee", true},
		{"timeout-01234567", true},
		{"oom-abcdef01", true},
		{"leak-89abcdef", true},
		{"slow-unit-deadbeef", true},
		{"fuzzer.log", false},
		{"state.json", false},
		{"coverage.profdata.gz", false},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			require.Equal(t, tc.want, isCrashArtifactName(tc.name))
		})
	}
}

func TestCollectCrashArtifacts_CopiesMatchingFiles(t *testing.T) {
	fs := oswrapper.CreateFSTestOSWrapper()
	taskDir := "/experiment/results/default/tint_wgsl_fuzzer/wgsl_full/runs_5000/iter_1"
	require.NoError(t, fs.MkdirAll(taskDir, 0755))
	require.NoError(t, fs.WriteFile(filepath.Join(taskDir, "crash-abc123"), []byte("bad wgsl"), 0644))
	require.NoError(t, fs.WriteFile(filepath.Join(taskDir, "timeout-def456"), []byte("slow wgsl"), 0644))
	require.NoError(t, fs.WriteFile(filepath.Join(taskDir, "fuzzer.log"), []byte("log"), 0644))

	cfg := &taskConfig{
		mainConfig: mainConfig{
			experimentPath: "/experiment",
			osWrapper:      fs,
		},
	}
	task := ExperimentTask{
		FuzzerName: "tint_wgsl_fuzzer",
		TaskDir:    taskDir,
	}

	require.NoError(t, collectCrashArtifacts(cfg, task))

	crashBytes, err := fs.ReadFile("/experiment/crashes/tint_wgsl_fuzzer/crash-abc123")
	require.NoError(t, err)
	require.Equal(t, "bad wgsl", string(crashBytes))

	timeoutBytes, err := fs.ReadFile("/experiment/crashes/tint_wgsl_fuzzer/timeout-def456")
	require.NoError(t, err)
	require.Equal(t, "slow wgsl", string(timeoutBytes))

	require.False(t, fileutils.IsFile("/experiment/crashes/tint_wgsl_fuzzer/fuzzer.log", fs))
}

func TestCollectCrashArtifacts_NoCrashesDoesNotCreateDir(t *testing.T) {
	fs := oswrapper.CreateFSTestOSWrapper()
	taskDir := "/experiment/results/default/tint_wgsl_fuzzer/wgsl_full/runs_5000/iter_1"
	require.NoError(t, fs.MkdirAll(taskDir, 0755))
	require.NoError(t, fs.WriteFile(filepath.Join(taskDir, "fuzzer.log"), []byte("log"), 0644))

	cfg := &taskConfig{
		mainConfig: mainConfig{
			experimentPath: "/experiment",
			osWrapper:      fs,
		},
	}
	task := ExperimentTask{
		FuzzerName: "tint_wgsl_fuzzer",
		TaskDir:    taskDir,
	}

	require.NoError(t, collectCrashArtifacts(cfg, task))
	require.False(t, fileutils.IsDir("/experiment/crashes", fs))
}

func TestCollectCrashArtifacts_SkipsExistingDuplicate(t *testing.T) {
	fs := oswrapper.CreateFSTestOSWrapper()
	taskDir := "/experiment/results/default/tint_wgsl_fuzzer/wgsl_full/runs_5000/iter_2"
	require.NoError(t, fs.MkdirAll(taskDir, 0755))
	require.NoError(t, fs.MkdirAll("/experiment/crashes/tint_wgsl_fuzzer", 0755))
	require.NoError(t, fs.WriteFile("/experiment/crashes/tint_wgsl_fuzzer/crash-abc123", []byte("existing"), 0644))
	require.NoError(t, fs.WriteFile(filepath.Join(taskDir, "crash-abc123"), []byte("new"), 0644))

	cfg := &taskConfig{
		mainConfig: mainConfig{
			experimentPath: "/experiment",
			osWrapper:      fs,
		},
	}
	task := ExperimentTask{
		FuzzerName: "tint_wgsl_fuzzer",
		TaskDir:    taskDir,
	}

	require.NoError(t, collectCrashArtifacts(cfg, task))
	got, err := fs.ReadFile("/experiment/crashes/tint_wgsl_fuzzer/crash-abc123")
	require.NoError(t, err)
	require.Equal(t, "existing", string(got))
}

func TestExecuteExperimentTask_CollectsCrashBeforeInvalidRunCount(t *testing.T) {
	fs := oswrapper.CreateFSTestOSWrapper()
	taskDir := "/experiment/results/default/tint_ir_fuzzer/ir_full/runs_5000/iter_1"
	require.NoError(t, fs.MkdirAll(taskDir, 0755))
	require.NoError(t, fs.WriteFile(filepath.Join(taskDir, "crash-abc123"), []byte("reproducer"), 0644))

	cfg := &taskConfig{mainConfig: mainConfig{
		experimentPath: "/experiment",
		osWrapper:      fs,
		execWrapper:    execwrapper.NewTestExecWrapperForSuccess([]byte("crashed before reporting run count"), nil),
	}}
	task := ExperimentTask{
		FuzzerName: "tint_ir_fuzzer",
		CorpusName: "ir_full",
		CorpusPath: "/experiment/corpora/ir_full",
		LimitType:  ExperimentLimitTypeRuns,
		LimitValue: 5000,
		Iteration:  1,
		TaskDir:    taskDir,
	}

	err := executeExperimentTask(context.Background(), cfg, "/experiment/bin", task, NormalizationScore{}, 0)
	require.ErrorContains(t, err, "failed to parse actual runs")
	got, err := fs.ReadFile("/experiment/crashes/tint_ir_fuzzer/crash-abc123")
	require.NoError(t, err)
	require.Equal(t, []byte("reproducer"), got)
	got, err = fs.ReadFile(filepath.Join(taskDir, "crash-abc123"))
	require.NoError(t, err)
	require.Equal(t, []byte("reproducer"), got)
}

func TestCheckCMakeArgs(t *testing.T) {
	baseline := "TINT_BUILD_FUZZERS:BOOL=ON\nTINT_BUILD_WGSL_READER:BOOL=TRUE\nDAWN_EMIT_COVERAGE:BOOL=1\n"
	tests := []struct {
		name           string
		cache          string
		fuzzers        []string
		wantErr        string
		wantSanitizers bool
	}{
		{name: "Native WGSL baseline", cache: baseline, fuzzers: []string{"tint_wgsl_fuzzer"}},
		{name: "Coverage disabled", cache: baseline + "DAWN_EMIT_COVERAGE:BOOL=OFF\n", fuzzers: []string{"tint_wgsl_fuzzer"}, wantErr: "DAWN_EMIT_COVERAGE"},
		{name: "Missing IR dependencies", cache: baseline, fuzzers: []string{"tint_ir_fuzzer"}, wantErr: "DAWN_BUILD_PROTOBUF"},
		{name: "Native IR", cache: baseline + "TINT_BUILD_IR_BINARY:BOOL=YES\nDAWN_BUILD_PROTOBUF:BOOL=ON\n", fuzzers: []string{"tint_ir_fuzzer"}},
		{name: "Native Mesa", cache: baseline + "TINT_BUILD_MESA:BOOL=ON\nTINT_BUILD_FUZZER_VULKAN_SUPPORT:BOOL=ON\n", fuzzers: []string{"tint_wgsl_mesa_fuzzer"}},
		{name: "Missing Mesa support", cache: baseline, fuzzers: []string{"tint_wgsl_mesa_fuzzer"}, wantErr: "TINT_BUILD_MESA"},
		{name: "Sanitizers", cache: baseline + "DAWN_ENABLE_ASAN:BOOL=TRUE\n", fuzzers: []string{"tint_wgsl_fuzzer"}, wantSanitizers: true},
		{name: "Compiler sanitizer flags", cache: baseline + "CMAKE_CXX_FLAGS:STRING=-O2 -fsanitize=undefined,address\n", fuzzers: []string{"tint_wgsl_fuzzer"}, wantSanitizers: true},
		{name: "Active configuration sanitizer flags", cache: baseline + "CMAKE_BUILD_TYPE:STRING=Release\nCMAKE_C_FLAGS_RELEASE:STRING=-fsanitize=thread\n", fuzzers: []string{"tint_wgsl_fuzzer"}, wantSanitizers: true},
		{name: "Inactive sanitizer configuration", cache: baseline + "CMAKE_BUILD_TYPE:STRING=Release\nCMAKE_CXX_FLAGS_DEBUG:STRING=-fsanitize=memory\n", fuzzers: []string{"tint_wgsl_fuzzer"}},
		{name: "Multiple configurations", cache: baseline + "CMAKE_CONFIGURATION_TYPES:STRING=Debug;Release\n", fuzzers: []string{"tint_wgsl_fuzzer"}, wantErr: "single-configuration"},
		{name: "Numeric boolean", cache: baseline + "DAWN_EMIT_COVERAGE:BOOL=2\n", fuzzers: []string{"tint_wgsl_fuzzer"}},
		{name: "Shared experiment build", cache: baseline + "BUILD_SHARED_LIBS:BOOL=ON\n", fuzzers: []string{"tint_wgsl_fuzzer"}, wantErr: "BUILD_SHARED_LIBS=OFF"},
		{name: "Unknown fuzzer", cache: baseline, fuzzers: []string{"unknown"}, wantErr: "unknown fuzzer"},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			fs := oswrapper.CreateFSTestOSWrapper()
			require.NoError(t, fs.MkdirAll("/build", 0755))
			require.NoError(t, fs.WriteFile("/build/CMakeCache.txt", []byte(tc.cache), 0644))
			cfg := &taskConfig{mainConfig: mainConfig{build: "/build", osWrapper: fs}}
			sanitizers, err := checkCMakeArgs(cfg, tc.fuzzers)
			if tc.wantErr != "" {
				require.ErrorContains(t, err, tc.wantErr)
			} else {
				require.NoError(t, err)
				require.Equal(t, tc.wantSanitizers, sanitizers)
			}
		})
	}
}

func TestGenerateTasksForFuzzer(t *testing.T) {
	secs := 3600
	runs := 100000
	customIters := 2

	corpus := CorpusDef{Name: "tint_tests", Path: "tint_tests_dir"}

	settings := &ExperimentSettings{
		DefaultIterations: 5,
		Durations: []DurationDef{
			{Seconds: &secs},
			{Runs: &runs, Iterations: &customIters},
		},
	}

	tasks, err := calculateExperimentTasksForFuzzer("tint_wgsl_fuzzer", corpus, "/root/corpora", "/root/results/default", settings)

	require.NoError(t, err)
	require.Len(t, tasks, 7)

	require.Equal(t, "tint_wgsl_fuzzer", tasks[0].FuzzerName)
	require.Equal(t, "tint_tests", tasks[0].CorpusName)
	require.Equal(t, filepath.Join("/root/corpora", "tint_tests_dir"), tasks[0].CorpusPath)
	require.Equal(t, ExperimentLimitTypeSeconds, tasks[0].LimitType)
	require.Equal(t, 3600, tasks[0].LimitValue)
	require.Equal(t, 1, tasks[0].Iteration)
	require.Equal(t, filepath.Join("/root/results/default", "tint_wgsl_fuzzer", "tint_tests", "seconds_3600", "iter_1"), tasks[0].TaskDir)

	lastIdx := len(tasks) - 1
	require.Equal(t, ExperimentLimitTypeRuns, tasks[lastIdx].LimitType)
	require.Equal(t, 100000, tasks[lastIdx].LimitValue)
	require.Equal(t, 2, tasks[lastIdx].Iteration)
	require.Equal(t, filepath.Join("/root/results/default", "tint_wgsl_fuzzer", "tint_tests", "runs_100000", "iter_2"), tasks[lastIdx].TaskDir)
}

func TestLoadExperimentSettings(t *testing.T) {
	tests := []struct {
		name        string
		setupFS     func(fs oswrapper.FSTestOSWrapper)
		wantErr     bool
		errContains string
		validate    func(t *testing.T, settings ExperimentSettings)
	}{
		{
			name: "Valid experiment config",
			setupFS: func(fs oswrapper.FSTestOSWrapper) {
				_ = fs.MkdirAll("/root/corpora/bench", 0755)
				_ = fs.MkdirAll("/root/corpora/test_corp", 0755)
				_ = fs.WriteFile("/root/experiment.json", []byte(`{
					"name": "test_exp",
					"hash": "abcdef",
					"fuzzers": ["tint_wgsl_fuzzer"],
					"wgsl_normalization_corpus": "bench",
					"wgsl_corpora": [
						{"name": "corp1", "path": "test_corp"}
					],
					"default_iterations": 2,
					"durations": [
						{"seconds": 10},
						{"runs": 1000}
					]
				}`), 0644)
			},
			wantErr: false,
			validate: func(t *testing.T, settings ExperimentSettings) {
				require.Nil(t, settings.NormalizationDuration)
			},
		},
		{
			name: "Valid experiment config with benchmark duration",
			setupFS: func(fs oswrapper.FSTestOSWrapper) {
				_ = fs.MkdirAll("/root/corpora/bench", 0755)
				_ = fs.MkdirAll("/root/corpora/test_corp", 0755)
				_ = fs.WriteFile("/root/experiment.json", []byte(`{
					"name": "test_exp",
					"hash": "abcdef",
					"fuzzers": ["tint_wgsl_fuzzer"],
					"wgsl_normalization_corpus": "bench",
					"wgsl_corpora": [
						{"name": "corp1", "path": "test_corp"}
					],
					"default_iterations": 2,
					"durations": [
						{"seconds": 10},
						{"runs": 1000}
					],
					"normalization_duration": 45
				}`), 0644)
			},
			wantErr: false,
			validate: func(t *testing.T, settings ExperimentSettings) {
				require.NotNil(t, settings.NormalizationDuration)
				require.Equal(t, 45, *settings.NormalizationDuration)
			},
		},
		{
			name: "Valid experiment config with burn-in duration and enabled",
			setupFS: func(fs oswrapper.FSTestOSWrapper) {
				_ = fs.MkdirAll("/root/corpora/bench", 0755)
				_ = fs.MkdirAll("/root/corpora/test_corp", 0755)
				_ = fs.WriteFile("/root/experiment.json", []byte(`{
					"name": "test_exp",
					"hash": "abcdef",
					"fuzzers": ["tint_wgsl_fuzzer"],
					"wgsl_normalization_corpus": "bench",
					"wgsl_corpora": [
						{"name": "corp1", "path": "test_corp"}
					],
					"default_iterations": 2,
					"durations": [
						{"seconds": 10}
					],
					"burnin_duration": 120,
					"burnin_enabled": false
				}`), 0644)
			},
			wantErr: false,
			validate: func(t *testing.T, config ExperimentSettings) {
				require.NotNil(t, config.BurnInDuration)
				require.Equal(t, 120, *config.BurnInDuration)
				require.NotNil(t, config.BurnInEnabled)
				require.False(t, *config.BurnInEnabled)
			},
		},
		{
			name: "Invalid experiment config (both limit types set)",
			setupFS: func(fs oswrapper.FSTestOSWrapper) {
				_ = fs.MkdirAll("/root/corpora/bench", 0755)
				_ = fs.MkdirAll("/root/corpora/test_corp", 0755)
				_ = fs.WriteFile("/root/experiment.json", []byte(`{
					"name": "test_exp",
					"hash": "abcdef",
					"fuzzers": ["tint_wgsl_fuzzer"],
					"wgsl_normalization_corpus": "bench",
					"wgsl_corpora": [
						{"name": "corp1", "path": "test_corp"}
					],
					"default_iterations": 2,
					"durations": [
						{"seconds": 10, "runs": 1000}
					]
				}`), 0644)
			},
			wantErr:     true,
			errContains: "has both 'seconds' and 'runs' defined",
		},
		{
			name: "Invalid experiment config (neither limit type set)",
			setupFS: func(fs oswrapper.FSTestOSWrapper) {
				_ = fs.MkdirAll("/root/corpora/bench", 0755)
				_ = fs.MkdirAll("/root/corpora/test_corp", 0755)
				_ = fs.WriteFile("/root/experiment.json", []byte(`{
					"name": "test_exp",
					"hash": "abcdef",
					"fuzzers": ["tint_wgsl_fuzzer"],
					"wgsl_normalization_corpus": "bench",
					"wgsl_corpora": [
						{"name": "corp1", "path": "test_corp"}
					],
					"default_iterations": 2,
					"durations": [
						{"iterations": 5}
					]
				}`), 0644)
			},
			wantErr:     true,
			errContains: "must define either 'seconds' or 'runs'",
		},
		{
			name: "Missing config file",
			setupFS: func(fs oswrapper.FSTestOSWrapper) {
				_ = fs.MkdirAll("/root", 0755)
			},
			wantErr:     true,
			errContains: "experiment configuration file '/root/experiment.json' not found",
		},
		{
			name: "No fuzzers specified",
			setupFS: func(fs oswrapper.FSTestOSWrapper) {
				_ = fs.MkdirAll("/root", 0755)
				_ = fs.WriteFile("/root/experiment.json", []byte(`{
					"name": "test_exp",
					"hash": "abcdef",
					"fuzzers": [],
					"default_iterations": 2,
					"durations": [
						{"seconds": 10}
					]
				}`), 0644)
			},
			wantErr:     true,
			errContains: "no fuzzers specified in 'fuzzers' list",
		},
		{
			name: "Unsupported fuzzer",
			setupFS: func(fs oswrapper.FSTestOSWrapper) {
				_ = fs.MkdirAll("/root", 0755)
				_ = fs.WriteFile("/root/experiment.json", []byte(`{
					"name": "test_exp",
					"hash": "abcdef",
					"fuzzers": ["invalid_fuzzer_name"],
					"default_iterations": 2,
					"durations": [
						{"seconds": 10}
					]
				}`), 0644)
			},
			wantErr:     true,
			errContains: "unsupported fuzzer 'invalid_fuzzer_name'",
		},
		{
			name: "Missing WGSL benchmark corpus",
			setupFS: func(fs oswrapper.FSTestOSWrapper) {
				_ = fs.MkdirAll("/root", 0755)
				_ = fs.WriteFile("/root/experiment.json", []byte(`{
					"name": "test_exp",
					"hash": "abcdef",
					"fuzzers": ["tint_wgsl_fuzzer"],
					"wgsl_corpora": [
						{"name": "corp1", "path": "test_corp"}
					],
					"default_iterations": 2,
					"durations": [
						{"seconds": 10}
					]
				}`), 0644)
			},
			wantErr:     true,
			errContains: "wgsl_normalization_corpus is required in experiment.json because WGSL fuzzers are specified",
		},
		{
			name: "Missing WGSL corpora",
			setupFS: func(fs oswrapper.FSTestOSWrapper) {
				_ = fs.MkdirAll("/root", 0755)
				_ = fs.WriteFile("/root/experiment.json", []byte(`{
					"name": "test_exp",
					"hash": "abcdef",
					"fuzzers": ["tint_wgsl_fuzzer"],
					"wgsl_normalization_corpus": "bench",
					"wgsl_corpora": [],
					"default_iterations": 2,
					"durations": [
						{"seconds": 10}
					]
				}`), 0644)
			},
			wantErr:     true,
			errContains: "at least one wgsl_corpora definition is required in experiment.json because WGSL fuzzers are specified",
		},
		{
			name: "WGSL benchmark corpus directory missing",
			setupFS: func(fs oswrapper.FSTestOSWrapper) {
				_ = fs.MkdirAll("/root", 0755)
				_ = fs.WriteFile("/root/experiment.json", []byte(`{
					"name": "test_exp",
					"hash": "abcdef",
					"fuzzers": ["tint_wgsl_fuzzer"],
					"wgsl_normalization_corpus": "bench",
					"wgsl_corpora": [
						{"name": "corp1", "path": "test_corp"}
					],
					"default_iterations": 2,
					"durations": [
						{"seconds": 10}
					]
				}`), 0644)
			},
			wantErr:     true,
			errContains: "wgsl normalization corpus directory 'bench' not found under corpora root",
		},
		{
			name: "WGSL corpus directory missing",
			setupFS: func(fs oswrapper.FSTestOSWrapper) {
				_ = fs.MkdirAll("/root/corpora/bench", 0755)
				_ = fs.WriteFile("/root/experiment.json", []byte(`{
					"name": "test_exp",
					"hash": "abcdef",
					"fuzzers": ["tint_wgsl_fuzzer"],
					"wgsl_normalization_corpus": "bench",
					"wgsl_corpora": [
						{"name": "corp1", "path": "test_corp"}
					],
					"default_iterations": 2,
					"durations": [
						{"seconds": 10}
					]
				}`), 0644)
			},
			wantErr:     true,
			errContains: "wgsl corpus directory 'test_corp' not found under corpora root",
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			fs := oswrapper.CreateFSTestOSWrapper()
			tc.setupFS(fs)

			cfg := &taskConfig{
				mainConfig: mainConfig{
					osWrapper: fs,
				},
			}

			settings, err := loadExperimentSettings(cfg, "/root")
			if tc.wantErr {
				require.Error(t, err)
				require.Contains(t, err.Error(), tc.errContains)
			} else {
				require.NoError(t, err)
				require.Equal(t, "test_exp", settings.Name)
				if tc.validate != nil {
					tc.validate(t, settings)
				}
			}
		})
	}
}

func TestPrepareBinariesWithRuntimeDeps(t *testing.T) {
	fs := oswrapper.CreateFSTestOSWrapper()

	// Create a test build directory and the fuzzer binary
	_ = fs.MkdirAll("/build", 0755)
	_ = fs.WriteFile("/build/tint_wgsl_fuzzer", []byte("fuzzer-binary"), 0755)

	// Keep the native compiler and source root in the CMake cache.
	require.NoError(t, fs.WriteFile("/build/CMakeCache.txt", []byte(
		"CMAKE_HOME_DIRECTORY:INTERNAL=/source\nCMAKE_CXX_COMPILER:FILEPATH=/toolchain/bin/clang++\n"), 0644))

	// Create mock LLVM tools
	_ = fs.MkdirAll("/toolchain/bin", 0755)
	_ = fs.WriteFile("/toolchain/bin/llvm-profdata", []byte("mock-profdata"), 0755)
	_ = fs.WriteFile("/toolchain/bin/llvm-cov", []byte("mock-cov"), 0755)

	// Create runtime_deps file
	depsContent := "tint_wgsl_fuzzer\nlib/libswiftshader.so\nlibvulkan.so.1\nsrc/some_other_dep.dat\nlvp_icd.json\n"
	_ = fs.WriteFile("/build/tint_wgsl_fuzzer.runtime_deps", []byte(depsContent), 0644)

	// Create test runtime dependencies to copy
	_ = fs.MkdirAll("/build/lib", 0755)
	_ = fs.WriteFile("/build/lib/libswiftshader.so", []byte("swiftshader-binary"), 0755)
	_ = fs.WriteFile("/build/libvulkan.so.1", []byte("vulkan-binary"), 0755)
	_ = fs.WriteFile("/build/lvp_icd.json", []byte("icd-json"), 0644)
	_ = fs.MkdirAll("/build/src", 0755)
	_ = fs.WriteFile("/build/src/some_other_dep.dat", []byte("some-data"), 0644)

	ew := execwrapper.NewTestExecWrapperForSuccess([]byte("main\n"), nil)

	cfg := &taskConfig{
		mainConfig: mainConfig{
			build:       "/build",
			osWrapper:   fs,
			execWrapper: ew,
		},
	}

	settings := &ExperimentSettings{
		Hash: "mock-hash",
	}

	binDir := "/experiment/bin"
	err := prepareBinaries(cfg, settings, binDir, []string{"tint_wgsl_fuzzer"})
	require.NoError(t, err)

	// Verify binary was copied
	require.True(t, fileutils.IsFile("/experiment/bin/tint_wgsl_fuzzer", fs))
	contentBin, _ := fs.ReadFile("/experiment/bin/tint_wgsl_fuzzer")
	require.Equal(t, "fuzzer-binary", string(contentBin))

	// Verify runtime dependencies were copied
	require.True(t, fileutils.IsFile("/experiment/bin/lib/libswiftshader.so", fs))
	contentLib, _ := fs.ReadFile("/experiment/bin/lib/libswiftshader.so")
	require.Equal(t, "swiftshader-binary", string(contentLib))

	// Verify versioned runtime dependencies were copied
	require.True(t, fileutils.IsFile("/experiment/bin/libvulkan.so.1", fs))
	contentVul, _ := fs.ReadFile("/experiment/bin/libvulkan.so.1")
	require.Equal(t, "vulkan-binary", string(contentVul))

	// Verify lvp_icd.json was copied
	require.True(t, fileutils.IsFile("/experiment/bin/lvp_icd.json", fs))
	contentIcd, _ := fs.ReadFile("/experiment/bin/lvp_icd.json")
	require.Equal(t, "icd-json", string(contentIcd))

	// Verify non-library dependencies were NOT copied
	require.False(t, fileutils.IsFile("/experiment/bin/src/some_other_dep.dat", fs))

	// Verify LLVM tools were copied
	require.True(t, fileutils.IsFile("/experiment/bin/llvm-profdata", fs))
	contentProfdata, _ := fs.ReadFile("/experiment/bin/llvm-profdata")
	require.Equal(t, "mock-profdata", string(contentProfdata))

	require.True(t, fileutils.IsFile("/experiment/bin/llvm-cov", fs))
	contentCov, _ := fs.ReadFile("/experiment/bin/llvm-cov")
	require.Equal(t, "mock-cov", string(contentCov))
}

func TestPrepareBinariesNoRuntimeDeps(t *testing.T) {
	fs := oswrapper.CreateFSTestOSWrapper()

	// Create a test build directory and the fuzzer binary
	_ = fs.MkdirAll("/build", 0755)
	_ = fs.WriteFile("/build/tint_wgsl_fuzzer", []byte("fuzzer-binary"), 0755)

	// Keep the native compiler and source root in the CMake cache.
	require.NoError(t, fs.WriteFile("/build/CMakeCache.txt", []byte(
		"CMAKE_HOME_DIRECTORY:INTERNAL=/source\nCMAKE_CXX_COMPILER:FILEPATH=/toolchain/bin/clang++\n"), 0644))

	// Create mock LLVM tools
	_ = fs.MkdirAll("/toolchain/bin", 0755)
	_ = fs.WriteFile("/toolchain/bin/llvm-profdata", []byte("mock-profdata"), 0755)
	_ = fs.WriteFile("/toolchain/bin/llvm-cov", []byte("mock-cov"), 0755)

	ew := execwrapper.NewTestExecWrapperForSuccess([]byte("main\n"), nil)

	cfg := &taskConfig{
		mainConfig: mainConfig{
			build:       "/build",
			osWrapper:   fs,
			execWrapper: ew,
		},
	}

	settings := &ExperimentSettings{
		Hash: "mock-hash",
	}

	binDir := "/experiment/bin"
	err := prepareBinaries(cfg, settings, binDir, []string{"tint_wgsl_fuzzer"})
	require.NoError(t, err)

	// Verify fuzzer binary was copied
	require.True(t, fileutils.IsFile("/experiment/bin/tint_wgsl_fuzzer", fs))
	contentBin, _ := fs.ReadFile("/experiment/bin/tint_wgsl_fuzzer")
	require.Equal(t, "fuzzer-binary", string(contentBin))

	// Verify LLVM tools were copied
	require.True(t, fileutils.IsFile("/experiment/bin/llvm-profdata", fs))
	contentProfdata, _ := fs.ReadFile("/experiment/bin/llvm-profdata")
	require.Equal(t, "mock-profdata", string(contentProfdata))

	require.True(t, fileutils.IsFile("/experiment/bin/llvm-cov", fs))
	contentCov, _ := fs.ReadFile("/experiment/bin/llvm-cov")
	require.Equal(t, "mock-cov", string(contentCov))
}

func TestAppendLibraryArgs(t *testing.T) {
	fs := oswrapper.CreateFSTestOSWrapper()

	// 1. Empty bin directory
	_ = fs.MkdirAll("/experiment/bin", 0755)
	args := []string{"arg1", "arg2"}
	args = appendLibraryArgs(args, "/experiment/bin", fs)
	require.Equal(t, []string{"arg1", "arg2"}, args)

	// 2. With DXC and ICD files in bin root
	_ = fs.WriteFile("/experiment/bin/libdxcompiler.so", []byte("dxc"), 0755)
	_ = fs.WriteFile("/experiment/bin/lvp_icd.json", []byte("icd"), 0644)
	_ = fs.WriteFile("/experiment/bin/vk_swiftshader_icd.json", []byte("swiftshader-icd"), 0644)

	args = []string{"arg1", "arg2"}
	args = appendLibraryArgs(args, "/experiment/bin", fs)
	require.Contains(t, args, "--dxc=/experiment/bin/libdxcompiler.so")
	require.Contains(t, args, "--vk_icd=/experiment/bin/lvp_icd.json")
	require.NotContains(t, args, "--vk_icd=/experiment/bin/vk_swiftshader_icd.json")

	// 3. With DXC and ICD files in subdirectories (nested)
	fs2 := oswrapper.CreateFSTestOSWrapper()
	_ = fs2.MkdirAll("/experiment/bin/lib", 0755)
	_ = fs2.MkdirAll("/experiment/bin/config", 0755)
	_ = fs2.WriteFile("/experiment/bin/lib/libdxcompiler.so", []byte("dxc"), 0755)
	_ = fs2.WriteFile("/experiment/bin/config/lvp_icd.json", []byte("icd"), 0644)
	_ = fs2.WriteFile("/experiment/bin/config/vk_swiftshader_icd.json", []byte("swiftshader-icd"), 0644)

	args2 := []string{"arg1", "arg2"}
	args2 = appendLibraryArgs(args2, "/experiment/bin", fs2)
	require.Contains(t, args2, "--dxc=/experiment/bin/lib/libdxcompiler.so")
	require.Contains(t, args2, "--vk_icd=/experiment/bin/config/lvp_icd.json")
	require.NotContains(t, args2, "--vk_icd=/experiment/bin/config/vk_swiftshader_icd.json")
}
