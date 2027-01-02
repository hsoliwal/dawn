# Copyright 2026 The Dawn & Tint Authors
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

"""Regression tests for the standalone native build, without network access."""

import argparse
import configparser
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import fetch_dawn_dependencies as fetch


ROOT = Path(__file__).resolve().parents[1]
CMAKE = os.environ.get('DAWN_TEST_CMAKE') or shutil.which('cmake')


class NativeDependenciesTest(unittest.TestCase):

    def setUp(self):
        self.args = fetch.parser.parse_args(['--directory', str(ROOT)])
        self.urls = fetch.submodule_urls(self.args, ROOT)

    def test_gitlinks_keep_native_pins_without_browser_tooling(self):
        modules = configparser.ConfigParser()
        modules.read(ROOT / '.gitmodules')
        native_sources = {modules[s]['path'] for s in modules.sections()}
        self.assertFalse((ROOT / 'DEPS').exists())
        self.assertEqual(set(self.urls), native_sources)
        self.assertEqual(set(fetch.REQUIRED_SUBMODULES) |
                         {'third_party/swiftshader', 'third_party/mesa/src'},
                         native_sources)
        self.assertFalse(any('gclient-condition' in modules[s]
                             for s in modules.sections()))
        removed = ('build', 'buildtools', 'testing', 'tools/clang', 'tools/mb',
                   'third_party/catapult', 'third_party/depot_tools',
                   'third_party/partition_alloc', 'third_party/perfetto',
                   'third_party/placeholder_chromium', 'third_party/v8',
                   'third_party/node', 'third_party/emscripten',
                   'third_party/emdawnwebgpu')
        for path in self.urls:
            self.assertFalse(any(path == prefix or path.startswith(prefix + '/')
                                 for prefix in removed), path)
            with self.subTest(path=path):
                self.assertRegex(fetch.pinned_commit(self.args, ROOT, path),
                                 r'^[0-9a-f]{40}$')

    def test_default_fetch_selects_only_native_dependencies(self):
        args = fetch.parser.parse_args(['--directory', str(ROOT)])
        with mock.patch.object(fetch, 'fetch_git_dependency') as git_fetch:
            with mock.patch.object(fetch, 'fetch_package') as package_fetch:
                fetch.main(args)
        selected = {
            call.args[3].relative_to(ROOT).as_posix()
            for call in git_fetch.call_args_list
        }
        self.assertEqual(selected, set(fetch.REQUIRED_SUBMODULES))
        self.assertTrue({
            'third_party/abseil-cpp',
            'third_party/jinja2',
            'third_party/spirv-tools/src',
            'third_party/vulkan-headers/src',
            'third_party/webgpu-headers/src',
        } <= selected)
        package_fetch.assert_not_called()

    def test_optional_native_drivers_fetch_their_pinned_dependencies(self):
        args = fetch.parser.parse_args([
            '--directory', str(ROOT), '--fetch-swiftshader', '--fetch-mesa',
            '--fetch-agility-sdk'
        ])
        with mock.patch.object(fetch, 'fetch_git_dependency') as git_fetch:
            with mock.patch.object(fetch, 'fetch_package') as package_fetch:
                fetch.main(args)
        source_paths = {call.args[3].relative_to(ROOT).as_posix()
                        for call in git_fetch.call_args_list}
        sdk_paths = {call.args[2].relative_to(ROOT).as_posix()
                     for call in package_fetch.call_args_list}
        self.assertTrue({'third_party/swiftshader', 'third_party/mesa/src'} <= source_paths)
        self.assertEqual(sdk_paths, {'third_party/agility-sdk/src',
                                    'third_party/llvm-dev', 'third_party/zstd'})

    def test_list_reports_selected_source_and_package_pins_without_fetching(self):
        args = fetch.parser.parse_args([
            '--directory', str(ROOT), '--list', '--fetch-swiftshader',
            '--fetch-mesa', '--fetch-agility-sdk'
        ])
        with mock.patch.object(fetch, 'fetch_git_dependency') as git_fetch:
            with mock.patch.object(fetch, 'fetch_package') as package_fetch:
                with mock.patch('sys.stdout', new_callable=io.StringIO) as output:
                    fetch.main(args)
        git_fetch.assert_not_called()
        package_fetch.assert_not_called()
        rows = [line.split('\t') for line in output.getvalue().splitlines()]
        pins = {path: (url, pin) for path, url, pin in rows}
        self.assertEqual(len(rows), len(pins))
        self.assertEqual(set(pins), set(self.urls) | {
            'third_party/agility-sdk/src', 'third_party/llvm-dev', 'third_party/zstd'
        })
        for path, url in self.urls.items():
            self.assertEqual(pins[path], (url, fetch.pinned_commit(args, ROOT, path)))
        self.assertEqual(pins['third_party/llvm-dev'],
                         ('infra/3pp/tools/llvm-dev/linux-amd64', 'version:3@22.1.0'))
        self.assertEqual(pins['third_party/zstd'],
                         ('infra/3pp/static_libs/libzstd/linux-amd64',
                          'Lf-seQJdussz81cZXnez5xIxEdkejDRxKumQpHbHMOUC'))

    def test_regular_file_cannot_supply_a_dependency_pin(self):
        with self.assertRaisesRegex(SystemExit, 'no pinned commit'):
            fetch.pinned_commit(self.args, ROOT, 'go.mod')

    def test_full_clone_does_not_reintroduce_transitive_submodules(self):
        args = argparse.Namespace(git='git', shallow=False)
        url, pin = 'https://example.invalid/native.git', 'a' * 40
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'native'
            completed = subprocess.CompletedProcess([], 0, stdout=('a' * 40).encode())
            with mock.patch.object(fetch.subprocess, 'run', return_value=completed) as run:
                fetch.fetch_git_dependency(args, url, pin, target)
        self.assertEqual(run.call_args_list[0].args[0], [
            'git', 'clone', 'https://example.invalid/native.git', target
        ])
        self.assertEqual(run.call_args_list[1].args[0],
                         ['git', '-C', target, 'checkout', '--detach', 'a' * 40])

    def test_native_fetch_failures_stop_before_success(self):
        args = argparse.Namespace(git='git', shallow=True)
        url, pin = 'https://example.invalid/native.git', 'a' * 40
        for failing_command in ('init', 'fetch', 'checkout'):
            with self.subTest(command=failing_command):
                with tempfile.TemporaryDirectory() as directory:
                    target = Path(directory) / 'native'
                    commands = []

                    def run(command, **kwargs):
                        commands.append(command)
                        self.assertTrue(kwargs['check'])
                        if command[3] == failing_command:
                            raise subprocess.CalledProcessError(1, command)
                        return subprocess.CompletedProcess(command, 0,
                                                           stdout=('a' * 40).encode())

                    with mock.patch.object(fetch.subprocess, 'run', side_effect=run):
                        with self.assertRaises(subprocess.CalledProcessError):
                            fetch.fetch_git_dependency(args, url, pin, target)
                    self.assertEqual(commands[-1][3], failing_command)

    def test_full_clone_failure_propagates(self):
        args = argparse.Namespace(git='git', shallow=False)
        url, pin = 'https://example.invalid/native.git', 'a' * 40
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'native'

            def clone(command, **kwargs):
                self.assertTrue(kwargs['check'])
                raise subprocess.CalledProcessError(1, command)

            with mock.patch.object(fetch.subprocess, 'run', side_effect=clone) as run:
                with self.assertRaises(subprocess.CalledProcessError):
                    fetch.fetch_git_dependency(args, url, pin, target)
            run.assert_called_once()

    def test_existing_git_submodule_updates_to_pin_without_recloning(self):
        args = argparse.Namespace(git='git', shallow=True)
        url, pin = 'https://example.invalid/native.git', 'a' * 40
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / '.git').write_text('gitdir: ../modules/native')
            before = subprocess.CompletedProcess([], 0, stdout=('b' * 40).encode())
            after = subprocess.CompletedProcess([], 0, stdout=('a' * 40).encode())
            with mock.patch.object(fetch.subprocess, 'run',
                                   side_effect=[before, after, after, after, after]) as run:
                fetch.fetch_git_dependency(args, url, pin, target)
            self.assertFalse(any('clone' in call.args[0] for call in run.call_args_list))
            self.assertIn('checkout', run.call_args_list[2].args[0])

    @unittest.skipUnless(shutil.which('git'), 'Git is required for retry regression')
    def test_interrupted_shallow_fetch_can_retry_without_head(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source'
            target = root / 'dependency'
            source.mkdir()
            subprocess.run(['git', '-C', source, 'init'], check=True, capture_output=True)
            subprocess.run(['git', '-C', source, '-c', 'user.name=Native build test',
                            '-c', 'user.email=native-build-test@example.invalid',
                            'commit', '--allow-empty', '-m', 'Native dependency fixture'],
                           check=True, capture_output=True)
            pin = subprocess.check_output(['git', '-C', source, 'rev-parse', 'HEAD'],
                                          text=True).strip()
            url = str(source)
            args = argparse.Namespace(git='git', shallow=True)
            real_run = subprocess.run

            def interrupted_fetch(command, **kwargs):
                if command[3] == 'fetch':
                    raise subprocess.CalledProcessError(1, command)
                return real_run(command, **kwargs)

            with mock.patch.object(fetch.subprocess, 'run', side_effect=interrupted_fetch):
                with self.assertRaises(subprocess.CalledProcessError):
                    fetch.fetch_git_dependency(args, url, pin, target)
            self.assertTrue((target / '.git').exists())
            fetch.fetch_git_dependency(args, url, pin, target)
            actual = subprocess.check_output(['git', '-C', target, 'rev-parse', 'HEAD'],
                                             text=True).strip()
            self.assertEqual(actual, pin)

    def test_unrequested_dependency_manifests_are_not_executed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nested = root / 'third_party/native'
            nested.mkdir(parents=True)
            (root / 'DEPS').write_text(
                "raise RuntimeError('retired root manifest')")
            (nested / 'DEPS').write_text(
                "raise RuntimeError('unrequested transitive manifest')")
            (root / '.gitmodules').write_text(
                '[submodule "third_party/native"]\n'
                '\tpath = third_party/native\n'
                '\turl = https://example.invalid/native.git\n')
            subprocess.run(['git', '-C', root, 'init'], check=True, capture_output=True)
            pin = 'a' * 40
            subprocess.run(['git', '-C', root, 'update-index', '--add', '--cacheinfo',
                            '160000,' + pin + ',third_party/native'],
                           check=True, capture_output=True)
            subprocess.run(['git', '-C', root, '-c', 'user.name=Native build test',
                            '-c', 'user.email=native-build-test@example.invalid',
                            'commit', '-m', 'Native gitlink fixture'],
                           check=True, capture_output=True)
            args = fetch.parser.parse_args(['--directory', str(root)])
            with mock.patch.object(fetch, 'REQUIRED_SUBMODULES', ['third_party/native']):
                with mock.patch.object(fetch, 'fetch_git_dependency') as git_fetch:
                    fetch.main(args)
            git_fetch.assert_called_once()
            self.assertEqual(git_fetch.call_args.args,
                             (args, 'https://example.invalid/native.git', pin, nested))


class RemovedBrowserTextureApiTest(unittest.TestCase):
    """Browser-specific queue operations must not re-enter the native fork."""

    def test_browser_only_api_is_absent_from_schema_and_native_build(self):
        schema = json.loads((ROOT / 'src/dawn/dawn.json').read_text(encoding='utf-8'))
        self.assertNotIn('alpha mode', schema)
        self.assertNotIn('copy texture for browser options', schema)
        self.assertFalse(any('for browser' in method['name']
                             for method in schema['queue']['methods']))
        for relative in ('src/dawn/native/CopyTextureForBrowserHelper.cpp',
                         'src/dawn/native/CopyTextureForBrowserHelper.h',
                         'src/dawn/tests/end2end/CopyTextureForBrowserTests.cpp',
                         'src/dawn/tests/end2end/CopyExternalTextureForBrowserTests.cpp',
                         'src/dawn/tests/unittests/validation/CopyTextureForBrowserTests.cpp'):
            with self.subTest(path=relative):
                self.assertFalse((ROOT / relative).exists())
        for relative in ('src/dawn/native/Queue.cpp', 'src/dawn/native/Queue.h',
                         'src/dawn/native/InternalPipelineStore.h',
                         'src/dawn/native/CMakeLists.txt', 'src/dawn/tests/CMakeLists.txt'):
            with self.subTest(path=relative):
                source = (ROOT / relative).read_text(encoding='utf-8')
                self.assertNotIn('CopyTextureForBrowser', source)
                self.assertNotIn('CopyExternalTextureForBrowser', source)
                self.assertNotIn('copyForBrowser', source)


    def test_native_texture_api_survives_browser_extension_removal(self):
        schema = json.loads((ROOT / 'src/dawn/dawn.json').read_text(encoding='utf-8'))
        queue_methods = {entry['name'] for entry in schema['queue']['methods']}
        encoder_methods = {entry['name'] for entry in schema['command encoder']['methods']}
        self.assertIn('write texture', queue_methods)
        self.assertIn('copy texture to texture', encoder_methods)
        self.assertIn('external texture', schema)

        # Removing the browser-only queue shader must not delete native texture
        # upload, external-texture support, or the standard copy implementation.
        sources = (ROOT / 'src/dawn/native/CMakeLists.txt').read_text(encoding='utf-8')
        for filename in ('"Texture.cpp"', '"ExternalTexture.cpp"'):
            self.assertIn(filename, sources)
        queue_source = (ROOT / 'src/dawn/native/Queue.cpp').read_text(encoding='utf-8')
        self.assertIn('QueueBase::APIWriteTexture(', queue_source)


class RemovedWireSchemaTest(unittest.TestCase):
    """Prevent retired wire/client and Android WebView source metadata from returning."""

    def test_wire_only_schema_entries_removed_without_native_api_loss(self):
        schema = json.loads((ROOT / 'src/dawn/dawn.json').read_text(encoding='utf-8'))
        for obsolete in ('ObjectType', 'ObjectId', 'ObjectHandle'):
            with self.subTest(obsolete=obsolete):
                self.assertNotIn(obsolete, schema)
        self.assertNotIn('wire transparent', schema['size_t'])
        fake_oom = schema['dawn fake buffer OOM for testing']
        self.assertEqual([m['name'] for m in fake_oom['members']],
                         ['fake OOM at native map', 'fake OOM at device'])
        self.assertIn('write texture', [m['name'] for m in schema['queue']['methods']])
        self.assertIn('external texture', schema)

    def test_retired_wire_parser_and_webview_toggle_are_absent(self):
        parser = (ROOT / 'generator/dawn_json_parsing.py').read_text(encoding='utf-8')
        for obsolete in ('is_wire_transparent', 'set_handle_type', 'set_id_type',
                         'wire transparent'):
            with self.subTest(obsolete=obsolete):
                self.assertNotIn(obsolete, parser)
        for relative in ('src/dawn/native/Toggles.h', 'src/dawn/native/Toggles.cpp',
                         'src/dawn/native/Instance.cpp',
                         'src/dawn/tests/unittests/validation/StableInstanceValidationTests.cpp'):
            with self.subTest(relative=relative):
                source = (ROOT / relative).read_text(encoding='utf-8')
                for token in ('WebViewInstance', 'webview_instance'):
                    self.assertFalse(token in source, f'{relative} still references {token}')


class RemovedBrowserTestResidueTest(unittest.TestCase):
    """The native test harness and real Vulkan dispatch must remain browser-free."""

    def test_native_helper_preserves_direct_dispatch_without_wire(self):
        owners = ('src/dawn/utils/NativeTestHelper.cpp',
                  'src/dawn/utils/NativeTestHelper.h',
                  'src/dawn/utils/CMakeLists.txt', 'src/dawn/tests/DawnTest.cpp',
                  'src/dawn/tests/DawnTest.h', 'src/dawn/tests/end2end/EventTests.cpp',
                  'src/dawn/tests/unittests/validation/ValidationTest.cpp',
                  'src/dawn/tests/unittests/validation/ValidationTest.h',
                  'src/dawn/tests/end2end/BufferTests.cpp', 'src/dawn/common/Constants.h')
        for relative in ('src/dawn/utils/WireHelper.cpp', 'src/dawn/utils/WireHelper.h'):
            self.assertFalse((ROOT / relative).exists(), relative)
        for relative in owners:
            source = (ROOT / relative).read_text(encoding='utf-8')
            for token in ('wirehelper', 'flushwire', 'kwirebufferalignment'):
                self.assertNotIn(token, source.lower(), relative)
        helper = (ROOT / owners[0]).read_text(encoding='utf-8')
        for token in ('dawnProcSetProcs(&procs)', 'dawnProcSetProcs(nullptr)',
                      'RegisterInstance', 'InstanceProcessEvents', 'ProcessEvents()',
                      'return device.Get()'):
            self.assertIn(token, helper)
        cmake = (ROOT / owners[2]).read_text(encoding='utf-8')
        for name in ('"NativeTestHelper.h"', '"NativeTestHelper.cpp"'):
            self.assertIn(name, cmake)
        events = (ROOT / owners[5]).read_text(encoding='utf-8')
        self.assertIn('#include "src/dawn/utils/NativeTestHelper.h"', events)
        self.assertIn('GetNativeTestHelper()', events)
        buffer_tests = (ROOT / owners[8]).read_text(encoding='utf-8')
        self.assertIn('EXPECT_EQ(GetInstance().WaitAny(future, 0), wgpu::WaitStatus::Success);',
                      buffer_tests)
        self.assertIn('EXPECT_TRUE(done);', buffer_tests)

        schema = json.loads((ROOT / 'src/dawn/dawn.json').read_text(encoding='utf-8'))
        methods = {entry['name'] for entry in schema['device']['methods']}
        self.assertTrue({'push error scope', 'pop error scope', 'create error buffer',
                         'create error compute pipeline', 'create error external texture',
                         'create error render pipeline', 'create error shader module',
                         'create error texture'} <= methods)
        for name in ('device lost callback info', 'uncaptured error callback info'):
            self.assertIn(name, schema)

    def test_real_vulkan_draw_dispatch_and_toggle_enum_table(self):
        header = (ROOT / 'src/dawn/native/Toggles.h').read_text(encoding='utf-8')
        table = (ROOT / 'src/dawn/native/Toggles.cpp').read_text(encoding='utf-8')
        device = (ROOT / 'src/dawn/native/vulkan/DeviceVk.cpp').read_text(encoding='utf-8')
        for source in (header, table, device):
            for token in ('VulkanSkipDraw', 'vulkan_skip_draw', 'NoopDrawFunction'):
                self.assertNotIn(token, source)
        enum_body = header.split('enum class Toggle {', 1)[1].split('EnumCount,', 1)[0]
        enum_names = re.findall(r'^\s*([A-Za-z_][A-Za-z0-9_]*),\s*$', enum_body, re.MULTILINE)
        table_names = re.findall(r'^\s*\{Toggle::([A-Za-z_][A-Za-z0-9_]*),',
                                 table, re.MULTILINE)
        self.assertGreater(len(enum_names), 100)
        self.assertEqual(enum_names, table_names)
        self.assertIn('functions->LoadDeviceProcs(', device)
        self.assertNotRegex(device, r'functions->CmdDraw(?:Indexed)?(?:Indirect)?\s*=')
        self.assertIn('"clear_color_with_draw"', table)
        self.assertIn('"d3d11_disable_map_on_default_buffers"', table)


class NativeBoundaryDocumentationTest(unittest.TestCase):
    """Contributor instructions must describe retained native source and tooling."""

    def test_retired_browser_documentation_is_not_active_guidance(self):
        retired = {
            'docs/dawn/codegen.md': ('"wire transparent" annotation may still occur',),
            'docs/dawn/buffer_mapping.md': ('dawn wire memory transfer',),
            'docs/dawn/external_resources.md': ('dawn wire memory transfer',),
            'docs/tint/fuzzing-experiments.md': ('Not available in this fork', 'args.gn',
                                                'gclient sync', '.gclient'),
            'docs/tint/fuzzers.md': ('autoninja', 'tint.gni', 'does not fetch them'),
            'docs/tint/style_guide.md': ('git cl upload', 'interacts with GN',
                                       'uses the Chromium build system'),
            'docs/tint/benchmark.md': ('## Chromium performance waterfall', 'chrome.perf console'),
            'docs/dangling-pointer-detector.md': ('Find a failing bot on the CQ',
                                                'also enforced as part of Chrome'),
            'src/dawn/partition_alloc/README.md': ('dawn_partition_alloc_dir',),
            'tools/src/cmd/fuzz/experiment.go': ('the GN args are correct',),
        }
        for relative, tokens in retired.items():
            text = (ROOT / relative).read_text(encoding='utf-8')
            for token in tokens:
                with self.subTest(path=relative, token=token):
                    self.assertNotIn(token, text)

    def test_native_source_guidance_does_not_reference_removed_browser_paths(self):
        retired = {
            'src/dawn/native/Device.cpp': ('For Dawn Wire',),
            'src/dawn/native/Device.h': ('For Dawn Wire',),
            'src/dawn/native/SubresourceStorage.h': ('tools/code_coverage/coverage.py',
                                                     'GN args for the out/coverage'),
            'src/dawn/native/webgpu/DeviceWGPU.cpp': ("dawn_wire doesn't support",),
            'src/dawn/tests/end2end/NonzeroBufferCreationTests.cpp': ('When we use Dawn wire',),
            'src/dawn/tests/end2end/FramebufferFetchTests.cpp': ("DawnWire doesn't support",),
            'src/dawn/tests/white_box/VulkanImageWrappingTests.cpp': ("DawnWire doesn't support",),
        }
        for relative, tokens in retired.items():
            text = (ROOT / relative).read_text(encoding='utf-8')
            for token in tokens:
                with self.subTest(path=relative, token=token):
                    self.assertTrue(token not in text, f'{relative}: retired guidance {token}')
        coverage = (ROOT / 'src/dawn/native/SubresourceStorage.h').read_text(encoding='utf-8')
        self.assertIn('100% code coverage', coverage)
        self.assertIn('--gtest_filter=SubresourceStorageTest.*', coverage)
        forwarding = (ROOT / 'src/dawn/native/webgpu/DeviceWGPU.cpp').read_text(encoding='utf-8')
        self.assertIn('wgpu->adapterCreateDevice(innerAdapter, &apiDesc)', forwarding)

    def test_retired_wire_merge_residue_is_absent(self):
        for relative in ('src/dawn/utils/TerribleCommandBuffer.cpp',
                         'src/dawn/utils/TerribleCommandBuffer.h'):
            self.assertFalse((ROOT / relative).exists(), relative)
        for relative in (
                'src/dawn/utils/NativeTestHelper.cpp',
                'src/dawn/tests/end2end/SubgroupMatrixTests.cpp',
                'src/dawn/tests/unittests/validation/RenderPassDescriptorValidationTests.cpp'):
            source = (ROOT / relative).read_text(encoding='utf-8')
            self.assertNotIn('TerribleCommandBuffer', source, relative)
            self.assertNotRegex(source, r'\bUsesWire\s*\(')

    def test_native_guidance_preserves_tool_and_safety_contracts(self):
        positive = {
            'docs/dawn/buffer_mapping.md': ('BufferBase::APIMapAsync',
                                           'APIGetConstMappedRange', 'APIUnmap',
                                           '../../src/dawn/tests/end2end/BufferTests.cpp'),
            'docs/tint/fuzzing-experiments.md': ('BUILD_SHARED_LIBS=OFF',
                                               'TINT_BUILD_FUZZERS=ON',
                                               'TINT_BUILD_WGSL_READER=ON', 'DAWN_EMIT_COVERAGE=ON',
                                               'DAWN_BUILD_PROTOBUF=ON', 'TINT_BUILD_IR_BINARY=ON',
                                               'TINT_BUILD_MESA=ON',
                                               'TINT_BUILD_FUZZER_VULKAN_SUPPORT=ON', 'LLVM_BIN_DIR'),
            'docs/tint/fuzzers.md': ('tint_cmd_fuzz_wgsl_fuzz_cmd_sanitize_fuzzer',
                                   'tint_cmd_fuzz_ir_as_cmd', '--fetch-mesa'),
            'docs/tint/benchmark.md': ('TINT_BUILD_BENCHMARKS=ON',
                                      'tint_cmd_bench_bench_cmd', '--benchmark_list_tests'),
            'docs/dangling-pointer-detector.md': ('not the real BackupRefPtr',
                                                 'DAWN_ENABLE_PARTITION_ALLOC',
                                                 'DAWN_ENABLE_ASAN=ON'),
            'src/dawn/partition_alloc/README.md': ('does not', 'runtime dangling-pointer'),
        }
        for relative, tokens in positive.items():
            text = (ROOT / relative).read_text(encoding='utf-8')
            for token in tokens:
                with self.subTest(path=relative, token=token):
                    self.assertIn(token, text)
        for relative in ('src/dawn/native/Buffer.cpp',
                         'src/dawn/tests/unittests/validation/BufferValidationTests.cpp',
                         'src/tint/cmd/bench/BUILD.cmake', 'src/tint/CMakeLists.txt',
                         'src/dawn/partition_alloc/partition_alloc/pointers/raw_ptr.h',
                         'tools/src/cmd/fuzz/build.go'):
            self.assertTrue((ROOT / relative).is_file(), relative)


class NativeGlfwBoundaryTest(unittest.TestCase):
    """Headless tests cannot link the deliberately disabled native GLFW target."""

    def blocks(self):
        top = (ROOT / 'CMakeLists.txt').read_text(encoding='utf-8')
        tests = (ROOT / 'src/dawn/tests/CMakeLists.txt').read_text(encoding='utf-8')
        option = top.split('option(DAWN_USE_GLFW ', 1)[1].split('option(DAWN_USE_WINDOWS_UI ', 1)[0]
        options = 'option(DAWN_USE_GLFW ' + option
        macro = re.search(r'if \(DAWN_SUPPORTS_GLFW_FOR_WINDOWING\)\n'
                          r'    target_compile_definitions\(dawn_internal_config INTERFACE '
                          r'"DAWN_SUPPORTS_GLFW_FOR_WINDOWING"\)\nendif\(\)', top)
        link = re.search(r'if \(DAWN_SUPPORTS_GLFW_FOR_WINDOWING\)\n'
                         r'    target_link_libraries\(dawn_test_infra PRIVATE\n'
                         r'        glfw\n        dawn::dawn_glfw\n    \)\nendif\(\)', tests)
        self.assertIsNotNone(macro)
        self.assertIsNotNone(link)
        return options, macro.group(), link.group()

    def test_glfw_option_gates_macro_and_test_link(self):
        option, _, _ = self.blocks()
        self.assertIn('if (NOT DAWN_USE_GLFW)', option)
        self.assertIn('set(DAWN_SUPPORTS_GLFW_FOR_WINDOWING OFF)', option)

    @unittest.skipUnless(CMAKE, 'CMake is required for native GLFW configuration fixture')
    def test_native_glfw_configurations(self):
        option, macro, link = self.blocks()
        script = (
            'cmake_minimum_required(VERSION 3.22)\n'
            'set(DAWN_SUPPORTS_GLFW_FOR_WINDOWING ${PLATFORM_SUPPORT})\n'
            + option +
            'function(target_compile_definitions target visibility definition)\n'
            '    if (definition STREQUAL "DAWN_SUPPORTS_GLFW_FOR_WINDOWING")\n'
            '        set_property(GLOBAL PROPERTY macro_seen ON)\n'
            '    endif()\nendfunction()\n'
            'function(target_link_libraries target visibility)\n'
            '    if ("dawn::dawn_glfw" IN_LIST ARGN)\n'
            '        set_property(GLOBAL PROPERTY link_seen ON)\n'
            '    endif()\nendfunction()\n'
            + macro + '\n' + link + '\n'
            'get_property(macro_seen GLOBAL PROPERTY macro_seen)\n'
            'get_property(link_seen GLOBAL PROPERTY link_seen)\n'
            'if (EXPECT_SUPPORT)\n'
            '    if (NOT macro_seen OR NOT link_seen)\n'
            '        message(FATAL_ERROR "Desktop GLFW macro or link dropped")\n'
            '    endif()\n'
            'else()\n'
            '    if (macro_seen OR link_seen)\n'
            '        message(FATAL_ERROR "Headless GLFW macro or link leaked")\n'
            '    endif()\n'
            'endif()\n')
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory) / 'glfw.cmake'
            fixture.write_text(script, encoding='utf-8')
            for platform, setting, expected in (('ON', 'OFF', 'OFF'),
                                                ('ON', 'ON', 'ON'),
                                                ('ON', None, 'ON'),
                                                ('OFF', 'OFF', 'OFF')):
                with self.subTest(platform=platform, glfw=setting):
                    args = [CMAKE, '-DPLATFORM_SUPPORT=' + platform,
                            '-DEXPECT_SUPPORT=' + expected]
                    if setting is not None:
                        args.append('-DDAWN_USE_GLFW=' + setting)
                    result = subprocess.run(args + ['-P', str(fixture)],
                                            capture_output=True, text=True, check=False)
                    self.assertEqual(result.returncode, 0, result.stderr)


