"""Exercise the actual frozen Windows app, its bundled recompiler, and handoff."""
import asyncio
import json
from pathlib import Path
import queue
import subprocess
import threading
import time
import urllib.parse
import hashlib
from zipfile import ZipFile, ZIP_DEFLATED
from playwright.async_api import async_playwright
from fixtures import dol


async def main():
    root=Path(__file__).resolve().parents[1];out=root/"test-results/windows";out.mkdir(parents=True,exist_ok=True)
    source=out/"desktop-sample.dol";source.write_bytes(dol())
    command=[str(root/"dist/PortTool/PortTool.exe"),"--workspace",str(out/"workspace"),"serve","--no-open"]
    process=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
    lines=queue.Queue()
    def reader():
        for line in process.stdout:lines.put(line)
    threading.Thread(target=reader,daemon=True).start()
    try:
        deadline=time.monotonic()+40;url=None
        while time.monotonic()<deadline:
            try:line=lines.get(timeout=.25)
            except queue.Empty:
                if process.poll() is not None:raise RuntimeError("Packaged desktop application exited during startup")
                continue
            if line.startswith("http://127.0.0.1:"):url=line.strip();break
        if not url:raise RuntimeError("Desktop application did not publish its local session")
        async with async_playwright() as p:
            browser=await p.chromium.launch(channel="msedge",headless=True)
            page=await browser.new_page(viewport={"width":1440,"height":1080})
            errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
            async def wait(expression,seconds=30):
                deadline=time.monotonic()+seconds
                while time.monotonic()<deadline:
                    if await page.evaluate(expression):return
                    await asyncio.sleep(.2)
                raise TimeoutError('Desktop condition did not become true: '+expression)
            try:
                await page.goto(url);await wait('document.getElementById("modeBadge").textContent==="Local tool"')
                await page.locator('#inputFile').set_input_files(source)
                await wait('document.getElementById("projectName").textContent==="desktop-sample"')
                await page.locator('[data-tab="build"]').click()
                await page.locator('[data-action="recover"]').click()
                await wait('document.getElementById("jobState").textContent==="recover · succeeded"',120)
                await page.locator('[data-action="build"][data-target="cpu"]').click()
                await wait('document.getElementById("jobState").textContent==="build · succeeded"',120)
                await page.get_by_role("button",name="Verify build files").click()
                await wait('document.getElementById("jobState").textContent==="verify-build · succeeded"')
                await wait('document.getElementById("message").textContent.includes("Gameplay was not checked.")')
                assert "Gameplay verification: not recorded" in await page.locator("#buildResults").inner_text()

                await page.locator('[data-action="build"][data-target="native"]').click()
                await wait('document.getElementById("jobState").textContent==="build · failed"')
                await page.locator('#handoffButton').click();await page.locator('#issueTitle').wait_for(state='visible')
                assert 'runtime' in await page.locator('#issueObserved').input_value()
                selected=out/'selected-source.c';selected_bytes=b'int example(void) { return 42; }\r\n';selected.write_bytes(selected_bytes)
                await page.locator('#exchangeMessage').fill('Please inspect this one issue and the selected source file.')
                await page.locator('#exchangeFiles').set_input_files(selected)
                async with page.expect_download() as download:
                    await page.locator('#dialogDownload').click()
                packet=out/"tested-exchange.porttool.json";await (await download.value).save_as(packet)
                outgoing=json.loads(packet.read_text(encoding="utf-8"));handoff=outgoing['handoff']
                (out/'tested-handoff.porttool.json').write_text(json.dumps(handoff))
                assert handoff['build_status']['builds'][-1]['state']=='compiled'
                assert handoff['build_status']['last_action']['state']=='failed'
                assert handoff['repro_steps'] and handoff['test_steps'] and handoff['relevant_paths']
                assert all(v is False for v in handoff['local_only'].values())
                assert outgoing['files'][0]['content'].encode('utf-8')==selected_bytes
                content='--- a/selected-source.c\n+++ b/selected-source.c\n@@ -1 +1 @@\n-old\n+proposed_only\n'
                reply={**outgoing,'id':'f'*32,'direction':'to-local','handoff':None,'messages':[{'author':'codebot','text':'Review-only proposal from Code Bot.'}],'files':[{'path':'proposal.patch','content':content,'sha256':hashlib.sha256(content.encode()).hexdigest()}]}
                reply_file=out/'desktop-return.porttool.json';reply_file.write_text(json.dumps(reply))
                await page.locator('#reviewPacketFile').set_input_files(reply_file)
                await wait('document.getElementById("reviewList").textContent.includes("Review-only proposal from Code Bot.")')
                async with page.expect_download() as reviewed:
                    await page.locator('[data-review][data-file="0"]').click()
                saved=out/'reviewed-proposal.patch';await (await reviewed.value).save_as(saved)
                assert saved.read_bytes()==content.encode()
                assert selected.read_bytes()==selected_bytes

                # Verify the frozen Windows UI imports a browser ZIP and opens it on its own
                # loopback origin without exposing the workspace. The fixture is authored here.
                browser_zip = out/'browser-fixture.zip'
                files = {
                    'index.html': b'<!doctype html><title>Local Browser Port</title><h1>Local Browser Port</h1><script src="game.js"></script>',
                    'game.js': b'WebAssembly.instantiateStreaming(fetch("game.wasm")).then(() => { document.body.dataset.ready = "true"; });',
                    'game.wasm': b'\x00asm\x01\x00\x00\x00',
                }
                manifest = {'schema':'porttool.web-port/1', 'format':'dol', 'entry':'index.html',
                            'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
                            'files':{k:hashlib.sha256(v).hexdigest() for k,v in files.items()}}
                with ZipFile(browser_zip,'w',ZIP_DEFLATED) as bundle:
                    bundle.writestr('player/porttool-web.json',json.dumps(manifest))
                    for name, data in files.items():
                        bundle.writestr('player/'+name,data)
                await page.locator('[data-tab="build"]').click()
                async with page.expect_response(lambda res: res.url.endswith("/web-port") and res.request.method == "POST") as response:
                    await page.locator('#browserBuildFile').set_input_files(browser_zip)
                imported = await response.value
                assert imported.ok, await imported.text()
                prepare = page.get_by_role('button',name='Prepare local preview')
                await prepare.click(timeout=30_000)
                open_preview = page.get_by_role('link',name='Open local preview')
                await open_preview.wait_for(state='visible',timeout=30_000)
                async with page.expect_popup() as opened:
                    await open_preview.click()
                preview = await opened.value
                await preview.locator('body[data-ready="true"]').wait_for(timeout=30_000)
                assert await preview.title() == 'Local Browser Port'
                parsed = urllib.parse.urlsplit(preview.url)
                assert parsed.hostname == '127.0.0.1' and parsed.port != urllib.parse.urlsplit(url).port
                assert (await preview.request.get(f'{parsed.scheme}://{parsed.netloc}/api/projects')).status == 404
                await preview.close()
                assert not errors,errors
                await page.screenshot(path=str(out/'desktop.png'),full_page=True)
                await page.set_viewport_size({'width':390,'height':844})
                assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Mobile view overflows'
                await page.screenshot(path=str(out/'desktop-narrow.png'),full_page=True)
                (out/'result.json').write_text(json.dumps({'packaged_app_launched':True,'bundled_recovery':True,'cpu_library_compiled':True,'artifact_checks_passed':True,'missing_runtime_reproduced':True,'handoff_exported':True,'selected_files_exported':True,'reply_imported':True,'patch_downloaded_review_only':True,'source_unchanged':True,'isolated_browser_build_preview':True,'page_errors':errors},indent=2))
            except Exception as error:
                await page.screenshot(path=str(out/'failure.png'),full_page=True)
                (out/'failure.txt').write_text(str(error).replace(url,'[local session]')+'\nPage errors: '+json.dumps(errors))
                raise
            await browser.close()
            print('Packaged desktop app: upload, recovery, CPU build, artifact checks, handoff, and isolated browser preview passed.')
    finally:
        process.terminate()
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill();process.wait()

asyncio.run(main())
