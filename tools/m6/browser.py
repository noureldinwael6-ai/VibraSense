"""First-use walkthrough on served Studio with an isolated profile and synthetic measurements."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/m1'))
import browser_acceptance as harness


def exercise(page, url, port):
    from test_m3_calibration import geometry
    output = Path(os.environ.get('M6_SCREENSHOTS', ROOT / '.work/m6-screens'))
    output.mkdir(parents=True, exist_ok=True)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('dialog', lambda d: d.accept())
    page.set_default_timeout(60000)
    page.set_default_navigation_timeout(90000)
    page.set_viewport_size(dict(width=1366, height=768))

    def shot(name):
        page.screenshot(path=output / (name+'.png'), animations='disabled')

    def fit():
        overflow = page.evaluate("""() => {
          const w=document.documentElement.clientWidth;
          return [...document.querySelectorAll('button,input,select,textarea,canvas,a')].filter(e=>{
            const b=e.getBoundingClientRect();
            return b.width && (b.right>w+1 || b.left< -1) && !e.closest('.table-wrap');
          }).map(e=>e.id||e.innerText||e.tagName)
        }""")
        assert not overflow, (page.url, overflow)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'), page.url

    def action(name):
        return page.locator(f'[data-act="{name}"]:visible').first

    def click(name):
        action(name).click()

    def nav(name):
        if page.locator('#mobile-menu').is_visible():
            page.click('#mobile-menu')
        page.click(f'button.nav-link[data-page="{name}"]')
        page.wait_for_function("name=>document.querySelector('button.nav-link.active')?.dataset.page===name", arg=name)

    def mode(name):
        page.click(f'[data-mode-choice={name}]')
        assert page.locator(f'[data-mode-choice={name}]').get_attribute('aria-pressed') == 'true'

    page.goto(url)
    page.wait_for_selector('.hero')
    fit()
    shot('01-overview')
    nav('results')
    page.get_by_text('No saved samples', exact=True).wait_for()
    nav('test')
    assert action('create-sample').is_disabled()
    assert page.locator('#post-seconds').is_disabled()
    assert page.locator('#sample-method').is_hidden()
    mode('advanced')
    page.select_option('#sample-method','displacement')
    page.select_option('#sample-trials','3')
    mode('guided')
    assert page.locator('#sample-method').is_visible()
    page.select_option('#sample-method','direct')
    page.select_option('#sample-trials','5')
    nav('advanced')
    mode('advanced')
    page.wait_for_selector('.field-guide')
    page.reload()
    page.wait_for_selector('.field-guide')
    mode('guided')
    nav('home')
    page.locator('.hero button').press('Enter')
    page.wait_for_selector('.modal')
    page.keyboard.press('Shift+Tab')
    assert page.evaluate("document.activeElement.closest('.modal')!==null")
    page.keyboard.press('Escape')
    assert page.evaluate("document.activeElement.matches('.hero button')")
    print('PASS onboarding, disconnected safeguards, optional settings, keyboard and mode persistence', flush=True)
    page.locator('.hero button').click()
    click('demo-connect')
    page.wait_for_selector('.hero [data-act=go-test]')
    click('run-self-test')
    page.wait_for_selector('.modal')
    page.keyboard.press('Escape')
    nav('sensor')
    page.wait_for_function("()=>document.querySelector('[data-read=bx]')?.innerText!=='—'")
    def stale(route):
        reply = route.fetch()
        info = reply.json()
        info['status_age_s'] = 8
        route.fulfill(response=reply, json=info)
    page.route('**/api/status', stale)
    page.wait_for_function("()=>document.querySelector('#main-status').innerText.includes('Stale')")
    for key in ('bx','by','bz','temp'):
        assert page.inner_text(f'[data-read={key}]') == '—'
    page.unroute('**/api/status', stale)
    page.wait_for_function("()=>document.querySelector('#main-status').innerText.includes('XYZ ready')")
    nav('home')
    click('go-test')
    click('create-sample')
    assert page.evaluate("document.activeElement.id==='sample-density'")
    page.fill('#sample-name','Practice · sample A')
    page.fill('#sample-density','1000')
    page.select_option('#post-seconds','10')
    page.select_option('#reference-mode','enhanced')
    click('create-sample')
    page.get_by_text('0/5 practice releases',exact=False).wait_for()
    print('PASS self-test, stale reading suppression and recovery, sample checks and 0/5',flush=True)
    for i in range(5):
        click('set-equilibrium')
        page.wait_for_selector('[data-phase=negative]')
        if i==0:
            fit()
            shot('02-reference')
        click('save-negative')
        page.wait_for_selector('[data-phase=rest]')
        click('return-zero')
        page.wait_for_selector('[data-phase=stretch]')
        click('save-stretch')
        page.wait_for_selector('[data-phase=release]')
        click('start-capture')
        page.get_by_text(f'{i+1}/5 practice releases',exact=False).wait_for()
        if i==1:
            page.reload()
            page.wait_for_selector('#sample-name')
            nav('history')
            click('resume-experiment')
        elif i<4:
            click('next-release')
    report = page.locator('.release-report')
    report.wait_for()
    assert '0 physical accepted' in report.inner_text()
    assert '5 releases' in report.inner_text()
    assert page.locator('.repeat-table tbody tr').count() >= 3
    print('PASS five enhanced Demo releases with reload, resume, comparable features and physical withholding', flush=True)
    click('show-experiment')
    report.wait_for()
    nav('known')
    page.fill('#sample-name','Practice · reference B')
    page.fill('#sample-density','998')
    page.fill('#reference-cp','1')
    page.fill('#reference-source','Synthetic QA only')
    click('create-sample')
    page.get_by_text('0/5 practice releases',exact=False).wait_for()
    nav('results')
    page.wait_for_selector('#result-sample')
    page.select_option('#result-sample',index=0)
    page.get_by_text('No captures yet.',exact=False).wait_for()
    page.select_option('#result-sample',index=1)
    page.wait_for_selector('.repeat-table')
    page.locator('.repeat-table').first.scroll_into_view_if_needed()
    shot('03-report')
    with page.expect_download() as dl:
        click('export-focused')
    with zipfile.ZipFile(dl.value.path()) as z:
        assert z.testzip() is None
        data = json.loads(z.read('experiment_summary.json'))
        assert data['practice_completed']==5 and data['accepted']==0
        assert not data['complete'] and data['completion']['viscosity_cP'] is None
        assert 'Demo' in z.read('report.html').decode()
        assert len(z.read('trial_features.csv').splitlines())==6
        assert b'cv_percent' in z.read('repeatability.csv')
        assert b'withheld' in z.read('result.csv') and b'scientific_source' in z.read('result.csv')
        for trial in data['trials']:
            for ref in trial['exported_evidence'].values():
                assert hashlib.sha256(z.read(ref['path'])).hexdigest()==ref['sha256']
    print('PASS exported report, CSV, JSON, five raw and five processed digests and ZIP integrity', flush=True)
    nav('scientist')
    click('analyse-record')
    page.wait_for_selector('#trace-style')
    traces = set()
    for view in ('raw','filtered','compare','unfiltered','overlay'):
        page.select_option('#trace-style',view)
        traces.add(page.locator('#m2-signal').evaluate('c=>c.toDataURL()'))
    assert len(traces)==5
    page.locator('vs-scientist').get_by_role('button',name='Explain my result',exact=True).click()
    page.wait_for_selector('vs-scientist article')
    page.keyboard.press('Escape')
    print('PASS Results and AI entry, five distinct display filters and bound assistant',flush=True)
    page.click('#device-button')
    click('do-disconnect')
    page.wait_for_selector('.modal', state='hidden')
    page.set_viewport_size(dict(width=375,height=730))
    for screen,selector in [('home','.hero'),('test','#sample-density'),('known','#reference-cp'),
                            ('sensor','#sensor-plot'),('history','#replay-file'),('library','#library-search'),
                            ('advanced','#app-k'),('results','#result-sample'),('scientist','#result-sample')]:
        nav(screen)
        page.wait_for_selector(selector)
        fit()
        if screen=='home':
            shot('04-mobile')
    page.locator('#mobile-menu').click()
    page.keyboard.press('Escape')
    assert page.locator('#main-nav').is_hidden()
    print('PASS 375 px navigation and viewport bounds across nine screens',flush=True)
    setup = page.request.post(url+'/api/calibration-hub/setup',data=geometry())
    assert setup.ok
    page.click('#mobile-menu')
    page.locator('#main-nav a[href="/web/hub.html"]').click()
    page.select_option('#rig',setup.json()['id'])
    page.get_by_text('Import evidence',exact=True).click()
    page.locator('#archive').set_input_files(dict(name='invalid.json',mimeType='application/json',buffer=b'{bad'))
    page.click('[data-op=preview]')
    page.wait_for_selector('.response.failed')
    assert page.locator('[data-op=import]').is_disabled()
    fit()
    page.locator('nav.tool-nav a[href="/#home"]').click()
    page.wait_for_selector('.hero')
    page.reload()
    page.wait_for_selector('.hero')
    assert not errors,errors
    assert not port.commands
    print('PASS invalid import, blocked commit, cross-page navigation and reload without JS errors or serial writes',flush=True)


if __name__=='__main__':
    harness.exercise = exercise
    with tempfile.TemporaryDirectory(prefix='vs-m6-') as tmp:
        harness.run(Path(tmp))
