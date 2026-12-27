"""Run Studio's RAW1 controls on loopback. Never enumerate or open physical ports."""
import csv
import json
import math
import zipfile
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools/m1'))
import browser_acceptance as harness
import m1_port
from raw1_port import RawPort


def exercise(page,url,port):
    from app.device import DEVICE
    try:
        check_controls(page,url,port)
    finally:
        # Release this process's simulated receiver even after a browser assertion.
        if DEVICE.raw_active:
            DEVICE.stop.set()
        DEVICE.owner.shutdown(wait=True)


def check_controls(page,url,port):
    errors=[]
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    page.set_default_timeout(25000)
    page.goto(url)
    page.click('#device-button')
    page.select_option('#connect-port','TEST_ONLY')
    page.locator('[data-act="do-connect"]:visible').first.click()
    page.wait_for_selector('#connect-port',state='hidden')
    page.locator('button.nav-link[data-page="sensor"]').first.click()
    port.auto=10
    port.faults['PULL']=['','offline']
    page.click('[data-act="raw-options"]')
    page.fill('#raw-duration','120')
    page.fill('#raw-before','0.5')
    page.fill('#raw-after','1')
    page.click('[data-act="raw-options-save"]')
    page.wait_for_selector('#raw-panel:has-text("120 s max")')
    page.click('[data-act="raw-start"]')
    page.wait_for_selector('[data-act="raw-resume"]:enabled')
    assert port.first==10 and port.mode=='LIVE'
    page.click('[data-act="raw-archives"]')
    page.wait_for_selector('a[href$="partial=true"]')
    page.click('.modal [data-act="preprocess"]')
    page.wait_for_selector('.recovery:has-text("Recording · incomplete")')
    assert 'Frequency · Withheld' in page.inner_text('.recovery')
    assert port.first==10 and port.starts==1 and port.mode=='LIVE'
    print('PASS reviewed an interrupted prefix with an unknown tail and no unsupported frequency before resume')
    page.keyboard.press('Escape')
    port.auto=0
    # The faulted PULL can have produced unacknowledged samples before throwing.
    port.produce(40-len(port.rows))
    assert len(port.rows)==40
    page.click('[data-act="raw-resume"]')
    page.wait_for_selector('[data-act="raw-stop"]')
    page.reload()
    page.wait_for_selector('[data-act="raw-stop"]')
    assert port.starts==1
    print('PASS start with no holds, interruption, reattach and page reload, one start',flush=True)
    for marker,x in [('mark-eq',25000),('mark-hold',26000),('mark-negative',24000),('mark-release',None)]:
        if x is not None:
            for i in range(100):
                port.tick=(port.tick+10000)&0xffffffff
                port.rows.append((port.tick,x+i%3,200,-50,1,1))
            page.wait_for_selector(f'#raw-panel:has-text("{len(port.rows)} observations saved")')
        with page.expect_response(lambda response:response.url.endswith('/raw/mark')) as response:
            page.click(f'[data-act="{marker}"]')
        assert response.value.ok
    page.click('#raw-panel [data-act="ref-review"]')
    page.wait_for_selector('.modal:has-text("Negative hold · rows 240–339 · provisional")')
    text=page.inner_text('.modal').casefold()
    assert 'positive hold · rows 140–239' in text and 'comparison equilibrium' in text,text
    assert page.locator('.modal svg path').count()==3
    page.fill('#ref-first','245')
    page.fill('#ref-last','324')
    page.fill('#ref-mm','10')
    page.click('[data-act="ref-preview"]')
    page.wait_for_selector('.modal:has-text("Rows 245–324 · counts")')
    page.click('[data-act="ref-save"]')
    page.wait_for_selector('.modal:has-text("Negative hold · rows 245–324")')
    detail=page.inner_text('.modal')
    assert 'counts/mm' in detail and port.mode=='LIVE' and port.starts==1,detail
    assert page.locator('.modal').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    page.keyboard.press('Escape')
    print('PASS strong equilibrium, both hold signs, trace preview and live correction without a restart')
    for i in range(160):
        port.tick=(port.tick+10000)&0xffffffff
        port.rows.append((port.tick,round(25000-1000*math.exp(-i/30)),200,-50,1,1))
    page.wait_for_selector('#raw-panel:has-text("500 observations saved")')
    page.click('[data-act="raw-stop"]')
    page.wait_for_selector('#raw-panel a[download]')
    page.wait_for_selector('#raw-panel:has-text("Suggested onset")')
    page.click('#raw-panel [data-act="release-review"]')
    page.wait_for_selector('.modal:has-text("Onset bracket")')
    detail=page.inner_text('.modal')
    assert '0.5 s before' in detail and 'Last saved row 339' in detail and 'matches the reviewed hold' in detail,detail
    page.fill('#release-row','340')
    page.click('[data-act="release-preview"]')
    page.wait_for_selector('.modal:has-text("Dashed line · row 340")')
    page.click('[data-act="release-save"]')
    page.wait_for_selector('.modal:has-text("Reviewed release · row 340")')
    page.click('.modal [data-act="preprocess"]')
    page.wait_for_selector('.preprocessing:has-text("Release row 340")')
    page.wait_for_selector('.method-selection:has-text("Quick magnetic analysis")')
    assert not page.locator('.method-selection summary').is_visible()
    with page.expect_download() as processed:
        page.click('.preprocessing a[download]')
    with zipfile.ZipFile(processed.value.path()) as z:
        manifest=json.loads(z.read('manifest.json'))
        assert manifest['release_row']==340 and manifest['source']['release_source']=='reviewed'
        assert manifest['recovery']['qualified'] is False
        assert manifest['selection']['mode']=='quick' and not manifest['selection']['qualified']
        assert manifest['recovery']['results']['dynamic_viscosity']['value'] is None
        assert 'magnetic_turn' in z.read('processed.csv').splitlines()[0].decode()
        assert len(z.read('processed.csv').splitlines())==len(port.rows)+1
        original=z.read('raw.csv')
    assert page.locator('.modal').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    page.keyboard.press('Escape')
    print('PASS recording options, automatic onset, manual boundary, XYZ preview and retrospective correction')
    with page.expect_download() as download:
        page.click('#raw-panel a[download]')
    assert original==download.value.path().read_bytes()
    print('PASS reviewed release, preprocessing masks, row count and byte-identical original CSV in export')
    with download.value.path().open() as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==len(port.rows)>=40 and port.mode=='SAVED'
    assert [int(r['index']) for r in rows]==list(range(len(rows)))
    assert [int(r['micros_u32']) for r in rows]==[r[0] for r in port.rows]
    assert 'timing flags' in page.inner_text('#raw-panel')
    with page.expect_download() as package:
        page.click('#raw-panel a[href$="bundle"]')
    with zipfile.ZipFile(package.value.path()) as z:
        assert z.testzip() is None
        events=[json.loads(line) for line in z.read('events.jsonl').splitlines()]
        assert [e['label'] for e in events if e['kind']=='operator']==['EQUILIBRIUM','HOLD','HOLD','RELEASE','HOLD']
    print('PASS interrupted archive visible, EQ/hold/release markers and sealed evidence ZIP')
    page.click('[data-act="raw-archives"]')
    page.click('.modal [data-act="ref-review"]')
    page.fill('#ref-first','250')
    page.click('[data-act="ref-save"]')
    page.wait_for_selector('.modal:has-text("Negative hold · rows 250–324")')
    page.keyboard.press('Escape')
    page.reload()
    page.click('[data-act="raw-archives"]')
    page.click('.modal [data-act="release-review"]')
    page.wait_for_selector('.modal:has-text("Reviewed release · row 340")')
    page.click('[data-act="release-none"]')
    page.wait_for_selector('.modal:has-text("Reviewed · no reliable release")')
    assert 'Reviewed row 340' in page.inner_text('.modal')
    page.keyboard.press('Escape')
    print('PASS release correction after reload, explicit rejection and preserved earlier decision')
    page.click('#raw-panel [data-act="ref-review"]')
    page.wait_for_selector('.modal:has-text("revised after saving")')
    assert page.locator('.modal [data-act="ref-inspect"]').count()==5
    page.locator('.modal [data-act="ref-inspect"]').last.click()
    page.wait_for_selector('.modal:has-text("Rows 40–139 · counts")')
    page.keyboard.press('Escape')
    print('PASS archived revision persists across reload, original equilibrium still selectable')
    page.click('#sensor-check')
    page.wait_for_selector('.modal:has-text("Recording 1 · observed rates")')
    detail=page.locator('.modal').inner_text()
    assert 'Recording 1 · timing' in detail and '30.00 ms' in detail
    assert 'cannot separate status and axis failures' in detail
    assert 'electrical fault is only a possibility' in detail
    assert port.starts==1 and port.mode=='SAVED'
    page.keyboard.press('Escape')
    print('PASS read-only sensor check shows measured rates, gap and legacy read-error limits')
    assert not errors, errors
    assert len(port.threads)==1
    print('PASS stop, flags, verified download and exact sequence, single owner, no page errors')
    print(json.dumps({'rows':len(rows),'end_reason':port.why,'starts':port.starts}))
    guided_run(page,port)
    assert not errors and len(port.threads)==1, errors


