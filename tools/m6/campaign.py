"""Exercise real campaign controls with generated test receipts in a temporary database only."""
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools/m1'))
import browser_acceptance as harness


def exercise(page,url,port):
    from test_m3_calibration import geometry,run_fixture
    from app import storage
    from app.m3 import models
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.set_default_timeout(30000)
    sid=page.request.post(url+'/api/calibration-hub/setup',data=geometry()).json()['id']
    save=storage.save_trial

    def receipt(eid,source,meta,rows,features,analysis,*args):
        analysis.update(method='direct',quality_version='M6-test-only',automated_quality_passed=True)
        return save(eid,source,meta,rows,features,analysis,*args)

    # Prepare receipts only. All registrations, reviews and actions run through the served UI.
    runs=[]
    with patch.object(storage,'save_trial',receipt), patch.object(models,'register_run',lambda d:d):
        for i,x in enumerate([-1.5,-.5,.5,1.5]):
            runs.append(run_fixture(sid,'standard '+str(i),x,'training'))
        runs.append(run_fixture(sid,'blind A',-.25,'holdout','blind',day='2026-12-02'))
        runs.append(run_fixture(sid,'withheld B',.4,'holdout',day='2026-12-03'))
        sample=run_fixture(sid,'coded unknown',.2,'diagnostic','unknown')
        dry=run_fixture(sid,'dry fixture',0,'diagnostic','air')
    print('Software fixtures only. No real fluids or measurements.',flush=True)
    page.goto(url+'/web/hub.html')
    page.select_option('#rig',sid)
    page.wait_for_function("()=>document.querySelector('#exp').options.length===8")

    def expand(text):
        page.locator('summary').filter(has_text=text).first.click()

    def send(name):
        with page.expect_response('**/api/calibration-hub/'+name) as response:
            page.click('[data-op='+name+']')
        r=response.value
        assert r.ok, (name,r.text()[:300])
        page.wait_for_function("()=>![...document.querySelectorAll('.response')].some(x=>x.textContent==='Working…')")
        return r.json()

    def register(pair):
        eid,d=pair
        page.select_option('#exp',eid)
        page.select_option('#campaignRole',d['role'])
        for field,key in [('fluid','fluid'),('batch','batch'),('source','source'),('refT','reference_T'),('unc','u_cp')]:
            page.fill('#'+field,str(d[key]))
        page.fill('#truth',str(d['truth_cp']) if d['fluid']=='blind A' else '')
        result=send('register')
        assert result['archived']==5
        return result

    expand('Dry baseline')
    page.fill('#refT','25')
    assert send('water')['reference_cP']>0
    for row in runs[:4]:
        assert register(row)['eligible']==5
    expand('Build, validate')
    page.select_option('#method','empirical')
    assert not send('build')['metrics']['passed']
    send('report')
    assert page.locator('[data-op=approve]').is_disabled()
    print('PASS water lookup, four five-release standard campaigns and approval withheld without holdouts',flush=True)
    for row in runs[4:]:
        register(row)
    register(sample)
    candidate=send('build')
    assert candidate['metrics']['passed']
    send('report')
    assert page.locator('.check-results li').count()==2
    assert 'bias' in page.inner_text('.check-results')
    assert candidate['id'] not in page.inner_text('body')
    page.click('[data-mode-choice=advanced]')
    assert page.locator('.response details.advanced-only').first.is_visible()
    page.click('[data-mode-choice=guided]')
    send('approve')
    with page.expect_download() as bundle:
        send('export')
    page.locator('#bundleFile').set_input_files(dict(name='model.json',mimeType='application/json',
                                                buffer=bundle.value.path().read_bytes()))
    send('bundle')
    print('PASS independent and blind checks, readable metrics, explicit approval and bundle verification',flush=True)
    expand('Evaluate an unknown')
    page.select_option('#samples',sample[0])
    page.select_option('#inference','empirical')
    assert send('infer')['status']=='diagnostic estimate'
    path=url+'/api/experiments/'+sample[0]
    assert page.request.get(path).json()['completion']['viscosity_cP'] is None
    register(dry)
    page.select_option('#samples',sample[0])
    checked=send('infer')
    assert checked['status']=='validated physical measurement',checked['reason']
    result=page.request.get(path).json()['completion']
    assert result['viscosity_cP']==checked['candidate_cP'] and result['model_revision']==candidate['id']
    expand('Choose the next experiment')
    page.fill('#query','water')
    assert send('catalog')['total']>0
    page.goto(url+'/#results')
    page.select_option('#result-sample',sample[0])
    page.get_by_text('Empirical estimate',exact=False).first.wait_for()
    assert not errors,errors
    assert not port.commands
    print('PASS diagnostic withholding, dry baseline, active revision matched to result and catalog search. Software only.',flush=True)


if __name__=='__main__':
    harness.exercise=exercise
    with tempfile.TemporaryDirectory(prefix='vs-m6-campaign-') as tmp:
        harness.run(Path(tmp))
