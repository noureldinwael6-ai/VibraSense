"""Run on a local Studio installation with Chrome and Playwright. Uses a fresh demo profile."""
from pathlib import Path
import json
import os
import sys
import tempfile

root=Path(__file__).resolve().parents[2]
work=Path(tempfile.mkdtemp(prefix='vs-twin-check-'))
os.environ['VIBRASENSE_DATA_DIR']=str(work/'isolated')
os.environ['VIBRASENSE_OFFLINE']='1'
sys.path[:0]=[str(root),str(root/'studio')]
from playwright.sync_api import sync_playwright
from tools.m0 import live_demo
import numpy as np
from app import storage,twin
from app.bench import catalog
sys.path.insert(0,'studio/tests')
from test_m8_twin_waveform import save as trial
from test_bench import wave
def create_fixture(folder):
    storage.HOME=folder
    storage.init()
    c=twin.config(dict(seconds=10,compare='none'))
    signal=np.array(twin.run(c,lambda *_:None)['series'])[:,14:17]
    tid=trial(signal=signal,times=np.arange(1001)*10000)
    catalog.ingest(wave(),'sample.csv','unknown','measured-60g')
    return tid

def verify_ui(url,tid):
 with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True,args=['--disable-gpu','--disable-background-networking'])
    page=browser.new_page(viewport={'width':1440,'height':975})
    errors=[]
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    page.set_default_timeout(95000)
    try:
        page.goto(url+'/web/twin.html')
        page.wait_for_selector('#json')
        print('PASS first scenario',flush=True)
        def run():
            with page.expect_response(lambda resp:resp.url.endswith('/result') and '/api/twin/' in resp.url) as info:
                page.click('#run')
            data=info.value.json()
            page.wait_for_selector('#json')
            return data
        page.select_option('#recording',tid)
        page.fill('[name=rho]','1220')
        page.click('#matchSettings')
        page.wait_for_function("document.querySelector('#settingsNote').textContent.startsWith('Applied')")
        assert page.input_value('[name=rho]')=='998' and page.input_value('[name=seconds]')=='10'
        page.uncheck('#limited')
        r=run()
        assert r['search']['status']=='compared'
        assert page.locator('#matchSource option').count()==2
        assert page.locator('#matchRank option').count()==4
        page.select_option('#matchSource','bank')
        assert '8 s' in page.inner_text('#matchSupport')
        page.select_option('#matchRank','1')
        page.select_option('#matchAxis','4')
        page.locator('#time').press('Home')
        page.locator('#time').press('ArrowRight')
        assert page.locator('#matchPlot').get_attribute('data-cursor')=='0.01'
        for id in ['matchesCsv','json','waveformCsv']:
            with page.expect_download() as dl:page.click('#'+id)
            raw=dl.value.path().read_bytes()
            if id=='json':
                assert json.loads(raw)['search']['bank']['partial'] and len(raw)<50000
            else:
                assert len(raw.splitlines())==(9 if id=='matchesCsv' else 1002)
        print('PASS saved settings, bank, local solver, cursor, residual and 3 exports',flush=True)
        page.set_viewport_size(dict(width=390,height=844))
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        page.set_viewport_size(dict(width=1440,height=975))
        page.select_option('#recording','')
        for id,value in [('lateral_x_mm','3'),('lateral_y_mm','2'),('orientation_peak_deg','15')]:
            loc=page.locator('#mag-'+id)
            loc.evaluate("e=>{for(let p=e.parentElement;p;p=p.parentElement)if(p.tagName==='DETAILS')p.open=true}")
            loc.fill(value)
        r=run()
        assert not page.is_visible('#simulationMatches')
        page.select_option('#metric','moving')
        assert 'rotating magnet' in page.inner_text('#legend')
        page.click('#orbit')
        page.locator('#time').evaluate("s=>{s.value=25;s.dispatchEvent(new Event('input',{bubbles:true}))}")
        view=page.locator('#view')
        assert np.allclose(json.loads(view.get_attribute('data-lateral')),[3,2])
        p=r['series'][25]
        assert abs(float(view.get_attribute('data-distance'))-p[r['columns'].index('lateral_distance_mm')])<1e-8
        v=np.array(r['magnetic']['moment_direction_world'])
        i='XYZ'.index(r['config']['magnetic']['orientation_axis'])
        from app.vector_field import rotation
        assert np.allclose(json.loads(view.get_attribute('data-moment')),rotation(i,15)@v)
        page.click('#section')
        assert np.allclose(json.loads(view.get_attribute('data-lateral')),[3,2])
        assert len(errors)==0,errors
        print('PASS narrow layout, 2D and 3D coordinates, distance, rotation and moving field',flush=True)
        # Pause only the response delivery in this isolated test page. The server computes the real report.
        page.add_init_script("""const send=window.fetch.bind(window);
          window.fetch=async(...args)=>{
            const v=await send(...args);
            if(v.url.endsWith('/api/bench/result'))await new Promise(done=>window.resumeResult=done);
            return v;
          }""")
        page.goto(url+'/web/bench.html')
        page.wait_for_function("typeof window.resumeResult==='function'")
        page.locator('#file').focus()
        page.evaluate("window.resumeResult()")
        page.wait_for_selector('#unified')
        assert page.is_visible('#file')
        assert page.locator('.d-panel').count()==1
        assert not errors,errors
        print('PASS late report does not close import during file selection. Chrome',browser.version,flush=True)
        return browser.version
    except Exception:
        print(errors[:3],page.inner_text('#status')[:190],flush=True)
        page.screenshot(path=work/'failed.png')
        raise
    finally:browser.close()

if __name__=='__main__':
    if len(sys.argv)>1:
        live_demo.WORK=Path(sys.argv[1]).resolve(strict=True)
        os.environ.pop('VIBRASENSE_SOURCE',None)
    else:
        os.environ['VIBRASENSE_SOURCE']='1'
    folder=work/'profile'
    tid=create_fixture(folder)
    with live_demo.server(folder,work/'run.log') as (url,env):
        verify_ui(url,tid)
