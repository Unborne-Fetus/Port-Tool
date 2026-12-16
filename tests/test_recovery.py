"""Integration tests use real architecture compilers, then execute recovered C."""
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from porttool.projects import Workspace
from porttool.operations import perform, resource_root, _powerpc_partition
from porttool.handoff import packet
from fixtures import dol,n64

DOL=os.environ.get("PORTTOOL_DOLRECOMP") or shutil.which("dolrecomp")
N64=os.environ.get("PORTTOOL_N64RECOMP") or shutil.which("N64Recomp")
RSP=os.environ.get("PORTTOOL_RSPRECOMP") or shutil.which("RSPRecomp")
EMCMAKE=os.environ.get("PORTTOOL_EMCMAKE") or shutil.which("emcmake")


class RecoveryTests(unittest.TestCase):
    def test_default_powerpc_partition_counts_only_executable_bytes(self):
        def info(*segments):
            return {"segments":[{"size":n,"executable":code} for n,code in segments]}
        self.assertEqual((4096,"automatic"),_powerpc_partition(info((1024*1024-1,True),(2**30,False)),{}))
        two=info((600000,True),(600000,True),(48,False))
        self.assertEqual((512,"automatic"),_powerpc_partition(two,{}))
        self.assertEqual((4096,"configured"),_powerpc_partition(two,{"powerpc_chunk_instructions":4096}))
        with self.assertRaisesRegex(ValueError,"must be an integer"):
            _powerpc_partition(two,{"powerpc_chunk_instructions":None})

    @unittest.skipUnless(DOL,"Real DolRecomp is required")
    def test_unresolved_system_register_lowering_is_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"service.dol";data=bytearray(dol())
            data[0x100:0x104]=bytes.fromhex("7c70faa6")  # mfspr r3,HID0
            source.write_bytes(data);p=Workspace(root/"work").create(source);p.configure({"tools":{"dolrecomp":DOL}})
            recovered=perform(p,"recover");self.assertGreaterEqual(recovered["fallback_sites"],1)
            self.assertTrue(any(b["id"]=="cpu-lowering" and b["status"]=="open" for b in p.report()["blockers"]))
            audit=perform(p,"audit");self.assertEqual(p.report()["recovery"]["fallback_sites"],audit["fallback_sites"])

    @unittest.skipUnless(DOL, "Real DolRecomp is required")
    def test_smaller_powerpc_chunks_preserve_instruction_addresses(self):
        import re
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); source=root/"input.dol"
            header=bytearray(dol()[:0x100])
            text=struct.pack(">I",0x3860002a)+struct.pack(">I",0x60000000)*259+struct.pack(">I",0x4e800020)
            struct.pack_into(">I",header,0x90,len(text))
            source.write_bytes(header+text)
            p=Workspace(root/"work").create(source)
            results=[]
            for size in (4096,128):
                p.configure({"tools":{"dolrecomp":DOL},"runtime":{"powerpc_chunk_instructions":size}})
                out=perform(p,"recover")
                self.assertEqual(size,out["powerpc_chunk_instructions"])
                self.assertEqual("configured",out["powerpc_chunk_source"])
                chunks=list((p.root/out["directory"]/"chunks").glob("*.c"))
                labels={address for f in chunks for address in re.findall(r"(?m)^label_([0-9A-Fa-f]+):",f.read_text())}
                self.assertEqual(261,len(labels))
                results.append((len(chunks),labels))
            self.assertEqual(results[0][1],results[1][1])
            self.assertGreater(results[1][0],results[0][0])
            p.configure({"runtime":{"powerpc_chunk_instructions":True}})
            with self.assertRaisesRegex(ValueError, "128 to 4096"):
                perform(p,"recover")

    @unittest.skipUnless(shutil.which("cmake"),"CMake and a native C compiler are required")
    def test_attached_runtime_builds_and_missing_artifacts_are_not_success(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"input.dol";source.write_bytes(dol());p=Workspace(root/"work").create(source)
            runtime=root/"runtime";runtime.mkdir();(runtime/"main.c").write_text('int main(void){return 0;}\n')
            (runtime/"CMakeLists.txt").write_text('cmake_minimum_required(VERSION 3.20)\nproject(RuntimeCheck C)\nif(NOT TEST_RUNTIME_FLAG)\nmessage(FATAL_ERROR "Missing native build option")\nendif()\nadd_executable(runtime_check main.c)\n')
            artifact="Release/runtime_check.exe" if os.name=="nt" else "runtime_check"
            settings={"source_dir":str(runtime),"native_target":"runtime_check","native_artifacts":[artifact],"native_options":{"TEST_RUNTIME_FLAG":True}}
            p.configure({"runtime":settings,"tools":{"cmake":shutil.which("cmake")}})
            out=perform(p,"build",{"target":"native"});self.assertEqual(out["state"],"compiled")
            subprocess.run([str(p.root/out["artifacts"][0]["path"])],check=True)
            settings["native_artifacts"]=["missing-file"]
            p.configure({"runtime":settings})
            with self.assertRaisesRegex(RuntimeError,"declared output artifact is missing"):perform(p,"build",{"target":"native"})
            self.assertEqual(len(p.report()["builds"]),1)
            from porttool.operations import verify_build
            verified=verify_build(p)
            self.assertEqual(verified["id"],out["id"])
            self.assertEqual(verified["artifact_count"],1)
            self.assertFalse(verified["gameplay_verified"])
            cli=subprocess.run([sys.executable,"-m","porttool","--workspace",str(p.root.parent),
                                "verify-build",p.root.name,"--build-id",out["id"]],
                               check=True,capture_output=True,text=True)
            self.assertEqual(json.loads(cli.stdout),verified)

            with self.assertRaisesRegex(ValueError, "No matching build"):
                verify_build(p,"native-0000000000")
            binary=p.root/out["artifacts"][0]["path"]
            payload=binary.read_bytes()
            binary.write_bytes(bytes([payload[0]^1])+payload[1:])
            with self.assertRaisesRegex(ValueError,"changed since compilation"):
                verify_build(p,out["id"])
            binary.unlink()
            with self.assertRaisesRegex(ValueError,"output is missing"):
                verify_build(p)


    @unittest.skipUnless(EMCMAKE and shutil.which("cmake") and shutil.which("node"),"Activated Emscripten SDK, Node and CMake are required")
    def test_attached_web_runtime_builds_real_wasm_and_executes(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"input.dol";source.write_bytes(dol());p=Workspace(root/"work").create(source)
            runtime=root/"runtime";runtime.mkdir();(runtime/"main.c").write_text('int main(void){return 0;}\n')
            (runtime/"CMakeLists.txt").write_text('cmake_minimum_required(VERSION 3.20)\nproject(WebRuntimeCheck C)\nif(NOT TEST_RUNTIME_FLAG)\nmessage(FATAL_ERROR "Missing web build option")\nendif()\nadd_executable(runtime_check main.c)\n')
            p.configure({"tools":{"cmake":shutil.which("cmake"),"emcmake":EMCMAKE},"runtime":{"source_dir":str(runtime),"web_target":"runtime_check","web_artifacts":["runtime_check.js","runtime_check.wasm"],"web_options":{"TEST_RUNTIME_FLAG":True}}})
            out=perform(p,"build",{"target":"web"});self.assertEqual(out["state"],"compiled")
            js=p.root/next(a["path"] for a in out["artifacts"] if a["path"].endswith(".js"))
            wasm=p.root/next(a["path"] for a in out["artifacts"] if a["path"].endswith(".wasm"))
            self.assertEqual(wasm.read_bytes()[:4],b"\0asm")
            subprocess.run([shutil.which("node"),str(js)],check=True,capture_output=True)

    @unittest.skipUnless(DOL and shutil.which("cmake"),"Real DolRecomp and CMake are required")
    def test_distinct_powerpc_programs_recover_compile_and_execute(self):
        for entry,value in ((0x80003100,42),(0x80004200,79)):
            with self.subTest(entry=entry),tempfile.TemporaryDirectory() as temp:
                root=Path(temp);source=root/"input.dol";source.write_bytes(dol(entry,value))
                p=Workspace(root/"work").create(source);p.configure({"tools":{"dolrecomp":DOL,"cmake":shutil.which("cmake")}})
                recovery=perform(p,"recover");self.assertGreater(recovery["c_files"],0);self.assertEqual(recovery["fallback_sites"],0)
                record=perform(p,"build",{"target":"cpu"});self.assertEqual(record["state"],"compiled");self.assertFalse(record["gameplay_verified"])
                generated=p.root/recovery["directory"];support=generated.parent.parent/"support"
                host=root/"host";host.mkdir()
                (host/"main.c").write_text('#include "generated.h"\nint main(void){CPUState c;if(!cpu_init(&c))return 2;c.pc='+hex(entry)+';c.lr=0;if(!dolrecomp_call(&c,c.pc))return 3;int result=c.gpr[3]=='+str(value)+'?0:4;cpu_free(&c);return result;}\n')
                cmake='cmake_minimum_required(VERSION 3.20)\nproject(CheckRecoveredCPU C)\nset(CMAKE_C_STANDARD 11)\n'
                cmake+='file(GLOB_RECURSE GAME '+json.dumps(generated.as_posix()+"/*.c")+')\nadd_executable(check_cpu main.c ${GAME} '+json.dumps((support/"cpu/cpu.c").as_posix())+')\n'
                cmake+='target_include_directories(check_cpu PRIVATE '+json.dumps(generated.as_posix())+' '+json.dumps(support.as_posix())+')\nif(UNIX)\ntarget_link_libraries(check_cpu m)\nendif()\n'
                (host/"CMakeLists.txt").write_text(cmake)
                for command in (["cmake","-S",str(host),"-B",str(root/"build")],["cmake","--build",str(root/"build"),"--config","Release","--parallel","2"]):
                    subprocess.run(command,check=True,capture_output=True,text=True)
                exe=next(f for f in (root/"build").rglob("check_cpu.exe" if os.name=="nt" else "check_cpu") if f.is_file())
                subprocess.run([str(exe)],check=True,capture_output=True)
                if os.environ.get("PORTTOOL_TEST_ARTIFACTS"):
                    out=Path(os.environ["PORTTOOL_TEST_ARTIFACTS"]);out.mkdir(parents=True,exist_ok=True)
                    # Add a concrete, reproduced integration issue to the successful CPU build.
                    try:perform(p,"build",{"target":"native"})
                    except ValueError:pass
                    (out/"tested-handoff.porttool.json").write_text(json.dumps(packet(p),indent=2))
                    from porttool.exchange import make_outgoing
                    import hashlib
                    content='int proposed_value(void) { return '+str(value)+'; }\n'
                    exchange=make_outgoing(p,messages=[{"author":"user","text":"Help resolve the one runtime integration issue."}],files=[{"path":"native/sample.c","content":content,"sha256":hashlib.sha256(content.encode()).hexdigest()}])
                    (out/"tested-exchange.porttool.json").write_text(json.dumps(exchange,indent=2))
                    (out/"synthetic-source.dol").write_bytes(source.read_bytes())

    @unittest.skipUnless(N64,"Real N64Recomp is required")
    def test_n64_rom_and_explicit_map_recover_c(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"input.v64";source.write_bytes(n64("v64"))
            symbols=root/"symbols.toml";symbols.write_text('[[section]]\nname = ".text"\nrom = 0x1000\nvram = 0x80000400\nsize = 12\nfunctions = [{name = "entry", vram = 0x80000400, size = 12}]\n')
            p=Workspace(root/"work").create(source);p.configure({"tools":{"N64Recomp":N64},"symbols_file":str(symbols)})
            out=perform(p,"recover");self.assertEqual(out["backend"],"n64recomp");self.assertGreater(out["c_files"],0)
            sources="\n".join(f.read_text() for f in (p.root/out["directory"]).rglob("*.c"))
            self.assertIn("ctx->r2",sources);self.assertIn("ADD32",sources)

    @unittest.skipUnless(N64 and RSP,"Real N64Recomp and RSPRecomp are required")
    def test_static_rsp_comes_from_same_canonical_input_and_is_staged(self):
        from hashlib import sha256
        from porttool.runtime import stage_runtime
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"input.v64";data=bytearray(n64("v64"))
            data[0x1040:0x1044]=bytes.fromhex("00000d00")  # RSP BREAK, byte-swapped.
            source.write_bytes(data)
            symbols=root/"symbols.toml"
            symbols.write_text('[[section]]\nname=".text"\nrom=0x1000\nvram=0x80000400\nsize=12\nfunctions=[{name="entry",vram=0x80000400,size=12}]\n')
            p=Workspace(root/"work").create(source)
            p.configure({"tools":{"N64Recomp":N64,"RSPRecomp":RSP},"symbols_file":str(symbols),
                         "runtime":{"n64_static":{"source_sha256":sha256(data).hexdigest(),
                             "use_absolute_symbols":True, "rsp":[{"text_offset":0x1040,"text_size":4,
                             "text_address":0x04001080,"function":"test_rsp","targets":[]}]}}})
            out=perform(p,"recover")
            self.assertFalse(out["playable"])
            generated=p.root/out["directory"]/"test_rsp_rsp.cpp"
            compiled=generated.read_text()
            self.assertIn("test_rsp",compiled)
            self.assertIn("RspExitReason::Broke",compiled)
            manifest=json.loads((p.root/out["manifest"]).read_text())
            self.assertIn(sha256(generated.read_bytes()).hexdigest(),[f["sha256"] for f in manifest])
            template=root/"template";template.mkdir();(template/"CMakeLists.txt").touch()
            stage_runtime(p,template,"generated",root/"ready")
            self.assertEqual((root/"ready/generated/test_rsp_rsp.cpp").read_bytes(),generated.read_bytes())


if __name__=="__main__":unittest.main()
