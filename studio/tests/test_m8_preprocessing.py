"""M8.4A numerical fixtures and loopback evidence. No actual board or physical accuracy claim."""
import csv
import hashlib
import io
import json
from zipfile import ZipFile

import numpy as np
import pytest
from scipy.optimize import least_squares

from app import acquisition, preprocessing as prep, preprocessing_review as review, raw_recording, storage
from test_m8_sensor import rig
from test_m8_workflow import URL, add, mark, sample, start, stop, xyz
from test_m8_ruler import sid, revision, SENSOR, capture, sample as buffered_sample, points


def linear(n=100):
    return np.arange(n)*10000,np.column_stack([np.arange(n),np.full(n,10),np.full(n,20)]),['']*n


def test_faults_never_overwrite_observations_or_hide_conversions():
    us,x,flags=linear()
    flags[10:12]=['IO_ERROR','STALE']
    flags[23:26]=['AXIS_IO_ERROR']*3
    x[32,1]=32767
    flags[38]='OVERFLOW'
    x[45,2]+=3000
    flags[62]='SKIPPED_CONVERSION'
    flags[69]='POSSIBLE_NONLINEARITY'
    flags[80]='STATUS_IO_ERROR'
    us[80:]+=45000
    us[91:]-=900000
    original=us.copy(),x.copy(),flags.copy()
    r,s=prep.process(us,x,flags,release=50)
    assert np.array_equal(us,original[0]) and np.array_equal(x,original[1]) and flags==original[2]
    assert r['timing_breaks']==2 and r['flag_counts']['DIGITAL_RAIL']==1
    assert s['observed'][45] and s['spike_axes'][45]=='Z' and not s['retained'][45]
    assert s['retained'][62] and s['observed'][69] and not s['retained'][69]
    assert np.flatnonzero(s['reconstructed']).tolist()==[10,11,45]
    assert s['clean_z'][45]==20 and s['clean_x'][11]==11
    assert np.isnan(s['signal'][[23,24,25,32,38,69,80]]).all()
    assert not np.any(s['reliable']&s['reconstructed'])
    assert r['retained']+r['reconstructed']+r['unavailable']==len(x)
    assert all(np.isfinite(s['signal'])==(s['retained']|s['reconstructed']))
    assert not s['filter_applied'][8:14].any()
    assert not s['filter_applied'][89:93].any()
    for interval in r['intervals']:
        a,b=interval['start'],interval['stop']
        assert s['retained'][a:b].all() and b-a>=5 and s['segment'][a]==s['segment'][b-1]
        assert len(set(s['stage'][a:b]))==1


@pytest.mark.parametrize('fault',['edge','stage','clock','step','rail','overflow','long','unexplained','sequence','slope'])
def test_no_unsupported_interpolation(fault):
    us,x,flags=linear()
    i=0 if fault=='edge' else 40
    flags[i]='STALE'
    if fault=='clock':us[i+1:]=us[i+1:]-10000
    if fault=='step':x[i+1:,0]+=200
    if fault=='slope':x[i+2,0]+=300
    if fault=='rail':x[i,0]=-32768
    if fault=='overflow':flags[i]+='|OVERFLOW'
    if fault=='sequence':flags[i]+='|SEQUENCE_BREAK'
    if fault=='long':flags[i:i+3]=['STALE']*3
    if fault=='unexplained':
        x=x.astype(float)
        x[i]=np.nan
        flags[i]=''
    r,s=prep.process(us,x,flags,release=i if fault=='stage' else None)
    assert not s['reconstructed'][i] and np.isnan(s['signal'][i])
    assert not r['qualified']


def test_real_tick_interpolation_and_filter_reproduce_polynomials():
    us,x,flags=linear()
    us[22]+=1500
    flags[22]='STALE'
    r,s=prep.process(us,x,flags)
    assert s['clean_x'][22]==pytest.approx(22.15)
    assert r['reconstructed']==1
    flags[22]=''
    t=us/1e6
    x=np.column_stack([100+500*t**2,np.zeros(len(t)),np.zeros(len(t))])
    _,s=prep.process(us,x,flags,eq=[100,0,0],hold=[600,0,0])
    np.testing.assert_allclose(s['filtered'][2:-2],t[2:-2]**2,atol=1e-11)
    assert np.isnan(s['filtered'][[0,1,-2,-1]]).all()


