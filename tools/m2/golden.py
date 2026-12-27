"""Small independent replay audit. Use the C++ binary built from preserved sources in M0."""
import csv
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np

from app.m2.capture import load,EXAMPLE
from app.m2.inverse import Context
from app.m2.registry import compare
from engines.mathlab import banks,direct
from engines.v4 import final4

ROOT=Path(__file__).resolve().parents[2]
GOLD=ROOT/'studio/tests/golden'


def run():
    native=ROOT/'.work/native/final4.exe'
    out=dict(native_sha256=hashlib.sha256(native.read_bytes()).hexdigest(),replays=[])
    for rec in json.loads((GOLD/'native.json').read_bytes()):
        path=GOLD/rec['file']
        assert hashlib.sha256(path.read_bytes()).hexdigest()==rec['sha256']
        with path.open(newline='') as f:
            rows=[tuple(map(int,row)) for row in list(csv.reader(f))[1:]]
        payload=f'{len(rows)} 0\n'+''.join(' '.join(map(str,row))+'\n' for row in rows)
        cpp=json.loads(subprocess.run([native],input=payload,capture_output=True,text=True,timeout=15,check=True).stdout)
        py=final4.analyze(rows)
        differences={}
        for key in (*rec['native'],'relative_linear_loss_per_s','frequency_hz','fusion_coherence'):
            if cpp[key] is None or isinstance(cpp[key],str):
                assert cpp[key]==py[key], (key,path)
            else:
                differences[key]=abs(cpp[key]-py[key])
                assert differences[key]<2e-6,(key,path,differences[key])
        out['replays'].append(dict(name=rec['file'],native=rec['native'],absolute_errors=differences,
                                   m2={k:py[k] for k in rec['native']}))
    ctx=Context(load(EXAMPLE))
    w=ctx.wave
    p,_=ctx.mechanical
    _,z,v,h,*_=direct.extract(w.b,w.mask,w.t,w.anchors,p)
    report=compare(ctx.c,'research')
    out['synthetic_audit']=dict(input_sha256=ctx.c.digest,
         archived=json.loads((banks.ROOT/'estimate_output.json').read_bytes()),
         order=['no_history_cP','fractional_cP','energy_cP','loss'],
         cli_reproduction=direct.physical_grid(z,v,h,p,ctx.rho,ctx.mm),
         campaign_si=direct.physical_grid(z,v,h,p,ctx.rho,ctx.mm/1000),
         status=report['status'],reasons=report['reasons'],
         methods=[{k:r[k] for k in ('name','status','flags','range_cP','candidate_cP')} for r in report['rows']])
    return out


if __name__=='__main__':
    print(json.dumps(run(),indent=2,allow_nan=False))
