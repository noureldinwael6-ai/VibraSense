"""Joint inverse for repeated same-liquid, same-setup captures at measured different amplitudes.
Run from root: python app/joint_match.py run_folder1 run_folder2 --same-apparatus
"""
from pathlib import Path
import argparse,json,math,csv
import numpy as np
from .analysis import prepare, score_record, describe, apparatus_mask, SCENARIOS, MODEL_VERSION, profile_info, select_mask

def combine(runs,profile=None,apparatus=None,progress=print,allow_synthetic=False):
    if len(runs)<2:raise ValueError('Provide at least two independent captures')
    rs=[];temp=[];density=[];files=[]
    for path in map(Path,runs):
        m=json.loads((path/'metadata.json').read_text());prev=json.loads((path/'result.json').read_text());rho=prev.get('density_kg_m3');T=prev.get('temperature_C');raw=np.loadtxt(path/'raw.csv',delimiter=',',skiprows=1,dtype=np.int64)
        if prev.get('source')!='physical_capture' and not allow_synthetic:raise ValueError('Only saved physical capture folders may be combined')
        if rho is None or T is None or not 0<=T<=100:raise ValueError(f'{path}: missing measured temperature or density')
        if -55<=m['temp_start']<=125 and -55<=m['temp_end']<=125 and abs(m['temp_start']-m['temp_end'])>1:raise ValueError(f'{path}: temperature drift')
        f,o=prepare(m,raw)
        if f['fatal'] or f.get('max_field',24000)>=18000 or o is None:raise ValueError(f'{path}: quality rejection {f.get("fatal")}')
        temp.append(T);density.append(rho);files.append(str(path.resolve()));rs.append(score_record(o,rho,m['stretch_mm'],noise=f['noise_normalized'],progress=progress))
    if len(set(files))!=len(files):raise ValueError('Duplicate run folder')
    if max(temp)-min(temp)>.5 or (max(density)-min(density))/np.mean(density)>.01:raise ValueError('Different temperature or density; do not assume common viscosity')
    # The same physical scenario and viscosity must explain every trial; nuisance magnetic curvature and release shift may differ.
    score=np.sqrt(np.mean([r['score']**2 for r in rs],axis=0));r=dict(rs[0],score=score,rho=float(np.mean(density)))
    # Strict intersection of individually compatible cases; adding a valid trial cannot widen this set.
    ok=np.logical_and.reduce([z['good'] for z in rs]);unrestricted=describe(r,ok)
    pm,refscore,refcount=profile_info(profile);constraint=apparatus_mask(apparatus)&pm
    mask=np.logical_and.reduce([select_mask(z,constraint) for z in rs]);rank=np.sqrt(score**2+.5*refscore[r['ss']]**2) if refcount else score;preferred=describe(r,mask,rank)
    for result in (preferred,unrestricted):
        if result:
            for key in ['conditional_peak_speed_m_s','conditional_peak_Re','conditional_effective_mass_kg','speed_range_m_s','curvature','magnetic_model','release_offset_s','early_rmse','envelope_log_rmse']:result.pop(key,None)
    out=dict(source='synthetic_validation' if allow_synthetic else 'physical_capture_joint',model_version=MODEL_VERSION,status='JOINT_VIRTUAL_ESTIMATE' if preferred else 'NO_COMMON_COMPATIBLE_CASE',dynamic_viscosity_cP=None,kinematic_viscosity_cSt=None,calibrated=False,preferred=preferred,unrestricted=unrestricted,run_folders=files,individual_ranges=[describe(z,z['good']) for z in rs],assumptions='Same fluid, temperature, apparatus and independent releases. Deterministic compatibility across all trials, not confidence interval or experimental certification.')
    if preferred:
        lo,hi=preferred['compatible_cP'];out['ambiguous']=hi/lo>1.5 or preferred['boundary'] or len(preferred['compatible_bands_cP'])>1
    return out
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('runs',nargs='+');p.add_argument('--same-apparatus',action='store_true');p.add_argument('--profile');p.add_argument('--apparatus');p.add_argument('--out',default='joint_result.json');p.add_argument('--synthetic-demo',action='store_true');a=p.parse_args()
    if not a.same_apparatus:p.error('Confirm same apparatus, same fluid and temperature with --same-apparatus')
    profile=None
    if a.profile:
        x=json.loads(Path(a.profile).read_text());assert x['model_version']==MODEL_VERSION;profile=x
    res=combine(a.runs,profile,json.loads(Path(a.apparatus).read_text()) if a.apparatus else None,allow_synthetic=a.synthetic_demo);Path(a.out).write_text(json.dumps(res,indent=2,allow_nan=False));print(res['status'],res['preferred']['compatible_cP'] if res['preferred'] else 'No estimate')
