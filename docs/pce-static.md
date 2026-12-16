# Reviewed PC Engine / TurboGrafx-16 HuCard native build

`python -m porttool.pce_static` is a headless local workflow. It takes a
headerless base HuCard, exact SHA-256, explicitly reviewed numeric static roots
and ROM address ranges, and a trusted local build toolkit. It does not
support CD, special boards, an interactive UI, or unreviewed commercial media.

Use Python 3.11+, Git, Ninja, CMake 3.20+, and a C++20 compiler on PATH.
Prepare the trusted [PC Engine Recomp](https://github.com/rages4calm/pcenginerecomp)
checkout at upstream revision `a223161edb5f90c8441f024d1a3dd130e6811592`. Apply
the companion source patch `docs/pce-sdk-strict-native.patch` with `git apply --unidiff-zero` and make one
local commit directly on that revision. Verify resulting git tree
`71311da8727759fa54c468ace92db55fe37c722f`. The patch replaces the CPU
interpreter implementation with a failure; no interpreter discovery step is used.

Create an authored fixture and its seed JSON without running any guest CPU:

```sh
cd /path/to/trusted-sdk
python examples/static-discovery/workflow.py create /path/to/fixture --call-depth 4
cd /path/to/port-tool
python -m porttool.pce_static /path/to/fixture/authored-card.pce \
  --sha256 228c70f1f1c0f93c64e6ea05e6d25dc5f4eb238b944abc3ff5da710fd1504f7d \
  --seeds /path/to/fixture/seed-roots.json --sdk /path/to/trusted-sdk \
  --out /path/to/new-local-output \
  --rom-range 0x100:8 --rom-range 0x2108:14 --rom-range 0x2140:9
```

Only the authored fixture uses these ranges. For other inputs, use exact
reviewed decoded-ROM ranges. A prepared consumer has not yet run. Successful
headless verification must report nonzero native instruction retirements,
zero interpreted instructions and zero guard misses. The build receipt
always leaves `gameplay_verified` false. Original media and generated code
remain private. Do not upload the build or its SDK/receipt directory.
