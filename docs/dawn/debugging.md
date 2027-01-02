# Debugging Dawn

## Toggles There are various debug-related Toggles that can help diagnose issues. Useful debug
   toggles:

 - `dump_shaders`: Log input WGSL shaders and translated backend shaders (MSL/ HLSL/DXBC/DXIL /
   SPIR-V).
 - `disable_symbol_renaming`: As much as possible, disable renaming of symbols (variables, function
   names, etc.). This can make dumped shaders more readable.
 - `emit_hlsl_debug_symbols`: Sets the D3DCOMPILE_SKIP_OPTIMIZATION and D3DCOMPILE_DEBUG compilation
   flags when compiling HLSL code.
 - `use_user_defined_labels_in_backend`: Forward object labels to the backend so that they can be
   seen in native debugging tools like RenderDoc, PIX, or Mac Instruments.

Toggles may be enabled/disabled in different ways.

- **In code:**

  Use extension struct `DawnTogglesDescriptor` chained on `DeviceDescriptor`.

  For example:
  ```c++
  const char* const enabledToggles[] = {"dump_shaders", "disable_symbol_renaming"};

  wgpu::DawnTogglesDescriptor deviceTogglesDesc;
  deviceTogglesDesc.enabledToggles = enabledToggles;
  deviceTogglesDesc.enabledToggleCount = 2;

  wgpu::DeviceDescriptor deviceDescriptor;
  deviceDescriptor.nextInChain = &deviceTogglesDesc;
  ```

- **Command-line for dawn_end2end_tests/dawn_unittests**

  Run Dawn test binaries with command line flags`--enable-toggles` and/or `--disable-toggles` to
  force enable/disable toggles. Toggles should be comma-delimited.

  For example:
  `dawn_end2end_tests --enable-toggles=dump_shaders,disable_symbol_renaming`

## Environment Variables

 - `DAWN_DEBUG_BREAK_ON_ERROR`

    Errors in WebGPU are reported asynchronously which may make debugging difficult because at the
    time an error is reported, you can't easily create a breakpoint to inspect the callstack in
    your application.

    Setting `DAWN_DEBUG_BREAK_ON_ERROR` to a non-empty, non-zero value will immediately causes the
    program to terminate as fast as possible, at an address that's inside the function that used
    the macro, and with a signal that's different from a segfault.
    See ([`DAWN_DETAIL_TRAP`](../../src/utils/force_crash.h))

## Tracing Native GPU API usage

Setting the environment variable `DAWN_TRACE_FILE_BASE` to some filename tells dawn to save a GPU
trace. Setting `DAWN_TRACE_DEVICE_FILTER` to some string lets you filter which devices are traced
based on the device's label. If `DAWN_TRACE_DEVICE_FILTER` is set then, if the label contains that
substring the device will be traced. Otherwise all devices are traced.

Tracing happens from device creation until device destruction.

Note that tracing is not currently implemented on all backends.

* DirectX11 - not yet implemented
* DirectX12 - not yet implemented
* OpenGL - not yet implemented
* Metal - implemented.

  Saves a .gputrace file that can be loaded into XCode's Metal Debugger.

  `MTL_CAPTURE_ENABLED=1` must also be set. Note that (anecdotally) this appears
  to disable (some?) validation layer outputs.

* Vulkan - not yet implemented

## Capturing a native application with RenderDoc

Dawn's native RenderDoc integration is compiled when D3D12 or Vulkan is enabled.
For example, use a Windows native application configured for D3D12:

1. Launch your native application using RenderDoc's normal application launch
   workflow, so that RenderDoc loads its capture library in the same process.
2. Enable the device toggle `enable_renderdoc_process_injection` using the
   `DawnTogglesDescriptor` in the example above. For a native Dawn test binary,
   use `--enable-toggles=enable_renderdoc_process_injection`.
3. Capture using RenderDoc or, when explicit capture boundaries are required,
   use the native `dawn::native::StartRenderDocCapture` and
   `dawn::native::EndRenderDocCapture` helpers on the device. Check their return
   values; they report failure when the capture API is unavailable.

The implementation in [RenderDoc.cpp](../../src/dawn/native/utils/RenderDoc.cpp)
looks up the already-loaded RenderDoc library and obtains its capture API; the
toggle does not inject the library itself. The source also supports Vulkan
device handles. Verify capture behavior on your platform and backend.
