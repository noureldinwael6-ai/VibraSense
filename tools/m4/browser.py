"""Served simulation acceptance and screenshots from the actual Studio entry point."""
import csv
import gc
import io
import json
import os
from pathlib import Path
import sys
import tempfile

BASE=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(BASE/'tools/m1'))
import browser_acceptance as harness

def exercise(page,url,port):
    failures=[]
    page.on('pageerror',lambda e:failures.append(str(e)))
    page.set_default_timeout(90000)
    from test_m3_calibration import geometry
    fixture=page.request.post(url+'/api/calibration-hub/setup',data=geometry())
    assert fixture.ok,fixture.text()
    page.goto(url)
    page.locator('.nav-link[data-page=simulation]').click()
    page.locator('a[href="/web/twin.html"]').click()
    page.wait_for_function("()=>document.querySelector('#status').textContent && !document.querySelector('#run').disabled")
    assert page.locator('#csv').is_visible(),page.inner_text('#status')
    assert 'Illustrative geometry' in page.inner_text('#diagnostics')
    page.locator('#time').fill('212')
    x=page.locator('#view').get_attribute('data-x')
    t=page.locator('#view').get_attribute('data-time')
    assert t==page.locator('#plot').get_attribute('data-cursor')
    assert x==page.locator('#plot').get_attribute('data-value')
    with page.expect_download() as dl:page.locator('#csv').click()
    preview=list(csv.DictReader(io.StringIO(dl.value.path().read_text())))
    assert float(preview[212]['time_s'])==float(t) and float(preview[212]['x_mm'])==float(x)
    screenshots=Path(os.environ.get('M4_SCREENSHOTS',BASE/'.work'))
    page.locator('#apparatus').scroll_into_view_if_needed()
    screenshots.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=screenshots/'twin-2d.png',full_page=True)
    page.locator('#orbit').click()
    before=page.locator('#view').evaluate('c=>c.toDataURL()')
    page.locator('#view').press('ArrowRight')
    assert before!=page.locator('#view').evaluate('c=>c.toDataURL()')
    assert page.locator('#view').get_attribute('data-x')==x
    assert page.locator('#view').get_attribute('data-time')==t
    page.locator('#view').evaluate('view=>view.blur()')
    page.screenshot(path=screenshots/'twin-3d.png',full_page=True)
    before=page.locator('#view').evaluate('c=>c.toDataURL()')
    page.locator('#zoom').fill('1.2')
    assert before!=page.locator('#view').evaluate('c=>c.toDataURL()')
    page.select_option('#speed','2')
    page.locator('#play').click()
    page.wait_for_function("(t)=>document.querySelector('#view').dataset.time!==t",arg=t)
    page.locator('#play').click()
    page.locator('#reset').click()
    assert page.locator('#view').get_attribute('data-time')=='0'
    page.locator('#plan').click()
    page.wait_for_function("()=>document.querySelector('#planResult').innerText.includes('nats')")
    assert 'lower log-viscosity SD' in page.inner_text('#planResult')
    page.select_option('#metric','loss')
    assert 'Mean squared mismatch' in page.inner_text('#legend')
    print('PASS Studio entry, 2D and orbit share exact frame, keyboard camera, play, reset, compatibility and experiment designer')
    page.select_option('#setup',fixture.json()['id'])
    mass=page.locator('[name=mass_g]')
    assert mass.is_disabled() and float(mass.input_value())==25
    page.select_option('#setup','')
    assert mass.is_enabled() and float(mass.input_value())==51.5
    page.locator('[name=water]').check()
    assert page.locator('[name=cp]').is_disabled()
    page.locator('[name=water]').uncheck()
    assert page.locator('[name=cp]').input_value()=='10'
    print('PASS measured setup values, manual input recovery, water switch, camera zoom and CSV parity at frame 212')
    page.select_option('#recording','water_batch1_fault')
    page.check('#limited')
    page.locator('#run').click()
    page.wait_for_function("()=>!document.querySelector('#run').disabled")
    assert page.locator('#csv').is_visible(),page.inner_text('#status')
    assert page.locator('#orbit').is_disabled()
    assert page.locator('#section').get_attribute('aria-pressed')=='true'
    page.select_option('#metric','field')
    assert 'right axis recorded counts' in page.inner_text('#legend')
    assert 'Replay Z' in page.inner_text('#legend') and 'Simulated X' in page.inner_text('#legend')
    page.select_option('#metric','recorded')
    assert 'archived XYZ counts' in page.inner_text('#legend')
    with page.expect_download() as dl:page.locator('#csv').click()
    rows=list(csv.DictReader(io.StringIO(dl.value.path().read_text())))
    assert len(rows)>2000 and abs(float(rows[0]['x_mm'])-12)<.0001
    with page.expect_download() as dl:page.locator('#json').click()
    saved=dl.value.path().read_bytes()
    assert json.loads(saved)['config']['memory_limited'] and len(json.loads(saved)['replay_sha256'])==64
    page.locator('#restore').set_input_files(dict(name='scenario.json',mimeType='application/json',buffer=saved))
    page.wait_for_function("()=>document.querySelector('#status').innerText.includes('Scenario loaded')")
    page.add_init_script('''
        Object.defineProperty(navigator,'deviceMemory',{value:2});
        const original=HTMLCanvasElement.prototype.getContext;
        HTMLCanvasElement.prototype.getContext=function(name,...args){
            if(name.includes('webgl'))return null;
            return original.call(this,name,...args);
        };
    ''')
    page.reload()
    page.wait_for_function("()=>document.querySelector('#csv').href && !document.querySelector('#run').disabled")
    assert page.locator('#limited').is_checked() and page.locator('#orbit').is_disabled()
    assert page.locator('#plan').is_disabled() and page.locator('#view').get_attribute('data-time')=='0'
    assert page.locator('#view').evaluate('v=>v.getContext("webgl")===null')
    assert not port.commands and not failures,failures
    print('PASS archived count overlay, recorded fault replay, simulated 2 GB/no WebGL fallback, complete CSV, JSON round trip, zero serial commands and page errors')

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='vs-m4-browser-') as home:
        harness.exercise=exercise
        try:
            harness.run(Path(home))
        finally:
            # Release Windows memory maps before removing this disposable profile.
            from app.m3 import virtual
            virtual.mapped.cache_clear()
            gc.collect()
