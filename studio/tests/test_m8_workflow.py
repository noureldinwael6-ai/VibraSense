"""M8.2C end-to-end guided RAW1/EVID1 experiments. Synthetic instruments only."""
import hashlib
import io
import json
import math
import time
import zipfile

import pytest

from app import raw_recording as raw, storage
from test_m8_sensor import rig, KEY
from test_m8_streaming import finish, wait_for


URL='/api/raw/31/1'
PLAN=dict(duration_s=90,pre_s=0,post_s=10,stop_after_mark=False)


def sample(**changes):
    fields=dict(kind='unknown',name='Test liquid',apparatus='prototype-1',density=983.5,
                density_uncertainty=2,temperature=23.75,release_mm=12,post_seconds=15,
                notes='strong-field simulation '+('x'*480))
    return storage.create_experiment({**fields,**changes})['id']


def start(rig,eid,*,batch=(),plan=PLAN):
    host,p,c=rig
    p.batch=list(batch)
    data=dict(**KEY,plan=plan,workflow=dict(experiment_id=eid))
    response=c.post('/api/raw/start',json=data)
    assert response.status_code==200,response.text
    wait_for(lambda:host.state()['raw']['saved']==len(batch))
    return host,p,c


def xyz(i,x=1200):
    return ((0xffff0000+i*10000)&0xffffffff,round(x),400,-200,1,1,6)


def add(host,p,n,x):
    first=len(p.rows)
    p.rows.extend(xyz(first+i,x(i) if callable(x) else x) for i in range(n))
    wait_for(lambda:host.state()['raw']['saved']==first+n)


def mark(c,label,**options):
    request=dict(**KEY,label=label)
    if options:
        request['reference']=options
    result=c.post('/api/raw/mark',json=request)
    assert result.status_code==200,result.text
    return result.json()


def stop(host):
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'
    return raw.verify(raw.directory(31,1))


