# Credits and source availability

Port Tool's original orchestration, parsers, desktop UI, handoff format and
companion Site are MIT licensed. Original game code and data retain their
original ownership; they are not included in this repository or tool downloads.

The Windows package aggregates these independent tools and libraries:

- [Capstone](https://github.com/capstone-engine/capstone), version 5.0.7,
  BSD-style license. Its packaged notices accompany the Python library.
- [python-lz4](https://github.com/python-lz4/python-lz4), version 4.4.5,
  BSD 3-Clause, with the bundled [LZ4](https://github.com/lz4/lz4) BSD 2-Clause
  compression library. The Python package metadata includes the notices.
- [DolRecomp](https://github.com/ExpansionPak/DolRecomp), commit
  `02e27aca1c408cfcb2a4079a3a5b5ab3ae39d340`, GPL-3.0-or-later.
  The original compiler is invoked as a separate process. Its CPU support files
  and GPL notice accompany generated PowerPC CPU library projects.
- [N64Recomp and RSPRecomp](https://github.com/N64Recomp/N64Recomp), commit
  `598ce2080004a5672d604dceadbda436045307b7`, MIT.
  Its dependencies include Rabbitizer, ELFIO, fmt, and toml++ with their upstream
  notices. The pinned repositories and submodules contain their corresponding
  sources; `scripts/build_toolchains.py` reproduces the packaged tools.
- [Python](https://www.python.org/), PSF license, and
  [PyInstaller](https://pyinstaller.org/), GPL with its application distribution
  exception, supply the frozen desktop application.

Build tool source pins and downloaded binary hashes are recorded in the
generated `toolchains/manifest.json`. This file and the compiler licenses are
bundled with the portable application. No interpreter for a console CPU is
bundled by Port Tool.

The optional mapper-0 build adapter invokes a separately supplied, locally
reviewed [nathsou/smb](https://github.com/nathsou/smb) compiler and runtime
(Apache-2.0). Those tools and original game data are not bundled.

The experimental Switch backend uses original Port Tool ARM64 lowering and host
runtime code. Its ABI follows [libnx](https://github.com/switchbrew/libnx) (ISC).
The opt-in proof downloads a pinned [devkitPro](https://devkitpro.org/) SDK into
local scratch and builds with [LLVM/Clang](https://llvm.org/). SDKs and homebrew
game files are not bundled with Port Tool. Source pins, licenses, exact scope,
and local-only verification are documented in [Switch ARM64](docs/SWITCH_ARM64.md).

The DS-era static callback compilers, peripheral subsets, presentation runtime
and original assembly fixtures are MIT licensed. Their hardware/API references
and explicit limits are in [DS-era console work](docs/CONSOLE_PORTS.md).
Fixture inputs, generated game ports and snapshots are not bundled or uploaded.
