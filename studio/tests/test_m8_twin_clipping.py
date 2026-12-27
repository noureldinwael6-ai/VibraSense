"""Synthetic M8.6B sensor clipping, independent of acquisition and qualification."""
import csv
import io
import json

import numpy as np
import pytest

from app import twin, twin_api
from app.vector_field import Dipole


def run(data):
    return twin.run(twin.config(data),lambda *_:None)


@pytest.mark.parametrize('axis',[0,1,2])
@pytest.mark.parametrize('sign',[-1,1])
def test_exact_limit_and_overshoot_by_sensor_axis(axis,sign):
    # Cancel the constant resting field exactly. The remaining change is sensor-frame drift.
    mag=dict(moment_am2=.02,limit_ut=15,clipping=True,sensor_roll_deg=37,sensor_pitch_deg=19)
    c=dict(sensor_mm=9,angle=45,magnetic=mag)
    rest=Dipole(twin.config(c)).observe([0])[2][0]
    mag.update(bias_ut=(-rest).tolist(),drift_ut_per_s=(10*sign*np.eye(3)[axis]).tolist())
    out=twin.observe_trajectory([3.,4.25,4.5,4.75],[0]*4,c)
    assert out['origin']=='synthetic' and not out['qualified'] and out['version']==twin.CLIP_VERSION
    np.testing.assert_array_equal(out['nominal_xyz_ut'],np.zeros((4,3)))
    np.testing.assert_array_equal(out['clipped_xyz_ut'][:,axis],sign*np.array([0.,12.5,15.,15.]))
    np.testing.assert_array_equal(out['clip_state_xyz'][:,axis],sign*np.array([0,0,1,1]))
    assert not np.delete(out['clip_state_xyz'],axis,axis=1).any()
    assert out['sensor_valid'].tolist()==out['drift_in_range'].tolist()==[True,True,False,False]
    stats=out['clip_summary']
    assert stats['at_limit']==2 and stats['beyond_limit']==1 and stats['missing']==0
    assert stats['positive_xyz' if sign>0 else 'negative_xyz'][axis]==2


def test_missing_rows_do_not_become_sensor_values_or_counts():
    mag=dict(moment_am2=.01,limit_ut=15,bias_ut=[22,-15,0],clipping=True)
    data=dict(magnetic=mag,gaps=.1)
    t=np.arange(10)*.02
    obs=twin.observe_trajectory(t,np.zeros(10),data)
    assert obs['clip_summary']==dict(at_limit=9,beyond_limit=9,missing=1,
                                     positive_xyz=[9,0,0],negative_xyz=[0,9,0])
    assert obs['clipped_xyz_ut'].tolist()[3]==obs['clip_state_xyz'].tolist()[3]==[None]*3
    assert obs['clipped_xyz_ut'][0,:2].tolist()==[15.,-15.]
    np.testing.assert_array_equal(obs['clipped_xyz_ut'][:,2].compressed(),
                                  np.delete(obs['nominal_xyz_ut'][:,2],3))
    assert not obs['sensor_valid'].any()
    clean=twin.observe_trajectory(t,np.zeros(10),data,faults=False)
    assert 'clipped_xyz_ut' not in clean and not clean['sensor_valid'].any()
    np.testing.assert_array_equal(clean['nominal_xyz_ut'],obs['nominal_xyz_ut'])
    print('Synthetic two-axis limit, one missing sample',obs['clip_summary'])


def test_no_reference_or_inward_drift_cannot_restore_validity():
    mag=dict(moment_am2=.01,limit_ut=15,clipping=True,bias_ut=[20,0,0],drift_ut_per_s=[-10,0,0])
    out=twin.observe_trajectory([0,1,2],[0]*3,dict(magnetic=mag))
    assert out['clipped_xyz_ut'][:,0].tolist()==[15.,10.,0.]
    assert out['clip_state_xyz'][:,0].tolist()==[1,0,0]
    assert not out['sensor_valid'].any()
    data=dict(sensor_mount='side',sensor_mm=50,sensor_z_mm=-6,magnetic=dict(
        moment_am2=.01,magnet_tilt_deg=90,magnet_azimuth_deg=90,clipping=True,limit_ut=1))
    obs=twin.observe_trajectory([0,1],[0,12],data)
    assert not obs['sensor_valid'].any() and obs['clip_summary']['at_limit']==2


