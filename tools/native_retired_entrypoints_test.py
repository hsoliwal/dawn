# Copyright 2027 The Dawn & Tint Authors
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice, this
#    list of conditions and the following disclaimer.
#
# 2. Redistributions in binary form must reproduce the above copyright notice,
#    this list of conditions and the following disclaimer in the documentation
#    and/or other materials provided with the distribution.
#
# 3. Neither the name of the copyright holder nor the names of its
#    contributors may be used to endorse or promote products derived from
#    this software without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
# DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
# FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
# DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
# SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
# CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
# OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
# OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

"""Guard exact retired source entry points without banning native WebGPU names."""

from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE_PATHS = ('src', 'include', 'generator')
RULES = (
    ('wire include', r'^[[:space:]]*#[[:space:]]*include[[:space:]]*[<"](src/)?dawn/wire/',
     SOURCE_PATHS),
    ('wire namespace', r'(^|[^[:alnum:]_])dawn[[:space:]]*::[[:space:]]*wire([^[:alnum:]_]|$)',
     SOURCE_PATHS),
    ('wire build target', r'(^|[[:space:]("])(dawn::)?dawn_wire([[:space:])"]|$)',
     ('*CMakeLists.txt', '*.cmake', '*.cmake.in')),
    ('browser texture API',
     r'CopyTextureForBrowser|CopyExternalTextureForBrowser|copy texture for browser|copy external texture for browser',
     SOURCE_PATHS),
    ('retired coverage runner', r'"vpython3"|tools/code_coverage/coverage[.]py',
     ('tools/src/cmd/fuzz', ':!**/*_test.go')),
    ('retired Mesa Python tooling', r'"vpython3"|--vpython-spec|vpython[.]toml',
     ('third_party/mesa/CMakeLists.txt', 'third_party/mesa/mesa_action.py')),
)


def retired_entrypoints(root):
    """Return explicit forbidden references in tracked source, not doc/history prose."""
    hits = {}
    for label, regex, paths in RULES:
        result = subprocess.run(
            ['git', '-C', str(root), 'grep', '-n', '-I', '-E', regex, '--', *paths],
            capture_output=True, text=True, check=False)
        if result.returncode not in (0, 1):
            raise RuntimeError(f'git grep failed for {label}: {result.stderr}')
        if result.returncode == 0:
            hits[label] = result.stdout
    return hits


class NativeRetiredEntrypointsTest(unittest.TestCase):

    def test_source_tree_has_no_retired_entrypoints(self):
        self.assertEqual(retired_entrypoints(ROOT), {})

    def test_exact_retired_edges_are_rejected_but_native_names_survive(self):
        retired = {
            'src/dawn/native/probe.cpp': (
                '#  include "dawn/wire/WireClient.h"\n'
                'using Client = dawn :: wire :: WireClient;\n'),
            'generator/templates/probe.cpp': 'wgpuQueueCopyTextureForBrowser();\n',
            'include/dawn/probe.h': 'void CopyExternalTextureForBrowser();\n',
            'src/dawn/native/CMakeLists.txt': 'target_link_libraries(native PRIVATE "dawn::dawn_wire")\n',
            'tools/src/cmd/fuzz/probe.go': 'task.runCmd("vpython3", args...)\n',
            'third_party/mesa/CMakeLists.txt': 'set(_spec "${PROJECT_SOURCE_DIR}/vpython.toml")\n',
            'third_party/mesa/mesa_action.py': 'cmd = ["vpython3", "--vpython-spec", spec]\n',

        }
        native = {
            'src/dawn/native/probe.cpp': (
                '#include "dawn/native/DawnNative.h"\n'
                'namespace dawn::native { void CopyTextureToTexture(); }\n'),
            'generator/templates/probe.cpp': 'wgpuCommandEncoderCopyTextureToTexture();\n',
            'include/dawn/probe.h': 'void WriteTexture();\n',
            'src/dawn/native/CMakeLists.txt': (
                'target_link_libraries(native PRIVATE dawn::dawn_native)\n'
                'set(DAWN_ENABLE_WIRE OFF)\n'),
            'tools/src/cmd/fuzz/probe.go': 'task.runCmd(llvmCovPath, args...)\n',
            'third_party/mesa/CMakeLists.txt': 'COMMAND "${Python3_EXECUTABLE}" script.py\n',
            'third_party/mesa/mesa_action.py': 'return subprocess.call(cmd)\n',

            # History or documentation may name retired mechanisms.
            'docs/history.md': 'dawn::wire / dawn_wire / CopyTextureForBrowser / vpython3\n',
            'tools/src/cmd/fuzz/probe_test.go': 'const oldRunner = "vpython3"\n',
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            for relative, source in native.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, encoding='utf-8')
            subprocess.run(['git', '-C', str(root), 'add', '.'], check=True)
            self.assertEqual(retired_entrypoints(root), {})
            for relative, source in retired.items():
                (root / relative).write_text(source, encoding='utf-8')
            violations = retired_entrypoints(root)
            self.assertEqual(set(violations), {rule[0] for rule in RULES})
            self.assertIn('include/dawn/probe.h', violations['browser texture API'])
            self.assertIn('generator/templates/probe.cpp', violations['browser texture API'])


if __name__ == '__main__':
    unittest.main()
