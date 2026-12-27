"""Offline conversion clock, seeded transmission-independent loss and observation masks."""
import csv
import io
import json

import numpy as np
import pytest

from app import twin, twin_api, twin_bank, twin_conversions, vector_field


def run(data):
    return twin.run(twin.config(data),lambda *_:None)


@pytest.mark.parametrize('bad',[
    dict(conversion_hz=True),dict(conversion_hz='50'),dict(conversion_hz=-1),
    dict(conversion_hz=201),dict(conversion_hz=50.5),dict(conversion_hz=float('nan')),
    dict(conversion_hz=0,conversion_loss_pct=1),dict(conversion_loss_pct=True),
    dict(conversion_loss_pct=-1),dict(conversion_loss_pct=100.01),dict(conversion_loss_pct=float('inf'))])
def test_invalid_conversion_inputs(bad):
    with pytest.raises(ValueError,match='conversion'):
        twin.config(dict(magnetic={'conversion_hz':100,**bad}))


@pytest.mark.parametrize('origin',[0.,-2.,3.,1000.])
@pytest.mark.parametrize('rate',[50,100,200])
def test_conversion_cadence_repeated_values_and_read_origin(origin,rate):
    t=origin+np.arange(201)/100
    obs=twin.observe_trajectory(t,np.zeros(201),dict(magnetic=dict(conversion_hz=rate)))
    path=obs['conversion']
    assert obs['version']==twin_conversions.VERSION and not obs['qualified']
    np.testing.assert_array_equal(obs['time_s'],t)
    fresh=np.arange(201)%2==0 if rate==50 else np.ones(201,dtype=bool)
    np.testing.assert_array_equal(path['fresh_xyz'],fresh)
    np.testing.assert_array_equal(path['stale'],~fresh)
    assert not path['unavailable'].any() and not path['gap'].any()
    np.testing.assert_array_equal(path['sensor_valid'],fresh)
    np.testing.assert_array_equal(path['due'],np.diff(np.arange(201)*rate//100,prepend=-1))
    assert path['time_s'].count()==int(fresh.sum())
    np.testing.assert_allclose(path['time_s'].compressed(),t[fresh],atol=1e-11,rtol=0)
    for axis in range(3):
        assert path['normalized_xyz'][:,axis].tolist()==[0. if good else None for good in fresh]
    assert path['nominal_xyz_ut'] is None


@pytest.mark.parametrize('origin',[-2.,0.,3.,1000.,1_700_000_000.])
def test_read_one_microsecond_early_then_on_boundary(origin):
    t=origin+np.array([0,.009999,.01,.010001,.02])
    path=twin.observe_trajectory(t,np.zeros_like(t),dict(magnetic=dict(conversion_hz=100)))['conversion']
    assert path['due'].tolist()==[1,0,1,0,1]
    assert path['fresh_xyz'].tolist()==[True,False,True,False,True]


def test_all_fresh_at_aligned_times_preserve_rotating_lateral_observations():
    mag=dict(conversion_hz=200,orientation_axis='X',orientation_peak_deg=-25,orientation_hz=4,
             lateral_x_mm=3,lateral_y_mm=-4,lateral_hz=2,moment_am2=.01,
             limit_ut=15,clipping=True,drift_ut_per_s=[10.,-1.,0.])
    t=np.arange(201)/100
    data=dict(magnetic=mag,noise=.02,spikes=.02)
    obs=twin.observe_trajectory(t,12*np.cos(3*t),data)
    converted=obs['conversion']
    assert converted['fresh_xyz'].all() and not converted['age_us'].any()
    for key in ('normalized_xyz','nominal_xyz_ut','sensor_valid','clipped_xyz_ut','clip_state_xyz'):
        np.testing.assert_array_equal(converted[key],obs['orientation'][key])
    clean=twin.observe_trajectory(t,12*np.cos(3*t),data,faults=False)
    assert 'conversion' not in clean and clean['version']==twin.ORIENTATION_VERSION


def test_irregular_poll_never_reuses_conversion_or_equates_long_interval_to_loss():
    t=np.array([0,.006,.018,.019,.046,.05,.051])
    x=10-100*t
    mag=dict(conversion_hz=100,moment_am2=.01,drift_ut_per_s=[2,-1,0])
    r=twin.observe_trajectory(t,x,dict(magnetic=mag))
    path=r['conversion']
    assert path['due'].tolist()==[1,0,1,0,3,1,0]
    assert path['time_s'].tolist()==[0,None,.01,None,.04,.05,None]
    np.testing.assert_allclose(path['age_us'].compressed(),[0,8000,6000,0],atol=1e-8)
    pos=np.array([10,9,6,5])
    np.testing.assert_allclose(path['x_mm'].compressed(),pos)
    np.testing.assert_allclose(path['nominal_xyz_ut'][:,2].compressed(),.002/((68-pos)*.001)**3)
    np.testing.assert_allclose(path['drift_xyz'][:,0].compressed(),2*np.array([0,.01,.04,.05]))
    assert path['fresh_xyz'][4] and path['sensor_valid'][4]


def test_all_due_slots_fail_without_fake_zeros_or_saturation():
    mag=dict(conversion_hz=100,conversion_loss_pct=100,moment_am2=.01,limit_ut=1,
             clipping=True,drift_ut_per_s=[3,0,0])
    r=run(dict(fs=100,seconds=2,compare='none',magnetic=mag))
    meta=r['magnetic']['conversions']
    info=meta['base']
    assert meta['comparison'] is None and meta['pre_release'] is None
    assert info['fresh']==info['valid']==info['paired_samples']==info['stale']==0
    assert info['unavailable']==info['attempts']==201
    assert info['peak_delta_normalized'] is None and info['longest_fresh_interval_s'] is None
    assert info['clipping']['missing']==201 and info['clipping']['at_limit']==0
    assert r['magnetic']['clipping']['base']['at_limit']==201
    for row in r['series']:
        rec=dict(zip(r['columns'],row,strict=True))
        assert rec['conversion_unavailable']==1 and rec['conversion_sensor_valid']==0
        for key in ('time_s','age_us','x_mm','Bx_normalized','By_model_uT','Bz_clipped_uT',
                    'Bx_limit_state','drift_in_range'):
            assert rec['conversion_'+key] is None
    json.dumps(r,allow_nan=False)


def test_fresh_is_independent_of_saturation_and_existing_gap_takes_precedence():
    mag=dict(conversion_hz=50,moment_am2=.01,limit_ut=1,clipping=True)
    data=dict(magnetic=mag,gaps=.1)
    t=np.arange(101)/100
    r=twin.observe_trajectory(t,np.zeros(101),data)
    path=r['conversion']
    assert path['gap'].sum()==10 and path['gap'][33:43].all()
    assert path['fresh_xyz'].sum()==46 and path['stale'].sum()==45
    assert not path['sensor_valid'].any()
    assert path['clip_summary']['missing']==55 and path['clip_summary']['at_limit']==46
    assert path['clipped_xyz_ut'][0,2]==1 and path['clip_state_xyz'][0,2]==1
    assert path['clipped_xyz_ut'][1].count()==path['clipped_xyz_ut'][34].count()==0
    assert 'conversion' not in twin.observe_trajectory(t,np.zeros(101),data,faults=False)


def test_loss_seed_and_newest_successful_slot_when_multiple_are_due():
    t=np.arange(201)/50
    data=dict(fs=50,seed=123,magnetic=dict(conversion_hz=200,conversion_loss_pct=50))
    def sample(**overrides):
        return twin.observe_trajectory(t,np.zeros_like(t),{**data,**overrides})['conversion']
    first=sample()
    repeated=sample(noise=.02,spikes=.04)
    other=sample(seed=456)
    assert first['time_s'].tolist()==repeated['time_s'].tolist()!=other['time_s'].tolist()
    assert first['unavailable'].any() and not first['stale'].any()
    assert np.any(first['age_us'].compressed()>4900)
    times=first['time_s'].compressed()
    assert np.all(np.diff(times)>0)
    fresh=first['fresh_xyz']
    assert np.all(times<=t[fresh]) and np.all(times>np.r_[-1,t[:-1]][fresh])
    np.testing.assert_allclose(times*200,np.rint(times*200),atol=1e-10)


def test_reuse_disabled_compatibility_no_inference_across_absences(monkeypatch):
    data=dict(seconds=8,fs=50,compare='fluid',noise=.01,spikes=.02,gaps=.08)
    ref=run(data)
    assert ref['losses'] and 'conversions' not in ref['magnetic']
    def forbidden(*args,**kwargs):
        pytest.fail('No new mechanical solve or regular bank fit for simulated conversions.')
    monkeypatch.setattr(twin.forward,'simulate_with_memory',forbidden)
    assert run(dict(data,magnetic=dict(conversion_hz=0,conversion_loss_pct=0)))==ref
    monkeypatch.setattr(twin_bank,'bank',forbidden)
    c=twin.config(dict(data,magnetic=dict(conversion_hz=30,conversion_loss_pct=10)))
    r=run(c)
    assert r['losses'] is None and r['bank_support']['status']=='withheld'
    assert r['bank_note']==twin_conversions.BANK_REASON
    with pytest.raises(ValueError,match='regular observation'):
        twin_bank.design(c)
    with pytest.raises(ValueError,match='regular observation'):
        twin_bank.lookup(c,vector_field.Dipole(c))
    for key in ('stats','compare_stats','convergence','sensitivity','warnings','field_profile'):
        assert r[key]==ref[key]
    n=len(ref['columns'])
    assert r['columns'][:n]==ref['columns']
    for key in ('series','compare'):
        assert [row[:n] for row in r[key]]==ref[key]
    assert twin.solve(c,c['cp'],c['law'],16,48)[0].tolist()==r['series']
    assert not any('uT' in key for key in r['columns'])


def test_seeded_combined_attempts_replay_masks_and_export(monkeypatch):
    mag=dict(orientation_peak_deg=-25,orientation_axis='X',orientation_hz=4,
             lateral_x_mm=3,lateral_y_mm=-4,lateral_hz=2,clipping=True,
             moment_am2=.01,limit_ut=15,drift_ut_per_s=[10.,-1.,0.],
             hand_peak_mm=-3,hand_duration_s=.5,hand_lead_s=.25,jitter_us=4000)
    data=dict(seconds=2,fs=100,compare='law',recording='water_batch1_fault',
              noise=.02,spikes=.02,gaps=.08,offset=.01)
    ref=run(dict(data,magnetic=mag))
    r=run(dict(data,magnetic=dict(mag,conversion_hz=80,conversion_loss_pct=25)))
    assert r['recording']==ref['recording']
    for key in ('drift','clipping','lateral','orientation','hand','jitter'):
        assert r['magnetic'][key]==ref['magnetic'][key]
    for original,result in [(ref,r),(ref['pre_release'],r['pre_release'])]:
        n=len(original['columns'])
        assert result['columns'][:n]==original['columns']
        assert [row[:n] for row in result['series']]==original['series']
    monkeypatch.setattr(twin_api,'result',lambda _:r)
    report=json.loads(twin_api.export('test','json').body)
    assert report['replay_sha256']==ref['recording']['hash'] and run(report['config'])==r
    metadata=report['magnetic']['conversions']
    assert report['version']==twin_conversions.VERSION and metadata['reference_version']==ref['version']
    assert metadata['origin']=='synthetic' and not metadata['qualified']
    assert metadata['attempt_clock']=='jitter_time_s'
    rows=list(csv.DictReader(io.StringIO(twin_api.export('test','csv').body.decode())))
    assert len(rows)==602
    hold,base,compare=rows[:200],rows[200:401],rows[401:]
    for group,label in [(hold,'pre_release'),(base,'base'),(compare,'comparison')]:
        info=metadata[label]
        assert info['attempts']==len(group)==sum(info[k] for k in ('fresh','stale','unavailable','gaps'))
        assert info['fresh'] and info['stale'] and info['unavailable'] and info['gaps']==16
        assert info['valid']==sum(float(row['conversion_sensor_valid']) for row in group)
        assert info['clipping']['missing']==len(group)-info['fresh']
        paired=[]
        previous=-np.inf
        for row in group:
            status=['conversion_'+s for s in ('gap','fresh_xyz','stale','unavailable')]
            assert sum(float(row[k]) for k in status)==1
            if float(row['conversion_fresh_xyz']):
                time=float(row['conversion_time_s'])
                assert previous<time<=float(row['jitter_time_s'])
                if label=='pre_release':
                    shift=-3*np.sin(np.pi*np.clip((-time-.25)/.5,0,1))**2
                    assert float(row['conversion_x_mm'])==pytest.approx(12+shift)
                before=float(row['conversion_Bx_model_uT'])+10*time
                assert float(row['conversion_Bx_clipped_uT'])==pytest.approx(np.clip(before,-15,15))
            else:
                assert float(row['conversion_sensor_valid'])==0
                for key in ('time_s','age_us','Bx_normalized','By_model_uT','Bz_clipped_uT','Bx_limit_state'):
                    assert row['conversion_'+key]==''
            if float(row['conversion_sensor_valid']) and float(row['jitter_sensor_valid']):
                paired.append(np.linalg.norm([float(row[f'conversion_B{a}_normalized'])-
                                              float(row[f'jitter_B{a}_normalized']) for a in 'xyz']))
            previous=float(row['jitter_time_s'])
        assert len(paired)==info['paired_samples'] and info['peak_delta_normalized']==pytest.approx(max(paired))
    assert [r['conversion_time_s'] for r in base]==[r['conversion_time_s'] for r in compare]
    print('Synthetic 80 Hz conversions, 25% loss, jittered 100 Hz reads, seed 2718',metadata['base'])
