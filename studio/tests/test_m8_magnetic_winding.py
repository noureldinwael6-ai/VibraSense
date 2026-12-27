"""Offline magnetic winding controls on measured rows or disposable demo data."""
import io
import json
from zipfile import ZipFile

import numpy as np
import pytest

from app import acquisition, magnetic_winding as winding, preprocessing_review as review, storage
from test_m8_ruler import SENSOR, capture, sample, sid
from test_m8_turn_timing import inspect, signal


def loop(direction=1, fraction=.48, offset=0., **kwargs):
    data = signal(**kwargs)
    t = (data['us']-data['us'][0])*1e-6
    y = 1000*fraction*np.exp(-kwargs.get('rate',.22)*t)*np.sin(2*np.pi*kwargs.get('hz',1.6)*t)
    data['xyz'][:,1] = 140+offset+direction*(data['xyz'][:,1]-140+y)
    return data


def save_loop_fixture(setup):
    e = sample(setup,method='direct')
    acquisition.bind_condition(e,'demo','5.1',SENSOR)
    meta,rows = capture()
    meta.update(capture_id=5,held=[280,0,0])
    for i in range(len(rows)):
        t = max(0.,(i-80)*.01)
        amp = 280*np.exp(-.18*t)
        rows[i] = (i,i*10000,round(amp*np.cos(10*t)),round(.5*amp*np.sin(10*t)),0,5,1)
    features,analysis,ok,reason = acquisition.analyze(e,meta,rows,'demo')
    return storage.save_trial(e['id'],'demo',meta,rows,features,analysis,ok,reason,5)['id']


def pairs():
    for i in range(8):
        yield dict(rate=.11+.015*i,hz=1.4+.04*i,noise=.8+.18*i,jitter=18*i,
                   seed=130+i,fraction=.43+.02*i)


def test_mirrored_trajectories_add_direction_on_matched_scalar_evidence():
    differences = []
    signs = []
    for kw in pairs():
        reports = [inspect(loop(direction=sign,**kw))[0] for sign in (1,-1)]
        scalar = []
        for r in reports:
            d = r['magnetic_winding']
            assert d['status']=='diagnostic' and d['simulated'] and not d['qualified']
            g = d['runs'][0]
            turn,band,decay = [r[k]['runs'][0] for k in ('turn_timing','frequency_domain','robust_envelope')]
            assert all((x['start'],x['stop'])==(g['start'],g['stop']) for x in (turn,band,decay))
            assert g['peak_hz']==turn['peaks']['frequency_hz']
            assert g['crossing_hz']==turn['zero']['frequency_hz']
            assert g['spectrum']['frequency_hz']==band['frequency_hz']
            assert g['envelope']['rate_per_s']==decay['rate_per_s']
            scalar.append([g['peak_hz'],g['crossing_hz'],band['frequency_hz'],decay['rate_per_s']])
            plane = g['planes'][0]
            assert plane['plane']=='XY' and plane['longest_streak']>=5
            signs.append(plane['winding'])
            assert r['recovery']['results']['mechanical_damping']['value'] is None
            assert r['recovery']['results']['dynamic_viscosity']['value'] is None
        differences.append(abs(np.subtract(*scalar)))
    assert signs==[1,-1]*8
    assert np.max(differences)<1.e-10
    print('Mirrored XY pairs, scalar ties at 1e-10, correct signs, maximum differences in turn, crossing, FFT Hz and decay 1/s',
          len(differences),sum(max(row)<1.e-10 for row in differences),len(signs),np.max(differences,axis=0).tolist())


