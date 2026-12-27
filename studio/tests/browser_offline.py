"""Full real Chromium UI test through in-process FastAPI bridge.

Chromium in the review sandbox blocks all URL navigation except about:blank, so
this test loads real HTML/CSS/JS into about:blank and proxies fetch to the
same real FastAPI TestClient. This tests the UI and API, not physical hardware.
"""
import os,tempfile,pathlib,asyncio,re,json,sys
os.environ['VIBRASENSE_DATA_DIR']=tempfile.mkdtemp(prefix='vs7_browser_')
ROOT=pathlib.Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from fastapi.testclient import TestClient
from app.server import app
from playwright.async_api import async_playwright
client=TestClient(app)

async def main():
    errors=[];screens=[]
    async with async_playwright() as p:
        browser=await p.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox'])
        page=await browser.new_page(viewport={'width':1366,'height':768},device_scale_factor=1)
        page.on('pageerror',lambda error:errors.append('JS '+str(error)))
        page.on('console',lambda msg:errors.append('Console '+msg.text) if msg.type=='error' else None)
        def request_bridge(path,method,body):
            if not path.startswith('/api'):
                return {'status':403,'text':'{"detail":"Offline browser bridge only supports /api"}'}
            try:
                resp=client.request(method,path,json=json.loads(body) if body else None)
                return {'status':resp.status_code,'text':resp.text}
            except Exception as error:
                return {'status':500,'text':json.dumps({'detail':str(error)})}
        await page.expose_function('__testFetch',request_bridge)
        html=(ROOT/'web'/'index.html').read_text()
        css=(ROOT/'web'/'styles.css').read_text()
        html=re.sub(r'<link rel="stylesheet" href="/web/styles.css">',f'<style>{css}</style>',html)
        html=re.sub(r'<script type="module" src="/web/app.js"></script>','',html)
        await page.goto('about:blank')
        await page.set_content(html,wait_until='domcontentloaded')
        await page.evaluate('''() => { window.fetch=async function(path,options={}){
          const result=await window.__testFetch(path,options.method||'GET',options.body||null);
          return new Response(result.text,{status:result.status,headers:{'Content-Type':'application/json'}});
        }; }''')
        await page.add_script_tag(content=(ROOT/'web'/'app.js').read_text())
        await page.wait_for_selector('.hero',timeout=10000)
        async def screenshot(name):
            await page.wait_for_timeout(120)
            target=ROOT/'docs'/'qa';target.mkdir(parents=True,exist_ok=True)
            file=target/(name+'.png');await page.screenshot(path=str(file),full_page=False)
            screens.append(file.name)
        await screenshot('overview-1366')
        await page.locator('#device-button').click()
        await page.wait_for_selector('[data-act="demo-connect"]')
        await page.locator('[data-act="demo-connect"]').click()
        await page.wait_for_timeout(450)
        assert 'DEMO' in await page.locator('#main-status').inner_text()
        await screenshot('overview-demo-1366')
        await page.locator('[data-act="run-self-test"]').click()
        await page.wait_for_selector('.modal')
        assert 'instrument self-test' in (await page.locator('.modal').inner_text()).lower()
        assert 'Demo simulator' in await page.locator('.modal').inner_text()
        await screenshot('self-test-demo-1366')
        await page.locator('[data-act="close-modal"]').first.click()
        await page.locator('[data-page="test"]').first.click()
        await page.wait_for_selector('#sample-name')
        await screenshot('test-start-1366')
        await page.locator('#sample-name').fill('Synthetic testing fluid')
        await page.locator('#sample-density').fill('1000')
        await page.locator('[data-act="create-sample"]').click()
        await page.wait_for_selector('[data-act="set-equilibrium"]',timeout=10000)
        await screenshot('test-step-zero-1366')
        await page.locator('[data-act="set-equilibrium"]').click()
        await page.wait_for_selector('[data-act="save-stretch"]',timeout=10000)
        await screenshot('test-step-stretch-1366')
        await page.locator('[data-act="save-stretch"]').click()
        await page.wait_for_selector('[data-act="start-capture"]',timeout=10000)
        await page.locator('[data-act="start-capture"]').click()
        await page.wait_for_selector('[data-act="next-release"]',timeout=20000)
        await screenshot('test-review-1366')
        await page.locator('[data-page="sensor"]').first.click()
        await page.wait_for_selector('#sensor-plot');await screenshot('sensor-1366')
        await page.locator('[data-page="library"]').first.click()
        await page.wait_for_selector('#library-search');await screenshot('library-1366')
        await page.locator('[data-page="simulation"]').first.click()
        await page.wait_for_selector('#sim-xplot');await page.wait_for_timeout(300);await screenshot('simulation-1366')
        await page.locator('[data-act="sim-run"]').click();await page.wait_for_timeout(400)
        await page.locator('[data-page="advanced"]').first.click();await screenshot('settings-1366')
        await page.locator('[data-page="history"]').first.click();await screenshot('history-1366')
        await page.locator('[data-act="resume-experiment"]').first.click()
        await page.wait_for_selector('[data-act="set-equilibrium"]',timeout=10000)
        assert 'Synthetic testing fluid' in await page.locator('#view').inner_text()
        await screenshot('resume-experiment-1366')
        await page.set_viewport_size({'width':1920,'height':1080})
        await page.locator('[data-page="home"]').first.click();await screenshot('overview-1920')
        print(json.dumps({'screens':screens,'js_errors':errors},indent=2))
        await browser.close()
        assert not errors,errors

if __name__=='__main__':asyncio.run(main())
