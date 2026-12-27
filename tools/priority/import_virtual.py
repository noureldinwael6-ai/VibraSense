"""Read-only virtual V3 import. Rebuild an immutable, isolated library from the kit index."""
import csv, gzip, json, math, hashlib, io
from pathlib import Path
from collections import Counter

ROOT=Path(__file__).resolve().parents[2]
DEST=ROOT/'studio/assets/priority'
SOURCE='VibraSense_V3_7992_Results.csv'
GEOMETRY=dict(moving_mass_g=58,spring_N_m=7,ball_diameter_mm=10,beaker_diameter_mm=80,beaker_depth_mm=170)
FIELDS='true_mu_cP true_density temperature_C stroke_mm mount_gap_mm bottom_thickness_mm sphere_center_height_mm magnet_rest_z_mm liquid_depth_mm mag_hydro_scale fractional_cP no_history_cP energy_cP compat_lo_cP compat_hi_cP'.split()

def ingest(raw,digest):
    if hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('Source changed after indexing')
    reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    required=set(GEOMETRY)|set(FIELDS)|set('geometry_hypothesis case_id fluid_id scenario synthetic reference_saturated flags status'.split())
    if not required<=set(reader.fieldnames) or 'split' in reader.fieldnames:raise ValueError('Unexpected schema')
    rejected=Counter()
    cases={}
    for row in reader:
        if row['synthetic']!='True' or row['geometry_hypothesis'] not in {'small_magnet_hypothesis','large_magnet_hypothesis'}:
            raise ValueError('Unexpected origin or geometry')
        if not all(float(row[k])==v for k,v in GEOMETRY.items()):
            rejected['different geometry']+=1
            continue
        if row['reference_saturated']!='False' or row['flags']!='PASS':
            rejected['sensor or reference flags']+=1
            continue
        if row['status'] not in ('WITHHOLD','RESEARCH_CANDIDATE_ONLY'):
            raise ValueError('Unsupported status')
        case={k:row[k] for k in ('case_id','fluid_id','scenario','geometry_hypothesis','status')}
        for k in FIELDS:
            value=float(row[k]) if row[k] else None
            if value is not None and not math.isfinite(value):raise ValueError(k)
            case[k]=value
        if any(not case[k] or case[k]<=0 for k in ('true_mu_cP','true_density','stroke_mm')):
            raise ValueError('Invalid simulated properties')
        key=(case['geometry_hypothesis'],int(case['case_id']))
        if key in cases:
            if cases[key]!=case:raise ValueError('Conflicting virtual case ID')
            rejected['duplicates']+=1
        else:cases[key]=case
    return list(cases.values()),rejected

def main():
    index=json.loads((ROOT/'.work/release-v2/data-index.json').read_bytes())['files']
    meta=next(r for r in index if r['path']==SOURCE)
    cases,rejected=ingest((ROOT.parent/'Data and sheets'/SOURCE).read_bytes(),meta['sha256'])
    data=gzip.compress(json.dumps(cases,separators=(',',':'),allow_nan=False).encode(),mtime=0)
    report=dict(origin='virtual',source=SOURCE,sha256=meta['sha256'],geometry=GEOMETRY,imported=len(cases),
                incompatible=rejected['different geometry'],duplicates=rejected['duplicates'],
                skipped=rejected['sensor or reference flags'],other_files=len(index)-1,
                policy='V3 bottom-mounted hypotheses only. Other geometries, holdouts, mixed archives and unverified schemas excluded. No training.',
                units=dict(true_density='kg/m³',temperature_C='°C',true_mu_cP='cP',lengths='mm'),
                included={'Windows/_internal/assets/priority/cases.json.gz':hashlib.sha256(data).hexdigest()})
    DEST.mkdir(parents=True,exist_ok=True)
    for filename,payload in [('cases.json.gz',data),('virtual-import.json',json.dumps(report,indent=2).encode())]:
        p=DEST/filename
        if p.exists() and p.read_bytes()!=payload:raise ValueError('Changed source. Review a new library revision before replacing '+filename)
        if not p.exists():p.write_bytes(payload)
    print(report)
if __name__=='__main__':main()
