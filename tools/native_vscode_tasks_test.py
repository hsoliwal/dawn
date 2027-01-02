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

"""Regression tests for standalone native VS Code tasks (no network)."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def run(args, cwd, env=None):
    return subprocess.run(args, cwd=cwd, env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True)


class NativeVscodeTasksTest(unittest.TestCase):

    def setUp(self):
        data = json.loads((ROOT / '.vscode/tasks.json').read_text(encoding='utf-8'))
        self.tasks = {task['label']: task for task in data['tasks']}
        self.inputs = {entry['id']: entry for entry in data['inputs']}
        self.assertEqual(len(data['tasks']), len(self.tasks))

    def test_native_contract_and_no_implicit_branch_change(self):
        build = self.tasks['build']
        self.assertEqual(build['group'], {'kind': 'build', 'isDefault': True})
        self.assertEqual([build['command'], *build['args']], ['cmake', '--build', 'out/active'])
        setup = self.tasks['setup build']
        self.assertEqual(setup['type'], 'process')
        self.assertEqual([setup['command'], *setup['args']],
                         ['bash', './tools/setup-build', 'cmake',
                          '${input:buildType}', '${input:buildArch}'])
        self.assertEqual(self.inputs['buildType']['default'], 'Debug')
        self.assertEqual(self.inputs['buildArch']['options'], ['native', 'x86'])
        self.assertNotIn('buildSystem', self.inputs)
        sync = self.tasks['sync']
        self.assertEqual(sync['dependsOrder'], 'sequence')
        self.assertEqual(sync['dependsOn'], ['fetch origin', 'fetch native dependencies'])
        self.assertNotIn('command', sync)
        self.assertNotIn('push', self.tasks)
        self.assertEqual(self.tasks['fetch origin']['args'], ['fetch', 'origin'])
        deps = self.tasks['fetch native dependencies']
        self.assertEqual(deps['command'], 'python3')
        self.assertEqual(deps['windows']['command'], 'python')
        self.assertEqual(deps['args'], ['tools/fetch_dawn_dependencies.py'])
        for task in self.tasks.values():
            if 'command' in task:
                self.assertEqual(task['type'], 'process')
                self.assertEqual(task['options']['cwd'], '${workspaceFolder}')

    def test_build_task_runs_real_cmake(self):
        cmake = os.environ.get('DAWN_TEST_CMAKE') or shutil.which('cmake')
        self.assertIsNotNone(cmake, 'CMake is required for native build task verification')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'CMakeLists.txt').write_text(
                'cmake_minimum_required(VERSION 3.22)\n'
                'project(NativeTask NONE)\n'
                'add_custom_target(native_task ALL\n'
                '  COMMAND ${CMAKE_COMMAND} -E touch ${CMAKE_BINARY_DIR}/built)\n',
                encoding='utf-8')
            run([cmake, '-S', '.', '-B', 'out/active'], root)
            build = self.tasks['build']
            run([cmake, *build['args']], root)
            self.assertTrue((root / 'out/active/built').is_file())

    def test_setup_task_delegates_to_existing_native_helper(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'tools').mkdir()
            shutil.copyfile(ROOT / 'tools/setup-build', root / 'tools/setup-build')
            (root / 'bin').mkdir()
            cmake = root / 'bin/cmake'
            # A command-boundary test double; the real helper computes its argv and symlink.
            cmake.write_text('#!/usr/bin/env python3\n'
                             'import json, pathlib, sys\n'
                             'pathlib.Path("cmake-argv.json").write_text(json.dumps(sys.argv[1:]))\n',
                             encoding='utf-8')
            cmake.chmod(0o755)
            env = dict(os.environ, PATH=str(root / 'bin') + os.pathsep + os.environ['PATH'])
            setup = self.tasks['setup build']
            args = [arg.replace('${input:buildType}', 'Debug')
                    .replace('${input:buildArch}', 'native') for arg in setup['args']]
            run([setup['command'], *args], root, env)
            self.assertEqual((root / 'out/active').readlink(), Path('cmake-debug'))
            argv = json.loads((root / 'cmake-argv.json').read_text(encoding='utf-8'))
            self.assertEqual(argv[:5], ['-S', '.', '-B', 'out/active', '-GNinja'])
            self.assertIn('-DCMAKE_BUILD_TYPE=Debug', argv)

    def test_sync_fetches_without_changing_the_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            remote = root / 'remote'
            remote.mkdir()
            run(['git', 'init', '-q', '-b', 'main'], remote)
            run(['git', 'config', 'user.name', 'Fixture'], remote)
            run(['git', 'config', 'user.email', 'fixture@example.invalid'], remote)
            (remote / 'source').write_text('first', encoding='utf-8')
            run(['git', 'add', 'source'], remote)
            run(['git', 'commit', '-qm', 'first'], remote)
            checkout = root / 'checkout'
            run(['git', 'clone', '-q', str(remote), str(checkout)], root)
            before = run(['git', 'rev-parse', 'HEAD'], checkout).stdout.strip()
            (remote / 'source').write_text('second', encoding='utf-8')
            run(['git', 'commit', '-qam', 'second'], remote)
            # Exercise exact process argv, with the native dependency command mocked
            # at its script boundary to avoid downloading network dependencies.
            (checkout / 'tools').mkdir()
            (checkout / 'tools/fetch_dawn_dependencies.py').write_text(
                'from pathlib import Path\nPath("dependency-called").write_text("called")\n',
                encoding='utf-8')
            fetch = self.tasks['fetch origin']
            run([fetch['command'], *fetch['args']], checkout)
            deps = self.tasks['fetch native dependencies']
            self.assertIn(deps['command'], ('python3', 'python'))
            run([sys.executable, *deps['args']], checkout)
            self.assertEqual(run(['git', 'rev-parse', 'HEAD'], checkout).stdout.strip(), before)
            self.assertNotEqual(run(['git', 'rev-parse', 'origin/main'], checkout).stdout.strip(),
                                before)
            self.assertEqual((checkout / 'source').read_text(encoding='utf-8'), 'first')
            self.assertEqual((checkout / 'dependency-called').read_text(encoding='utf-8'), 'called')


if __name__ == '__main__':
    unittest.main()
