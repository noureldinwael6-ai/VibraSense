"""Read only the verified MathLab x/A paths for synthetic twin diagnostics."""
import csv
import hashlib
import io
import json
import math
import tempfile
import zipfile
from functools import lru_cache
from types import MappingProxyType

import numpy as np

from engines.mathlab import banks
from . import geometry, twin_conversions, vector_field
from .m3 import repository, virtual
from .m3.repository import require

VERSION = 'M8.6B-bank-1'
WAVE_SHA = '3eeafcd73cecc8571f1cce5350b0f89ae410c10d6ca3f59ad04a5e36149417f4'
PROFILE_SHA = '2c17275ee7c7a4ea491ce9fa3dcc961c2064a60971700f545e252ba55c99090c'
PROFILE_FILE = banks.ROOT/'selected_profiles.csv'
ORIGIN = dict(archive='VibraSense_Mathematical_Laboratory_Core.zip',
              member='VibraSense_MathLab/data/wave_bank.npz',sha256=WAVE_SHA)


def source_key():
    """Invalidate both the numerical and whole-scenario caches on source replacement."""
    require(virtual.ORIGIN==ORIGIN,'Unrecognized bank. Signed motion and units are unverified.')
    def stamp(path):
        stat=path.stat()
        return str(path),stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns
    try:
        return stamp(banks.directory()/ORIGIN['archive']),stamp(PROFILE_FILE)
    except OSError as exc:
        raise ValueError('Missing wave bank or profile geometry. Check the offline research files.') from exc


@lru_cache(maxsize=1)
def _read(key):
    # One bounded read of the pinned NPZ. Never inflate the old magnetic or Re arrays.
    raw=PROFILE_FILE.read_bytes()
    require(repository.digest(raw)==PROFILE_SHA,'Bank profile geometry checksum mismatch.')
    profiles=tuple(MappingProxyType(row) for row in csv.DictReader(io.StringIO(raw.decode('utf-8'))))
    with zipfile.ZipFile(key[0][0]) as archive, tempfile.TemporaryFile() as temp:
        info=archive.getinfo(ORIGIN['member'])
        require(info.file_size==74886877,'Unexpected wave bank size.')
        sha=hashlib.sha256()
        with archive.open(info) as src:
            while block:=src.read(1024*1024):
                sha.update(block)
                temp.write(block)
        require(sha.hexdigest()==WAVE_SHA,'Wave bank checksum mismatch.')
        temp.seek(0)
        with np.load(temp,allow_pickle=False) as f:
            b={name:f[name] for name in ('displacement','profiles','t','rho','amp','mu')}
    require(source_key()==key,'Bank changed during verification. Try again.')
    require(np.array_equal(b['profiles'],[int(p['profile_id']) for p in profiles]) and
            b['displacement'].shape==(18,6,7,81,161) and np.array_equal(b['t'],np.arange(161)/20)
            and np.array_equal(b['rho'],[700,900,1100,1300,1500,1600])
            and np.array_equal(b['amp'],[3,6,12,20,30,40,45])
            and np.allclose(b['mu'],np.geomspace(.35,15000,81),rtol=1e-12,atol=0),
            'Unverified profile order, time grid or units.')
    for a in b.values():
        a.setflags(write=False)
    return MappingProxyType(b),profiles


def bank():
    try:
        return _read(source_key())
    except (KeyError,zipfile.BadZipFile,OSError) as exc:
        raise ValueError('Cannot verify the signed waveform archive or profile metadata.') from exc


def provenance():
    return dict(version=VERSION,origin='synthetic',qualified=False,expected_source=dict(ORIGIN),
                profiles_sha256=PROFILE_SHA,coordinate=geometry.AXIS,
                displacement='Signed x/A from positive release, rescaled by stroke in mm.',
                magnetic='Excluded. Archived polynomial response has no verified sensor pose.',
                features='Excluded. Derived quantities cannot supply signed motion.')


def _rig(c,p):
    return dict(immersion_mm=c['depth_mm'],fill_mm=c['fill_mm'],clearance_mm=c['clearance_mm'],
                wet_magnet_radius_mm=c['magnet_radius_mm'],length_u_mm=c['geometry_uncertainty_mm'],
                sphere_diameter_mm=2000*float(p['radius_m']),vessel_mm=2000*float(p['vessel_radius_m']),
                rod_diameter_mm=2000*float(p['rod_radius_m']))


