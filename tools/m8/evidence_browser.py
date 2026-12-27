"""Historical evidence, timing, departures, noise, fit starts and planning on loopback only."""
import json
from pathlib import Path
import sys
import tempfile
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools/m1'))
import browser_acceptance as harness


def exercise(page,url,port):
    from app import library
    from app.m2 import capture
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'studio/tests'))
    from test_m8_historical_comparison import make_pair, experiment
    from test_m8_historical_noise import noisy_release
    from test_m8_historical_plausibility import other_standard
    from test_m8_ruler import measured, points, TRAIN, HOLD, approve, service

    sid = measured(odr='200')['id']
    points(sid,'training',TRAIN)
    points(sid,'holdout',HOLD)
    revision = service.build(sid,'ruler')
    approve(revision)
    old,new = make_pair(sid,revision)
    quiet = noisy_release(sid,revision,129)
    varying = noisy_release(sid,revision,130,2)
    faster = other_standard(sid,revision,11.3)

    errors = []
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    page.set_default_timeout(15000)
    page.goto(url)
    page.locator('[data-mode-choice="advanced"]:visible').first.click()
    page.locator('button.nav-link[data-page="history"]').first.click()
    modal = page.locator('.modal')
    for ident in (*capture.WATER,capture.EXAMPLE):
        page.select_option('#replay-file',ident)
        page.click('[data-act="replay-water"]')
        modal.locator('#replay-raw').wait_for()
        card = modal.locator('.historical-evidence').first
        card.locator('summary').click()
        label = ('synthetic' if ident==capture.EXAMPLE else
                 'physically measured · water batch '+('2' if ident=='water_batch2_last' else '1'))
        assert label in card.inner_text() and capture.ARCHIVE_SHA256[ident] in card.inner_text()
        assert 'No automatic calibration.' in card.inner_text()
        if ident!=capture.EXAMPLE:
            assert 'temperature, stretch' in card.inner_text() and 'farther from the sensor' in card.inner_text()
        if ident=='water_batch2_last':
            modal.locator('[data-act="preprocess"]').click()
            modal.locator('.recovery').wait_for()
            with page.expect_download() as download:
                modal.locator('.preprocessing a[download]').click()
            with zipfile.ZipFile(download.value.path()) as z:
                item = json.loads(z.read('manifest.json'))['source']['evidence']
                assert item['conditions']['batch']=='water batch 2'
                assert item['sha256'] in card.inner_text() and not item['automatic_calibration']
        assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
        print('PASS',ident,label,'and source checksum',flush=True)
        page.keyboard.press('Escape')
        modal.wait_for(state='hidden')
    page.locator(f'[data-act="view-experiment"][data-id="{experiment(new)}"]').click()
    page.locator('[data-act="compare-history"]').click()
    picker = modal.locator('#compare-source')
    picker.select_option('water_batch2_last')
    modal.locator('#compare-run').click()
    report = modal.locator('[data-comparison="withheld"]')
    report.wait_for()
    assert 'water batch 2' in report.inner_text() and 'temperature (°C)' in report.inner_text()
    assert '1.37' in report.inner_text() and report.locator('tbody tr td:last-child').all_inner_texts()==['Withheld']*5
    report.locator('#history-check').click()
    withheld = report.locator('[data-plausibility="withheld"]')
    withheld.wait_for()
    assert 'water_batch2_last' in withheld.inner_text() and 'Missing conditions' in withheld.inner_text()
    assert not withheld.locator('table').count()
    report.locator('#history-anomalies').click()
    refused = report.locator('[data-anomaly="withheld"]')
    refused.wait_for()
    assert 'water_batch2_last' in refused.inner_text() and 'Missing conditions' in refused.inner_text()
    assert not refused.locator('table').count()
    report.locator('#history-plan').click()
    blocked = report.locator('[data-plan="withheld"]')
    blocked.wait_for()
    assert all(x in blocked.inner_text() for x in ('water_batch2_last','water batch 2','Missing conditions'))
    assert 'Suggested validation positions' not in blocked.inner_text()
    report.locator('#history-noise').click()
    no_noise = report.locator('[data-noise="withheld"]')
    no_noise.wait_for()
    assert 'water_batch2_last' in no_noise.inner_text() and 'Flat' in no_noise.inner_text()
    assert no_noise.locator('tbody tr td:last-child').all_inner_texts()==['Withheld']*3
    assert report.locator('#history-start').is_disabled()
    report.locator('#history-fit').click()
    ordinary = report.locator('[data-start="ordinary"]')
    ordinary.wait_for()
    assert new in ordinary.inner_text() and '1.389 Hz' in ordinary.inner_text()
    picker.select_option('exp:'+experiment(new))
    modal.get_by_text('There is no second release',exact=False).wait_for()
    assert modal.locator('#compare-run').is_disabled() and not modal.locator('a[download]').count()
    picker.select_option('exp:'+experiment(old))
    modal.locator('#compare-run').click()
    report = modal.locator('[data-comparison="diagnostic"]')
    report.wait_for()
    assert 'Ruler sensitivity' in report.inner_text() and '-0.02' in report.inner_text()
    report.locator('summary').first.click()
    assert 'Source SHA-256' in report.inner_text()
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    with page.expect_download() as download:
        report.locator('a[download]').click()
    pair = json.loads(download.value.path().read_bytes())
    assert pair['current']['evidence']['source_id']==new and pair['historical']['evidence']['source_id']==old
    assert sum(r['difference'] is not None for r in pair['rows'])==4 and not pair['qualified']
    print('PASS software releases, archive refusal, selection reset, supported differences and comparison JSON',flush=True)
    report.locator('#history-plan').click()
    plan = report.locator('[data-plan="advisory"]')
    plan.wait_for()
    assert all(x in plan.inner_text() for x in (new,old,'diagnostic','6.9 mm','-5.4 mm','Simulated'))
    plan.locator('summary').click()
    assert revision['id'] in plan.inner_text() and 'Independent checks' in plan.inner_text()
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    with page.expect_download() as download:
        plan.locator('a[download]').click()
    saved = json.loads(download.value.path().read_bytes())
    assert saved['comparison']==pair and saved['ruler']['revision']==revision['id']
    assert not saved['qualified'] and not saved['automatic_calibration']
    print('PASS archive plan withheld, independent signed checks, source review and calibration plan JSON',flush=True)
    use = report.locator('#history-start')
    assert use.is_enabled() and not use.is_checked()
    use.check()
    report.locator('#history-fit').click()
    seeded = report.locator('[data-start="historical"]')
    seeded.wait_for()
    assert old in seeded.inner_text() and new in seeded.inner_text() and 'recorded conditions match' in seeded.inner_text()
    assert '1.351 Hz' in seeded.inner_text() and '1.385 Hz' in seeded.inner_text()
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    with page.expect_download() as download:
        seeded.locator('a[download]').click()
    result = json.loads(download.value.path().read_bytes())
    assert result['initialization']['source_id']==old and result['window']['source_id']==new
    assert result['comparison_id']==pair['comparison_id'] and not result['qualified']
    report.locator('#history-check').click()
    checked = report.locator('[data-plausibility="overlap"]')
    checked.wait_for()
    assert all(x in checked.inner_text() for x in (new,old,'Zero crossings','1.333 – 1.408 Hz','No fitted frequency'))
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    with page.expect_download() as download:
        checked.locator('a[download]').click()
    timing = json.loads(download.value.path().read_bytes())
    assert timing['comparison']==pair and not timing['qualified'] and 'candidate' not in timing
    report.locator('#history-anomalies').click()
    ordinary_pair = report.locator('[data-anomaly="no_flag"]')
    ordinary_pair.wait_for()
    assert 'No sustained shift flagged' in ordinary_pair.inner_text() and old in ordinary_pair.inner_text()
    use.uncheck()
    assert not report.locator('[data-start]').count() and checked.is_visible()
    picker.select_option('exp:'+experiment(faster))
    assert not modal.locator('[data-anomaly],a[download]').count()
    modal.locator('#compare-run').click()
    modal.locator('#history-anomalies').click()
    flag = modal.locator('[data-anomaly="review"]')
    flag.wait_for()
    assert all(x in flag.inner_text() for x in (new,faster,'7 consecutive cycles lower','Rows 115–642','0.1961 Hz'))
    flag.locator('summary').click()
    assert flag.locator('tbody tr').count()==7
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    with page.expect_download() as download:
        flag.locator('a[download]').click()
    departure = json.loads(download.value.path().read_bytes())
    assert departure['flagged'] and not departure['qualified'] and departure['events'][0]['cycles']==7
    assert departure['support']['historical']['source_id']==faster
    picker.select_option('water_batch1_last')
    assert not modal.locator('[data-plausibility],[data-anomaly],a[download]').count()
    print('PASS sustained shifts, ordinary pair, archived refusal, cycle ranges, source IDs, JSON and reset',flush=True)
    print('PASS frequency plausibility, archive refusal, independent check after seeded fit, JSON and reset',flush=True)
    print('PASS ordinary start, historical opt-in, separate fit rows, rechecked fit JSON and reset',flush=True)
    page.keyboard.press('Escape')
    modal.wait_for(state='hidden')
    page.locator(f'[data-act="view-experiment"][data-id="{experiment(varying)}"]').click()
    page.locator(f'[data-act="compare-history"][data-id="{experiment(varying)}"]').click()
    picker.select_option('exp:'+experiment(quiet))
    modal.locator('#compare-run').click()
    modal.locator('#history-noise').click()
    scatter = modal.locator('[data-noise="diagnostic"]')
    scatter.wait_for()
    scatter.locator('summary').first.click()
    assert all(x in scatter.inner_text() for x in (quiet,varying,'SD (counts)','18–77','60 used','RMS step'))
    assert scatter.locator('tbody tr td:last-child').all_inner_texts()==['1.4','1.419','1.608']
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    with page.expect_download() as download:
        scatter.locator('a[download]').click()
    noise = json.loads(download.value.path().read_bytes())
    assert noise['selected']['source_id']==varying and noise['historical']['source_id']==quiet
    assert noise['selected']['window']['rows']==60 and not noise['qualified']
    picker.select_option('water_batch1_last')
    assert not modal.locator('[data-noise],a[download]').count()
    print('PASS hold noise, raw count units, flat and archive refusal, source windows, JSON and reset',flush=True)
    page.keyboard.press('Escape')
    modal.wait_for(state='hidden')
    page.locator('button.nav-link[data-page="library"]').first.click()
    key = next(r['id'] for r in library.CATALOG if r['filename']=='MASTER_measured_plus_interpolated_paths.csv')
    page.locator(f'[data-act="preview-dataset"][data-id="{key}"]').click()
    card = modal.locator('.historical-evidence')
    card.locator('summary').click()
    assert '111 physically measured' in card.inner_text() and '496 interpolated' in card.inner_text()
    assert key in card.inner_text() and not modal.locator('[data-act="import-dataset"]').count()
    assert modal.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS mixed calibration counts, original checksum, no import action, page errors or serial commands')


if __name__=='__main__':
    harness.exercise=exercise
    with tempfile.TemporaryDirectory(prefix='vs-m86a-evidence-') as tmp:
        harness.run(Path(tmp))