@pytest.mark.parametrize('order,expected', [([0,1,2],'XY'),([0,2,1],'XZ'),([2,0,1],'YZ')])
def test_fixed_sensor_axes_and_observed_cycle_evidence(order,expected):
    data = loop(direction=-1,jitter=120)
    data['us'] += 2**32-200000
    for key in ('eq','hold','xyz'):
        data[key] = data[key][...,order]
    r,s,_ = inspect(data,sign=-1)
    d = r['magnetic_winding']
    g = d['runs'][0]
    timing = r['turn_timing']['runs'][g['timing_run']]
    p = next(v for v in g['planes'] if v['plane']==expected)
    assert p['winding']==-1 and p['min_clearance_scales']>4
    assert g['first_tick_us']==s['tick_us'][g['start']]>2**32
    assert g['last_tick_us']==s['tick_us'][g['stop']-1]
    assert len(p['cycles'])==len(timing['turn_rows'])-2==g['windows']
    for i,item in enumerate(p['cycles']):
        a,b = item['start'],item['stop']
        assert [a,b-1]==timing['turn_rows'][i:i+3:2]
        x,y = (data['xyz'][a:b,k]-data['eq'][k] for k in map('XYZ'.index,expected))
        z = x+1j*y
        angle = np.unwrap(np.angle(np.r_[z,z[0]]))
        assert (angle[-1]-angle[0])/(2*np.pi)==pytest.approx(item['winding'])
        assert item['full']['winding']==item['alternate']['winding']==-1
        assert item['full']['clearance_scales']>4 and item['alternate']['max_step_deg']<=90
    assert all(v['status']=='withheld' for v in g['planes'] if v is not p)


@pytest.mark.parametrize('turns',[-2,-1,1,2])
def test_polygon_winding_and_clearance_under_bounded_perturbation(turns):
    t = np.linspace(0,2*np.pi*turns,129)
    xy = 30*np.column_stack([np.cos(t),np.sin(t)])
    check = winding._polygon(xy)
    assert check['winding']==turns
    assert check['clearance_scales']==pytest.approx(30*np.cos(t[1]/2))
    phase = np.random.default_rng(43).uniform(0,2*np.pi,len(t))
    perturbed = xy+2*np.column_stack([np.cos(phase),np.sin(phase)])-[0.,2.]
    assert winding._polygon(perturbed)['winding']==turns


def test_zero_is_distinct_from_unresolved_and_close_edges_are_checked():
    off = inspect(loop(fraction=0.,offset=240.))[0]['magnetic_winding']
    assert off['runs'][0]['planes'][0]['winding']==0
    through = inspect(loop(fraction=0.))[0]['magnetic_winding']
    assert through['status']=='withheld'
    assert all('winding' not in p for p in through['runs'][0]['planes'])
    for points,reason in [([[10,0],[10,0],[-10,0]],'near equilibrium'),
                          ([[10,0],[10,10],[0,10]],'wide closing angle'),
                          ([[10,0],[-5,10],[10,0]],'large angular step')]:
        assert winding._polygon(np.array(points,dtype=float))['reason']==reason
    # Full rows give 60° steps, alternate rows give unresolved 120° steps.
    t = np.linspace(0,2*np.pi,7)
    failure = winding._cycle(20*np.column_stack([np.cos(t),np.sin(t)]),0,7)
    assert failure['full']['winding']==1 and failure['reason']=='alternate rows large angular step'
    assert 'winding' not in failure


@pytest.mark.parametrize('fault',['clock','repair','stage','unobserved','dropped','nonfinite','segment','unreliable'])
def test_no_interval_spans_bad_support(fault):
    r,s,_ = inspect(loop())
    if fault=='clock':s['tick_us'][490:]+=30000
    if fault=='repair':s['reconstructed'][490]=True
    if fault=='stage':s['stage'][490]='hold'
    if fault=='unobserved':s['observed'][490]=False
    if fault=='dropped':s['retained'][490]=False
    if fault=='nonfinite':s['clean_y'][490]=np.nan
    if fault=='segment':s['segment'][490:]+=1
    if fault=='unreliable':s['reliable'][490]=False
    d = winding.compare(r,s)
    assert d['status']=='withheld' and not d['runs'][0]['planes']
    assert 'original XYZ' in d['runs'][0]['reason']