class NativeAdapterLimitModeTest(unittest.TestCase):
    """Strict native adapter-limit mode with a compatible legacy test switch."""

    def test_strict_mode_and_legacy_alias_share_one_state(self):
        env = (ROOT / 'src/dawn/tests/DawnTest.cpp').read_text(encoding='utf-8')
        header = (ROOT / 'src/dawn/tests/DawnTest.h').read_text(encoding='utf-8')
        limits = (ROOT / 'src/dawn/tests/end2end/ArchTierLimitsExhaustive.cpp').read_text(
            encoding='utf-8')
        self.assertIn('strcmp("--require-known-adapter-limits", argv[i]) == 0', env)
        self.assertIn('strcmp("--test-launcher-bot-mode", argv[i]) == 0', env)
        self.assertIn('mRequireKnownAdapterLimits = true;', env)
        self.assertIn('bool mRequireKnownAdapterLimits = false;', header)
        self.assertIn('return RequireKnownAdapterLimits();', env)
        self.assertEqual(2, header.count('bool RequireKnownAdapterLimits() const;'))
        self.assertEqual(2, header.count('bool IsTestLauncherBotMode() const;'))
        self.assertEqual(3, limits.count('if (RequireKnownAdapterLimits())'))
        self.assertNotIn('if (IsTestLauncherBotMode())', limits)
        self.assertIn('GTEST_SKIP();', limits)
        self.assertNotIn("Chromium's test launcher forks", env)