def _check_profile(c,p,stroke):
    # Each archived path retains its own mechanics. Only the observation pose
    # and the scenario's immersion, fill and travel are imposed on it.
    rig=_rig(c,p)
    mass=float(p['mass_kg'])
    k=float(p['k_Nm'])
    if c['setup']:
        observed=(c['mass_g'],c['k'],c['radius_mm'],c['vessel_mm'],c['rod_mm'],c['rod_radius_mm'])
        recorded=(1000*mass,k,rig['sphere_diameter_mm']/2,rig['vessel_mm'],
                  1000*float(p['rod_length_m']),rig['rod_diameter_mm']/2)
        require(np.allclose(observed,recorded,rtol=1e-12,atol=0),
                'No archived mass, spring and geometry match for this saved setup.')
    pose=geometry.placement(c,rig)
    require(stroke<pose['available_mm'] and 1000*float(p['rod_length_m'])<=c['fill_mm'],
            'Profile exceeds immersion or available travel.')
    require(rig['sphere_diameter_mm']/rig['vessel_mm']<=.48 and
            mass>c['rho']*4*math.pi*float(p['radius_m'])**3/3 and
            k+3*float(p['cubic_Nm3'])*(stroke/1000)**2>0,
            'Profile exceeds confinement, buoyancy or spring support.')


def _domain(c,b,stroke):
    require(c.get('geometry_version')==geometry.VERSION and c.get('coordinate')==geometry.AXIS,
            'Unknown signed coordinate or geometry convention.')
    require(c['law']=='finite','This bank supports the finite-Re drag law only.')
    require(not c['setup'] or c['origin']=='Measured setup geometry',
            'Saved apparatus has no verified placement.')
    require(0<stroke<c['available_mm'],'Stroke exceeds the selected travel.')
    for axis,x,unit in [('rho',c['rho'],'kg/m³'),('amp',stroke,'mm'),('mu',c['cp'],'cP')]:
        lo,hi=b[axis][[0,-1]]
        require(lo<=x<=hi,f'Outside bank support of {lo:g}–{hi:g} {unit}. No extrapolation.')


def _curves(c,b,profiles,model,indices=slice(None),*,vector=False):
    """Interpolate x/A only, then apply the selected pose before chord projection."""
    stroke=c['stroke_mm']
    _domain(c,b,stroke)
    keep=[]
    excluded={}
    for i,p in enumerate(profiles):
        try:
            _check_profile(c,p,stroke)
            keep.append(i)
        except ValueError as exc:
            excluded[p['profile_id']]=str(exc)
    if not keep:
        raise ValueError('No compatible mechanical profiles. '+next(iter(excluded.values())))
    i,u=virtual.bracket(b['rho'],c['rho'])
    j,v=virtual.bracket(b['amp'],stroke)
    # Convert before interpolation to keep an exact unit release on the grid.
    shape=(len(keep),len(b['mu'][indices]),len(b['t']))
    x=np.zeros(shape)
    corners=[]
    for r,a,w in ((i,j,(1-u)*(1-v)),(i+1,j,u*(1-v)),(i,j+1,(1-u)*v),(i+1,j+1,u*v)):
        if w==0:
            continue
        paths=b['displacement'][keep,r,a,indices,:]
        require(np.isfinite(paths).all() and np.all(paths[...,0]==1) and np.max(np.abs(paths))<=1,
                'Unsupported or incomplete signed displacement in the bank.')
        x+=float(w)*paths.astype(float)
        corners.append([float(b['rho'][r]),float(b['amp'][a]),float(w)])
    x*=stroke
    require(np.max(np.abs(x))<c['available_mm'],'Bank motion exceeds available travel.')
    xyz,valid,_=model.observe(x.ravel())
    require(model.has_reference and valid.all() and np.isfinite(xyz).all(),
            'Projected bank motion lacks a usable reference or reaches the sensor limit.')
    result=xyz.reshape(*shape,3) if vector else (xyz@model.chord).reshape(shape)
    info=dict(profile_ids=b['profiles'][keep].tolist(),excluded=excluded,
              interpolation_rho_kg_m3_stroke_mm_weight=corners,stroke_mm=stroke,
              basis=('Synthetic mechanical alternatives under the selected sensor pose. '
                     'Saved setups require matching mass, spring and dimensions.'))
    return result,info