@pytest.mark.parametrize('fault',['weak','release','reference','noise','short','undersampled','budget','thin'])
def test_measurement_and_resource_gates(monkeypatch,fault):
    data = loop()
    if fault=='weak':data=loop(noise=160.)
    if fault=='reference':data=loop(refs=False)
    if fault=='release':data['release']=None
    if fault=='short':data=loop(n=200)
    if fault=='undersampled':data=loop(hz=9.,rate=.05)
    if fault=='thin':data=loop(fraction=.03)
    if fault=='budget':monkeypatch.setitem(winding.LIMITS,'max_windows',4)
    r,s,_ = inspect(data)
    if fault=='noise':r['noise']['sd_counts'][0]=0
    d = winding.compare(r,s)
    assert d['status']=='withheld' and d['reason']
    assert all('winding' not in p for g in d['runs'] for p in g['planes'])


@pytest.mark.parametrize('split',[True,False])
def test_direction_reversal_is_not_averaged(split):
    data = loop()
    data['xyz'][500:,1] = 280-data['xyz'][500:,1]
    if split:data['flags'][500]='STALE'
    r,s,_ = inspect(data)
    d = r['magnetic_winding']
    assert d['status']=='conflict' and 'winding' not in d
    if split:
        assert d['split_support'] and len(d['runs'])==2
        assert [g['planes'][0]['winding'] for g in d['runs']]==[1,-1]
        assert d['runs'][0]['stop']<=500<d['runs'][1]['start']
    else:
        p = d['runs'][0]['planes'][0]
        assert p['status']=='conflict' and 'winding' not in p
        # One window covers opposing half-turns that cancel at the reversal.
        assert {item['winding'] for item in p['cycles']}=={1,0,-1}
        zero, = [c for c in p['cycles'] if c['winding']==0]
        a,b = zero['start'],zero['stop']
        assert a<500<b
        x,y = (data['xyz'][a:b,:2]-data['eq'][:2]).T
        z = x+1j*y
        angles = np.unwrap(np.angle(np.r_[z,z[0]]))
        assert angles[-1]-angles[0]==pytest.approx(0.,abs=1.e-10)


def test_unmatched_decay_clock_and_scalar_conflicts_stay_separate():
    r,s,_ = inspect(loop(rate=.55))
    g = r['magnetic_winding']['runs'][0]
    assert g['envelope']==dict(status='unmatched')
    assert r['robust_envelope']['runs'][0]['stop']!=g['stop']
    r,s,_ = inspect(loop(jitter=1200))
    g = r['magnetic_winding']['runs'][0]
    assert g['status']=='diagnostic' and g['spectrum']['status']=='withheld'
    assert 'frequency_hz' not in g['spectrum']
    r['frequency_domain']['runs'][0].update(status='conflict',reason='competing peaks')
    d = winding.compare(r,s)
    assert d['status']=='conflict' and not d['runs'][0]['planes']


def test_demo_review_export_and_version_binding(sid,monkeypatch):
    name = save_loop_fixture(sid)
    before = storage.get_trial(name)
    result = review.buffered(name)
    full = result[0]['magnetic_winding']
    view = review.preview(result)
    d = view['magnetic_winding']
    assert not d['qualified'] and d['simulated'] and d['status']=='diagnostic'
    g = d['runs'][0]
    p = g['planes'][0]
    assert p['winding']==1 and 'cycles' not in p
    assert len(p['example']['counts'])<=128
    assert len(winding.preview(dict(full,runs=full['runs']*16))['runs'])==12
    with ZipFile(io.BytesIO(review.bundle(result,view['review_id']))) as z:
        manifest = json.loads(z.read('manifest.json'))
        assert manifest['magnetic_winding']==full
        assert z.read('raw.csv')==result[2].read_bytes()
        assert len(full['runs'][0]['planes'][0]['cycles'])==g['windows']
        assert manifest['linear_damping']['status']=='withheld'
    print('Demo XY rows, winding, windows, minimum clearance in noise scales',
          g['start'],g['stop']-1,p['winding'],g['windows'],p['min_clearance_scales'])
    monkeypatch.setattr(winding,'VERSION','changed')
    changed = review.buffered(name)
    assert changed[0]['review_id']!=view['review_id']
    with pytest.raises(ValueError,match='changed'):
        review.bundle(changed,view['review_id'])
    assert storage.get_trial(name)==before