@unittest.skipUnless(CMAKE, 'CMake is required for configuration tests')
class NativeConfigurationTest(unittest.TestCase):

    def configure(self, *settings):
        return subprocess.run([
            CMAKE, *settings, '-P',
            str(ROOT / 'src/cmake/DawnNativeOnly.cmake')
        ], capture_output=True, text=True, check=False)

    def test_browser_configurations_fail_explicitly(self):
        for setting in ('-DEMSCRIPTEN=ON',
                        '-DCMAKE_SYSTEM_NAME=Emscripten',
                        '-DDAWN_BUILD_NODE_BINDINGS=ON',
                        '-DTINT_CHECK_CHROMIUM_STYLE=ON'):
            with self.subTest(setting=setting):
                result = self.configure(setting)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('removed from this fork', result.stderr)

    def test_native_backends_and_legacy_disabled_options_remain_valid(self):
        for system in ('Linux', 'Windows', 'Darwin', 'Android', 'iOS'):
            with self.subTest(system=system):
                result = self.configure('-DCMAKE_SYSTEM_NAME=' + system,
                                        '-DEMSCRIPTEN=OFF',
                                        '-DDAWN_BUILD_NODE_BINDINGS=OFF',
                                        '-DTINT_CHECK_CHROMIUM_STYLE=OFF',
                                        '-DDAWN_ENABLE_WEBGPU_ON_WEBGPU=ON')
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(shutil.which('bash'), 'Bash is required for setup-build')
class NativeSetupBuildTest(unittest.TestCase):

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / 'tools').mkdir()
        (self.root / 'bin').mkdir()
        shutil.copy2(ROOT / 'tools/setup-build', self.root / 'tools/setup-build')
        self.arguments = self.root / 'cmake-arguments.json'
        cmake = self.root / 'bin/cmake'
        cmake.write_text(
            '#!' + os.sys.executable + '\n'
            'import json, os, sys\n'
            'from pathlib import Path\n'
            'Path(os.environ["DAWN_TEST_CMAKE_ARGUMENTS"]).write_text('
            'json.dumps(sys.argv[1:]))\n')
        cmake.chmod(0o755)
        self.env = dict(os.environ,
                        PATH=str(self.root / 'bin') + os.pathsep + os.environ['PATH'],
                        DAWN_TEST_CMAKE_ARGUMENTS=str(self.arguments))

    def test_setup_build_produces_only_native_configuration(self):
        result = subprocess.run([
            'bash', str(self.root / 'tools/setup-build'),
            'cmake', 'debug', 'local'
        ], env=self.env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        arguments = json.loads(self.arguments.read_text())
        self.assertIn('-DCMAKE_BUILD_TYPE=Debug', arguments)
        self.assertFalse(any('NODE_BINDINGS' in arg for arg in arguments))

    def test_removed_remote_toolchain_fails_before_configuring(self):
        result = subprocess.run([
            'bash', str(self.root / 'tools/setup-build'),
            'cmake', 'debug', 'remoteexec'
        ], env=self.env, capture_output=True, text=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('removed Chromium build tooling', result.stdout)
        self.assertFalse(self.arguments.exists())


@unittest.skipUnless(shutil.which('bash') and shutil.which('find') and shutil.which('dirname'),
                     'Bash and file discovery tools are required for native tooling')
class NativeToolsTest(unittest.TestCase):

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / 'tools/src/cmd/gen').mkdir(parents=True)
        (self.root / 'tools/src/cmd/run-parallel').mkdir()
        (self.root / 'bin').mkdir()
        for tool in ('format', 'run', 'run.py'):
            shutil.copy2(ROOT / 'tools' / tool, self.root / 'tools' / tool)
        for command in ('bash', 'find', 'dirname'):
            (self.root / 'bin' / command).symlink_to(shutil.which(command))
        (self.root / 'bin/python3').symlink_to(os.sys.executable)
        self.arguments = self.root / 'arguments.json'
        self.env = dict(os.environ, PATH=str(self.root / 'bin'),
                        DAWN_TEST_TOOL_ARGUMENTS=str(self.arguments))

    def install_tool(self, name):
        tool = self.root / 'bin' / name
        tool.write_text(
            '#!' + os.sys.executable + '\n'
            'import json, os, sys\n'
            'from pathlib import Path\n'
            'Path(os.environ["DAWN_TEST_TOOL_ARGUMENTS"]).write_text(json.dumps({'
            '"args": sys.argv[1:], "cwd": os.getcwd(), '
            '"cgo": os.environ.get("CGO_ENABLED"), '
            '"modules": os.environ.get("GO111MODULE")}))\n'
            'sys.exit(int(os.environ.get("DAWN_TEST_TOOL_EXIT", "0")))\n')
        tool.chmod(0o755)

    def test_format_uses_native_tools_without_gn_or_depot_tools(self):
        sources = ['src/sample.h', 'src/sample.cc', 'src/sample.cpp',
                   'src/sample.m', 'src/sample.mm', 'include/public.h']
        for source in sources:
            path = self.root / source
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('// native formatter input\n')
        self.install_tool('clang-format')
        for parallel in (False, True):
            with self.subTest(parallel=parallel):
                if parallel:
                    self.install_tool('go')
                # Neither branch has GN or a depot_tools formatter wrapper.
                result = subprocess.run([
                    shutil.which('bash'), str(self.root / 'tools/format')
                ], cwd=self.root, env=self.env, capture_output=True,
                   text=True, check=False)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                actual = json.loads(self.arguments.read_text())
                if parallel:
                    prefix = ['run', './tools/src/cmd/run-parallel',
                              'clang-format', '-i', '$', '--']
                    self.assertEqual(actual['args'][:len(prefix)], prefix)
                    self.assertCountEqual(actual['args'][len(prefix):], sources)
                    self.assertEqual(actual['cgo'], '0')
                    self.assertEqual(actual['modules'], 'on')
                else:
                    self.assertEqual(actual['args'][0], '-i')
                    self.assertCountEqual(actual['args'][1:], sources)
                self.assertEqual(actual['cwd'], str(self.root))

    def test_launcher_preserves_native_go_arguments_environment_and_failure(self):
        self.install_tool('go')
        self.env['DAWN_TEST_TOOL_EXIT'] = '7'
        for relative_path in (False, True):
            with self.subTest(relative_path=relative_path):
                self.arguments.unlink(missing_ok=True)
                self.env['PATH'] = (os.path.relpath(self.root / 'bin', self.root.parent)
                                    if relative_path else str(self.root / 'bin'))
                result = subprocess.run([
                    os.sys.executable, str(self.root / 'tools/run.py'),
                    'gen', 'build', '-check-stale'
                ], cwd=self.root.parent, env=self.env, capture_output=True,
                   text=True, check=False)
                self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
                actual = json.loads(self.arguments.read_text())
                self.assertEqual(actual, {
                    'args': ['run', './tools/src/cmd/gen', 'build', '-check-stale'],
                    'cwd': str(self.root), 'cgo': '0', 'modules': 'on'
                })

    def test_launcher_reports_missing_go_before_starting_a_tool(self):
        result = subprocess.run([
            os.sys.executable, str(self.root / 'tools/run.py'), 'gen', 'build'
        ], env=self.env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn('Go is not installed or not in PATH', result.stderr)
        self.assertFalse(self.arguments.exists())


@unittest.skipUnless(importlib.util.find_spec('jinja2'),
                     'Jinja2 is required for native generator tests')
class NativeGeneratorTest(unittest.TestCase):

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.templates = self.root / 'templates'
        self.templates.mkdir()
        self.output = self.root / 'generated'
        shutil.copy2(ROOT / 'generator/generator_lib.py', self.root / 'generator_lib.py')
        (self.templates / 'header.tmpl').write_text('#define NATIVE_VALUE {{ value }}\n')
        (self.templates / 'source.tmpl').write_text('int native_value() { return {{ value }}; }\n')
        (self.templates / 'metadata.tmpl').write_text('{"value": {{ value }}}\n')
        self.expected = {
            'include/native.h': b'#define NATIVE_VALUE 7\n',
            'src/native.cpp': b'int native_value() { return 7; }\n',
            'metadata/native.json': b'{"value": 7}\n',
        }
        self.driver = self.root / 'generate.py'
        self.driver.write_text(
            'from generator_lib import Generator, GeneratorOutput, FileRender, run_generator\n'
            'class NativeGenerator(Generator):\n'
            '    def add_commandline_arguments(self, parser):\n'
            '        parser.add_argument("--javascript")\n'
            '    def get_outputs(self, args):\n'
            '        renders = [\n'
            '            FileRender("header.tmpl", "include/native.h", [{"value": 7}]),\n'
            '            FileRender("source.tmpl", "src/native.cpp", [{"value": 7}]),\n'
            '            FileRender("metadata.tmpl", "metadata/native.json", [{"value": 7}])\n'
            '        ]\n'
            '        if args.javascript:\n'
            '            renders.append(FileRender("source.tmpl", args.javascript, [{"value": 7}]))\n'
            '        return GeneratorOutput(renders, [])\n'
            'raise SystemExit(run_generator(NativeGenerator()))\n')

    def generate(self, *args):
        return subprocess.run([
            os.sys.executable, str(self.driver),
            '--template-dir', str(self.templates),
            '--root-dir', str(self.root), '--output-dir', str(self.output),
            *args
        ], cwd=self.root.parent, capture_output=True, text=True, check=False)

    def assert_generated_files(self):
        actual = {p.relative_to(self.output).as_posix(): p.read_bytes()
                  for p in self.output.rglob('*') if p.is_file()}
        self.assertEqual(actual, self.expected)

    def test_native_generator_lists_and_writes_outputs_at_a_fixed_point(self):
        listed = self.generate('--print-cmake-outputs')
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertEqual(set(listed.stdout.split(';')),
                         {(self.output / path).as_posix() for path in self.expected})
        self.assertFalse(self.output.exists())
        for repeat in range(2):
            with self.subTest(repeat=repeat):
                generated = self.generate()
                self.assertEqual(generated.returncode, 0, generated.stderr)
                self.assert_generated_files()

    def test_native_generator_preserves_input_and_output_validation(self):
        listed = self.generate('--print-cmake-dependencies')
        self.assertEqual(listed.returncode, 0, listed.stderr)
        expected_dependencies = {self.driver, self.root / 'generator_lib.py',
                                 *self.templates.iterdir()}
        self.assertEqual(set(listed.stdout.split(';')),
                         {p.as_posix() for p in expected_dependencies})
        inputs = self.root / 'inputs.txt'
        inputs.write_text('\n'.join([
            self.driver.as_posix(), (self.root / 'generator_lib.py').as_posix(),
            (self.templates / '*').as_posix()
        ]) + '\n')
        outputs = self.root / 'outputs.txt'
        outputs.write_text('\n'.join(self.expected) + '\n')
        arguments = ['--expected-inputs-file', str(inputs),
                     '--expected-outputs-file', str(outputs)]
        generated = self.generate(*arguments)
        self.assertEqual(generated.returncode, 0, generated.stdout + generated.stderr)
        self.assert_generated_files()
        shutil.rmtree(self.output)
        outputs.write_text('unexpected.h\n')
        rejected = self.generate(*arguments)
        self.assertEqual(rejected.returncode, 1)
        self.assertIn('Wrong expected outputs', rejected.stdout)
        self.assertFalse(self.output.exists())
        outputs.write_text('\n'.join(self.expected) + '\n')
        inputs.write_text((self.root / 'missing.py').as_posix() + '\n')
        rejected = self.generate(*arguments)
        self.assertEqual(rejected.returncode, 1)
        self.assertIn('Wrong expected inputs', rejected.stdout)
        self.assertFalse(self.output.exists())

    def test_retired_generator_archive_flags_fail_before_writing(self):
        archive = self.root / 'obsolete-output'
        for flag in ('--output-json-tarball', '--depfile'):
            with self.subTest(flag=flag):
                rejected = self.generate(flag, str(archive))
                self.assertEqual(rejected.returncode, 2)
                self.assertIn('unrecognized arguments: ' + flag, rejected.stderr)
                self.assertFalse(archive.exists())
                self.assertFalse(self.output.exists())

    def configure_generator(self, *args):
        (self.root / 'CMakeLists.txt').write_text(
            'cmake_minimum_required(VERSION 3.16)\n'
            'project(NativeGeneratorContract NONE)\n'
            f'set(Python3_EXECUTABLE "{Path(os.sys.executable).as_posix()}")\n'
            f'set(Dawn_SOURCE_DIR "{self.root.as_posix()}")\n'
            f'set(DAWN_TEMPLATE_DIR "{self.templates.as_posix()}")\n'
            f'set(DAWN_BUILD_GEN_DIR "{self.output.as_posix()}")\n'
            f'include("{(ROOT / "generator/CMakeLists.txt").as_posix()}")\n'
            'if(DAWN_TEST_OUTPUT_JS)\n'
            '  list(APPEND generator_arguments OUTPUT_JS browser_outputs)\n'
            'endif()\n'
            'if(DAWN_TEST_JS_OUTPUT)\n'
            '  list(APPEND generator_arguments EXTRA_PARAMETERS --javascript "${DAWN_TEST_JS_OUTPUT}")\n'
            'endif()\n'
            f'DawnGenerator(SCRIPT "{self.driver.as_posix()}" PRINT_NAME NativeContract\n'
            '  OUTPUT_HEADERS headers OUTPUT_SOURCES sources OUTPUT_JSONS jsons\n'
            '  ${generator_arguments})\n'
            'add_custom_target(native_codegen ALL DEPENDS ${headers} ${sources} ${jsons})\n'
            'file(WRITE "${CMAKE_BINARY_DIR}/outputs.txt" "${headers}\n${sources}\n${jsons}\n")\n')
        return subprocess.run([
            CMAKE, '-S', str(self.root), '-B', str(self.root / 'build'), *args
        ], cwd=self.root.parent, capture_output=True, text=True, check=False)

    @unittest.skipUnless(CMAKE, 'CMake is required for generator build tests')
    def test_cmake_generator_retains_native_outputs(self):
        configured = self.configure_generator()
        self.assertEqual(configured.returncode, 0, configured.stdout + configured.stderr)
        self.assertEqual((self.root / 'build/outputs.txt').read_text().splitlines(),
                         [(self.output / path).as_posix() for path in self.expected])
        built = subprocess.run([
            CMAKE, '--build', str(self.root / 'build'), '--target', 'native_codegen'
        ], capture_output=True, text=True, check=False)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        self.assert_generated_files()

    @unittest.skipUnless(CMAKE, 'CMake is required for generator build tests')
    def test_cmake_generator_rejects_retired_javascript_output(self):
        configured = self.configure_generator('-DDAWN_TEST_OUTPUT_JS=ON')
        self.assertNotEqual(configured.returncode, 0)
        self.assertIn('Unparsed arguments for DawnGenerator', configured.stderr)
        self.assertIn('OUTPUT_JS', configured.stderr)
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(CMAKE, 'CMake is required for generator build tests')
    def test_cmake_generator_rejects_javascript_as_a_native_source(self):
        for filename in ('native.js', 'native.mjs', 'native.cjs', 'native.h.js',
                         'native.JS', 'native.Mjs', 'native.h.JS', 'native.jsx'):
            with self.subTest(filename=filename):
                configured = self.configure_generator('-DDAWN_TEST_JS_OUTPUT=' + filename)
                self.assertNotEqual(configured.returncode, 0)
                self.assertIn('Browser JavaScript outputs were removed from this fork',
                              configured.stderr)
                self.assertFalse(self.output.exists())

    @unittest.skipUnless(CMAKE, 'CMake is required for generator build tests')
    def test_cmake_generator_rejects_browser_artifacts_as_native_outputs(self):
        for filename in ('native.ts', 'native.mts', 'native.cts', 'native.tsx', 'native.wasm',
                         'native.wat', 'native.html', 'native.HTM', 'native.css'):
            with self.subTest(filename=filename):
                configured = self.configure_generator('-DDAWN_TEST_JS_OUTPUT=' + filename)
                self.assertNotEqual(configured.returncode, 0)
                self.assertIn('Browser-only outputs were removed from this fork',
                              configured.stderr)
                self.assertFalse(self.output.exists())

    @unittest.skipUnless(CMAKE, 'CMake is required for generator build tests')
    def test_cmake_generator_uses_final_extension_for_native_outputs(self):
        for filename, output_group in (('native.h.cpp', 1), ('native.json.hpp', 0),
                                       ('native.h.metadata.json', 2)):
            with self.subTest(filename=filename):
                configured = self.configure_generator('-DDAWN_TEST_JS_OUTPUT=' + filename)
                self.assertEqual(configured.returncode, 0,
                                 configured.stdout + configured.stderr)
                output_groups = (self.root / 'build/outputs.txt').read_text().splitlines()
                self.assertEqual(len(output_groups), 3)
                output = (self.output / filename).as_posix()
                self.assertIn(output, output_groups[output_group].split(';'))
                for group_index, group in enumerate(output_groups):
                    if group_index != output_group:
                        self.assertNotIn(output, group.split(';'))


if __name__ == '__main__':
    unittest.main()
