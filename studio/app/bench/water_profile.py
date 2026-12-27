"""Refit the experimental water gain from immutable, method-matched observations."""
import math
from statistics import mean, median, stdev
from dataclasses import asdict, replace

from . import water_linear as law

LIMITATION = ('Experimental water-only comparison. Historical setup equivalence is unverified. '
              'No independent viscometer. Water repeatability does not establish accuracy for other fluids.')


def feature(row, offset=5):
    value = row.get('water_windows', {}).get(str(offset))
    expected = law.FIT_ID if offset == 5 else law.FIT_ID.replace('5-17s', f'{offset}-{offset+12}s')
    if not value or value.get('fit_id') != expected or row.get('extraction') != law.FIT_ID:
        raise ValueError(row.get('water_errors', {}).get(str(offset)) or
                         'No matching contiguous XYZ fit. Review timing and the observed release.')
    if row['role'] == 'air':
        if value['end_s']-value['start_s'] != 40:
            raise ValueError('Air requires a screened 40 s control.')
    elif (row.get('release_s') is None or value['start_s'] != row['release_s']+offset
          or value['end_s'] != value['start_s']+12):
        raise ValueError('Wrong release-relative fit window.')
    if (not row['usable'] or value['strong_samples'] or value['standardized_r2'] < .50 or
            set(row['flags']) & {'SIMULATION','INCOMPLETE','CONFIG_MISMATCH'}):
        raise ValueError('Signal or configuration check failed.')
    return value


def matched(row, offset=5):
    try:
        feature(row,offset)
        return True
    except ValueError:
        return False


def reference(row, offset=5):
    fit=feature(row,offset)
    temp=row['temperature_c']
    if row['role']=='transfer':
        # Only used for the separately reported historical transfer diagnostic.
        temp=row.get('stale_temperature_c') if row['temperature_origin']=='STALE' else temp
    elif row['role']!='water':
        raise ValueError('Only known water can define the liquid reference.')
    return dict(key=row['key'],source=row['raw_sha256'],temperature_c=temp,
                water_cp=law.reference_water_cp(temp),decay=fit['decay_per_s'],hz=fit['midpoint_hz'],
                density=row['density'],noise=fit['noise_per_s'],fit_id=fit['fit_id'])


def train(air, refs, setup):
    if not refs or len({v['fit_id'] for v in refs})!=1:
        raise ValueError('Select water references with a common fit.')
    if set(air['sources']) & {r['source'] for r in refs}:
        raise ValueError('Air and water must be distinct recordings.')
    # Positive operational resolution, not an absolute uncertainty bound.
    floor=max(.002,3*math.hypot(air['noise'],max(r['noise'] for r in refs)))
    return law.calibrate(air['decay'],[law.Reference(r['source'],r['decay'],r['water_cp']) for r in refs],
                         setup_key=setup,fit_id=refs[0]['fit_id'],minimum_net_s_inv=floor)


def estimate(cal, air, fit, raw_hash, setup, density=None):
    if raw_hash in air['sources']:
        raise ValueError('An air control cannot be its own target.')
    current=replace(cal, minimum_net_s_inv=max(cal.minimum_net_s_inv,
                            3*math.hypot(air['noise'],fit['noise_per_s'])))
    result=law.predict(current,fit['decay_per_s'],source=raw_hash,setup_key=setup,
                       fit_id=fit['fit_id'],usable=True,density_kg_m3=density)
    return dict(result,minimum_net_s_inv=current.minimum_net_s_inv)


def boundary(refs, fit, air, density=None, equal=False):
    if not equal and not density:
        return None
    if not fit['midpoint_hz']>0:
        return None
    values=[]
    for r in refs:
        if not equal and (not r['density'] or r['density']<=0):
            return None
        ratio=(fit['decay_per_s']-air['decay'])/(r['decay']-air['decay'])
        values.append(r['water_cp']*ratio**2*r['hz']/fit['midpoint_hz']*
                      (1 if equal else r['density']/density))
    return median(values)