def test_weak_references_and_isolated_outlier_prefer_signed_robust_axis():
    us,x,flags=linear(900)
    y=np.sin(us*1.6e-5)
    x=np.column_stack([800*y,-400*y,np.zeros(len(y))])
    x[550,2]=16000
    r,s=prep.process(us,x,flags,eq=[0,0,0],hold=[1,0,0])
    assert r['representation']['selected']=='pca' and r['representation']['pca_fraction']>.99
    assert np.corrcoef(y[s['retained']],s['signal'][s['retained']])[0,1]>.9999
    assert np.nanmin(s['signal'])<0<np.nanmax(s['signal'])
    assert not np.isfinite(s['weighted']).any()


def test_anisotropic_noise_downweighted_and_transverse_motion_visible():
    rng=np.random.default_rng(81)
    us,x,flags=linear(1000)
    y=np.r_[np.zeros(100),np.cos(np.arange(900)*.03)]
    x=y[:,None]*[800,800,0]+rng.normal(size=(1000,3))*[20,1,2]
    x[450:490,2]+=200
    r,s=prep.process(us,x,flags,eq=[0,0,0],hold=[800,800,0],windows=[(0,100,'equilibrium')])
    assert r['representation']['selected']=='weighted'
    assert np.std(s['signal'][:100])<.25*np.std((x[:100,0]+x[:100,1])/1600)
    assert np.median(s['transverse_sigma'][450:490])>50
    assert r['noise']['sd_counts'][0]>10*r['noise']['sd_counts'][1]


def test_three_point_curve_is_signed_and_bounded():
    us,_,flags=linear(401)
    u=np.linspace(-1.1,1.1,len(us))
    path=lambda q:np.stack((1000*q+240*q*q,170*q*q,-50*q),axis=-1)
    x=path(u)
    x[215,1]+=80
    x[220:225,1]+=50
    r,s=prep.process(us,x,flags,eq=path(0),hold=path(-1),opposite=path(1),sign=-1)
    mask=np.abs(u)<.99
    mask[215]=False
    mask[220:225]=False
    np.testing.assert_allclose(s['quadratic'][mask],u[mask],atol=1e-10)
    assert s['reconstructed'][215] and s['retained'][223]
    assert np.isnan(s['quadratic'][[0,-1,215,223]]).all()
    assert 'displacement_mm' not in s and not r['qualified']
    r,s=prep.process(us,x,flags,eq=path(0),hold=[1000,0,0],opposite=[-80,0,0])
    assert 'sensitivity' in r['representation']['quadratic'] and np.isnan(s['quadratic']).all()


def test_robust_drift_comparison_bounded_by_rest_and_clock():
    us,x,flags=linear(500)
    t=us/1e6
    x=x.astype(float)
    x[:,0]=5*t
    x[100:350,0]+=100*np.sin(t[100:350]*4)
    x[20,0]=5500
    windows=[(0,60,'equilibrium'),(440,500,'equilibrium')]
    r,s=prep.process(us,x,flags,windows=windows,eq=[0,10,20],hold=[500,10,20])
    assert r['drift']['counts_per_s'][0]==pytest.approx(5,abs=.02)
    assert np.nanmax(s['detrended'][400:])<.005
    assert np.isnan(s['detrended'][[0,-1]]).all() and s['signal'][-1]>.04
    us[200:]+=1000000
    r,s=prep.process(us,x,flags,windows=windows)
    assert 'local_window' in r['drift'] and np.isnan(s['detrended']).all()


@pytest.mark.parametrize('frequency,beta',[(.7,.24),(2.5,.45),(4.,.7)])
def test_candidate_phase_and_damping_on_jittered_ticks(frequency,beta):
    rng=np.random.default_rng(54)
    us=np.cumsum(rng.integers(8700,11301,1100))
    t=(us-us[0])/1e6
    omega=2*np.pi*frequency
    y=np.exp(-beta*t)*np.cos(omega*t+.3)
    x=y[:,None]*[1200,400,-100]+rng.normal(0,1,(len(t),3))
    _,s=prep.process(us,x,['']*len(t),eq=[0,0,0],hold=[1200,400,-100],release=0)
    def fit(v):
        k=s['filter_applied']
        def residual(p):
            a,b,w,phase=p
            return a*np.exp(-b*t[k])*np.cos(w*t[k]+phase)-v[k]
        return least_squares(residual,[1,beta,omega,.3]).x
    base=fit(s['signal'])
    filtered=fit(s['filtered'])
    assert abs(filtered[1]-beta)<.002 and abs(filtered[2]-omega)<.002
    assert abs(filtered[1]-base[1])<.0003 and abs(filtered[3]-base[3])<.001
    assert abs(filtered[0]/base[0]-1)<.002


