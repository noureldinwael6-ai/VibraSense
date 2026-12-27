"""Served Studio regression for controls off the five-release path."""
from pathlib import Path
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/m1'))
import browser_acceptance as harness


def exercise(page, url, port):
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('dialog', lambda d: d.accept())
    page.set_default_timeout(30000)
    page.set_viewport_size(dict(width=1366,height=768))

    def click(action):
        page.locator(f'[data-act="{action}"]:visible').first.click()

    def nav(name):
        page.click(f'button.nav-link[data-page="{name}"]')

    def close():
        page.wait_for_selector('.modal')
        page.keyboard.press('Escape')
        page.wait_for_selector('.modal',state='hidden')

    page.goto(url)
    page.wait_for_selector('.hero')
    page.click('#device-button')
    click('demo-connect')
    page.wait_for_selector('.hero [data-act=go-test]')
    nav('sensor')
    page.fill('#ruler-distance','100')
    page.select_option('#ruler-purpose','candidate')
    click('ruler-snapshot')
    page.wait_for_selector('[data-act=ruler-match]:enabled')
    assert page.input_value('#ruler-distance')=='100'
    assert page.input_value('#ruler-purpose')=='candidate'
    assert page.locator('[data-act=ruler-save]').is_disabled()
    click('ruler-match')
    close()
    click('go-library')
    click('profile-details')
    click('activate-profile')
    page.wait_for_function("()=>document.querySelector('#toast').innerText.includes('Confirm')")
    click('create-revision')
    page.wait_for_function("()=>document.querySelector('#toast').innerText.includes('candidate point')")
    close()
    click('compare-sources')
    click('evaluate-comparison')
    page.wait_for_selector('#compare-result .callout')
    close()
    print('PASS snapshot, retained ruler fields, Demo save block, profile guards and dataset comparison',flush=True)
    page.select_option('#library-category','measured')
    assert page.input_value('#library-category')=='measured'
    page.fill('#library-search','__absent__')
    page.press('#library-search','Enter')
    page.get_by_text('No datasets match.',exact=False).wait_for()
    page.fill('#library-search','')
    page.press('#library-search','Enter')
    click('preview-dataset')
    page.wait_for_selector('#dataset-geometry')
    with page.expect_download() as blob:
        page.locator('.modal a[href$="/csv"]').click()
    assert blob.value.path().stat().st_size>0
    page.fill('#dataset-geometry','disposable archive QA')
    click('import-dataset')
    page.wait_for_selector('.modal',state='hidden')
    print('PASS archive filters, empty result, original CSV and separate inactive candidate import',flush=True)
    nav('simulation')
    page.wait_for_function("()=>document.querySelector('#sim-xplot')?.width>300")
    click('sim-play')
    page.wait_for_function("()=>Number(document.querySelector('#sim-time').textContent)>0")
    click('sim-play')
    click('sim-restart')
    assert float(page.inner_text('#sim-time'))==0
    page.click('[data-mode-choice=advanced]')
    page.get_by_text('Advanced force-model parameters',exact=True).click()
    for key,val in dict(k=7,mass=.09,radius=14,rho=998,mu=12,amp=18,c0=.005,friction=.0003,drag=1.1,added=.5).items():
        page.fill('#sim-'+key,str(val))
    with page.expect_response('**/api/simulate') as r:
        click('sim-run')
    assert r.value.ok
    page.wait_for_function("()=>document.querySelector('#toast').innerText.includes('integrated')")
    assert float(page.input_value('#sim-mu'))==12
    print('PASS original simulation play, pause, reset, ten input controls and reintegration',flush=True)
    nav('advanced')
    click('lcd-preview')
    click('lcd-next')
    assert page.inner_text('#lcd-counter').startswith('2 /')
    click('lcd-prev')
    assert page.inner_text('#lcd-counter').startswith('1 /')
    close()
    click('show-verification')
    close()
    page.fill('#app-k','7.1')
    page.fill('#app-mass','0.1')
    page.fill('#app-radius','0.015')
    page.fill('#app-vessel','120')
    page.fill('#app-geometry','disposable prototype')
    click('save-apparatus')
    page.wait_for_function("()=>document.querySelector('#toast').innerText.includes('configuration saved')")
    click('backup-db')
    close()
    with page.expect_download() as backup:
        click('backup-full')
    with zipfile.ZipFile(backup.value.path()) as z:
        assert z.testzip() is None
    assert not errors,errors
    assert not port.commands
    print('PASS LCD preview, diagnostics, prototype settings, database and full backup with no device writes',flush=True)


if __name__ == '__main__':
    harness.exercise=exercise
    with tempfile.TemporaryDirectory(prefix='vs-m6-controls-') as tmp:
        harness.run(Path(tmp))