@pytest.mark.parametrize('mag',[
    dict(clipping=True),dict(moment_am2=.01,clipping=True),dict(limit_ut=1,clipping=True),
    dict(moment_am2=.01,limit_ut=0,clipping=True),dict(moment_am2=.01,limit_ut=-1,clipping=True),
    dict(moment_am2=.01,limit_ut=np.inf,clipping=True),dict(moment_am2=np.nan,limit_ut=15,clipping=True),
    *[dict(moment_am2=.01,limit_ut=15,clipping=value) for value in (0,1,None,'true',[],{})]])
def test_requires_unambiguous_choice_scale_and_limit(mag):
    with pytest.raises(ValueError):
        twin.config(dict(magnetic=mag))


def test_clip_only_export_and_legacy_defaults(monkeypatch):
    mag=dict(moment_am2=.01,limit_ut=8.)
    data=dict(seconds=2,fs=50,compare='none',memory_limited=True)
    baseline=run(dict(data,magnetic=mag))
    assert run(dict(data,magnetic=dict(mag,clipping=False)))==baseline
    c=twin.config(dict(data,magnetic=dict(mag,clipping=True)))
    clipped=run(c)
    rows,stats=twin.solve(c,c['cp'],c['law'],8,24)
    assert rows.tolist()==clipped['series'] and clipped['compare'] is None
    assert clipped['columns'][:-6]==baseline['columns'] and 'drift' not in clipped['magnetic']
    assert clipped['magnetic']['clipping']['comparison'] is None
    assert rows[0,20]>8 and rows[0,23]==8 and rows[0,26]==1 and rows[0,17]==0
    monkeypatch.setattr(twin_api,'result',lambda _:clipped)
    report=json.loads(twin_api.export('test','json').body)
    assert report['version']==twin.CLIP_VERSION and report['config']['magnetic']['clipping'] is True
    assert run(report['config'])==clipped


def test_clipping_leaves_motion_faults_bank_and_analysis_untouched(monkeypatch):
    mag=dict(moment_am2=.01,limit_ut=15,drift_ut_per_s=[10.,-1.,0.])
    data=dict(seconds=8,fs=50,compare='fluid',noise=.02,offset=.23,spikes=.02,gaps=.08)
    base=run(dict(data,magnetic=mag))
    def forbidden(*args,**kwargs):
        pytest.fail('Clipping must reuse the existing mechanical trajectories.')
    monkeypatch.setattr(twin.forward,'simulate_with_memory',forbidden)
    r=run(dict(data,magnetic=dict(mag,clipping=True)))
    assert r['losses'] and r['losses']==base['losses']
    for key in ('stats','compare_stats','convergence','sensitivity','field_profile','bank_support'):
        assert r[key]==base[key]
    assert r['magnetic']['drift']==base['magnetic']['drift']
    assert r['columns'][-6:]==['Bx_clipped_uT','By_clipped_uT','Bz_clipped_uT',
                              'Bx_limit_state','By_limit_state','Bz_limit_state']
    for key in ('series','compare'):
        assert [row[:-6] for row in r[key]]==base[key]
    metadata=r['magnetic']['clipping']
    assert not metadata['qualified'] and metadata['origin']=='synthetic'
    assert metadata['base']==metadata['comparison']
    monkeypatch.setattr(twin_api,'result',lambda _:r)
    report=json.loads(twin_api.export('test','json').body)
    assert report['magnetic']['clipping']==metadata
    assert run(report['config'])==r
    csv_rows=list(csv.DictReader(io.StringIO(twin_api.export('test','csv').body.decode())))
    assert len(csv_rows)==802
    for name in ('base','comparison'):
        rows=[row for row in csv_rows if row['scenario']==name]
        assert len(rows)==401
        for i,row in enumerate(rows):
            if 133<=i<165:
                assert all(row[k]=='' for k in r['columns'][-6:])
                assert float(row['sensor_valid'])==0
            else:
                # X is centred. Only the explicit µT drift contributes to this component.
                assert float(row['Bx_clipped_uT'])==min(15.,10.*float(row['time_s']))
                assert float(row['Bx_limit_state'])==(1 if i>=75 else 0)
        assert metadata[name]['missing']==32 and metadata[name]['at_limit']==294
        assert metadata[name]['beyond_limit']==293
    print('Synthetic base and comparison, unchanged bank loss and fault masks',metadata['base'])
