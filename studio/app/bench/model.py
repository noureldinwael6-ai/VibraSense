"""Experimental field-decay comparisons. Air is a control, never a liquid standard."""
from statistics import median, stdev, mean
import math
import hashlib
import json

import numpy as np
from .signal import VERSION
from . import water_linear as linear, water_profile

RIG = dict(assembly_g=60,spring_g=10,extension_mm=65,apparent_k_N_m=9.055,
           effective_mass_g=60+10/3,ball_mm=10,vessel_mm=80,vessel_depth_mm=170,
           placement='below',fill_mm=None,drag_radius_mm=None,orientation=None,submerged_volume=None,
           sensor='QMC5883L-compatible',range_gauss=8,odr_hz=200,read_hz=100,firmware='5.1')
RIG_ID='measured-60g'
SOURCE='https://iapws.org/technical-guidance/release/LiquidWater'
DISCLAIMER=('Exploratory magnetic proxy. Historical geometry and starting positions are unverified. '
            'One liquid cannot validate a viscosity scale. Model spread is not a confidence interval.')
def encode(data):
    return json.dumps(data,sort_keys=True,allow_nan=False,separators=(',',':'))

def digest(data):
    return hashlib.sha256(data if isinstance(data,bytes) else encode(data).encode()).hexdigest()

def water(tc):
    if tc is None or not -20<=tc<=110:
        return None
    return linear.reference_water_cp(tc)

def positive(x):
    return isinstance(x,(float,int)) and not isinstance(x,bool) and math.isfinite(x) and x>0

def pooled(rows):
    ds=[r['fit']['decay'] for r in rows]
    center=median(ds)
    scatter=stdev(ds) if len(ds)>1 else None
    return dict(ids=[r['key'] for r in rows],n=len(ds),decay=center,mean_decay=mean(ds),
                hz=median(r['fit']['hz'] for r in rows),sd=scatter,
                cv_percent=100*scatter/center if scatter is not None else None,
                mad=median(abs(d-center) for d in ds),
                by_interval={str(w):median(v) for w in (3,5,7)
                             if (v:=[a['decay'] for r in rows for a in [r['fit'],*r['sensitivity']]
                                    if a['relative_s'][0]==w])})

def predict(model,row,rho=None):
    if model.get('method')==linear.METHOD:
        value=water_profile.predict(model,row,rho)
        relation=model.get('relation')
        if ('linear_cP' in value and relation and relation['supported']
                and relation['decay'][0]<=value['decay_per_s']<=relation['decay'][-1]):
            value['monotone_cP']=float(np.interp(value['decay_per_s'],relation['decay'],relation['cp']))
        return value
    a,w=model['air'],model['water']
    def block(msg):
        return dict(status='WITHHELD',reason=msg)
    if not row.get('usable') or 'INCOMPLETE' in row['flags']:
        return block(row['reason']+' · Need a complete decay.')
    if 'STRONG_FIELD' in row['flags']:
        return block('Strong field. Verify sensor linearity before comparing this liquid.')
    if row.get('setup')!=model['setup'] or row['version']!=VERSION or 'CONFIG_MISMATCH' in row['flags']:
        return block('Incompatible setup, sensor or processing version.')
    f=row['fit']
    if 'LOW_COHERENCE' in row['flags'] or 'LATERAL_RETURN' in row['flags'] or f['r2']<.80:
        return block('Low coherence or strong lateral motion. Realign the assembly.')
    if f['relative_s']!=[5,17]:
        return block('Use the common 5 to 17 second window.')
    if rho is not None and (not positive(rho) or rho>=2500):
        return block('Check density in kg/m³.')
    den=w['decay']-a['decay']
    net=f['decay']-a['decay']
    if den<=max(.005,3*(w['sd'] or 0)) or net<=max(.002,3*f['noise_scale_per_s']):
        return block('Net damping is unresolved.')
    ratio=net/den
    if not .25<=ratio<=2.5:
        return block('Outside the experimental comparison guard.')
    cp=w['cp']*ratio
    alt=None
    if positive(f.get('hz')) and positive(w.get('hz')):
        if not .75<=f['hz']/w['hz']<=1.25:
            return block('Mode frequency incompatible with reference.')
        if rho and positive(w.get('density')):
            alt=w['cp']*ratio**2*w['density']/rho*w['hz']/f['hz']
    out=dict(status='EXPLORATORY',ratio=ratio,linear_cP=cp,boundary_cP=alt,
             model_spread_cP=abs(cp-alt) if alt is not None else None,
             linear_cSt=1000*cp/rho if rho else None,boundary_cSt=1000*alt/rho if alt else None,
             density_kg_m3=rho,noise_response_cP=f['noise_scale_per_s']*w['cp']/den,
             reference_sd_response_cP=cp*w['sd']/den if w['sd'] is not None else None,
             interval_cP={},warning=DISCLAIMER)
    for v in row['sensitivity']:
        k=str(v['relative_s'][0])
        m=w['by_interval'].get(k)
        if m and m>a['decay'] and v['decay']>a['decay']:
            out['interval_cP'][k]=w['cp']*(v['decay']-a['decay'])/(m-a['decay'])
    if model.get('broad') and model['broad']['decay']>a['decay']:
        out['broad_reference_cP']=w['cp']*net/(model['broad']['decay']-a['decay'])
    rel=model.get('relation')
    if rel and rel['supported'] and rel['decay'][0]<=f['decay']<=rel['decay'][-1]:
        out['monotone_cP']=float(np.interp(f['decay'],rel['decay'],rel['cp']))
    return out

