"""Focused bank comparison and stroke planning in Chrome using an isolated profile."""
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools/m1'))
import browser_acceptance as harness


def exercise(page,url,port):
    from test_m8_geometry import measured
    saved=measured(magnet_offset_mm=38)
    errors=[]
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    page.set_default_timeout(60000)
    page.goto(url+'/web/twin.html')
    page.locator('#json').wait_for(state='visible')
    page.select_option('#metric','loss')
    assert 'Synthetic mechanical alternatives' in page.inner_text('#legend'),page.inner_text('#legend')
    with page.expect_download() as download:
        page.locator('#json').click()
    report=json.loads(download.value.path().read_bytes())
    support=report['bank_support']
    assert support['status']=='projected' and support['origin']=='synthetic' and not support['qualified']
    assert report['bank_sha256']==support['expected_source']['sha256']
    print('PASS projected motion, synthetic label and verified source in configuration JSON',flush=True)
    page.click('#plan')
    page.locator('#planResult').get_by_text('nats',exact=False).first.wait_for()
    ranked=page.inner_text('#planResult')
    assert 'Suggested stroke' in ranked and 'profiles' in ranked
    print('PASS ranked illustrative strokes with compatible profile counts',flush=True)
    page.select_option('#setup',saved['id'])
    assert not page.inner_text('#planResult')
    page.click('#plan')
    page.get_by_text('Travel limits only',exact=False).first.wait_for()
    clearance=page.inner_text('#planResult')
    assert 'saved setup' in clearance and 'Suggested stroke' not in clearance and 'nats' not in clearance
    assert '12 mm' in clearance and '20 mm' not in clearance
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS saved setup limited to travel only, no ranking, page errors or serial commands',flush=True)


if __name__=='__main__':
    harness.exercise=exercise
    with tempfile.TemporaryDirectory(prefix='vs-m86b-bank-') as tmp:
        harness.run(Path(tmp))
