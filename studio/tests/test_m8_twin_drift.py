"""Synthetic drift on sensor axes, without device access or measured calibration."""
import csv
import io
import json
from copy import deepcopy

import numpy as np
import pytest

from app import twin, twin_api
from app.vector_field import Dipole


def run(c):
    return twin.run(c,lambda *_:None)


@pytest.mark.parametrize('absolute',[False,True])
def test_irregular_elapsed_time_sensor_frame_and_units(absolute):
    t=np.array([12.25,12.26,12.425,13.5,14.75])
    x=np.array([-10.,0.,6.,1.,-2.])
    key='drift_ut_per_s' if absolute else 'drift_normalized_per_s'
    rate=np.array([.02,-.03,.015])
    mag=dict(sensor_roll_deg=18,sensor_pitch_deg=-20)
    if absolute:
        mag.update(moment_am2=.025,background_ut=[4.,5.,-45.],bias_ut=[-.1,.1,2.])
    data=dict(angle=73,sensor_axis='down',sensor_mm=9,fs=40,magnetic={**mag,key:rate.tolist()})
    unchanged=deepcopy(data)
    observed=twin.observe_trajectory(t,x,data)
    clean=twin.observe_trajectory(t,x,data,faults=False)
    delta=(t-t[0])[:,None]*rate
    assert observed['version']==twin.DRIFT_VERSION and observed['origin']=='synthetic'
    assert not observed['qualified'] and observed['drift_in_range'] is None
    assert observed['drift_units']==('µT' if absolute else 'normalized')
    np.testing.assert_array_equal(observed['drift_xyz'],delta)
    assert 'drift_xyz' not in clean
    assert data==unchanged
    np.testing.assert_array_equal(observed['time_s'],t)
    np.testing.assert_array_equal(observed['sensor_valid'],clean['sensor_valid'])
    scale=1.
    if absolute:
        nominal=clean['nominal_xyz_ut']
        np.testing.assert_array_equal(observed['nominal_xyz_ut'],nominal)
        scale=np.linalg.norm(Dipole(twin.config(data)).signal([0.,12.])[1]-
                             Dipole(twin.config(data)).signal([0.,12.])[0])
    else:
        assert observed['nominal_xyz_ut'] is None
    np.testing.assert_allclose(observed['normalized_xyz']-clean['normalized_xyz'],delta/scale,atol=1e-14)
    shifted=twin.observe_trajectory(t-t[0],x,data)
    np.testing.assert_array_equal(shifted['normalized_xyz'],observed['normalized_xyz'])
    print('Synthetic irregular path',observed['drift_units'],'elapsed',t[-1]-t[0],'s, end XYZ',delta[-1])


def test_direction_range_boundary_and_conservative_mask():
    # Centred magnet gives zero nominal X. Hitting either signed limit is invalid.
    for sign in (-1,1):
        mag=dict(moment_am2=.01,limit_ut=15,drift_ut_per_s=[10*sign,0,0])
        obs=twin.observe_trajectory([1,2.49,2.5,3],[0]*4,dict(magnetic=mag))
        assert obs['sensor_valid'].tolist()==obs['drift_in_range'].tolist()==[True,True,False,False]
        assert obs['drift_xyz'][-1,0]==20*sign and np.all(obs['nominal_xyz_ut'][:,0]==0)
    mag=dict(moment_am2=.01,limit_ut=15,bias_ut=[20,0,0],drift_ut_per_s=[-10,0,0])
    obs=twin.observe_trajectory([0,1,2],[0]*3,dict(magnetic=mag))
    assert obs['drift_in_range'].tolist()==[False,True,True]
    assert not obs['sensor_valid'].any()


def test_zero_contrast_never_gains_a_reference_from_drift():
    c=dict(sensor_mount='side',sensor_z_mm=-6,sensor_mm=50,
           magnetic=dict(magnet_tilt_deg=90,magnet_azimuth_deg=90,drift_normalized_per_s=[.02,0,0]))
    obs=twin.observe_trajectory([0,1],[12,0],c)
    assert not obs['sensor_valid'].any() and not obs['normalized_xyz'].any()


def test_seeded_noise_spikes_and_gap_do_not_shift_or_reset():
    x=np.linspace(-8,8,201)
    t=np.arange(len(x))/100
    rates=[.03,-.01,0.]
    opts=dict(seed=622,noise=.02,spikes=.03,gaps=.15,offset=.02)
    c=twin.config(dict(opts,magnetic=dict(drift_normalized_per_s=rates)))
    base=twin.observe_trajectory(t,x,opts)
    changed=twin.observe_trajectory(t,x,c)
    mask=base['sensor_valid']
    assert (~mask).sum()==30 and mask[-1]
    np.testing.assert_array_equal(changed['sensor_valid'],mask)
    np.testing.assert_allclose(changed['normalized_xyz']-base['normalized_xyz'],t[:,None]*rates,atol=1e-14)
    np.testing.assert_array_equal(changed['normalized_xyz'],twin.observe_trajectory(t,x,c)['normalized_xyz'])
    b,valid=twin.sensor(x/1000,c)
    np.testing.assert_allclose(b,changed['normalized_xyz'],atol=1e-14)
    np.testing.assert_array_equal(valid,mask)
    clean=twin.observe_trajectory(t,x,c,faults=False)
    assert clean['sensor_valid'].all()
    np.testing.assert_array_equal(clean['normalized_xyz'],twin.observe_trajectory(t,x,{},faults=False)['normalized_xyz'])


