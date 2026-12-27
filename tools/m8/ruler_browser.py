"""Exercise M8.3C through the served UI in a fresh software-only profile."""
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools/m1'))
import browser_acceptance as harness


def exercise(page,url,port):
    from test_m8_ruler import measured,points,TRAIN,HOLD
    from app.m3 import repository as repo,ruler
    errors=[]
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    page.set_default_timeout(10000)
    sid=measured(odr='200')['id']
    other=measured(odr='200',magnet='other magnet')['id']
    points(sid,'training',TRAIN)
    points(sid,'training',TRAIN,session='other session')
    points(sid,'holdout',HOLD)
    group=next(g for g in ruler.sessions(repo.records(sid,'point')) if g['name']=='software fixture training')

    def send(op,success=True):
        with page.expect_response('**/api/calibration-hub/'+op) as result:
            page.click('[data-op='+op+']')
        assert result.value.ok==success,result.value.text()[:180]
        return result.value.json()

    page.goto(url+'/web/hub.html')
    page.select_option('#rig',sid)
    page.wait_for_function("()=>document.querySelector('#trainingSession').options.length===3")
    page.get_by_text('Build, validate and approve a revision',exact=True).click()
    assert 'training session' in send('build',False)['detail']
    page.select_option('#trainingSession',group['id'])
    v=send('build')
    assert len(v['training'])==5 and len(v['held'])==2
    page.wait_for_function("()=>document.querySelector('#revision').options.length===1")
    send('report')
    page.wait_for_selector('[data-op=approve]:enabled')
    summary=page.locator('[data-op=build]').locator('xpath=ancestor::details[1]').locator('.response').inner_text()
    assert 'uncertainty screen' in summary and '-25 to 25 mm' in summary and 'other session' not in summary
    send('approve')
    page.wait_for_function("id=>document.querySelector('#approvedRuler').textContent.includes(id)",arg=v['id'][:10])
    page.get_by_text('Measure and verify ruler positions',exact=True).click()
    page.fill('#fieldVector','-200,20,-30')
    result=send('position')
    assert abs(result['z_mm']+10)<.001 and result['revision']==v['id']
    page.fill('#fieldVector','520,-52,78')
    assert 'Extrapolation' in send('position',False)['detail']
    print('PASS explicit session, reviewed uncertainty and range, signed lookup and extrapolation refusal')

    page.goto(url+'/?campaign=known')
    page.wait_for_selector('#sample-apparatus')
    page.click('[data-mode-choice=advanced]')
    assert page.input_value('#sample-method')=='direct' and not page.is_visible('#sample-ruler')
    page.select_option('#sample-method','displacement')
    page.wait_for_selector('#sample-ruler')
    assert not page.input_value('#sample-ruler')
    page.select_option('#sample-ruler',v['id'])
    assert 'software fixture training' in page.locator('#sample-ruler').inner_text()
    page.select_option('#sample-apparatus',other)
    assert not page.input_value('#sample-ruler') and page.locator('#sample-ruler option').count()==1
    page.click('button.nav-link[data-page="sensor"]')
    page.wait_for_selector('#live-ruler')
    assert not page.input_value('#live-ruler') and page.locator('#live-ruler option').count()==2
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS raw default, explicit sample revision, reset on changed apparatus and opt-in live preview. Zero serial commands.')


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='vs-m83c-ruler-') as home:
        harness.exercise=exercise
        harness.run(Path(home))