def projection_key(c):
    # Never include recording identifiers, trial contents or application paths
    # in a portable report. Revalidate the actual source on every request.
    config=json.dumps({k:v for k,v in c.items() if k!='recording'},
                      sort_keys=True,separators=(',',':'),allow_nan=False)
    return source_key(),VERSION,vector_field.VERSION,config


@lru_cache(maxsize=1)
def projected(key):
    source,_,_,config=key
    c=json.loads(config)
    require(source_key()==source,'Bank changed before projection.')
    b,profiles=bank()
    xyz,info=_curves(c,b,profiles,vector_field.Dipole(c),vector=True)
    require(source_key()==source,'Bank changed during projection.')
    xyz.setflags(write=False)
    return b['t'],b['mu'],xyz,json.dumps(info)


def lookup(c,model):
    """Use the same screened field and actual time grid as the twin comparison."""
    require('conversion_hz' not in c['magnetic'],twin_conversions.BANK_REASON)
    reason=vector_field.motion_reason(c['magnetic'])
    require(not reason,reason)
    grid,mu,xyz,info=projected(projection_key(c))
    return grid,mu,xyz@model.chord,json.loads(info)


def design(c):
    """Rank strokes from the two local viscosity columns using the same observation as the twin."""
    require('conversion_hz' not in c['magnetic'],twin_conversions.BANK_REASON)
    reason=vector_field.motion_reason(c['magnetic'])
    require(not reason,reason)
    b,profiles=bank()
    require(b['mu'][0]<=c['cp']<=b['mu'][-1],'Outside bank viscosity support of 0.35–15000 cP.')
    j,w=virtual.bracket(np.log(b['mu']),np.log(c['cp']))
    projected=[]
    skipped=[]
    for amp in b['amp']:
        if not 4<=amp<=45 or amp>=c['available_mm']:
            continue
        scenario=dict(c,stroke_mm=float(amp))
        try:
            require(c['magnetic']['separation_mm']<=2*amp,'Test separation exceeds stroke.')
            model=vector_field.Dipole(scenario)
            screen=model.screen()
            require(screen['chord_supported'],screen['reason'] or 'Release chord is unsupported.')
            y,info=_curves(scenario,b,profiles,model,slice(j,j+2))
        except ValueError as exc:
            skipped.append(dict(stroke_mm=float(amp),reason=str(exc)))
            continue
        projected.append((y,info))
    if not projected:
        require(skipped,'No bank stroke fits the available travel.')
        # A known travel limit still supports a clearance list, never an information score.
        return dict(candidates=skipped,recommended=None,skipped=[],
                    bank_support=dict(provenance(),status='withheld',reason=skipped[0]['reason']),
                    interpretation='Travel limits only. No supported ranking or stroke recommendation. Verify both holds independently.')
    # A different population at each stroke would confound the information ranking.
    common=set.intersection(*(set(info['profile_ids']) for _,info in projected))
    require(common,'No common mechanical profile supports the proposed strokes.')
    scores=[]
    for y,info in projected:
        keep=[pid in common for pid in info['profile_ids']]
        for pid in set(info['profile_ids'])-common:
            info['excluded'][str(pid)]='Outside the common profile set for these strokes.'
        info['profile_ids']=[pid for pid in info['profile_ids'] if pid in common]
        y=y[keep]
        delta=(y[:,1]-y[:,0])/np.log(b['mu'][j+1]/b['mu'][j])
        var=.04**2+np.var((1-w)*y[:,0]+w*y[:,1],axis=0)
        fisher=float(np.mean(delta**2/var))
        scores.append(dict(info,information_gain_nats=.5*math.log1p(fisher)))
    scores.sort(key=lambda row:-row['information_gain_nats'])
    return dict(candidates=scores,recommended=scores[0],skipped=skipped,bank_support=dict(provenance(),status='projected'),
                interpretation='Synthetic profiles reprojected at the selected sensor pose. Verify both holds independently.')