def test_complete_enhanced_experiment_and_diagnostic_bridge(rig):
    eid=sample(enhanced=True)
    host,p,c=start(rig,eid,batch=[xyz(i) for i in range(100)])
    assert host.state()['raw']['guide']['step']=='settle'
    assert c.post('/api/raw/start',json=dict(**KEY,workflow=dict(experiment_id='other'))).status_code==400
    assert [cmd for cmd in p.commands if cmd[0]=='UI'][-1]==('UI','DOWNLOAD')
    assert p.commands[-1]==('CAPS',)  # recheck the boot after allowing the display to settle
    ui=len(p.commands)
    mark(c,'EQUILIBRIUM')
    assert host.state()['raw']['guide']['step']=='negative'
    add(host,p,100,400)
    mark(c,'HOLD',side='negative',distance_mm=11.8)
    assert host.state()['raw']['guide']['step']=='return'
    assert c.post('/api/raw/mark',json=dict(**KEY,label='CUE')).status_code==400
    add(host,p,100,1200)
    eq=mark(c,'EQUILIBRIUM')['reference']
    assert host.state()['raw']['guide']['step']=='positive'
    add(host,p,100,2000)
    hold=mark(c,'HOLD',side='positive',distance_mm=12.1)['reference']
    assert host.state()['raw']['cue_ready']
    assert mark(c,'CUE')['cue_ready']
    assert host.state()['raw']['guide']['step']=='cue'
    mark(c,'RELEASE')
    assert host.state()['raw']['guide']['step']=='damping'
    add(host,p,1050,lambda i:1200+800*math.exp(-i/200)*math.cos(i/12))
    assert len(p.commands)==ui  # only RAW1 frames while pending
    receipt=stop(host)
    assert p.commands[-1]==('UI','REVIEW')
    assert p.starts==1 and p.first==receipt['rows']==1450 and receipt['wraps']==1
    assert receipt['capture_plan']['plan']==PLAN and not receipt['qualified']
    context=receipt['workflow']
    assert context['experiment_id']==eid and context['apparatus']==storage.get_apparatus()
    assert context['sensor_position']=='below_beaker' and context['planned_mm']==12
    assert context['sample']['density']==983.5 and context['sample']['temperature']==23.75
    assert len(context['sample']['notes'])>480
    res=c.get(URL+'/workflow')
    assert res.status_code==200,res.text
    r=res.json()
    assert r['version']=='M8.2C-1' and r['workflow']==context
    assert r['equilibrium_id']==eq['id'] and r['hold_id']==hold['id']
    # Competing oscillatory departures require an explicit operator choice.
    assert r['automatic']=='ambiguous' and r['selected_row'] is None
    assert 'unavailable' in r['v5']
    assert 'unavailable' in r['v6']
    assert c.post(URL+'/release',json=dict(row=400,source_sha256=r['source_sha256'])).status_code==200
    r=c.get(URL+'/workflow').json()
    assert r['selected_source']=='reviewed'
    assert r['motion']['fresh']>1000 and r['motion']['peak_to_peak'][0]>800
    assert len(r['projection'])==300 and r['final4']['stop']-r['final4']['start']>=1000
    v=r['v5']
    assert not v['qualified'] and v['selected_row']==400 and v['v5_release_row']==400
    assert (v['start'],v['stop'])==(350,1401) and v['sample_rate_hz']==pytest.approx(100)
    assert v['equilibrium_id']==eq['id'] and v['hold_id']==hold['id']
    assert v['period_s']==pytest.approx(2*math.pi*.12,abs=.01)
    assert v['magnetic_decay_index_per_s']==pytest.approx(.5,abs=.02)
    assert v['E5_signal_s']==pytest.approx(.5,abs=.02)
    prepared=r['v6']
    assert 'unavailable' not in prepared, prepared.get('unavailable')
    assert (prepared['start'],prepared['stop'],prepared['v6_release_row'])==(321,1401,400)
    assert prepared['context_trimmed_rows']==1 and prepared['selected_row']==400
    assert prepared['stretch_mm']==12.1 and prepared['stretch_mm']!=context['planned_mm']
    assert not prepared['qualified'] and not prepared['viscosity_available']
    assert not prepared['temperature_pair_available'] and 'temperature_start_C' not in prepared
    requirements=prepared['requirements']
    assert requirements['observed_seconds']==10
    assert not requirements['inverse_ready'] and not requirements['reference_inputs_ready']
    assert any('probe' in why for why in requirements['inverse_blockers'])
    assert prepared['period_s']==pytest.approx(v['period_s'])
    assert abs(prepared['late_offset_normalized'])<.02
    path=URL+'/preprocessing'
    quick=c.get(path).json()
    assert 'm2_spectral' not in quick['selection']
    assert 'mathlab_knn' not in quick['selection']
    assert 'direct_energy' not in quick['selection']
    request=dict(refine=quick['review_id'])
    advanced=c.get(path,params=request).json()
    timing=quick['turn_timing']
    assert advanced['turn_timing']==timing and not timing['qualified']
    assert timing['status']=='diagnostic',timing['runs'][:1]
    local=next(g for g in timing['runs'] if 'zero' in g)
    assert local['stage']=='post_release' and local['start']>=400
    assert local['zero']['frequency_hz']==pytest.approx(1/(2*math.pi*.12),abs=.02)
    spectrum=quick['frequency_domain']
    assert advanced['frequency_domain']==spectrum and not spectrum['qualified']
    assert spectrum['status']=='diagnostic',spectrum['runs'][:1]
    peak=next(g for g in spectrum['runs'] if g['status']=='diagnostic')
    assert (peak['start'],peak['stop'])==(local['start'],local['stop'])
    assert peak['frequency_hz']==pytest.approx(1/(2*math.pi*.12),abs=.015)
    assert peak['loss']['rate_per_s']==pytest.approx(.5,abs=.025)
    assert 'power_fraction' not in peak
    winding=quick['magnetic_winding']
    relaxation=quick['relaxation']
    assert advanced['relaxation']==relaxation and relaxation['status']=='withheld'
    assert not relaxation['qualified'] and 'magnetic' not in relaxation
    assert advanced['magnetic_winding']==winding and not winding['qualified']
    trace=next(g for g in winding['runs'] if g['start']==peak['start'])
    assert trace['stop']==peak['stop'] and trace['spectrum']['frequency_hz']==peak['frequency_hz']
    assert all('cycles' not in p for p in trace['planes'])
    decrement=quick['log_decrement']
    assert advanced['log_decrement']==decrement and not decrement['qualified']
    assert decrement['status']=='diagnostic',decrement['runs'][:1]
    loss=next(g for g in decrement['runs'] if g['status']=='diagnostic')
    for direction in ('peaks','troughs'):
        assert loss[direction]['decrement']==pytest.approx(.5*2*math.pi*.12,abs=.015)
        assert 'pairs' not in loss[direction]
    envelope=quick['robust_envelope']
    assert advanced['robust_envelope']==envelope and not envelope['qualified']
    assert envelope['status']=='diagnostic',envelope['runs'][:1]
    fit=next(g for g in envelope['runs'] if g['status']=='diagnostic')
    assert fit['rate_per_s']==pytest.approx(.5,abs=.015)
    assert fit['stage']=='post_release' and fit['start']>=400
    assert 'points' not in fit and 'slope_indices' not in fit
    linear=quick['linear_damping']
    assert advanced['linear_damping']==linear and linear['status']=='withheld'
    assert not linear['runs'] and 'signed ruler' in linear['reason']
    weak=quick['weak_form']
    assert advanced['weak_form']==weak and weak['status']=='withheld'
    assert not weak['qualified'] and not weak['runs'] and 'signed ruler' in weak['reason']
    balance=quick['energy_loss']
    assert advanced['energy_loss']==balance and balance['status']=='withheld'
    assert not balance['qualified'] and not balance['runs'] and 'signed ruler' in balance['reason']
    history=quick['history_damping']
    assert advanced['history_damping']==history and history['status']=='withheld'
    assert not history['qualified'] and not history['runs'] and 'signed ruler' in history['reason']
    inference=quick['likelihood']
    assert advanced['likelihood']==inference and inference['status']=='withheld'
    assert not inference['qualified'] and not inference['runs'] and 'signed ruler' in inference['reason']
    inverse=quick['nonlinear_inverse']
    assert advanced['nonlinear_inverse']==inverse and inverse['status']=='withheld'
    assert not inverse['qualified'] and not inverse['runs'] and 'signed ruler' in inverse['reason']
    nonlinear=quick['nonlinear_damping']
    assert advanced['nonlinear_damping']==nonlinear and nonlinear['status']=='withheld'
    assert not nonlinear['runs'] and not nonlinear['qualified']
    comparison=advanced['selection']['m2_spectral']
    topology=advanced['selection']['mathlab_topology']
    knn=advanced['selection']['mathlab_knn']
    assert knn.get('unavailable') is None, knn
    assert (knn['start'],knn['stop'],knn['hold_id'])==(400,1201,hold['id'])
    assert knn['stroke_mm']==12.1 and knn['density_kg_m3']==983.5
    assert len(knn['distances'])==24 and knn['withhold'] and knn['candidate_cP'] is None
    energy=advanced['selection']['direct_energy']
    assert energy['grid_rows']==801 and energy['stroke_m']==pytest.approx(.0121)
    assert energy['density_kg_m3']==983.5 and energy['withhold'] and energy['candidate_cP'] is None
    assert energy['opposite_id'] is None and any('opposite' in x for x in energy['input_issues'])
    assert any('probe' in x for x in energy['missing_evidence'])
    assert (topology['start'],topology['stop'])==(400,1201)
    assert topology['grid_rows']==161 and topology['grid_step_s']==.05
    assert topology['frequency_hz']==pytest.approx(1/(2*math.pi*.12),abs=.06)
    assert topology['turns']>=4 and not topology['qualified']
    assert (comparison['equilibrium_id'],comparison['hold_id'])==(eq['id'],hold['id'])
    assert not comparison['qualified'] and comparison['start']>=400
    assert advanced['recovery']==quick['recovery']
    for hz in comparison['estimates'].values():
        assert hz==pytest.approx(1/(2*math.pi*.12),abs=.04)
    with zipfile.ZipFile(io.BytesIO(c.get(path,params=dict(request,download=advanced['review_id'])).content)) as z:
        manifest=json.loads(z.read('manifest.json'))
        assert manifest['selection']['m2_spectral']==comparison
        assert manifest['selection']['mathlab_topology']==topology
        assert manifest['selection']['mathlab_knn']==knn
        assert manifest['selection']['direct_energy']==energy
        assert manifest['linear_damping']==linear
        assert manifest['weak_form']==weak
        assert manifest['energy_loss']==balance
        assert manifest['history_damping']==history
        assert manifest['likelihood']==inference
        assert manifest['nonlinear_inverse']==inverse
        assert manifest['nonlinear_damping']==nonlinear
        full_trace=manifest['magnetic_winding']['runs'][trace['timing_run']]
        assert manifest['relaxation']==relaxation
        assert full_trace['planes'] and all(len(p['cycles'])==trace['windows'] for p in full_trace['planes'])
        saved_peak=next(g for g in manifest['frequency_domain']['runs'] if g['start']==peak['start'])
        assert saved_peak['first_tick_us']==local['first_tick_us']>2**32
        assert sum(saved_peak['power_fraction'])==pytest.approx(1.)
        assert saved_peak['loss']==peak['loss']
        full=next(g for g in manifest['turn_timing']['runs'] if g['start']==local['start'])
        assert full['crossings'][0]==local['first_crossing']
        assert len(full['crossings'])==local['turn_count']-1
        assert full['turn_ticks_us'][0]==local['first_tick_us']>2**32
        exported=manifest['log_decrement']['runs'][loss['timing_run']]
        saved=manifest['robust_envelope']['runs'][fit['timing_run']]
        assert saved['rate_per_s']==fit['rate_per_s'] and len(saved['points'])==fit['swings']
        assert saved['points'][0]['ticks_us'][0]>2**32
        assert saved['slope_indices'][-1]==fit['swings']-1
        for direction in ('peaks','troughs'):
            pairs=exported[direction]['pairs']
            assert len(pairs)==loss[direction]['cycles']
            assert pairs[0]['ticks_us'][0]>2**32
            assert sum(p['elapsed_s'] for p in pairs)==pytest.approx(loss[direction]['elapsed_s'])
            assert all(i in full['turn_rows'] for p in pairs for i in p['rows'])
    assert not r['qualified'] and not storage.list_trials(eid)
    with zipfile.ZipFile(io.BytesIO(c.get(URL+'/bundle').content)) as z:
        meta=json.loads(z.read('metadata.json'))
        assert meta==receipt
        assert hashlib.sha256(z.read('raw.csv')).hexdigest()==meta['sha256']
        assert hashlib.sha256(z.read('events.jsonl')).hexdigest()==meta['events_sha256']
        events=[json.loads(line) for line in z.read('events.jsonl').splitlines()]
        assert [e['workflow'] for e in events if e['kind']=='workflow']==[context]
        assert [m['label'] for m in events if m['kind']=='operator']==[
            'EQUILIBRIUM','HOLD','EQUILIBRIUM','HOLD','CUE','RELEASE']
    assert c.get('/api/raw/archives').json()[0]['sample']=='Test liquid'
    # A reviewed rejection removes the derived trace. The original capture still verifies.
    assert c.post(URL+'/release',json=dict(row=None,source_sha256=r['source_sha256'])).status_code==200
    revised=c.get(URL+'/workflow').json()
    assert revised['selected_row'] is None and 'projection' not in revised
    assert 'unavailable' in revised['v5'] and 'E5_signal_s' not in revised['v5']
    assert 'unavailable' in revised['v6'] and 'E5_signal_s' not in revised['v6']
    assert c.get(path,params=request).status_code==400
    assert raw.verify(raw.directory(31,1))==receipt