@pytest.mark.parametrize('n',[1,2,45])
def test_unusable_recording_retains_indices(n):
    us,x,flags=linear(n)
    r,s=prep.process(us,x,['OVERFLOW']*n)
    assert r['unavailable']==n and not r['intervals']
    assert r['representation']['selected']=='unavailable' and len(s['signal'])==n


def unpack(data):
    with ZipFile(io.BytesIO(data)) as z:
        original=z.read('raw.csv')
        output=z.read('processed.csv')
        manifest=json.loads(z.read('manifest.json'))
    assert hashlib.sha256(output).hexdigest()==manifest['processed_sha256']
    assert hashlib.sha256(original).hexdigest()==manifest['source']['raw_sha256']
    assert manifest['qualified'] is False
    return manifest,original,list(csv.DictReader(io.StringIO(output.decode())))


def test_sealed_raw_review_and_revision_bound_export(rig):
    host,p,c=start(rig,sample(),batch=[xyz(i) for i in range(100)])
    mark(c,'EQUILIBRIUM')
    add(host,p,100,2000)
    mark(c,'HOLD',side='positive',distance_mm=12)
    add(host,p,200,lambda i:1200+800*np.exp(-.02*i)*np.cos(.08*i))
    stop(host)
    folder=raw_recording.directory(31,1)
    original={n:(folder/n).read_bytes() for n in ('metadata.json','events.jsonl','raw.csv','metadata.sha256')}
    seal=c.get(URL+'/release').json()['source_sha256']
    def choose(i):
        assert c.post(URL+'/release',json=dict(source_sha256=seal,row=i)).status_code==200
    choose(200)
    path=URL+'/preprocessing'
    r=c.get(path).json()
    assert r['representation']['selected']=='weighted' and r['release_row']==200
    assert r['stages']['positive']==100 and r['stages']['equilibrium']==100
    params=dict(download=r['review_id'])
    m,raw,rows=unpack(c.get(path,params=params).content)
    assert len(rows)==400 and raw==original['raw.csv'] and m['source']['metadata_sha256']==seal
    assert m['source']['hold_id'] and rows[200]['stage']=='post_release'
    assert 'displacement_mm' not in rows[0] and int(rows[-1]['tick_us'])>2**32
    choose(None)
    assert c.get(path,params=params).status_code==400
    assert c.get(path).json()['release_row'] is None
    assert all((folder/n).read_bytes()==v for n,v in original.items())
    (folder/'raw.csv').write_bytes(b'damaged disposable fixture')
    assert c.get(path).status_code==400


def test_buffered_displacement_requires_original_receipt_and_current_revision(sid,revision):
    e=buffered_sample(sid,ruler_revision=revision['id'])
    acquisition.bind_condition(e,'physical','5.1',SENSOR)
    meta,raw=capture()
    f,a,accepted,reason=acquisition.analyze(e,meta,raw,'physical')
    assert accepted,reason
    t=storage.save_trial(e['id'],'physical',meta,raw,f,a,accepted,reason,meta['capture_id'])
    result=review.buffered(t['id'])
    r=review.preview(result)
    assert result[0]['source']['input_hashes_match'] and r['stages']['positive']>=20
    assert r['ruler']['revision']==revision['id']
    _,_,rows=unpack(review.bundle(result,r['review_id']))
    assert float(rows[0]['displacement_mm'])==pytest.approx(14,abs=.02)
    points(sid,'validation',[-10])
    changed=review.buffered(t['id'])
    assert 'displacement_mm' not in changed[1] and 'Withheld' in changed[0]['displacement_status']
    with pytest.raises(ValueError,match='changed'):review.bundle(changed,r['review_id'])
    changed[2].write_bytes(changed[2].read_bytes().replace(b'280,-28,42',b'281,-28,42',1))
    with pytest.raises(ValueError,match='checksum'):review.buffered(t['id'])


def test_archived_export_has_unknown_freshness_and_no_simulated_qualification():
    for name in ('water_batch1_last','water_batch1_fault','water_batch2_last','mathlab-11001'):
        result=review.buffered(name)
        r=review.preview(result)
        m,_,rows=unpack(review.bundle(result,r['review_id']))
        assert len(rows)==m['rows'] and 'displacement_mm' not in rows[0]
        if name.startswith('water'):
            assert r['flag_counts']['FRESHNESS_UNKNOWN']==len(rows) and r['release_row'] is None
            if name=='water_batch1_fault':
                assert r['flag_counts']['STRONG_FIELD']>0 and 'DIGITAL_RAIL' not in r['flag_counts']
        else:assert r['origin']=='synthetic'
