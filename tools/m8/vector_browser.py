"""M8.3B served twin checks. No ports, profile data or credentials required."""
import csv
import gc
import json
import math
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools/m1'))
import browser_acceptance as harness


def exercise(page,url,port):
    # The harness has already checked that Studio uses its own disposable home.
    from app import storage
    exp=storage.create_experiment(dict(name='Demo waveform fixture',density=998,kind='unknown'))
    meta=dict(eq=[0,0,0],held=[0,0,1000],onset=30,count=231,capture_id=13,
              stretch_mm=12,reason='COMPLETE')
    ticks=[[i,10000*i,0,0,round(1000*math.cos(max(0,i-30)*.12)),1,int(i!=42)] for i in range(231)]
    demo=storage.save_trial(exp['id'],'demo',meta,ticks,{},dict(practice_passed=True),False,'Practice',13)
    errors=[]
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    page.set_default_timeout(45000)
    page.goto(url+'/web/twin.html')

    def done():
        page.wait_for_function("()=>!document.querySelector('#run').disabled")
        assert page.locator('#json').is_visible(),(page.inner_text('#status'),errors)

    def run():
        page.locator('#run').click()
        done()

    def change(key,number):
        page.locator('#mag-'+key).fill(str(number))

    def restore(data):
        page.locator('#restore').set_input_files(dict(name='test.json',mimeType='application/json',
                                                       buffer=json.dumps(data).encode()))
        page.wait_for_function("()=>document.querySelector('#status').textContent.includes('Scenario loaded')")

    done()
    assert 'Relative signal only' in page.inner_text('#fieldRange')
    assert page.locator('#mag-background_ut-Z').is_disabled()
    clip=page.locator('#mag-clipping')
    assert clip.is_disabled() and page.locator('#metric option[value=clipped]').is_disabled()
    page.locator('#magneticInputs summary').click()
    change('moment_am2',.02)
    assert clip.is_disabled()
    change('limit_ut',800)
    change('background_ut-Z',28)
    change('bias_ut-X',3.5)
    change('magnet_tilt_deg',20)
    change('magnet_azimuth_deg',25)
    change('sensor_pitch_deg',23)
    page.select_option('[name=compare]','none')
    page.fill('[name=seconds]','2')
    run()
    assert 'Within selected range' in page.inner_text('#fieldRange')
    assert 'separates positions' in page.inner_text('#fieldStatus')
    page.locator('#plotStroke').click()
    assert page.locator('#metric').input_value()=='stroke'
    assert 'µT' in page.inner_text('#legend')
    page.locator('#fieldCheck summary').click()
    assert 'µT/mm' in page.inner_text('#fieldAxes')
    panel=page.locator('#plot').locator('..')
    panel.screenshot(path=str(output/'signed-field.png'))
    with page.expect_download() as download:
        page.locator('#json').click()
    saved=json.loads(download.value.path().read_bytes())
    assert saved['version']=='M8.3B' and saved['magnetic']['inverse_status']=='conditional'
    print('PASS normalized default, absolute XYZ, signed travel plot and scenario diagnostics')
    change('limit_ut',10)
    run()
    assert 'unsupported' in page.inner_text('#fieldStatus') and 'Range exceeded' in page.inner_text('#fieldRange')
    page.select_option('#metric','absolute')
    assert 'limit' in page.inner_text('#legend')
    panel.screenshot(path=str(output/'range-exceeded.png'))
    restore(saved)
    assert float(page.input_value('#mag-limit_ut'))==800
    assert float(page.input_value('#mag-bias_ut-X'))==3.5
    change('orientation_error_deg',3)
    run()
    assert 'error envelopes' in page.inner_text('#fieldStatus')
    print('PASS limit exceedance, absolute field versus time, JSON restore and uncertain orientation veto')
    saved['version']='M8.3A'
    del saved['config']['magnetic']
    restore(saved)
    assert page.input_value('#mag-moment_am2')==''
    run()
    assert page.locator('#metric').input_value()=='stroke'
    assert 'Relative signal only' in page.inner_text('#fieldRange')
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS old scenario clears field parameters, no page errors or serial commands')

    assert page.locator('#metric option[value=drift]').is_disabled()
    change('drift_normalized_per_s-X',.01)
    change('drift_normalized_per_s-Y',-.03)
    run()
    page.select_option('#metric','drift')
    assert 'normalized' in page.inner_text('#legend') and '0.02, -0.06, 0' in page.inner_text('#driftStatus')
    page.select_option('#metric','field')
    assert 'includes synthetic sensor drift' in page.inner_text('#legend')
    with page.expect_download() as download:
        page.locator('#json').click()
    relative=json.loads(download.value.path().read_bytes())
    assert relative['config']['magnetic']['drift_normalized_per_s']==[.01,-.03,0]
    print('PASS signed normalized drift, elapsed change, sensor plot and JSON')
    change('moment_am2',.01)
    assert page.locator('#mag-drift_normalized_per_s-X').is_hidden()
    assert page.input_value('#mag-drift_ut_per_s-X')=='0'
    change('drift_ut_per_s-X',10)
    change('limit_ut',15)
    run()
    assert 'Before drift' in page.inner_text('#fieldRange')
    assert '20, 0, 0 µT' in page.inner_text('#driftStatus')
    page.select_option('#metric','drift')
    assert 'µT' in page.inner_text('#legend')
    with page.expect_download() as download:
        page.locator('#csv').click()
    with download.value.path().open(newline='',encoding='utf-8') as f:
        rows=list(csv.DictReader(f))
    assert float(rows[-1]['Bx_drift_uT'])==20 and float(rows[-1]['drift_in_range'])==0
    assert float(rows[-1]['sensor_valid'])==0 and float(rows[-1]['Bx_model_uT'])==0
    print('PASS independent µT/s inputs, nominal XYZ and drifted range mask in CSV')
    assert not clip.is_checked() and clip.is_enabled()
    clip.check()
    page.get_by_text('Geometry, damping and sensor faults',exact=True).click()
    page.fill('[name=gaps]','.05')
    run()
    page.select_option('#metric','clipped')
    assert 'includes drift' in page.inner_text('#legend') and '±15 µT' in page.inner_text('#clipStatus')
    with page.expect_download() as download:
        page.locator('#csv').click()
    with download.value.path().open(newline='',encoding='utf-8') as f:
        rows=list(csv.DictReader(f))
    assert float(rows[-1]['Bx_clipped_uT'])==15 and float(rows[-1]['Bx_limit_state'])==1
    assert float(rows[-1]['Bx_model_uT'])==0 and float(rows[-1]['Bx_drift_uT'])==20
    assert any(r['Bx_clipped_uT']==r['Bx_limit_state']=='' and float(r['sensor_valid'])==0 for r in rows)
    with page.expect_download() as download:
        page.locator('#json').click()
    clipped=json.loads(download.value.path().read_bytes())
    assert clipped['magnetic']['clipping']['base']['at_limit']>0
    print('PASS clipping requires scale and limit, separate clipped plot, missing CSV cells and signed state')
    change('limit_ut','')
    assert clip.is_disabled() and not clip.is_checked()
    restore(clipped)
    assert clip.is_checked() and float(page.input_value('#mag-drift_ut_per_s-X'))==10
    run()
    restore(relative)
    assert page.input_value('#mag-moment_am2')=='' and float(page.input_value('#mag-drift_normalized_per_s-Y'))==-.03
    run()
    assert not clip.is_checked() and page.locator('#clipStatus').is_hidden()
    assert page.locator('#metric').input_value()=='field'
    print('PASS clipping JSON restores drift and limit, earlier scenario clears clipping')
    restore(saved)
    run()
    assert page.locator('#metric').input_value()=='field' and page.locator('#driftStatus').is_hidden()
    assert page.input_value('#mag-drift_normalized_per_s-X')=='0'
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS drift restore, legacy reset and zero serial commands')
    restore(clipped)
    change('lateral_x_mm',3)
    change('lateral_y_mm',-4)
    change('lateral_hz',2)
    run()
    assert 'Lateral motion' in page.inner_text('#fieldStatus') and 'Axial reference' in page.inner_text('#fieldRange')
    assert page.locator('#plan').is_disabled() and '5 mm at 2 Hz' in page.inner_text('#lateralStatus')
    assert 'Axial reference' in page.inner_text('#legend')
    with page.expect_download() as download:
        page.locator('#csv').click()
    with download.value.path().open(newline='',encoding='utf-8') as f:
        rows=list(csv.DictReader(f))
    for row in rows:
        sine=math.sin(4*math.pi*float(row['time_s']))
        assert abs(float(row['lateral_x_mm'])-3*sine)<1e-9
        assert abs(float(row['lateral_y_mm'])+4*sine)<1e-9
    assert any(r['lateral_Bx_clipped_uT']=='' and float(r['lateral_sensor_valid'])==0 for r in rows)
    with page.expect_download() as download:
        page.locator('#json').click()
    lateral=json.loads(download.value.path().read_bytes())
    assert lateral['version']=='M8.6B-lateral-1' and lateral['bank_support']['status']=='withheld'
    print('PASS signed lateral CSV, masked clipping, axial-only status, disabled planner and withheld bank')
    restore(relative)
    run()
    assert page.locator('#lateralStatus').is_hidden() and page.locator('#plan').is_enabled()
    assert page.input_value('#mag-lateral_x_mm')=='0' and page.input_value('#mag-lateral_hz')=='1'
    restore(lateral)
    assert clip.is_checked() and float(page.input_value('#mag-drift_ut_per_s-X'))==10
    assert float(page.input_value('#mag-lateral_y_mm'))==-4 and float(page.input_value('#mag-lateral_hz'))==2
    run()
    assert '5 mm at 2 Hz' in page.inner_text('#lateralStatus')
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS lateral JSON restores drift and clipping, older scenario clears motion, zero serial commands')
    restore(relative)
    change('lateral_y_mm',2)
    run()
    with page.expect_download() as download:
        page.locator('#json').click()
    normalized=json.loads(download.value.path().read_bytes())
    restore(normalized)
    assert not clip.is_checked() and float(page.input_value('#mag-drift_normalized_per_s-Y'))==-.03
    assert float(page.input_value('#mag-lateral_y_mm'))==2 and page.input_value('#mag-moment_am2')==''
    normalized['config']['magnetic']['lateral_y_mm']=None
    page.locator('#restore').set_input_files(dict(name='invalid.json',mimeType='application/json',
                                                  buffer=json.dumps(normalized).encode()))
    page.wait_for_function("()=>document.querySelector('#status').textContent.includes('saved lateral peaks')")
    assert float(page.input_value('#mag-lateral_y_mm'))==2
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS relative lateral drift restore and malformed lateral scenario rejected without changing inputs')
    restore(relative)
    axis=page.locator('#mag-orientation_axis')
    assert axis.input_value()=='Y' and page.input_value('#mag-orientation_peak_deg')=='0'
    change('orientation_peak_deg',-30)
    change('orientation_hz',2)
    run()
    assert 'Magnet rotation' in page.inner_text('#fieldStatus')
    assert page.locator('#plan').is_disabled() and 'Axial reference' in page.inner_text('#legend')
    assert '-30° about world +Y at 2 Hz' in page.inner_text('#orientationStatus')
    with page.expect_download() as download:
        page.locator('#json').click()
    turning=json.loads(download.value.path().read_bytes())
    assert turning['version']=='M8.6B-orientation-1' and turning['bank_support']['status']=='withheld'
    assert turning['magnetic']['orientation']['reference_path']=='axial'
    assert turning['magnetic']['orientation']['base']['peak_delta_normalized']>0
    print('PASS signed magnet rotation with relative drift, fixed-pose warning and withheld bank')
    restore(lateral)
    assert page.input_value('#mag-orientation_peak_deg')=='0'
    axis.select_option('X')
    change('orientation_peak_deg',15)
    run()
    assert 'on the lateral path' in page.inner_text('#orientationStatus')
    with page.expect_download() as download:
        page.locator('#csv').click()
    with download.value.path().open(newline='',encoding='utf-8') as f:
        rows=list(csv.DictReader(f))
    assert len(rows)>0
    for row in rows:
        assert abs(float(row['orientation_angle_deg'])-15*math.sin(2*math.pi*float(row['time_s'])))<1e-9
    assert any(r['orientation_By_clipped_uT']==r['orientation_By_limit_state']=='' and
               float(r['orientation_sensor_valid'])==0 for r in rows)
    with page.expect_download() as download:
        page.locator('#json').click()
    combined=json.loads(download.value.path().read_bytes())
    assert combined['magnetic']['orientation']['reference_path']=='lateral'
    print('PASS rotating magnet on lateral path, signed CSV angles, masked sensor samples and clipping')
    restore(turning)
    assert not clip.is_checked() and axis.input_value()=='Y'
    assert page.input_value('#mag-lateral_x_mm')=='0' and page.input_value('#mag-orientation_hz')=='2'
    run()
    restore(combined)
    assert axis.input_value()=='X' and page.input_value('#mag-orientation_peak_deg')=='15'
    assert page.input_value('#mag-lateral_y_mm')=='-4' and clip.is_checked()
    run()
    invalid_turn=json.loads(json.dumps(combined))
    invalid_turn['config']['magnetic']['orientation_axis']='invalid'
    page.locator('#restore').set_input_files(dict(name='invalid-turn.json',mimeType='application/json',
                                                  buffer=json.dumps(invalid_turn).encode()))
    page.wait_for_function("()=>document.querySelector('#status').textContent.includes('saved magnet rotation')")
    assert axis.input_value()=='X'
    restore(saved)
    run()
    assert axis.input_value()=='Y' and page.input_value('#mag-orientation_peak_deg')=='0'
    assert page.locator('#orientationStatus').is_hidden() and page.locator('#plan').is_enabled()
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS both rotation JSON modes, malformed axis rejection, legacy reset and zero serial commands')
    assert page.input_value('#mag-hand_peak_mm')=='0' and page.locator('#handStatus').is_hidden()
    change('hand_peak_mm',-3)
    change('hand_duration_s',.5)
    change('hand_lead_s',.25)
    run()
    assert '-3 mm from the hold, -0.75 to -0.25 s' in page.inner_text('#handStatus')
    assert 'After release' in page.inner_text('#fieldRange') and page.locator('#plan').is_enabled()
    assert 'exclude' in page.inner_text('#planHelp')
    with page.expect_download() as download:
        page.locator('#json').click()
    held=json.loads(download.value.path().read_bytes())
    assert held['version']=='M8.6B-hand-1' and held['magnetic']['hand']['bank_status']=='excluded'
    with page.expect_download() as download:
        page.locator('#csv').click()
    with download.value.path().open(newline='',encoding='utf-8') as f:
        rows=list(csv.DictReader(f))
    n=2*held['config']['fs']
    assert all(row['scenario']=='pre_release' and float(row['time_s'])<0 for row in rows[:n])
    assert rows[n]['scenario']=='base' and float(rows[n]['time_s'])==0 and rows[n]['hand_shift_mm']==''
    assert min(float(row['hand_shift_mm']) for row in rows[:n])==-3
    print('PASS signed hand excursion, common negative-time CSV hold and separate free-motion screening')
    restore(combined)
    assert page.input_value('#mag-hand_peak_mm')=='0'
    change('hand_peak_mm',2)
    run()
    assert 'missing' in page.inner_text('#handStatus')
    with page.expect_download() as download:
        page.locator('#json').click()
    hand=json.loads(download.value.path().read_bytes())
    restore(held)
    assert page.input_value('#mag-hand_lead_s')=='0.25' and not clip.is_checked()
    run()
    restore(hand)
    assert page.input_value('#mag-hand_peak_mm')=='2' and clip.is_checked() and axis.input_value()=='X'
    assert page.input_value('#mag-lateral_y_mm')=='-4' and page.input_value('#mag-drift_ut_per_s-X')=='10'
    run()
    invalid_hand=json.loads(json.dumps(hand))
    invalid_hand['config']['magnetic']['hand_duration_s']=2
    page.locator('#restore').set_input_files(dict(name='invalid-hold.json',mimeType='application/json',
                                                  buffer=json.dumps(invalid_hand).encode()))
    page.wait_for_function("()=>document.querySelector('#status').textContent.includes('saved hand movement')")
    assert page.input_value('#mag-hand_duration_s')=='0.4'
    restore(saved)
    run()
    assert page.locator('#handStatus').is_hidden() and page.input_value('#mag-hand_peak_mm')=='0'
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS hand JSON with all prior disturbances, malformed timing rejection, legacy reset and zero serial commands')
    assert page.input_value('#mag-jitter_us')=='0' and page.locator('#jitterStatus').is_hidden()
    page.fill('[name=fs]','200')
    assert '2499 µs' in page.inner_text('#jitterLimit')
    page.fill('[name=fs]','100')
    assert '4999 µs' in page.inner_text('#jitterLimit')
    change('jitter_us',4000)
    run()
    assert '±4000 µs' in page.inner_text('#jitterStatus') and 'Nominal timing' in page.inner_text('#legend')
    assert 'nominal sample times' in page.inner_text('#planHelp')
    with page.expect_download() as download:
        page.locator('#json').click()
    simple=json.loads(download.value.path().read_bytes())
    assert simple['version']=='M8.6B-jitter-1' and simple['magnetic']['jitter']['base']['over_15ms']>0
    print('PASS dynamic jitter bound, long-interval report and nominal timing scope')
    restore(hand)
    assert page.input_value('#mag-jitter_us')=='0'
    change('jitter_us',1200)
    page.fill('[name=seed]','8261')
    run()
    with page.expect_download() as download:
        page.locator('#csv').click()
    with download.value.path().open(newline='',encoding='utf-8') as f:
        rows=list(csv.DictReader(f))
    n=2*hand['config']['fs']
    assert len(rows)==2*n+1 and float(rows[n]['jitter_time_s'])==0
    assert rows[-1]['jitter_to_next_us']==rows[-1]['jitter_over_15ms']==''
    for left,right in zip(rows,rows[1:]):
        dt=float(right['jitter_time_s'])-float(left['jitter_time_s'])
        assert dt>0 and abs(dt*1e6-float(left['jitter_to_next_us']))<1e-5
    assert any(row['jitter_Bx_clipped_uT']=='' and float(row['jitter_sensor_valid'])==0 for row in rows)
    with page.expect_download() as download:
        page.locator('#json').click()
    jitter=json.loads(download.value.path().read_bytes())
    assert jitter['magnetic']['jitter']['pre_release']['intervals']==n
    print('PASS jitter CSV including hold-to-release interval, masked clipping and blank final interval')
    restore(simple)
    assert page.input_value('#mag-jitter_us')=='4000' and not clip.is_checked()
    run()
    restore(jitter)
    assert page.input_value('#mag-jitter_us')=='1200' and clip.is_checked() and axis.input_value()=='X'
    assert page.input_value('[name=seed]')=='8261'
    assert page.input_value('#mag-hand_peak_mm')=='2' and page.input_value('#mag-lateral_y_mm')=='-4'
    run()
    with page.expect_download() as repeated:
        page.locator('#csv').click()
    with repeated.value.path().open(newline='',encoding='utf-8') as f:
        assert list(csv.DictReader(f))==rows
    invalid_clock=json.loads(json.dumps(jitter))
    del invalid_clock['config']['seed']
    page.locator('#restore').set_input_files(dict(name='missing-seed.json',mimeType='application/json',
                                                 buffer=json.dumps(invalid_clock).encode()))
    page.wait_for_function("()=>document.querySelector('#status').textContent.includes('saved timing seed')")
    assert page.input_value('[name=seed]')=='8261'
    print('PASS custom timing seed, identical CSV after restore and missing seed rejection')
    invalid_jitter=json.loads(json.dumps(jitter))
    invalid_jitter['config']['magnetic']['jitter_us']=5000
    page.locator('#restore').set_input_files(dict(name='invalid-clock.json',mimeType='application/json',
                                                  buffer=json.dumps(invalid_jitter).encode()))
    page.wait_for_function("()=>document.querySelector('#status').textContent.includes('saved timing jitter')")
    assert page.input_value('#mag-jitter_us')=='1200'
    restore(saved)
    run()
    assert page.locator('#jitterStatus').is_hidden() and page.input_value('#mag-jitter_us')=='0'
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS simple and combined jitter restore, invalid bound rejection, legacy reset and zero serial commands')
    loss=page.locator('#mag-conversion_loss_pct')
    assert loss.is_disabled() and page.locator('#conversionStatus').is_hidden()
    change('conversion_hz',50)
    assert loss.is_enabled()
    run()
    assert '101/201 fresh, 101 usable, 100 stale' in page.inner_text('#conversionStatus')
    assert page.locator('#plan').is_disabled() and 'regular observations' in page.inner_text('#planHelp')
    assert 'Before conversion losses' in page.inner_text('#legend')
    with page.expect_download() as download:
        page.locator('#json').click()
    slower=json.loads(download.value.path().read_bytes())
    assert slower['version']=='M8.6B-conversions-1' and slower['bank_support']['status']=='withheld'
    print('PASS independent conversion and polling rates, stale counts and disabled bank planner')
    restore(jitter)
    assert loss.is_disabled()
    change('conversion_hz',80)
    change('conversion_loss_pct',25)
    run()
    with page.expect_download() as download:
        page.locator('#csv').click()
    with download.value.path().open(newline='',encoding='utf-8') as f:
        observed=list(csv.DictReader(f))
    assert len(observed)==len(rows)
    assert all(r['jitter_time_s']==s['jitter_time_s'] for r,s in zip(observed,rows))
    for status_key in ('conversion_stale','conversion_gap','conversion_unavailable','conversion_fresh_xyz'):
        assert any(float(r[status_key]) for r in observed)
    for row in observed:
        if not float(row['conversion_fresh_xyz']):
            assert row['conversion_time_s']==row['conversion_Bx_normalized']==row['conversion_Bz_clipped_uT']==''
            assert float(row['conversion_sensor_valid'])==0
    with page.expect_download() as download:
        page.locator('#json').click()
    conversions=json.loads(download.value.path().read_bytes())
    assert conversions['magnetic']['conversions']['attempt_clock']=='jitter_time_s'
    print('PASS missed, stale, gap and fresh states with jittered attempts, pre-release rows and blank CSV cells')
    restore(slower)
    assert page.input_value('#mag-conversion_hz')=='50' and loss.input_value()=='0' and not clip.is_checked()
    run()
    restore(conversions)
    assert loss.input_value()=='25' and page.input_value('#mag-jitter_us')=='1200' and clip.is_checked()
    run()
    with page.expect_download() as download:
        page.locator('#csv').click()
    with download.value.path().open(newline='',encoding='utf-8') as f:
        assert list(csv.DictReader(f))==observed
    invalid_conversion=json.loads(json.dumps(conversions))
    invalid_conversion['config']['magnetic']['conversion_loss_pct']=101
    page.locator('#restore').set_input_files(dict(name='invalid-conversions.json',mimeType='application/json',
                                                 buffer=json.dumps(invalid_conversion).encode()))
    page.wait_for_function("()=>document.querySelector('#status').textContent.includes('saved conversion rate')")
    assert loss.input_value()=='25'
    restore(saved)
    run()
    assert loss.is_disabled() and page.locator('#conversionStatus').is_hidden() and page.locator('#plan').is_enabled()
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS conversion restore reproduces CSV, malformed loss rejected, older JSON reset and zero serial commands')
    assert page.locator('#releaseStatus').is_hidden() and page.input_value('#mag-release_late_ms')=='0'
    change('release_early_ms',15.125)
    change('release_late_ms',20)
    run()
    status=page.inner_text('#releaseStatus')
    assert '-15.125 to 20 ms' in status and '2 ambiguous, 199 at or after' in status
    assert 'No samples cover' in status and 'Simulated release at 0 s' in page.inner_text('#legend')
    assert 'release at zero' in page.inner_text('#planHelp') and page.locator('#plan').is_enabled()
    with page.expect_download() as download:
        page.locator('#json').click()
    release=json.loads(download.value.path().read_bytes())
    assert release['version']=='M8.6B-release-1' and not release['magnetic']['release']['qualified']
    print('PASS asymmetric alignment bounds, uncovered early side and nominal comparison labels')
    restore(conversions)
    assert page.input_value('#mag-release_early_ms')=='0'
    change('release_early_ms',100)
    change('release_late_ms',35)
    run()
    assert 'Hold ·' in page.inner_text('#releaseStatus')
    with page.expect_download() as download:
        page.locator('#csv').click()
    with download.value.path().open(newline='',encoding='utf-8') as f:
        aligned=list(csv.DictReader(f))
    assert len(aligned)==len(observed)
    for before,after in zip(observed,aligned):
        assert all(after[k]==v for k,v in before.items())
        assert abs(float(after['release_read_min_s'])-(float(after['jitter_time_s'])-.035))<1e-12
        if not float(after['conversion_sensor_valid']):
            assert after['release_signal_phase']=='' and float(after['release_post_valid'])==0
        else:
            assert abs(float(after['release_signal_max_s'])-(float(after['conversion_time_s'])+.1))<1e-12
    with page.expect_download() as download:
        page.locator('#json').click()
    uncertain=json.loads(download.value.path().read_bytes())
    assert uncertain['magnetic']['release']['signal_clock']=='conversion_time_s'
    print('PASS release CSV uses actual attempt and usable conversion times, preserving all prior cells')
    restore(release)
    assert page.input_value('#mag-release_early_ms')=='15.125' and loss.is_disabled()
    run()
    restore(uncertain)
    assert page.input_value('#mag-release_late_ms')=='35' and loss.input_value()=='25'
    assert page.input_value('#mag-jitter_us')=='1200' and clip.is_checked() and axis.input_value()=='X'
    run()
    with page.expect_download() as download:
        page.locator('#csv').click()
    with download.value.path().open(newline='',encoding='utf-8') as f:
        assert list(csv.DictReader(f))==aligned
    uncertain['config']['magnetic']['release_late_ms']=-3
    page.locator('#restore').set_input_files(dict(name='invalid-release.json',mimeType='application/json',
                                                 buffer=json.dumps(uncertain).encode()))
    page.wait_for_function("()=>document.querySelector('#status').textContent.includes('saved release timing bounds')")
    assert page.input_value('#mag-release_late_ms')=='35'
    restore(saved)
    run()
    assert page.locator('#releaseStatus').is_hidden() and page.input_value('#mag-release_late_ms')=='0'
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS release JSON restore, deterministic CSV, invalid bounds, older reset and zero serial commands')
    assert page.locator('#waveformResult').is_hidden()
    page.select_option('#recording',demo['id'])
    page.locator('[name=stroke_mm]').fill('12')
    page.locator('[name=rho]').fill('998')
    run()
    assert 'Demo practice' in page.inner_text('#waveformTitle')
    assert 'XYZ difference' in page.inner_text('#waveformStatus'),page.inner_text('#waveformStatus')
    assert '200 of 201 points' in page.inner_text('#waveformDetail')
    with page.expect_download() as download:
        page.locator('#waveformCsv').click()
    residuals=list(csv.DictReader(download.value.path().read_text().splitlines()))
    assert len(residuals)==201 and residuals[12]['residual_z_normalized']==''
    with page.expect_download() as download:
        page.locator('#json').click()
    scenario=json.loads(download.value.path().read_bytes())
    assert scenario['waveform']['status']=='compared' and 'rows' not in scenario['waveform']
    assert residuals[0]['source']=='demo' and residuals[0]['capture_sha256']==scenario['waveform']['capture_sha256']
    print('PASS saved demo waveform, paired coverage, masked residual CSV and compact comparison JSON')
    page.select_option('#recording','water_batch1_fault')
    run()
    assert 'Archived counts' in page.inner_text('#waveformStatus') and page.locator('#waveformCsv').is_hidden()
    assert not page.get_attribute('#waveformCsv','href')
    restore(scenario)
    run()
    assert page.input_value('#recording')==demo['id'] and page.locator('#waveformCsv').is_visible()
    page.select_option('#recording','')
    run()
    assert page.locator('#waveformResult').is_hidden()
    assert not errors and not port.commands,(errors,port.commands)
    print('PASS archived replay withheld, residual link cleared, restore and deselection with zero serial commands')


if __name__=='__main__':
    output=Path(sys.argv[1])
    output.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='vs-m83b-browser-') as home:
        harness.exercise=exercise
        try:
            harness.run(Path(home))
        finally:
            from app.m3 import virtual
            virtual.mapped.cache_clear()
            gc.collect()
