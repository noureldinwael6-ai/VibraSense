"""Selective, hash-checked reads of existing offline banks. Never execute archive code."""
import hashlib
import io
import json
import os
import sys
from functools import lru_cache
from pathlib import Path
import zipfile
import numpy as np

ROOT=Path(__file__).resolve().parent
ORIGINS=json.loads((ROOT/'origins.json').read_bytes())


def directory():
    override=os.environ.get('VIBRASENSE_RESEARCH_DIR')
    if override:
        return Path(override).resolve()
    if getattr(sys,'frozen',False):
        return Path(sys.executable).parent/'research'
    packaged=ROOT.parents[2]/'Windows'/'research'
    return packaged if packaged.is_dir() else ROOT.parents[3]/'Data and sheets'


@lru_cache(maxsize=2)
def load(twin=False):
    name='current/inverse_ensemble.npz' if twin else 'data/wave_bank.npz'
    info=ORIGINS[name]
    folder=directory()
    path=folder/info['archive']
    if not path.is_file():
        raise ValueError('Offline bank unavailable. Supply '+path.name+' in VIBRASENSE_RESEARCH_DIR.')
    with zipfile.ZipFile(path) as archive:
        if archive.getinfo(info['member']).file_size>90000000:
            raise ValueError('Unexpected bank size')
        data=archive.read(info['member'])
    if hashlib.sha256(data).hexdigest()!=info['sha256']:
        raise ValueError('Archive member hash mismatch. Wave bank disabled.')
    with np.load(io.BytesIO(data),allow_pickle=False) as f:
        bank={k:f[k] for k in f.files}
    for a in bank.values():
        a.flags.writeable=False
    return bank


def support(bank,rho,stroke):
    amps=bank['amp'] if 'amp' in bank else bank['stroke_mm']
    densities=bank['rho']
    if not (densities[0]<=rho<=densities[-1] and amps[0]<=stroke<=amps[-1]):
        raise ValueError(f'Outside bank support of {densities[0]}–{densities[-1]} kg/m³ and {amps[0]}–{amps[-1]} mm.')