def test_imperfect_reference_manual_release_and_repeat(rig):
    eid=sample()
    host,p,c=start(rig,eid,batch=[xyz(i,25000) for i in range(7)])
    mark(c,'EQUILIBRIUM')
    add(host,p,50,26000)
    hold=mark(c,'HOLD',side='positive')
    assert hold['reference']['distance_mm'] is None
    mark(c,'RELEASE')
    add(host,p,100,26000)
    meta=stop(host)
    r=c.get(URL+'/workflow').json()
    assert r['references'][0]['status']=='unavailable'
    assert r['selected_row'] is None and r['rows']==157 and 'unavailable' in r['final4']
    assert c.post(URL+'/release',json=dict(row=56,source_sha256=r['source_sha256'])).status_code==200
    assert c.get(URL+'/workflow').json()['motion']['fresh']==101
    repeat=dict(boot_id=31,recording_id=2,plan=PLAN,workflow=dict(experiment_id=eid,repeat_of=KEY))
    assert c.post('/api/raw/start',json=repeat).status_code==200
    assert c.post('/api/raw/start',json=repeat).status_code==200
    assert p.starts==2 and host.state()['raw']['guide']==dict(step='settle',enhanced=False)
    add(host,p,40,1300)
    host.raw_stop(31,2)
    assert finish(host)['phase']=='connected'
    second=raw.verify(raw.directory(31,2))
    assert second['workflow']['repeat_of']['source_sha256']==r['source_sha256']
    assert raw.verify(raw.directory(31,1))==meta and not storage.list_trials(eid)


