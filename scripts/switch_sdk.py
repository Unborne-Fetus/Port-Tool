"""Fetch a pinned, public libnx SDK into a local scratch directory.

No game input is downloaded here. The SDK's target libraries are portable across
build hosts. LLVM/Clang supplies ARM64 code generation on Windows. Nothing from
this directory belongs in tool releases, exchange packets, or Actions artifacts.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path, PurePosixPath
import tarfile
import urllib.request

IMAGE = "devkitpro/devkita64"
LAYER = "sha256:da5be4661c9ac4e389f9e5f939e58bff7d32bc60569fa7c14e849d5246881691"


class HashedStream:
    def __init__(self, stream):
        self.stream = stream
        self.hash = hashlib.sha256()

    def read(self, size=-1):
        data = self.stream.read(size)
        self.hash.update(data)
        return data


def fetch(output):
    output = Path(output).resolve()
    receipt = output / "sdk.local.json"
    if receipt.exists():
        if json.loads(receipt.read_text())["layer"] != LAYER:
            raise ValueError("Local SDK receipt has a different layer")
        return output
    output.mkdir(parents=True, exist_ok=True)
    token_url = "https://auth.docker.io/token?service=registry.docker.io&scope=repository:" + IMAGE + ":pull"
    token = json.load(urllib.request.urlopen(token_url, timeout=60))["token"]
    request = urllib.request.Request("https://registry-1.docker.io/v2/" + IMAGE + "/blobs/" + LAYER,
                                     headers={"Authorization": "Bearer " + token})
    count = 0
    with urllib.request.urlopen(request, timeout=60) as response:
        stream = HashedStream(response)
        with tarfile.open(fileobj=stream, mode="r|gz") as archive:
            for member in archive:
                name = member.name.removeprefix("./")
                if not name.startswith("opt/devkitpro/") or not member.isfile():
                    continue
                relative = name[len("opt/devkitpro/"):]
                take = relative.startswith("libnx/") or relative.startswith("devkitA64/aarch64-none-elf/include/") or relative.startswith("devkitA64/aarch64-none-elf/lib/pic/") or relative.startswith("devkitA64/lib/gcc/aarch64-none-elf/15.2.0/pic/")
                if not take or relative.endswith(("libnxd.a", "libdeko3d.a", "libdeko3dd.a")):
                    continue
                if any(p in ("..", "") for p in PurePosixPath(relative).parts):
                    raise ValueError("Unsafe SDK member")
                destination = output / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as source, destination.open("wb") as target:
                    while data := source.read(1024 * 1024):
                        target.write(data)
                count += 1
        while stream.read(1024 * 1024):
            pass
        if stream.hash.hexdigest() != LAYER.split(":")[1]:
            raise ValueError("SDK layer checksum mismatch; discard this local directory")
    receipt.write_text(json.dumps({"image": IMAGE, "layer": LAYER, "files": count}, indent=2) + "\n")
    return output


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    print(fetch(parser.parse_args().output))