def guided_run(page,port):
    def act(name):
        page.locator(f'[data-act="{name}"]:visible').first.click()

    def append(n,x):
        for i in range(n):
            port.tick=(port.tick+10000)&0xffffffff
            port.rows.append((port.tick,round(x(i) if callable(x) else x),200,-50,1,1))
        page.wait_for_selector(f'#raw-panel:has-text("{len(port.rows)} observations saved")')

    page.locator('button.nav-link[data-page="test"]').first.click()
    page.fill('#sample-name','Workflow liquid')
    page.fill('#sample-density','984.25')
    page.select_option('#sample-apparatus','prototype-1')
    page.select_option('#post-seconds','10')
    act('flow-create')
    page.wait_for_selector('#flow-prompt:has-text("Let the ball settle")')
    assert port.starts==2
    append(8,25000)
    act('mark-eq')
    page.wait_for_selector('#flow-prompt:has-text("Measure the initial stretch")')
    page.reload()
    page.wait_for_selector('#flow-prompt:has-text("Measure the initial stretch")')
    page.fill('#flow-mm','12.3')
    append(100,26000)
    act('mark-hold')
    page.wait_for_selector('#flow-prompt:has-text("Hold the ball steady")')
    for _ in range(10):
        append(10,26000)
        if page.locator('[data-act="flow-cue"]').is_enabled():
            break
    act('flow-cue')
    page.wait_for_selector('.flow-cue:has-text("Release gently now")',timeout=2500)
    act('mark-release')
    page.wait_for_selector('#flow-prompt:has-text("Record the damping motion")')
    append(175,lambda i:25000+1000*math.exp(-i/30))
    act('raw-stop')
    page.wait_for_selector('#raw-panel [data-act="flow-review"]')
    act('flow-review')
    page.wait_for_selector('.modal:has-text("Recording review")')
    detail=page.inner_text('.modal')
    assert 'Workflow liquid' in detail and '12.3 mm' in detail and 'Manual release' in detail,detail
    assert 'unavailable' in detail and '984.25' in detail,detail
    page.click('.modal [data-act="preprocess"]')
    page.wait_for_selector('.preprocessing:has-text("Trial decisions stay unchanged")')
    page.keyboard.press('Escape')
    print('PASS guided sample, 8-row equilibrium, live reload, measured hold, cue, manual release and review')
    act('flow-repeat')
    page.wait_for_selector('#flow-prompt:has-text("Let the ball settle")')
    assert port.starts==3 and page.input_value('#flow-mm')==''
    append(20,24000)
    act('raw-stop')
    page.wait_for_selector('#raw-panel [data-act="flow-review"]')
    act('raw-archives')
    page.wait_for_selector('.modal:has-text("Workflow liquid")')
    assert page.locator('.modal [data-act="flow-review"]').count()==2
    page.keyboard.press('Escape')
    print('PASS repeat uses fresh marks and preserves both named archives')
    page.click('[data-mode-choice="advanced"]')
    page.locator('button.nav-link[data-page="history"]').first.click()
    page.click('[data-act="replay-water"]')
    page.click('.modal [data-act="preprocess"]')
    page.wait_for_selector('.preprocessing:has-text("Static references unavailable")')
    page.wait_for_selector('.recovery:has-text("What can be recovered?")')
    assert 'Kinematic viscosity · Withheld' in page.inner_text('.recovery')
    page.click('.method-selection summary')
    before=page.inner_text('.recovery')
    refine=page.locator('[data-act="refine-signal"]')
    key=refine.get_attribute('data-quick')
    refine.click()
    page.wait_for_selector('.method-selection:has-text("Advanced magnetic analysis")')
    panel=page.inner_text('.method-selection')
    assert 'Damped sinusoid · rejected' in panel and 'residuals' in panel
    assert 'Observed turns · selected' in panel and 'condition number' in panel
    assert page.inner_text('.recovery')==before
    with page.expect_download() as advanced:
        page.click('.preprocessing a[download]')
    with zipfile.ZipFile(advanced.value.path()) as z:
        manifest=json.loads(z.read('manifest.json'))
        assert manifest['quick_id']==key and manifest['review_id']!=key
        assert manifest['selection']['mode']=='advanced' and not manifest['selection']['qualified']
        assert manifest['selection']['selected']=='Observed turns'
    print('PASS Advanced comparison, residual-based rejection, unchanged recovery and refined ZIP')
    assert page.locator('.modal').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    print('PASS guided and archived water preprocessing previews without page errors')


if __name__=='__main__':
    harness.exercise=exercise
    m1_port.BufferedPort=RawPort
    with tempfile.TemporaryDirectory(prefix='vs-m81b-') as tmp:
        harness.run(Path(tmp))
