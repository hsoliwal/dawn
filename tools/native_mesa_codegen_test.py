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

"""Exercise standalone Mesa Python codegen without fetching the optional driver."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MESA = ROOT / 'third_party/mesa'
CMAKE = os.environ.get('DAWN_TEST_CMAKE') or shutil.which('cmake')
PROBE = """
import json
from pathlib import Path
import sys

if sys.argv[1] == 'capture':
    print(json.dumps(sys.argv[2:]))
elif sys.argv[1] == 'direct':
    Path(sys.argv[2]).write_text(json.dumps(sys.argv[3:]), encoding='utf-8')
elif sys.argv[1] == 'fail':
    print('partial stdout')
    sys.exit(9)
else:
    raise RuntimeError('unexpected mode')
"""


def run(*args, check=True):
    return subprocess.run(args, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, check=check)


class NativeMesaCodegenTest(unittest.TestCase):

    def test_native_code_gen_has_no_retired_runner(self):
        source = (MESA / 'CMakeLists.txt').read_text(encoding='utf-8')
        wrapper = (MESA / 'mesa_action.py').read_text(encoding='utf-8')
        for old in ('vpython3', 'vpython.toml', '--vpython-spec'):
            self.assertNotIn(old, source)
            self.assertNotIn(old, wrapper)
        self.assertIn('import mako; import yaml', source)
        self.assertIn('Mesa codegen requires Mako and PyYAML', source)
        self.assertIn('"--" "${Python3_EXECUTABLE}" "${ARG_PYTHON_SCRIPT}" ${ARG_ARGS}', source)
        self.assertIn('${ARG_INPUTS}\n            ${ARG_DEPENDS}', source)

    def test_capture_direct_and_failure_preserve_native_command_semantics(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            probe = root / 'probe script.py'
            probe.write_text(PROBE, encoding='utf-8')
            output = root / 'new dir' / 'capture.json'
            direct = root / 'direct.json'
            wrapper = [sys.executable, str(MESA / 'mesa_action.py')]
            run(*wrapper, '--capture-stdout', str(output), '--', sys.executable,
                str(probe), 'capture', 'with spaces', 'pipe|character')
            self.assertEqual(json.loads(output.read_text()), ['with spaces', 'pipe|character'])
            run(*wrapper, '--', sys.executable, str(probe), 'direct', str(direct), 'value')
            self.assertEqual(json.loads(direct.read_text()), ['value'])
            old = output.read_bytes()
            failed = run(*wrapper, '--capture-stdout', str(output), '--', sys.executable,
                         str(probe), 'fail', check=False)
            self.assertEqual(failed.returncode, 9)
            self.assertEqual(output.read_bytes(), old)
            failed = run(*wrapper, '--capture-stdout', str(root / 'failed.json'), '--',
                         sys.executable, str(probe), 'fail', check=False)
            self.assertEqual(failed.returncode, 9)
            self.assertFalse((root / 'failed.json').exists())

    @unittest.skipUnless(CMAKE, 'CMake unavailable')
    def test_actual_cmake_codegen_preserves_arguments_and_dependencies(self):
        # Extract the production function verbatim; no Mesa source, LLVM archives
        # or Python extension packages are needed for this focused command boundary.
        source = (MESA / 'CMakeLists.txt').read_text(encoding='utf-8')
        start = source.index('function(_mesa_action target_name)')
        end = source.index('endfunction()', start) + len('endfunction()')
        function = source[start:end]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            src = root / 'source dir'
            build = root / 'build dir'
            src.mkdir()
            shutil.copyfile(MESA / 'mesa_action.py', src / 'mesa_action.py')
            probe = src / 'probe.py'
            probe.write_text(PROBE, encoding='utf-8')
            dependency = src / 'input file.txt'
            dependency.write_text('input', encoding='utf-8')
            (src / 'CMakeLists.txt').write_text(
                'cmake_minimum_required(VERSION 3.20)\n'
                'project(MesaCodegenFixture NONE)\n'
                'find_package(Python3 REQUIRED COMPONENTS Interpreter)\n'
                'set(_mesa_action_script "${CMAKE_CURRENT_SOURCE_DIR}/mesa_action.py")\n'
                + function + r"""
_mesa_action(capture_probe CAPTURE_STDOUT
    PYTHON_SCRIPT "${CMAKE_CURRENT_SOURCE_DIR}/probe.py"
    INPUTS "${CMAKE_CURRENT_SOURCE_DIR}/input file.txt"
    OUTPUTS "${CMAKE_CURRENT_BINARY_DIR}/captured.json"
    ARGS "capture" "with spaces" "pipe|character")
_mesa_action(direct_probe
    PYTHON_SCRIPT "${CMAKE_CURRENT_SOURCE_DIR}/probe.py"
    DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/input file.txt"
    OUTPUTS "${CMAKE_CURRENT_BINARY_DIR}/direct.json"
    ARGS "direct" "${CMAKE_CURRENT_BINARY_DIR}/direct.json" "with spaces")
_mesa_action(fail_probe CAPTURE_STDOUT
    PYTHON_SCRIPT "${CMAKE_CURRENT_SOURCE_DIR}/probe.py"
    OUTPUTS "${CMAKE_CURRENT_BINARY_DIR}/failed.json"
    ARGS "fail")
add_custom_target(generated DEPENDS "${CMAKE_CURRENT_BINARY_DIR}/captured.json" "${CMAKE_CURRENT_BINARY_DIR}/direct.json")
add_custom_target(failed DEPENDS "${CMAKE_CURRENT_BINARY_DIR}/failed.json")
""", encoding='utf-8')
            run(CMAKE, '-S', str(src), '-B', str(build),
                '-DPython3_EXECUTABLE=' + sys.executable)
            run(CMAKE, '--build', str(build), '--target', 'generated')
            self.assertEqual(json.loads((build / 'captured.json').read_text()),
                             ['with spaces', 'pipe|character'])
            self.assertEqual(json.loads((build / 'direct.json').read_text()), ['with spaces'])
            for name in ('captured.json', 'direct.json'):
                (build / name).write_text('stale', encoding='utf-8')
                os.utime(build / name, (1, 1))
            # Dependencies declared by the production function invalidate both outputs.
            run(CMAKE, '--build', str(build), '--target', 'generated')
            self.assertEqual(json.loads((build / 'captured.json').read_text()),
                             ['with spaces', 'pipe|character'])
            self.assertEqual(json.loads((build / 'direct.json').read_text()), ['with spaces'])
            failed = run(CMAKE, '--build', str(build), '--target', 'failed', check=False)
            self.assertNotEqual(failed.returncode, 0)
            self.assertFalse((build / 'failed.json').exists())


if __name__ == '__main__':
    unittest.main()
