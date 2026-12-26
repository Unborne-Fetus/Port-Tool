# Local Switch package recovery

Port Tool can select a supported homebrew program from an NSP/PFS0 or XCI/HFS0
container, verify its executable against a matching symbol-bearing ELF, recover
ARM64 into editable C and build a local player. Plaintext NCA2/NCA3 Program
archives support ExeFS with hierarchical SHA-256 and RomFS with six IVFC levels.
The importer checks directory bounds, extents, hashes and module bytes. It does
not authenticate Nintendo signatures.

**This is a libnx homebrew subset. Arbitrary retail NSP/XCI games remain
unsupported.** Import and decryption do not provide Horizon services, NVN/deko3d,
shader translation, threads, multi-module dynamic linkage or complete ARM64/NEON
coverage. A distribution file alone also lacks the function symbols this
compiler requires. Unsupported code and services stop explicitly. No console
CPU interpreter or dynamic CPU fallback is supplied.

Build tools are needed to create the port. The resulting Windows executable
embeds the recovered program and supported read-only assets. It needs no runtime
NSP/XCI selection, keys or extractor. Browser builds contain the same recovered
program in the existing web player bundle and require an HTTP origin. They do
not require an end-user game-file picker or SDK.

```text
porttool list-switch local.nsp
porttool port-switch local.nsp NEW_PRIVATE_PORT --symbols matching.elf --target windows --compiler clang
porttool port-switch local.xci ANOTHER_PRIVATE_PORT --symbols matching.elf --target web --compiler emcc
```

For multiple program candidates, `--program` selects an exact name returned by
`list-switch`, including the partition prefix for XCI. A normal Program ExeFS
uses its `main` module. The importer records that other modules have not been
linked. Direct NRO/NSO members in homebrew PFS0/HFS0 bundles are also supported.
They are classified separately from NCA content.

The desktop project workflow can Analyze a package, accept the matching ELF in
Symbols, Recover and Build. Package analysis alone stays a catalog with blocked
recovery until the executable has been verified. CLI `inspect-switch` and
`recompile-switch` accept the same package inputs. `port-switch` combines
recovery and build. A successful build still records gameplay as unverified.

Encrypted NCAs require an existing hactool-compatible executable and an explicit
local keyset. Port Tool neither searches for credentials nor downloads keys.
The local extractor handles decryption. Its output is suppressed because it can
contain keys. Keyset contents, paths and extractor arguments are excluded from
recovery receipts. Temporary content is removed after import.

```text
porttool port-switch local.nsp NEW_PRIVATE_PORT --symbols matching.elf --program PROGRAM_MEMBER --nca-tool LOCAL_HACTOOL --keyset LOCAL_KEYSET --target windows --compiler clang
```

Desktop local runtime settings can supply
`switch_package` with `program`, `nca_tool` and `keyset` path strings. Keep those
settings local. Both CLI and desktop use the same importer. Updates, delta/BKTR
content, DLC composition, rights-management setup and arbitrary module graphs
remain unresolved. A compatible local extractor and keys are necessary for
encrypted content. They do not establish game runtime compatibility.

RomFS is a read-only mount available through `romfsInit`, `romfsExit`, `fopen`,
`fread`, `fseek`, `ftell`, `fclose` and `stat`. The importer can embed assets from
NCA RomFS, an NRO ASET tail, or `--romfs LOCAL_IMAGE` for standalone NRO/NSO
inputs. Guest reads use `romfs:/` paths. Attempts to open writable RomFS files
fail. Normal confined `sdmc:/` save-file behavior remains available. Host
snapshots require all guest files to be closed, including RomFS handles.

The RomFS parser checks metadata bounds, safe UTF-8 components, parent and
sibling references, tree cycles, duplicate paths, file extents and table overlap.
Assets are emitted into a private `assets.inc`. Both it and `program.inc` carry
markers that block exchanging embedded game data through the Site, including
when the file is renamed. Source edits and changed assets invalidate older host
snapshots through the existing build identity check.

The NSO loader now accepts bounded dynamic string/symbol extents and normal
local ELF dynamic metadata. Compressed segments are expanded with the existing
safe raw LZ4 decoder and checked against advertised SHA-256 hashes and ELF load
bytes. External ELF dependencies and interpreters remain rejected. Valid unused
TLS templates can be present, but accessing a thread pointer remains unsupported
and is tested to stop recovery. This does not implement threading or TLS access.

The package verification script packages unchanged public Snake and 2048
homebrew into locally generated unsigned plaintext containers, then recovers the
contained NSO. It tests both titles through both NSP and XCI. Windows runs first
and checks gameplay, GDI presentation, keyboard events and saves. The browser
job checks the existing Chromium/Canvas gameplay and IndexedDB behavior after
Windows passes. These generated containers test distribution import and static
porting. They do not establish retail installation or signature validity.

```text
python scripts/verify_switch_packages.py --target windows --title snake --kind nsp --scratch NEW_PRIVATE_DIRECTORY --receipt METADATA_FILE.json
python scripts/verify_switch_packages.py --target web --title 2048 --kind xci --scratch ANOTHER_PRIVATE_DIRECTORY --receipt ANOTHER_METADATA_FILE.json
```

An opt-in Windows integration test uses the SHA-256-pinned upstream hactool
1.4.0 test binary and fresh ephemeral test-only AES keys. It encrypts original
fixture headers with AES-XTS and content sections with AES-CTR, imports them
through the configured local extractor and verifies the recovered program and
RomFS. The CI workflow also runs encrypted Snake NSP/XCI gameplay checks. No
Nintendo keys, retail games or credentials are used in these fixtures. This
checks the external extraction interface for those generated inputs. It does
not prove arbitrary key generations, commercial decryption, or retail gameplay.

Only small metadata receipts are eligible for workflow artifacts. Source games,
NSPs, XCIs, NCAs, ELFs, generated C, assets, screenshots, keys, browser profiles
and saves remain in private scratch and are removed after CI. The existing
Mario 64, PlayChoice-10, console and Site backends remain available.

### Importing a collection locally

In the desktop workbench, choose multiple unpacked NSP or XCI files together.
The queue copies one file at a time, reports each result and continues after
a failed file. Each copy can be up to 32 GiB. Allow space for all copies plus
64 MiB of headroom. The space check runs before each copy. Reimporting files
can consume additional space. To avoid copying, use the CLI in place.

The catalog checks directory bounds and counts members. A full source hash
still reads every byte. A catalog entry does not verify a playable game.
Keep base games, updates and DLC separate. The workbench cannot merge them.
