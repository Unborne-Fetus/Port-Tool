Port Tool is an early local reverse-engineering workbench with a private fresh-chat handoff and two-way message/file companion.

Extract the complete Windows ZIP and open `PortTool.exe`. Python, instruction analysis, DolRecomp, N64Recomp, and RSPRecomp are bundled. CMake/C/C++ build tools are needed for compilation; web targets also need Emscripten.

The tool detects executable formats and CPU architectures without a game whitelist. It analyzes code/load maps, recovers PowerPC and supported N64 C, extracts GameCube disc assets, audits generated source, and builds CPU libraries or an attached runtime project. It does not automatically turn every game into a working port. Runtime integration and actual gameplay validation remain engineering work. No CPU interpreter fallback is supplied.

Use **Prepare handoff** for build status, one known issue, relevant path references, and exact repro/test steps. Optionally select text source files and a message, then import the exchange packet into https://port-tool.r4f86c2gzg.chatgpt.site to generate a prompt, five core files, and the text attachments you chose. Paste a reply and choose patches in the Site to download a return packet. Import it into the local Review inbox and download files for review; no returned patch is applied or executed. ROMs, saves and credentials stay local. No API key or automatic chat control is required.

Before publication CI checks real recovery/native execution on distinct synthetic programs, MIPS C recovery, actual Windows application actions, one reproduced build failure, and the two-way message/file handoff, ZIP contents, and review-only patch download. Source: https://github.com/Unborne-Fetus/Port-Tool/tree/main

Reviewed N64 audio microcode can now be statically recovered alongside CPU code. A separate mapper-0 adapter can build verified game-chip ZIPs with a trusted, local compiler and runtime; it does not recreate the PlayChoice cabinet BIOS. No original game data is bundled.

The workbench now lists the sixteen retro expansion platforms and distinguishes format identification, experimental source proofs, and playable builds. This update adds limited static Master System/Game Gear builds verified on authored homebrew, GB/GBC startup recovery, a narrow interactive SNES browser bootstrap, Sony executable/disc analysis and a PS1 leaf proof, plus reviewed Neo Geo program mapping. No commercial title compatibility or original ROM redistribution is implied.

A second retro batch adds playable authored browser demonstrations for SNES (guest-written sprites, movement and a goal) and GBA (static ARM, Mode 3 bitmap and keypad input). This is not broad retail compatibility.

The fixed-cartridge Game Boy and Game Boy Color paths now have playable authored browser demos with guest-written tiles and palettes. PS1 adds a small native controller and GPU rectangle proof, not a playable console boot.

Additional experimental progress: bounded GBA ARM boot diagnostics, native SH-2, SH-4, R5900 and fixed Allegrex C proof paths, and a local reviewed PC Engine HuCard build with a pinned interpreter-free SDK. These do not add retail gameplay support.

Sega CD now has a bounded local IP/SP boot-record extraction path and a synthetic proof with both 68000 programs running as native code. There is no Sega CD BIOS, disc boot, or gameplay support in this path. Windows headless Switch builds now use and validate the expected EXE filename.