def standard(rows):
    return dict(pooled(rows),cp=median(water(r['temperature_c']) for r in rows),
                density=median(r['density'] for r in rows if positive(r['density']))
                if any(positive(r['density']) for r in rows) else None,
                temperature_c=mean(r['temperature_c'] for r in rows))

def relation(points,air):
    # Equal weight per fluid, then per session. Constrain the slope through air.
    groups={}
    for label,session,d,cp in points:
        groups.setdefault(label,{}).setdefault(session,[]).append((d,cp))
    data=[]
    for name,group in groups.items():
        centers=np.array([np.median(rows,axis=0) for rows in group.values()])
        d,c=np.median(centers,axis=0)
        data.append((float(d),float(c),name,len(group)))
    data.sort()
    x=np.array([d for d,*_ in data])
    y=np.array([c for _,c,*_ in data])
    net=x-air
    if not len(data) or min(net)<=0:
        return dict(supported=False,reason='Unresolved standard')
    slope=float(net@y/(net@net))
    monotonic=bool(np.all(np.diff(x)>0) and np.all(np.diff(y)>0))
    held=[]
    if len(data)>1:
        for i,(_,c,name,_) in enumerate(data):
            xx,yy=np.delete(net,i),np.delete(y,i)
            held.append(dict(fluid=name,linear_error_cP=float(net[i]*(xx@yy)/(xx@xx)-c),
                             interpolation_error_cP=float(np.interp(net[i],xx,yy)-c)
                             if monotonic and xx.min()<net[i]<xx.max() else None))
    sessions=[]
    for name,g in groups.items():
        if len(g)<2:
            continue
        for sid,records in g.items():
            rest=[np.median(v,axis=0) for k,v in g.items() if k!=sid]
            sessions.append(dict(session=sid,delta_per_s=float(np.median(records,axis=0)[0]-np.median(rest,axis=0)[0])))
    return dict(supported=monotonic and len(data)>=3,monotonic=monotonic,decay=x.tolist(),cp=y.tolist(),
                linear_slope=slope,residuals_cP=(y-slope*net).tolist(),standards=data,
                held_liquids=held,held_sessions=sessions,
                reason='Nonmonotonic standards' if not monotonic else 'Experimental only. Interpolate inside range with at least three distinct liquids.')