@pytest.mark.parametrize('bad',[None,0,[],[1,2],[1,2,3,4],[True,0,0],['1',2,3],
                                 [np.nan,1,2],[1,2,np.inf],[-1e10,0,0]])
def test_reject_bad_rates(bad):
    for key,moment in [('drift_normalized_per_s',None),('drift_ut_per_s',.02)]:
        with pytest.raises(ValueError,match='drift'):
            twin.config(dict(magnetic={key:bad,'moment_am2':moment}))


@pytest.mark.parametrize('mag',[
    dict(drift_ut_per_s=[1,0,0]),
    dict(moment_am2=.01,drift_normalized_per_s=[.2,0,0]),
    dict(moment_am2=.01,drift_normalized_per_s=[.2,0,0],drift_ut_per_s=[1,0,0]),
    dict(drift=[0,1,2])])
def test_ambiguous_or_wrong_units_rejected(mag):
    with pytest.raises(ValueError):
        twin.config(dict(magnetic=mag))


def test_nonfinite_accumulated_change_refused():
    with pytest.raises(ValueError,match='numerical range'):
        twin.observe_trajectory([-1e308,1e308],[0,0],dict(magnetic=dict(drift_normalized_per_s=[1.,0,0])))


@pytest.mark.parametrize('mag,key',[({},'drift_normalized_per_s'),(dict(moment_am2=.01),'drift_ut_per_s')])
def test_zero_drift_exact_legacy_result(mag,key):
    opts=dict(seconds=2,fs=50,noise=.01,spikes=.02,gaps=.04,memory_limited=True)
    c=twin.config(dict(opts,magnetic=mag))
    zero=twin.config(dict(opts,magnetic={**mag,key:[0,-0.,0]}))
    assert c==zero and key not in zero['magnetic']
    before=run(c)
    assert before==run(zero) and before['version']=='M8.3B'
    assert 'drift' not in before['magnetic'] and len(before['columns'])==(21 if mag else 18)


def test_drift_reuses_motion_clean_bank_and_nominal_field(monkeypatch):
    c=twin.config(dict(seconds=8,fs=50,compare='law'))
    original=run(c)
    def forbidden(*args,**kwargs):
        pytest.fail('Changing only drift must not require new mechanical trajectories.')
    monkeypatch.setattr(twin.forward,'simulate_with_memory',forbidden)
    updated=twin.config(dict(c,magnetic=dict(drift_normalized_per_s=[0,0,.02])))
    first=twin.twin_bank.lookup(c,Dipole(c))
    second=twin.twin_bank.lookup(updated,Dipole(updated))
    np.testing.assert_array_equal(first[2],second[2])
    r=run(updated)
    assert r['bank_support']['target_drift'] and not r['bank_support']['bank_drift']
    assert r['losses']['loss']!=original['losses']['loss']
    assert r['field_profile']==original['field_profile'] and r['sensitivity']==original['sensitivity']
    assert r['columns'][18:]==['Bx_drift_normalized','By_drift_normalized','Bz_drift_normalized']
    for name in ('series','compare'):
        a,b=np.asarray(original[name]),np.asarray(r[name])
        np.testing.assert_array_equal(a[:,:16],b[:,:16])
        np.testing.assert_allclose(b[:,16]-a[:,16],b[:,0]*.02,atol=1e-14)
        np.testing.assert_array_equal(a[:,17],b[:,17])
    assert r['stats']==original['stats'] and r['compare_stats']==original['compare_stats']
    assert r['magnetic']['drift']['base_outside_range'] is None
    print('Synthetic drift changed only the target, unchanged bank, comparison and base mechanical columns')


def test_absolute_csv_and_scenario_roundtrip(monkeypatch):
    c=twin.config(dict(seconds=2,fs=50,memory_limited=True,compare='fluid',gaps=.08,
                       magnetic=dict(moment_am2=.01,limit_ut=15,drift_ut_per_s=[10.,-1.,0.])))
    result=run(c)
    monkeypatch.setattr(twin_api,'result',lambda _:result)
    report=json.loads(twin_api.export('test','json').body)
    assert report['version']==twin.DRIFT_VERSION
    assert run(twin.config(report['config']))==result
    drift=report['magnetic']['drift']
    assert drift['units']=='µT' and drift['end_xyz']==[20.,-2.,0.]
    assert drift['base_outside_range']==drift['comparison_outside_range']==26
    assert report['magnetic']['range_state']=='within' and not report['magnetic']['qualified']
    rows=list(csv.DictReader(io.StringIO(twin_api.export('test','csv').body.decode())))
    assert len(rows)==202
    for case in ('base','comparison'):
        group=[r for r in rows if r['scenario']==case]
        assert all(float(r['Bx_model_uT'])==0. for r in group)
        assert all(float(r['Bx_drift_uT'])==float(r['time_s'])*10 for r in group)
        assert sum(float(r['drift_in_range'])==0 for r in group)==26
        assert sum(float(r['sensor_valid'])==0 for r in group)==34
    print('Nominal full-stroke range',report['magnetic']['range_state'],'synthetic sample checks',drift)
