# Native buffer mapping

The native buffer implementation is in [Buffer.cpp](../../src/dawn/native/Buffer.cpp)
and [Buffer.h](../../src/dawn/native/Buffer.h). The generated C and C++ entry points
are described by the buffer object in [dawn.json](../../src/dawn/dawn.json).

## Contributor walkthrough

- `BufferBase::APIMapAsync` validates device, range and buffer state, calls the
  backend mapping implementation, and tracks a future through the instance event
  manager. Successful submission enters the pending-map state.
- `APIGetMappedRange` and `APIGetConstMappedRange` share the range validation in
  `GetMappedRangeInternal`; the writable and const paths have different access
  requirements.
- `APIUnmap` validates and unmaps the buffer, and may submit pending uploader
  commands. The native unmap path clears the mapped range.

The [buffer end-to-end tests](../../src/dawn/tests/end2end/BufferTests.cpp) exercise
read/write mapping and callback modes; the [buffer validation
tests](../../src/dawn/tests/unittests/validation/BufferValidationTests.cpp)
exercise invalid usage and range/state conditions. Start with those tests
before changing backend mapping behavior.