def score(air, training, target, setup, offset=5):
    """All target labels stay outside train(), estimate() and boundary()."""
    if any(r['setup']!=setup for r in [*training,target]):
        raise ValueError('Mixed setup identities.')
    fit=feature(target,offset)
    refs=[reference(r,offset) for r in training]
    cal=train(air,refs,setup)
    result=estimate(cal,air,fit,target['raw_sha256'],setup)
    cp=result['dynamic_cp']
    alternative=boundary(refs,fit,air,equal=True)
    constant=median(r['water_cp'] for r in refs)
    truth=law.reference_water_cp(target['temperature_c'])
    def error(x):
        return 100*(x/truth-1)
    return dict(train=[r['key'] for r in refs],test=target['key'],gain_cp_s=cal.gain_cp_s,
                fit_id=cal.fit_id,linear_cp=cp,reference_cp=truth,signed_error_pct=error(cp),
                boundary_equal_density_cp=alternative,boundary_error_pct=error(alternative),
                constant_cp=constant,constant_error_pct=error(constant),
                flags=target['flags'],status=law.STATUS,minimum_net_s_inv=cal.minimum_net_s_inv)


def check_session(air, rows, selected, earlier, setup):
    keys={r['raw_sha256'] for r in rows}
    if len(keys)!=len(rows):
        raise ValueError('Duplicate diagnostic recording.')
    strong=[r for r in selected if r['raw_sha256'] in keys]
    errors=[]
    def run(train_rows,target,offset=5):
        try:
            return score(air,train_rows,target,setup,offset)
        except ValueError as exc:
            errors.append(dict(test=target['key'],offset=offset,reason=str(exc)))
            return None
    def folds_at(offset):
        if len(rows)<2 or not all(matched(r,offset) for r in rows):
            return []
        return [v for target in rows if (v:=run([r for r in rows if r['raw_sha256']!=target['raw_sha256']],target,offset))]
    def mape(values,field='signed_error_pct'):
        return mean(abs(v[field]) for v in values) if values and len(values)==len(rows) else None
    folds=folds_at(5)
    prior=[v for target in rows if (v:=run([earlier],target))] if earlier else []
    windows={'5-17s':mape(folds)}
    for offset in (3,7):
        windows[f'{offset}-{offset+12}s']=mape(folds_at(offset))
    pair=reverse=None
    if len(strong)==2:
        pair=run(strong[:1],strong[1])
        reverse=run(strong[1:],strong[0])
    return dict(session=rows[0]['session'],pair=pair,reverse=reverse,folds=folds,prior_session=prior,
                linear_mape_pct=mape(folds),boundary_mape_pct=mape(folds,'boundary_error_pct'),
                constant_mape_pct=mape(folds,'constant_error_pct'),transfer_mape_pct=mape(prior),
                max_ape_pct=max((abs(v['signed_error_pct']) for v in folds),default=None),
                window_mape_pct=windows,excluded=errors,interpretation=LIMITATION,
                prior_assumption=(dict(key=earlier['key'],release_s=earlier['release_s'],
                    measured_age_s=earlier.get('temperature_age_s'),state=earlier['temperature_origin'],
                    assumed_c=earlier.get('stale_temperature_c',earlier.get('temperature_c'))) if earlier else None))


def predict(model, row, rho=None):
    """No scoring label, water lookup or fluid name enters inference."""
    def block(reason):
        return dict(status='WITHHELD',method=law.METHOD,reason=reason)
    if not row.get('usable'):
        return block(row.get('reason','Insufficient motion'))
    if row['role'] in ('air','negative') or set(row['flags']) & {
        'LOW_COHERENCE','LATERAL_RETURN','STRONG_FIELD','ESTIMATOR_DISAGREEMENT','REST_INCOMPLETE'}:
        return block('Control, interference or low signal quality. Review the recording.')
    if row.get('marker') is not None or row.get('interval') or row['version']!=model['version']:
        return block('Use the automatic release and common processing version.')
    if model.get('fit_id')!=law.FIT_ID or model['setup']!=row['setup']:
        return block('Incompatible apparatus or fit revision.')
    if rho is not None and (not isinstance(rho,(int,float)) or isinstance(rho,bool) or not 0<rho<2500):
        return block('Check independent density in kg/m³.')
    try:
        f=feature(row)
        if f['standardized_r2']<.8:
            return block('XYZ fit residuals are too large.')
        cal=law.Calibration(**model['coefficients'])
        air=model['air']
        r=estimate(cal,air,f,row['raw_sha256'],row['setup'],rho)
    except ValueError as exc:
        return block(str(exc))
    ratio=(f['decay_per_s']-air['decay'])/(model['water']['decay']-air['decay'])
    if not .25<=ratio<=2.5 or not .75<=f['midpoint_hz']/model['water']['hz']<=1.25:
        return block('Damping or frequency outside comparison limits.')
    cp=r['dynamic_cp']
    alt=boundary(model['training'],f,air,rho)
    spread=model['gain_sd']
    return dict(status=r['status'],method=r['method'],fit_id=cal.fit_id,
                gain_cp_s=cal.gain_cp_s,air_decay_per_s=air['decay'],decay_per_s=f['decay_per_s'],
                minimum_net_s_inv=r['minimum_net_s_inv'],linear_cP=cp,linear_cSt=r['kinematic_cst'],
                density_kg_m3=rho,boundary_cP=alt,boundary_cSt=1000*alt/rho if alt is not None else None,
                model_spread_cP=abs(cp-alt) if alt is not None else None,ratio=ratio,
                noise_response_cP=f['noise_per_s']*cal.gain_cp_s,
                reference_sd_response_cP=spread*(f['decay_per_s']-air['decay']) if spread is not None else None,
                warning=LIMITATION)


