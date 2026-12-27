"""Secondary, label-blind comparison. Never modifies primary viscosity or approval."""
from collections import defaultdict
import csv
from functools import lru_cache
import json
import math
from pathlib import Path

from .. import model
from . import engine


@lru_cache(maxsize=1)
def reference_bank():
    root = Path(__file__).resolve().parents[3]
    groups = defaultdict(dict)
    sources = {}
    def rows(path):
        with path.open(encoding='utf-8-sig', newline='') as f:
            yield from csv.DictReader(f)
    def add(source, label, family, t, cp, rho):
        if all(math.isfinite(v) for v in (t,cp,rho)) and cp>0 and rho>0:
            groups[(source,label,family)][t]=(cp,rho)
            sources[source]=sources.get(source,0)+1

    for r in rows(engine.ROOT/'lab/references.csv'):
        add('V5',r['fluid'],r['family'],float(r['temp_C']),float(r['ref_cP']),float(r['rho_kg_m3']))
    # Multiple hypothetical grids and arbitrary Newtonian stress fluids have
    # no identifiable liquid. Keep them out of the chemical name search.
    for r in rows(root/'engines/v6/fluid_catalog.csv'):
        if r['kind']=='hypothetical':
            continue
        if r['mass_pct']:
            pct=float(r['mass_pct'])
            if pct==0:
                continue  # ordinary water already has a dedicated curve
            family=r['family'].split('-')[0].title()
            label=f'{family} {pct:g}%'
        else:
            family='Silicone oil'
            label=r['formulation_id']
        add('V6',label,family,float(r['temp_C']),float(r['mu_cP']),float(r['rho_kg_m3']))
    for r in rows(root/'calibrations/property_catalog.csv'):
        if r['family'].startswith('generic') or r['fluid_id']=='GW000':
            continue
        family='Silicone oil' if 'silicone' in r['family'] else r['family'].split('-')[0].title()
        add('Recipes',r['label'],family,float(r['base_temp_C']),1000*float(r['mu_Pas']),float(r['rho_kgm3']))
    return groups,sources


def at_temperature(points,t):
    """Interpolate viscosity in log space. Single table points stay at their own temperature."""
    if t in points:
        return (*points[t],t)
    lower=max((v for v in points if v<t),default=None)
    upper=min((v for v in points if v>t),default=None)
    if lower is not None and upper is not None and upper-lower<=20:
        a,b=points[lower]
        c,d=points[upper]
        w=(t-lower)/(upper-lower)
        return (math.exp(math.log(a)*(1-w)+math.log(c)*w), b*(1-w)+d*w,t)
    nearest=min(points,key=lambda x:abs(t-x))
    if abs(nearest-t)<=1:
        return (*points[nearest],nearest)


def shortlist(cp,rho,t,density_u,standards=()):
    # Distances are a heuristic ordering only, with floors for imperfect tables.
    # Different concentrations in a dense grid must not crowd out other families.
    if not model.positive(cp) or not model.positive(rho) or t is None or not math.isfinite(t):
        return dict(status='missing',action='Supply measured temperature and density and obtain a usable response.')
    groups,counts=reference_bank()
    scale=max(.025*rho,density_u if model.positive(density_u) else 0)
    best={}
    checked=0
    def compare(label,family,source,properties):
        nonlocal checked
        if not properties:
            return
        mu,density,temp=properties
        distance=math.hypot(math.log(mu/cp)/.18,(density-rho)/scale,temp-t)
        checked+=1
        if distance>2 or (family in best and best[family]['distance']<=distance):
            return
        best[family]=dict(label=label,family=family,source=source,reference_cP=mu,
                          density_kg_m3=density,temperature_C=temp,distance=distance)
    for (source,label,family),points in groups.items():
        compare(label,family,source,at_temperature(points,t))
    for x in standards:
        compare(x['label'],x['label'],'Local standard',x['properties'])
    ranked=sorted(best.values(),key=lambda x:x['distance'])[:4]
    close=bool(ranked and ranked[0]['distance']<=1)
    return dict(status='tentative' if close else 'no_close_match',candidates=ranked,
                closest=ranked[0]['label'] if close else None,compared=checked,
                reference_rows=counts,density_uncertainty=density_u,density_scale=scale,
                local_standards=len(standards),identity_verified=False,
                action=('Closest property match only. Density and viscosity cannot establish identity.'
                        if close else 'No close match in the available temperature and property range.'))


@lru_cache(maxsize=1)
def project_models():
    entries=json.loads((engine.ROOT/'lab/project_models.json').read_text(encoding='utf8'))
    if any(model.digest(body)!=h for h,body in entries.items()):
        raise ValueError('Project reference checksum mismatch.')
    return entries


def comparisons(row,u,calibrations):
    """Show compatible models individually. Never vote or pool correlated estimates."""
    profiles=project_models()
    choices=[('Project',h,b) for h,b in profiles.items()]
    choices.extend(('Local library',v['active'],v['body']) for v in calibrations if not v['archived'])
    results=[]
    seen=set()
    for origin,revision,body in choices:
        method=body.get('method','legacy')
        hashes=body.get('sources') or [x.get('hash') for x in body.get('points',())]
        fingerprint=(method,body.get('setup'),body.get('air',{}).get('decay'),
                     body.get('water',{}).get('decay'),body.get('gain_cp_s'),tuple(sorted(h for h in hashes if h)))
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        item=dict(origin=origin,revision=revision,method=method,validated=False)
        if row['raw_sha256'] in hashes:
            item.update(reason='Source recording excluded from its own comparison.')
        elif body['setup']!=row['setup'] or u.get('conditional_setup'):
            item.update(reason='Requires confirmed matching apparatus.')
        elif row['role']!='unknown' or not u.get('dynamic_cP') or not u['records'][0].get('diagnostic_cP'):
            item.update(reason='Requires an independent usable unknown release.')
        else:
            prediction=model.predict(body,row,u['density_kg_m3'])
            item.update(reason=prediction.get('reason'),linear_cP=prediction.get('linear_cP'),
                        boundary_cP=prediction.get('boundary_cP'))
        results.append(item)
    return dict(methods=results,project_sources=len({s for b in profiles.values() for s in b['sources']}),
                project_profiles=len(profiles),warning='Comparisons share observations. They are not independent votes.')


def attach(out,row,calibrations,standards):
    u=out['unified']
    u['knowledge']['comparison']=comparisons(row,u,calibrations)
    if row['role']!='unknown' or not u.get('dynamic_cP'):
        return
    record=u['records'][0]
    density_u=record.get('density_uncertainty')
    match=shortlist(u['dynamic_cP'],u['density_kg_m3'],u['temperature_C'],density_u,standards)
    if u.get('conditional_setup') or u.get('route')=='slow' or 'LOW_COHERENCE' in row['flags']:
        match['caution']='Weak or conditional evidence. A near-water response can be biased toward the water reference.'
    if len(match.get('candidates',[]))>1:
        ranking=match['candidates']
        match['ambiguous']=ranking[1]['distance']-ranking[0]['distance']<1
    u['fluid_match']=match
