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
	"errors"
	"testing"

	"dawn.googlesource.com/dawn/tools/src/execwrapper"
	"dawn.googlesource.com/dawn/tools/src/oswrapper"
	"github.com/stretchr/testify/require"
)

type nativeTriageCall struct {
	name string
	args []string
}

type nativeTriageResult struct {
	output string
	err    error
}

// Scripted exec wrapper records the command used by the actual verifyReproduction
// implementation. Responses model process status/output only.
type nativeTriageExec struct {
	t       *testing.T
	results []nativeTriageResult
	calls   []nativeTriageCall
}

func (e *nativeTriageExec) Command(name string, args ...string) execwrapper.CmdWrapper {
	e.t.Helper()
	index := len(e.calls)
	e.calls = append(e.calls, nativeTriageCall{name, append([]string(nil), args...)})
	require.Less(e.t, index, len(e.results), "unexpected command %s", name)
	result := e.results[index]
	wrapper := &execwrapper.TestExecWrapper{Stdout: []byte(result.output), Err: result.err}
	return wrapper.Command(name, args...)
}

func (e *nativeTriageExec) CommandContext(_ context.Context, name string, args ...string) execwrapper.CmdWrapper {
	return e.Command(name, args...)
}

func newNativeTriage(t *testing.T, mode FuzzMode, results ...nativeTriageResult) (*triageConfig, *nativeTriageExec) {
	t.Helper()
	e := &nativeTriageExec{t: t, results: results}
	tc := &triageConfig{
		taskConfig: &taskConfig{
			mainConfig: mainConfig{
				execWrapper: e,
				osWrapper:   oswrapper.CreateFSTestOSWrapper(),
				triageFile:  "crash.tirb",
				fuzzMode:    mode,
				timeout:     60,
			},
			fuzzer:    "tint_ir_fuzzer",
			assembler: "tint_fuzz_as",
		},
		reproFile: "crash.tirb.repro",
	}
	return tc, e
}

func TestVerifyReproductionNativeStripInvalidIdentifiers(t *testing.T) {
	crash := errors.New("fuzzer crash")
	tc, e := newNativeTriage(t, FuzzModeIr,
		nativeTriageResult{}, nativeTriageResult{"failing transformation", crash}, nativeTriageResult{})
	out, err := verifyReproduction(tc)
	require.NoError(t, err)
	require.Equal(t, "failing transformation", out)
	require.Equal(t, []nativeTriageCall{
		{"tint_ir_fuzzer", []string{"-timeout=60", "--verbose", "crash.tirb"}},
		{"tint_ir_fuzzer", []string{"-timeout=60", "--verbose", "--strip-invalid-identifiers", "crash.tirb"}},
		{"tint_fuzz_as", []string{"--strip-invalid-identifiers", "--format=tirb", "-o", "crash.tirb.repro", "crash.tirb"}},
	}, e.calls)
	require.Equal(t, "Reproduced with `--strip-invalid-identifiers`", tc.reproStatus.StatusString())
	require.Empty(t, tc.reproStatus.NoteString())
}

func TestVerifyReproductionNativeAssemblerDiagnostic(t *testing.T) {
	crash := errors.New("fuzzer crash")
	assembly := errors.New("assembler failed")
	tc, e := newNativeTriage(t, FuzzModeIr,
		nativeTriageResult{}, nativeTriageResult{"failure", crash}, nativeTriageResult{"\ninvalid IR module\n", assembly})
	out, err := verifyReproduction(tc)
	require.Empty(t, out)
	require.ErrorIs(t, err, assembly)
	require.Contains(t, err.Error(), "failed to strip invalid identifiers")
	require.Contains(t, err.Error(), "\ninvalid IR module")
	require.Len(t, e.calls, 3)
}

func TestVerifyReproductionNativeNoCrash(t *testing.T) {
	tc, e := newNativeTriage(t, FuzzModeIr, nativeTriageResult{}, nativeTriageResult{})
	out, err := verifyReproduction(tc)
	require.Empty(t, out)
	require.EqualError(t, err, "issue did not reproduce even with --strip-invalid-identifiers")
	require.Len(t, e.calls, 2)
}

func TestVerifyReproductionNativeWgslNoRetry(t *testing.T) {
	tc, e := newNativeTriage(t, FuzzModeWgsl, nativeTriageResult{})
	out, err := verifyReproduction(tc)
	require.Empty(t, out)
	require.EqualError(t, err, "issue did not reproduce")
	require.Len(t, e.calls, 1)
}

func TestVerifyReproductionNativeIdenticalCrash(t *testing.T) {
	tc, e := newNativeTriage(t, FuzzModeIr, nativeTriageResult{"original crash", errors.New("fuzzer crash")})
	require.NoError(t, tc.osWrapper.WriteFile(tc.triageFile, []byte("original input"), 0644))
	out, err := verifyReproduction(tc)
	require.NoError(t, err)
	require.Equal(t, "original crash", out)
	require.Equal(t, ReproStatusIdentical, tc.reproStatus)
	got, err := tc.osWrapper.ReadFile(tc.reproFile)
	require.NoError(t, err)
	require.Equal(t, []byte("original input"), got)
	require.Len(t, e.calls, 1)
}
