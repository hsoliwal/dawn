# Native PartitionAlloc compatibility shim

The native CMake build uses the header-only shim in this directory to supply
`raw_ptr`, `raw_ref` and related annotations without the real PartitionAlloc
dependency. It retains compatible non-owning pointer semantics but does not
provide BackupRefPtr memory-safety protection or runtime dangling-pointer
detection. Keep this distinction when interpreting test results.

The shim allows native Dawn consumers to build without Chromium's allocator
build infrastructure. See [Dangling Pointer Detector](../../../docs/dangling-pointer-detector.md)
for the native fork's support boundary.
