"""Read-only adapters for the archived property catalog and expanded waveform campaign."""
import csv
import hashlib
import json
import os
import shutil
import tempfile
import threading
import zipfile
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import numpy as np
from engines.mathlab import banks
from .. import storage
from .repository import require

ORIGIN=banks.ORIGINS['data/wave_bank.npz']
LOCK=threading.Lock()
CAMPAIGNS={'V6':{'scenarios':144,'trajectories':190944},'expanded':{'trajectories':61236},
           'ring_down':{'total':10656,'replay':7104,'apparatus_disjoint':3552},
           'virtual_references':540,'design_sensitivity':21312}

@lru_cache(maxsize=1)
def catalog():
    with (storage.ROOT/'calibrations/property_catalog.csv').open(encoding='utf-8-sig',newline='') as f:
        return {r['fluid_id']:r for r in csv.DictReader(f)}

def filehash(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

@lru_cache(maxsize=2)
def mapped(root,source):
    keys=('rho','amp','mu','magnetic')
    with LOCK:
        root.mkdir(parents=True,exist_ok=True)
        dest=root/ORIGIN['sha256']
        if not dest.exists():
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                temp=Path(tmp)
                require(source.is_file(),'Install the original MathLab archive in VIBRASENSE_RESEARCH_DIR.')
                with zipfile.ZipFile(source) as z,z.open(ORIGIN['member']) as src,(temp/'bank.npz').open('wb') as out:
                    require(z.getinfo(ORIGIN['member']).file_size<90000000,'Unexpected bank size.')
                    shutil.copyfileobj(src,out)
                require(filehash(temp/'bank.npz')==ORIGIN['sha256'],'Bank checksum mismatch.')
                stage=temp/'arrays'
                stage.mkdir()
                with zipfile.ZipFile(temp/'bank.npz') as inner:
                    for key in keys:
                        p=stage/(key+'.npy')
                        with inner.open(p.name) as src,p.open('wb') as out:shutil.copyfileobj(src,out)
                (stage/'hashes.json').write_text(json.dumps({k:filehash(stage/(k+'.npy')) for k in keys}))
                try:stage.rename(dest)
                except FileExistsError:pass
        hashes=json.loads((dest/'hashes.json').read_text())
        for key in keys:require(filehash(dest/(key+'.npy'))==hashes[key],'Cached bank checksum mismatch.')
        return {k:np.load(dest/(k+'.npy'),allow_pickle=False,mmap_mode='r') for k in keys}

def bank():
    folder=banks.directory()
    return mapped(storage.HOME/'calibration_cache',folder/ORIGIN['archive'])

def bracket(axis,x):
    require(axis[0]<=x<=axis[-1],'Outside archived grid.')
    i=int(np.clip(np.searchsorted(axis,x)-1,0,len(axis)-2))
    return i,(x-axis[i])/(axis[i+1]-axis[i])

def curves(b,rho,stroke):
    i,u=bracket(b['rho'],rho)
    j,v=bracket(b['amp'],stroke)
    B=b['magnetic']
    return sum(w*B[:,r,a] for r,a,w in ((i,j,(1-u)*(1-v)),(i+1,j,u*(1-v)),
                                         (i,j+1,(1-u)*v),(i+1,j+1,u*v)))

def discrete_profile(groups):
    b=bank()
    by=defaultdict(list)
    for g in groups:
        j,w=bracket(np.log(b['mu']),np.log(g['mu']))
        losses=[]
        for row in g['rows']:
            y=curves(b,row['density'],row['stroke'])
            ref=(1-w)*y[:,j]+w*y[:,j+1]
            losses.append(np.mean((ref-row['wave'])**2,axis=-1))
        by[g['fluid']].append(np.mean(losses,axis=0))
    loss=np.mean([np.mean(v,axis=0) for v in by.values()],axis=0)
    ids=np.flatnonzero(loss<=loss.min()+.04**2)
    logweights=-12*(loss[ids]-loss.min())/(2*.04**2)
    weights=np.exp(logweights)
    return dict(profiles=ids.tolist(),weights=(weights/weights.sum()).tolist(),bank_hash=ORIGIN['sha256']),dict(
        fit_ok=bool(loss.min()<=.06**2),reference_rmse=np.sqrt(loss).tolist())

def design(rig,density,target,profile=None):
    b=bank()
    rho=float(density)
    j,w=bracket(np.log(b['mu']),np.log(float(target)))
    if 'placement' in rig:
        safe=np.nextafter(rig['placement']['available_mm'],0.)
    else:
        safe=min(rig['clearance_mm'],rig['immersion_mm']-rig['sphere_diameter_mm']/2,
                 rig['gap_mm'])-2*rig['length_u_mm']
    scores=[]
    for amp in b['amp']:
        if not 4<=amp<=min(45,safe):continue
        y=curves(b,rho,amp)
        if profile:y=y[profile['profiles']]
        delta=(y[:,j+1]-y[:,j])/np.log(b['mu'][j+1]/b['mu'][j])
        # Marginalize between-profile disagreement as an additional model-error term.
        var=.04**2+np.var((1-w)*y[:,j]+w*y[:,j+1],axis=0)
        fisher=float(np.mean(delta**2/var))
        scores.append(dict(stroke_mm=float(amp),information_gain_nats=.5*np.log1p(fisher)))
    require(scores,'No bank stroke fits measured clearance and immersion. Recheck geometry.')
    return dict(candidates=sorted(scores,key=lambda r:-r['information_gain_nats']),recommended=max(scores,key=lambda r:r['information_gain_nats']),
                interpretation='Virtual expected information for log viscosity. Verify both travel limits manually before release.')
