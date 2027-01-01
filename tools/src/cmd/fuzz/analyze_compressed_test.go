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
	"bytes"
	"compress/gzip"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"dawn.googlesource.com/dawn/tools/src/fileutils"
	"dawn.googlesource.com/dawn/tools/src/oswrapper"
	"github.com/stretchr/testify/require"
)

func makeCompressedProfile(t *testing.T, content []byte) []byte {
	t.Helper()
	var b bytes.Buffer
	w := gzip.NewWriter(&b)
	_, err := w.Write(content)
	require.NoError(t, err)
	require.NoError(t, w.Close())
	return b.Bytes()
}

// Historical compact profiles must be readable without replacing raw-profile analysis.
func TestNativeHistoricalCompressedProfiles(t *testing.T) {
	good := makeCompressedProfile(t, []byte("nonempty indexed profile fixture"))
	truncated := good[:len(good)-4]
	for _, tt := range []struct {
		name          string
		gzip          []byte
		gzipDir       bool
		raw           []byte
		exportFailure bool
		wantErr       string
		calls         int
	}{
		{name: "compressed-only", gzip: good, calls: 1},
		{name: "bad-header", gzip: []byte("invalid gzip"), wantErr: "compressed profile"},
		{name: "truncated", gzip: truncated, wantErr: "compressed profile"},
		{name: "empty-decoded", gzip: makeCompressedProfile(t, nil), wantErr: "compressed profile is empty"},
		{name: "empty-file", gzip: []byte{}, wantErr: "compressed profile is empty"},
		{name: "directory", gzipDir: true, wantErr: "regular file"},
		{name: "no-input", wantErr: "no .profraw"},
		{name: "raw-only", raw: []byte("raw fixture"), calls: 2},
		{name: "raw-precedence", raw: []byte("raw fixture"), gzip: []byte("invalid gzip"), calls: 2},
		{name: "bad-raw-not-hidden", raw: []byte{}, gzip: good, wantErr: "malformed (empty) .profraw"},
		{name: "failed-export", gzip: good, exportFailure: true, wantErr: "export LCOV", calls: 1},
	} {
		t.Run(tt.name, func(t *testing.T) {
			root := t.TempDir()
			binDir := filepath.Join(root, "bin")
			require.NoError(t, os.MkdirAll(binDir, 0755))
			for _, n := range []string{"llvm-cov", "llvm-profdata", "fuzzer"} {
				require.NoError(t, os.WriteFile(filepath.Join(binDir, n+fileutils.ExeExt), []byte("fixture"), 0755))
			}
			suffix := filepath.Join("machine", "fuzzer", "corpus", "runs_1", "iter_1")
			iterDir := filepath.Join(root, "results", suffix)
			coverageDir := filepath.Join(root, "coverage", suffix)
			require.NoError(t, os.MkdirAll(iterDir, 0755))
			gzipPath := filepath.Join(iterDir, "coverage.profdata.gz")
			rawPath := filepath.Join(iterDir, "sample.profraw")
			if tt.gzip != nil {
				require.NoError(t, os.WriteFile(gzipPath, tt.gzip, 0644))
			}
			if tt.gzipDir {
				require.NoError(t, os.Mkdir(gzipPath, 0755))
			}
			if tt.raw != nil {
				require.NoError(t, os.WriteFile(rawPath, tt.raw, 0644))
			}
			ew := &nativeRecordingExec{output: map[int]string{1: testLCOV, 2: testLCOV}}
			if tt.exportFailure {
				ew.failAt = 1
				ew.err = errors.New("synthetic export failure")
			}
			cfg := &taskConfig{mainConfig: mainConfig{analyzePath: root, osWrapper: oswrapper.GetRealOSWrapper(), execWrapper: ew}}
			d := &IterationData{Machine: "machine", Fuzzer: "fuzzer", Corpus: "corpus", LimitType: "runs", LimitValue: 1, Iteration: 1}
			err := getOrRunCoverage(cfg, d)
			if tt.wantErr != "" {
				require.ErrorContains(t, err, tt.wantErr)
				require.NoFileExists(t, filepath.Join(coverageDir, "coverage.json"))
			} else {
				require.NoError(t, err)
				require.Equal(t, 6, d.Coverage[CoverageComponentTint].LinesHit)
				require.FileExists(t, filepath.Join(coverageDir, "coverage.json"))
			}
			require.Len(t, ew.calls, tt.calls)
			if tt.calls > 0 && tt.raw == nil {
				require.Equal(t, "export", ew.calls[0][1])
				require.NoFileExists(t, filepath.Join(iterDir, "coverage.profdata"))
			}
			if tt.gzip != nil {
				unchanged, err := os.ReadFile(gzipPath)
				require.NoError(t, err)
				require.Equal(t, tt.gzip, unchanged)
			}
			if tt.raw != nil {
				unchanged, err := os.ReadFile(rawPath)
				require.NoError(t, err)
				require.Equal(t, tt.raw, unchanged)
			}
			entries, err := os.ReadDir(coverageDir)
			require.NoError(t, err)
			for _, entry := range entries {
				require.False(t, entry.IsDir(), "temporary directory should be removed: %s", entry.Name())
			}
		})
	}
}
