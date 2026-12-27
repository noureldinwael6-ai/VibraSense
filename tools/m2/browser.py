"""Exercise the real served analysis UI in a disposable profile with no COM device."""
import json
import os
from pathlib import Path
import sys
import tempfile

BASE=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(BASE/'tools/m1'))
import browser_acceptance as harness


def exercise(page,url,port):
    errors=[]
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    page.on('console',lambda message:errors.append(message.text) if message.type=='error' else None)
    page.set_default_timeout(90000)
    def click(name):
        page.locator(f'[data-act="{name}"]:visible').first.click()
    def ready():
        page.wait_for_function("()=>document.querySelector('#m2-results tbody') || document.querySelector('#m2-status')?.innerText.includes('Analysis error')")
        assert 'Analysis error' not in page.inner_text('#m2-status'),page.inner_text('#m2-status')
        page.locator('#m2-results tbody').wait_for()
    def history():
        page.locator('button.nav-link[data-page="history"]').first.click()
    try:
        page.goto(url)
        history()
        click('analyse-example')
        ready()
        assert page.locator('#m2-results tbody tr').count()==2
        assert page.locator('#m2-signal').is_visible()
        print('PASS immutable synthetic preview and plots',flush=True)
        with page.expect_response(lambda res:res.url.endswith('/api/analysis') and res.request.method=='POST') as start:
            page.locator('[data-mode=full]').click()
        job=start.value.json()['id']
        with page.expect_response(lambda res:res.url.endswith('/'+job+'/cancel')) as stopped:
            click('analyse-stop')
        assert stopped.value.json()['status']=='cancelled'
        page.wait_for_function("()=>document.querySelector('#m2-status').innerText.includes('cancelled')")
        assert page.request.get(url+'/api/health').ok
        print('PASS stop and continued HTTP service',flush=True)
        page.locator('[data-mode=research]').click()
        ready()
        assert page.locator('#m2-results tbody tr').count()==19
        assert 'Physical viscosity withheld' in page.inner_text('#m2-results')
        page.select_option('#m2-loss-select',index=1)
        assert page.locator('#m2-loss').evaluate('(c)=>c.width>400 && c.height>100')
        for ext in ('json','svg'):
            with page.expect_download() as dl:
                page.locator(f'#m2-results a[href$="/{ext}"]').click()
            data=dl.value.path().read_bytes()
            if ext=='json':
                result=json.loads(data)
                assert not any(r['status']=='error' for r in result['rows'])
                assert result['physical_cP'] is None and result['source']=='synthetic'
                assert result['rows'][7]['range_cP'][1]>28
            else:
                assert data.startswith(b'<svg') and data.count(b'<path')==7
        if os.environ.get('M2_SCREENSHOT'):
            page.locator('#m2-loss').scroll_into_view_if_needed()
            page.screenshot(path=os.environ['M2_SCREENSHOT'])
        print('PASS 19 methods, SI profile, withholding, JSON and SVG downloads',flush=True)
        page.keyboard.press('Escape')
        page.select_option('#replay-file','water_batch1_fault')
        click('replay-water')
        click('analyse-record')
        ready()
        assert 'overflow' in page.inner_text('#m2-results').lower()
        assert not page.locator('#m2-signal').count()
        page.keyboard.press('Escape')
        print('PASS recorded water fault and no invented corrected trace',flush=True)
        page.locator('#device-button').click()
        click('demo-connect')
        page.wait_for_selector('#connect-port',state='hidden')
        page.locator('button.nav-link[data-page=test]').first.click()
        page.fill('#sample-density','998')
        click('create-sample')
        click('set-equilibrium')
        page.fill('#hold-stretch','12')
        click('save-stretch')
        click('start-capture')
        click('analyse-record')
        ready()
        assert 'demo' in page.inner_text('#m2-status')
        assert page.locator('#m2-signal').is_visible()
        page.locator('[data-mode=full]').click()
        ready()
        assert page.locator('#m2-results tbody tr').count()==13
        assert 'Valid temperature pair required' in page.inner_text('#m2-results')
        assert not errors,errors
        assert not port.commands
        print('PASS guided release review, demo identity and no page errors or serial writes')
    except Exception:
        print(page.inner_text('body')[-720:],errors)
        raise


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='m2-browser-') as home:
        harness.exercise=exercise
        harness.run(Path(home))
