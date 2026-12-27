"""Recompute selected aggregate errors from indexed results, without training or running a sweep."""
import csv
import hashlib
import io
import json
from pathlib import Path
import zipfile

import numpy as np

BASE=Path(__file__).resolve().parents[2]
DATA=BASE.parent/'Data and sheets'
CORE='VibraSense_Mathematical_Laboratory_Core.zip'


def audit():
    index=json.loads((BASE/'evidence/m0/research_assets.json').read_bytes())[CORE]
    hashes={}
    def rows(name):
        item=next(i for i in index if i['path'].endswith('/'+name+'.csv'))
        with zipfile.ZipFile(DATA/CORE) as f:
            raw=f.read(item['path'])
        hashes[name]=hashlib.sha256(raw).hexdigest()
        assert hashes[name]==item['sha256']
        return list(csv.DictReader(io.StringIO(raw.decode('utf8'))))
    continuous={r['case_id']:r for r in rows('continuous_calibration_holdouts') if r['mode']=='three_references'}
    fresh=rows('direct_physics_holdouts')
    assert len(continuous)==len(fresh)==3552
    for r in fresh:
        ref=continuous[r['case_id']]
        assert abs(float(r['true_mu_cP'])/float(ref['true_mu_cP'])-1)<1e-12
        r['continuous']=ref['mu_est_cP']
        r['gates']=r['additional_quality']==ref['capture_flags']=='PASS'
    clean=[r for r in fresh if r['scenario'] in ('new_small_stroke','new_medium_stroke','new_large_stroke')]
    compound=[r for r in fresh if r['scenario']=='new_compound_mechanics']
    def summarize(data):
        result=dict(count=len(data),both_gates_passed=sum(r['gates'] for r in data))
        for k in ('weak_direct_fractional','fixed_sensor_forward','energy_direct','continuous','weak_direct_no_history'):
            values=[abs(float(r[k])/float(r['true_mu_cP'])-1)*100 for r in data]
            result[k]=dict(median_error_pct=float(np.median(values)),p90_error_pct=float(np.percentile(values,90)))
        return result
    old=DATA/'VibraSense6_Validation_Summary.json'
    hashes[old.name]=hashlib.sha256(old.read_bytes()).hexdigest()
    v6=json.loads(old.read_bytes())['holdouts']['all']
    assert v6['compatible']==v6['ambiguous']==31 and v6['total']==36
    result=dict(scope='Archived synthetic outputs only. Historical audit does not validate physical accuracy.',
                sha256=hashes,fresh=summarize(fresh),clean=summarize(clean),compound=summarize(compound),
                below_3_cP=summarize([r for r in clean if float(r['true_mu_cP'])<3]),V6=v6,
                case_11001=next(r for r in fresh if r['case_id']=='11001'))
    assert len(clean)==1332 and result['compound']['both_gates_passed']==444
    for group,expected in [('fresh',12.407),('clean',7.262),('compound',1029.043),('below_3_cP',35.863)]:
        assert abs(result[group]['weak_direct_fractional']['median_error_pct']-expected)<.001
    return result


if __name__=='__main__':
    print(json.dumps(audit(),indent=2))
