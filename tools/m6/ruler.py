"""Read archival inputs, exercise remaining axial controls under a private software board."""
import base64
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools/m1'))
import browser_acceptance as harness


def exercise(page,url,port):
    from test_m3_calibration import geometry, imported
    from app import library
    from app.m3 import repository as repo
    faults=[]
    page.on('pageerror',lambda e:faults.append(str(e)))
    page.set_default_timeout(30000)
    page.set_viewport_size(dict(width=1366,height=768))
    measured=repo.measured_setup(geometry())['id']
    historical=repo.measured_setup(dict(geometry(),name='Overlap test',mount='archived fixture'))['id']
    repo.import_data(imported(measured,[90,100,115,135,155],'training'),True)
    repo.import_data(imported(measured,[105,145],'holdout'),True)
    archive=next(m for m in library.CATALOG if 'WORKING_ANCHORS_7' in m['filename'])
    points=library.measured_vectors(archive['id'])
    for role,zs in [('training',[90,130,165]),('validation',[100,145])]:
        upload=imported(historical,zs,role)
        rows=json.loads(base64.b64decode(upload['content']))
        for r in rows:
            pt=next(p for p in points if p['z']==r['z_mm'])
            r.update({k+'_raw':pt[k] for k in ('bx','by','bz')})
        upload['content']=base64.b64encode(repo.encode(rows).encode()).decode()
        repo.import_data(upload,True)

    def send(action,ok=True):
        with page.expect_response('**/api/calibration-hub/'+action) as result:
            page.click('[data-op='+action+']')
        assert result.value.ok==ok,(action,result.value.text()[:180])
        page.wait_for_function("()=>![...document.querySelectorAll('.response')].some(x=>x.textContent==='Working…')")
        return result.value.json()

    page.goto(url)
    page.click('#device-button')
    page.select_option('#connect-port','TEST_ONLY')
    page.click('[data-act=do-connect]')
    page.wait_for_selector('.modal',state='hidden')
    page.click('#main-nav a[href="/web/hub.html"]')
    page.select_option('#rig',measured)
    page.wait_for_function("()=>document.getElementById('status').innerText.includes('7 ruler points')")
    page.get_by_text('Build, validate and approve a revision',exact=True).click()
    send('build')
    send('report')
    send('approve')
    page.get_by_text('Measure and verify ruler positions',exact=True).click()
    page.fill('#fieldVector','2400, ,360')
    page.click('[data-op=position]')
    page.wait_for_selector('.response.failed')
    page.fill('#fieldVector','2400,-240,360')
    assert abs(send('position')['z_mm']-120)<.01
    print('PASS ruler review and approval, blank field component blocked, in-domain position on a software fixture',flush=True)
    page.fill('#session','software only')
    page.fill('#z','112')
    page.fill('#zu','0.1')
    page.select_option('#pointRole','validation')
    assert send('point')['z']==112
    assert len(port.threads)==1
    print('PASS saved simulated sensor snapshot as a validation point in the temporary profile, one serial owner',flush=True)
    page.select_option('#rig',historical)
    page.wait_for_function("()=>document.getElementById('status').innerText.includes('5 ruler points')")
    page.select_option('#historic',archive['id'])
    assert send('history')['transferable']
    assert 'Verify geometry' in send('transfer',False)['detail']
    page.check('#confirmGeometry')
    assert send('transfer')['available_positions_mm']==[110,120]
    assert not faults,faults
    print('PASS historical alignment, explicit geometry guard and separate transformed positions in the fixture',flush=True)


if __name__=='__main__':
    harness.exercise=exercise
    with tempfile.TemporaryDirectory(prefix='vs-m6-ruler-') as tmp:
        harness.run(Path(tmp))