def test_recovery_restores_context_and_marks_without_new_start(rig):
    eid=sample()
    host,p,c=start(rig,eid,batch=[xyz(i) for i in range(40)])
    mark(c,'EQUILIBRIUM')
    p.outage=True
    assert finish(host)['phase']=='raw_interrupted'
    assert c.post(URL+'/prefix',json={}).json()['workflow']['experiment_id']==eid
    assert c.get(URL+'/workflow').status_code==400
    host.disconnect()
    p.outage=False
    host.connect('TEST_ONLY')
    assert c.post('/api/raw/resume',json=dict(**KEY,workflow=dict(experiment_id=sample()))).status_code==400
    assert c.post('/api/raw/resume',json=KEY).status_code==200
    status=host.state()['raw']
    assert status['workflow']['experiment_id']==eid and status['guide']['step']=='positive'
    assert not status['cue_ready']
    add(host,p,100,1500)
    mark(c,'HOLD',side='positive',distance_mm=10)
    host._raw_advanced=time.monotonic()-3
    assert c.post('/api/raw/mark',json=dict(**KEY,label='CUE')).status_code==400
    mark(c,'RELEASE')
    assert stop(host)['rows']==140 and p.starts==1
    assert [m['label'] for m in c.get(URL+'/workflow').json()['marks']]==['EQUILIBRIUM','HOLD','RELEASE']


