"""Make a portable numerical reference bank from verified local calibration artifacts.

Run with the Studio Python environment. Never touches the operating profile.
"""
import json
import os
from pathlib import Path
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]


def snapshot(body):
    keep = ('setup','version','method','fit_id','coefficients','gain_sd','gain_cp_s')
    reduced = {k: body[k] for k in keep if k in body}
    for section in ('air','water'):
        reduced[section] = {k:v for k,v in body[section].items() if k!='ids'}
    if 'training' in body:
        reduced['training'] = [{k:v for k,v in row.items() if k!='key'} for row in body['training']]
    # Protect every source from self-prediction. Never package trial files,
    # free text, user names, trial/session IDs or calibration owner IDs.
    reduced['sources'] = sorted({p['hash'] for p in body['points']})
    reduced['roles']={p['hash']:p['role'] for p in body['points']}
    return reduced


def build():
    sys.path.insert(0,str(ROOT/'studio'))
    with tempfile.TemporaryDirectory() as path:
        os.environ['VIBRASENSE_DATA_DIR']=path
        from app import storage
        from app.bench import catalog,model
        from app.bench.unified import engine
        if storage.HOME.resolve()!=Path(path).resolve():
            raise RuntimeError('Expected an isolated verification profile.')
        storage.init()
        bank={}
        for artifact in sorted((ROOT/'Private results').glob('*/*.vscal.json')):
            owner=catalog.restore(artifact.read_bytes())
            with storage.connect() as db:
                body=catalog.get_model(db,owner)['body']
            if body['setup']!=model.digest(model.RIG):
                continue
            # Only reproduce the project controls with known provenance.
            sources={p['hash'] for p in body['points'] if p['use'] in ('control','standard')}
            if not sources <= {engine.ANCHORS['air'],*engine.ANCHORS['water']}:
                continue
            entry=snapshot(body)
            bank[model.digest(entry)]=entry
        if len(bank)<2:
            raise ValueError('Both historical comparison methods are required.')
        (engine.ROOT/'lab/project_models.json').write_text(
            json.dumps(bank,sort_keys=True,indent=2,allow_nan=False)+'\n',encoding='utf8')
        print('Verified project models',len(bank))


if __name__=='__main__':
    build()