def build(rows, method=linear.METHOD):
    if not rows or len(set(r['raw_sha256'] for r in rows))!=len(rows):
        raise ValueError('Select distinct recordings by raw identity.')
    if method not in (linear.METHOD,'legacy'):
        raise ValueError('Unsupported calibration method.')
    originals=rows
    current=method==linear.METHOD
    if current:
        # Use exactly the selected version for pooling, plots and relation fitting.
        rows=[]
        for r in originals:
            if not water_profile.matched(r):
                rows.append(dict(r,usable=False,eligible=False,fit={},sensitivity=[]))
                continue
            f=water_profile.feature(r)
            fits=[dict(relative_s=[int(k),int(k)+12],decay=w['decay_per_s'])
                  for k,w in r['water_windows'].items() if k!='5']
            rows.append(dict(r,fit=dict(r['fit'],decay=f['decay_per_s'],hz=f['midpoint_hz'],
                                        r2=f['standardized_r2']),sensitivity=fits))
    if len({r['setup'] for r in rows})!=1 or any(r['version']!=VERSION for r in rows):
        raise ValueError('Separate incompatible setups and processing revisions.')
    setup=rows[0]['setup']
    valid=[r for r in rows if r['usable'] and not set(r['flags'])&{'CONFIG_MISMATCH','INCOMPLETE','MANUAL_REVIEW','SIMULATION'}]
    air=[r for r in valid if r['role']=='air' and r['fit']['r2']>=.8]
    broad=[r for r in valid if r['role']=='water' and water(r['temperature_c']) is not None]
    strong=[r for r in broad if r['eligible'] and 'STRONG_FIELD' not in r['flags'] and (not current or r['fit']['r2']>=.8)]
    if not air or not strong:
        raise ValueError('Select a usable air control and a comparable water candidate with a valid temperature.')
    m=dict(version=VERSION,setup=setup,air=pooled(air),water=standard(strong),broad=standard(broad),
           source=SOURCE,pressure_MPa=.1,assumption='IAPWS SR6-08(2011) Eq. 7. Tap water is approximate.',
           baseline='Linear net magnetic damping',alternative='Boundary layer scaling with frequency and density',
           warning=DISCLAIMER,verified=False,points=[],holdouts=[])
    if m['water']['decay']-m['air']['decay']<=max(.005,3*(m['water']['sd'] or 0)):
        raise ValueError('Water and air damping are not resolved.')
    points=[]
    for r in rows:
        cp=water(r['temperature_c']) if r['role']=='water' else r.get('reference_cp') if r['role']=='standard' else None
        train=r in strong or (r in valid and r['role']=='standard' and r['eligible'] and positive(cp)
                              and r.get('reference_source') and 'STRONG_FIELD' not in r['flags'])
        label='water' if r['role']=='water' else r['fluid'].strip().casefold()
        if train:
            points.append((label,r['session'],r['fit']['decay'],cp))
        m['points'].append(dict(key=r['key'],revision=r['revision'],hash=r['raw_sha256'],session=r['session'],
                                cp=cp,entered_cp=r.get('reference_cp'),role=r['role'],flags=r['flags'],
                                decay=r.get('fit',{}).get('decay'),use='control' if r in air else
                                'standard' if train else 'diagnostic' if r in broad else 'excluded'))
    m['relation']=relation(points,m['air']['decay'])
    m['static_hz']=math.sqrt(RIG['apparent_k_N_m']/(RIG['effective_mass_g']/1000))/(2*math.pi)
    m['frequency_warning']='Static prediction conflicts with air. Check moving mass and dynamic stiffness.' if abs(m['static_hz']-m['air']['hz'])>.15 else None
    if current:
        return water_profile.extend(m,originals,air,strong,broad)
    for r in rows:
        if r['role'] not in ('water','transfer'):
            continue
        others=[q for q in strong if q['raw_sha256']!=r['raw_sha256']]
        masked={k:r[k] for k in ('setup','version','usable','flags','reason','sensitivity','fit') if k in r}
        pred=predict(dict(air=m['air'],water=standard(others),setup=setup),masked,r.get('density')) if others else dict(status='WITHHELD',reason='No remaining independent release.')
        cp=water(r['temperature_c']) if r['role']=='water' else None
        m['holdouts'].append(dict(key=r['key'],kind='transfer' if r['role']=='transfer' else 'water consistency',
                                training=[q['key'] for q in others],prediction=pred,reference_cP=cp,
                                error_cP=pred['linear_cP']-cp if cp and 'linear_cP' in pred else None))
    return m