def test_wrong_source_setup_identity_and_damaged_recording(rig):
    host,p,c=rig
    for eid in ['missing',sample(apparatus='absent')]:
        assert c.post('/api/raw/start',json=dict(**KEY,workflow=dict(experiment_id=eid))).status_code==400
    assert p.starts==0
    eid=sample()
    host,p,c=start(rig,eid,batch=[xyz(i) for i in range(30)])
    stop(host)
    repeat=dict(boot_id=31,recording_id=2,workflow=dict(experiment_id=sample(),repeat_of=KEY))
    assert c.post('/api/raw/start',json=repeat).status_code==400
    repeat['workflow']['experiment_id']=eid
    with storage.connect() as db:
        db.execute("UPDATE apparatus SET k=8 WHERE id='prototype-1'")
    assert c.post('/api/raw/start',json=repeat).status_code==400
    assert c.get(URL+'/workflow').json()['workflow']['apparatus']['k']==7
    (raw.directory(31,1)/'raw.csv').write_text('changed fixture')
    assert c.get(URL+'/workflow').status_code==400 and p.starts==1


def test_optional_lcd_and_no_reference_start(rig):
    host,p,c=rig
    host._lcd_supported=False
    ui=len([cmd for cmd in p.commands if cmd[0]=='UI'])
    host,p,c=start(rig,sample(),batch=[xyz(i) for i in range(25)])
    assert stop(host)['rows']==25
    assert len([cmd for cmd in p.commands if cmd[0]=='UI'])==ui
    r=c.get(URL+'/workflow').json()
    assert not r['references'] and not r['marks'] and not r['qualified']
