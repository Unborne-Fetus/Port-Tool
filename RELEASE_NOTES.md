Port Tool is an early local reverse-engineering workbench with a private fresh-chat handoff and two-way message/file companion.

Extract the complete Windows ZIP and open `PortTool.exe`. Python, instruction analysis, DolRecomp, and N64Recomp are bundled. CMake/C/C++ build tools are needed for compilation; web targets also need Emscripten.

The tool detects executable formats and CPU architectures without a game whitelist. It analyzes code/load maps, recovers PowerPC and supported N64 C, extracts GameCube disc assets, audits generated source, and builds CPU libraries or an attached runtime project. It does not automatically turn every game into a working port. Runtime integration and actual gameplay validation remain engineering work. No CPU interpreter fallback is supplied.

Use **Prepare handoff** for build status, one known issue, relevant path references, and exact repro/test steps. Optionally select text source files and a message, then import the exchange packet into https://port-tool.r4f86c2gzg.chatgpt.site to generate a prompt, five core files, and the text attachments you chose. Paste a reply and choose patches in the Site to download a return packet. Import it into the local Review inbox and download files for review; no returned patch is applied or executed. ROMs, saves and credentials stay local. No API key or automatic chat control is required.

Before publication CI checks real recovery/native execution on distinct synthetic programs, MIPS C recovery, actual Windows application actions, one reproduced build failure, and the two-way message/file handoff, ZIP contents, and review-only patch download. Source: https://github.com/Unborne-Fetus/Port-Tool/tree/main
