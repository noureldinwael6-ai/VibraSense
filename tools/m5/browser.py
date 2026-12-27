"""M5 integration through Studio, analysis modal, simulation and calibration hub."""
import asyncio
import gc
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/m1'))
import browser_acceptance as harness


def exercise(page, url, port):
    from app.m5 import runtime
    from test_m3_calibration import geometry
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.set_default_timeout(120000)
    panel = page.locator('vs-scientist')
    def ask(label):
        panel.get_by_role('button', name=label, exact=True).click()
        page.wait_for_function("()=>document.querySelector('vs-scientist form button[type=button]').disabled")
        return panel.locator('article').last.inner_text()
    page.goto(url)
    page.locator('button.nav-link[data-page=history]').first.click()
    page.locator('[data-act=analyse-example]').click()
    assert 'Physical viscosity withheld' in ask('Explain my result')
    assert 'stroke units' in panel.inner_text()
    assert 'Refitted field response' in ask('Refit field response')
    assert 'Full analysis' in ask('Compare mathematical models')
    panel.locator('form input').fill('Which reports explain viscosity and damping?')
    answer = ask('Ask')
    assert 'Magnetic decay' in answer and '.pdf' in answer
    panel.locator('article').last.locator('details').first.locator('summary').click()
    assert panel.locator('article').last.locator('blockquote').first.inner_text()
    with page.expect_download() as download:
        panel.get_by_text('Source JSON', exact=True).click()
    assert download.value.suggested_filename.endswith('.json')
    panel.get_by_text('Show raw XYZ', exact=True).click()
    assert page.locator('#m2-raw').is_visible()
    print('PASS Studio entry, scoped chat, synthetic conflict, explicit field refit, citations, raw chart and evidence link', flush=True)
    page.locator('[data-mode=research]').click()
    page.wait_for_function("()=>document.querySelectorAll('#m2-results tbody tr').length===19")
    answer = ask('Compare mathematical models')
    assert 'Physical viscosity withheld' in answer and 'Conditional projection' in answer
    assert '28.4956' in answer and 'cP' in answer
    print('PASS 19-method case 11001, conditional cP bands and physical withholding', flush=True)
    page.keyboard.press('Escape')
    page.select_option('#replay-file', 'water_batch1_fault')
    page.locator('[data-act=replay-water]').click()
    page.locator('[data-act=analyse-record]').first.click()
    runtime.available_mb = lambda: 64
    panel.locator('[type=checkbox]').check()
    assert 'historical model envelope' in ask('Why was trial rejected?')
    assert 'Limited available memory' in panel.locator('.vs-note').inner_text()
    assert 'sensor range' in ask('How should I calibrate next?')
    if os.environ.get('M5_SCREENSHOT'):
        panel.scroll_into_view_if_needed()
        panel.screenshot(path=os.environ['M5_SCREENSHOT'])
    print('PASS archived strong field without confirmed clipping, calibration action, forced low-memory fallback', flush=True)
    async def delayed(client, review, ident, previous):
        yield dict(event='progress', received=2)
        await asyncio.sleep(20)
    runtime.ollama = delayed
    runtime.available_mb = lambda: 4096
    panel.get_by_text('Explain my result', exact=True).first.click()
    page.wait_for_function("()=>document.querySelector('.vs-note').innerText.includes('Checking local')")
    panel.get_by_text('Stop', exact=True).click()
    page.wait_for_function("()=>document.querySelector('.vs-note').innerText.includes('Stopped')")
    for _ in range(50):
        if not runtime._slot.locked():
            break
        page.wait_for_timeout(50)
    assert not runtime._slot.locked()
    assert page.request.get(url+'/api/health').ok
    print('PASS browser cancellation during a delayed model stream, released slot and responsive server', flush=True)
    page.goto(url+'/web/twin.html')
    assert 'Simulation only' in ask('Explain my result')
    assert 'Computed comparison' in ask('Compare mathematical models')
    setup = page.request.post(url+'/api/calibration-hub/setup', data=geometry())
    assert setup.ok
    page.goto(url+'/web/hub.html')
    page.select_option('#rig', setup.json()['id'])
    page.wait_for_function("()=>document.querySelector('#status').innerText.includes('ruler points')")
    page.locator('summary').filter(has_text='Choose the next experiment').click()
    page.fill('#rho', '998')
    page.fill('#target', '10')
    page.locator('[data-op=design]').click()
    assert 'Suggested stroke' in ask('How should I calibrate next?')
    assert not port.commands and not errors, errors
    print('PASS twin comparison and measured setup planner, zero serial commands and page errors', flush=True)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='vs-m5-') as folder:
        harness.exercise = exercise
        try:
            harness.run(Path(folder))
        finally:
            from app.m3 import virtual
            virtual.mapped.cache_clear()
            gc.collect()