def extend(body,rows,controls,strong,broad):
    """Keep diagnostic co-features separate from the versioned water extraction."""
    if not controls or not strong:
        raise ValueError('Choose a clean air tail and a water candidate with a complete 5–17 s XYZ window.')
    setup=body['setup']
    air=body['air']
    air.update(sources=[r['raw_sha256'] for r in controls],
               noise=max(feature(r)['noise_per_s'] for r in controls))
    earlier=[r for r in rows if r['role']=='transfer' and matched(r) and r.get('stale_temperature_c') is not None]
    sessions={}
    for r in broad:
        sessions.setdefault(r['session'],[]).append(r)
    # The leave-one-out diagnostic is recomputed before fitting the deployable profile.
    checks=[check_session(air,group,strong,earlier[0] if len(earlier)==1 else None,setup)
            for group in sessions.values()]
    refs=[reference(r) for r in strong]
    cal=train(air,refs,setup)
    for ref in refs:
        ref['gain_cp_s']=ref['water_cp']/(ref['decay']-air['decay'])
    gains=[r['gain_cp_s'] for r in refs]
    body.update(method=law.METHOD,status=law.STATUS,fit_id=law.FIT_ID,
                default_enabled=False,setup_verified=False,physical_validation=False,
                training=refs,coefficients=asdict(cal),gain_cp_s=cal.gain_cp_s,
                gain_sd=stdev(gains) if len(gains)>1 else None,checks=checks,warning=LIMITATION,
                minimum_net_s_inv=cal.minimum_net_s_inv,holdouts=[],
                resolution_policy='Maximum of 0.002 and three times combined control and fit noise in 1/s.')
    try:
        body['broader_gain_cp_s']=train(air,[reference(r) for r in broad],setup).gain_cp_s
    except ValueError:
        body['broader_gain_cp_s']=None
    for point,r in zip(body['points'],rows):
        if matched(r):
            f=feature(r)
            point.update(window_s=[f['start_s'],f['end_s']],fit_id=f['fit_id'],decay=f['decay_per_s'])
        point.update(source_hash=r['file'],original_decision=r['original'].get('decision'),
                     temperature_c=r['temperature_c'],temperature_origin=r['temperature_origin'])
        if r['role'] not in ('water','transfer'):
            continue
        others=[v for v in strong if v['raw_sha256']!=r['raw_sha256']]
        pred=dict(status='WITHHELD',method=law.METHOD,reason='No independent water reference remains.')
        if others:
            train_refs=[reference(v) for v in others]
            fold=train(air,train_refs,setup)
            # No full-pool coefficients, dispersion, normalization or limits leak into the test.
            reduced=dict(version=body['version'],setup=setup,air=air,fit_id=law.FIT_ID,
                         training=train_refs,coefficients=asdict(fold),gain_sd=None,
                         water=dict(decay=median(v['decay'] for v in train_refs),hz=median(v['hz'] for v in train_refs)))
            pred=predict(reduced,r,r['density'])
        cp=point['cp']
        body['holdouts'].append(dict(key=r['key'],kind='transfer' if r['role']=='transfer' else 'water consistency',
                         training=[v['key'] for v in others],prediction=pred,reference_cP=cp,
                         error_cP=pred['linear_cP']-cp if cp and 'linear_cP' in pred else None))
    return body
