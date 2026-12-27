"""Read-only adapters for sealed RAW1 and stored buffered releases."""
import csv
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

import numpy as np

from . import magnetic, preprocessing, raw_recording, raw_references, raw_release, recovery, reports, science, selection, storage
from .m2 import capture, direct_energy, knn, topology
from .m3 import repository, ruler
from . import (buoyancy, confinement, energy_loss, fluid_consistency, force_balance, frequency_domain, history_damping, likelihood, linear_damping,
               historical_evidence, history_force, log_decrement, magnetic_winding, mechanical_loss, nonlinear_damping, nonlinear_inverse, relaxation, robust_envelope,
               inverse_identifiability, physical_uncertainty, restoring_force, sphere_drag, spring_tension, turn_timing, weak_form)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _encoded(data):
    return json.dumps(science.safe_json(data),sort_keys=True,allow_nan=False,separators=(',',':')).encode()


def _result(report,series,source,path,experiment=None,trial=None):
    # Bind the view to the original bytes, all interpretation choices and the algorithm.
    report['recovery']=recovery.recover(report,series,source,experiment)
    report['selection']=selection.quick(report,series)
    report['turn_timing']=turn_timing.compare(report,series,source)
    report['log_decrement']=log_decrement.compare(report,series)
    report['robust_envelope']=robust_envelope.compare(report,series)
    report['linear_damping']=linear_damping.compare(report,series,source)
    report['weak_form']=weak_form.compare(report,series)
    report['energy_loss']=energy_loss.compare(report,series)
    report['nonlinear_damping']=nonlinear_damping.screen(report)
    report['history_damping']=history_damping.screen(report,series)
    report['likelihood']=likelihood.screen(report)
    report['nonlinear_inverse']=nonlinear_inverse.screen(report)
    report['frequency_domain']=frequency_domain.compare(report,series)
    report['magnetic_winding']=magnetic_winding.compare(report,series)
    report['relaxation']=relaxation.screen(report,series,source)
    report['fluid_consistency']=fluid_consistency.compare(report,series,source,experiment,trial)
    report['sphere_drag']=sphere_drag.compare(report['fluid_consistency'],report['linear_damping'])
    report['confinement']=confinement.compare(report,series,source)
    report['buoyancy']=buoyancy.compare(report,source)
    report['spring_tension']=spring_tension.compare(report,series,source)
    report['restoring_force']=restoring_force.compare(report,series,source,report['nonlinear_inverse'])
    report['mechanical_loss']=mechanical_loss.compare(report,series,source)
    report['history_force']=history_force.compare(report,series,source)
    report['force_balance']=force_balance.compare(report,series,source)
    report['physical_uncertainty']=physical_uncertainty.compare(report,series,source)
    report['inverse_identifiability']=inverse_identifiability.compare(report,series,source)
    key=_sha(_encoded([report['version'],report['parameters'],source,report['release_row'],
                       report.get('ruler'),report.get('displacement_status'),report['recovery'],report['selection'],
                       report['turn_timing'],report['log_decrement'],report['robust_envelope'],
                       report['linear_damping'],report['nonlinear_damping'],report['frequency_domain'],
                       report['weak_form'],report['energy_loss'],report['history_damping'],report['likelihood'],
                       report['nonlinear_inverse'],report['magnetic_winding'],report['relaxation'],
                       report['fluid_consistency'],report['sphere_drag'],report['confinement'],report['buoyancy'],
                       report['spring_tension'],report['restoring_force'],report['mechanical_loss'],report['history_force'],
                       report['force_balance'],report['physical_uncertainty'],report['inverse_identifiability']]))
    report.update(review_id=key,source=source,displacement_status=report.get('displacement_status',
                  'Magnetic only. No validated displacement bound to this recording.'))
    return report,series,path


def _raw_spectral(report,series):
    """Compare M2 timing methods on the same retained rows as the optional oscillation fit."""
    from .m2 import processing
    source=report['source']
    quick=report['selection']
    result=dict(engine=processing.PARAMS['version'],qualified=False)

    def skip(reason):
        return dict(result,unavailable=reason)

    if (source['kind']!='RAW1' or not source.get('session_complete')
            or not (source.get('settings') or {}).get('configuration_matches')):
        return skip('M2 needs a completed RAW1 recording with verified settings.')
    if quick.get('refinement')!='Damped sinusoid' or quick['coordinate']!='weighted':
        return skip('M2 needs oscillations on the signed equilibrium-to-hold projection.')
    a,b=quick['start'],quick['stop']
    release=report['release_row']
    if release is None or a<release or b-a<100 or not np.all(series['stage'][a:b]=='post_release'):
        return skip('M2 needs at least 100 post-release rows with a resolved release.')
    refs=report['references']
    if (not source.get('equilibrium_id') or not source.get('hold_id')
            or np.linalg.norm(refs['hold']-refs['equilibrium'])<250
            or report['representation']['reference_snr']<processing.PARAMS['min_snr']):
        return skip('The measured reference pair does not resolve the M2 minimum signal.')
    if (not series['retained'][a:b].all() or np.ptp(series['segment'][a:b])
            or any(np.max(abs(series['clean_'+axis][a:b]))>=18000 for axis in 'xyz')
            or np.max(np.abs([refs['equilibrium'],refs['hold']]))>=18000):
        return skip('M2 needs continuous retained XYZ within the historical field range.')
    ticks=series['tick_us'][a:b]
    dt=np.diff(ticks)
    if (dt.min()<5000 or dt.max()>15000 or not 80<=1e6/np.median(dt)<=120
            or not 80<=1e6/np.mean(dt)<=120):
        return skip('M2 needs continuous sampling at 80 to 120 Hz.')
    # M8 signs the coordinate by stroke direction. M2 defines either initial hold as +1.
    y=series['signal'][a:b]*refs['sign']
    grid,_,smooth=processing.spectral_input((ticks-ticks[0])/1e6,y)
    features=processing.spectral(grid,smooth)
    estimates=science.safe_json({k:features[k] for k in
                               ('extrema_hz','crossing_hz','autocorrelation_hz','spectrum_hz')})
    values=[f for f in estimates.values() if f is not None]
    if not values:
        return skip('M2 found too few repeated turns or rising crossings.')
    return dict(result,start=a,stop=b,grid_hz=1/grid[1],hold_sign=refs['sign'],
                equilibrium_id=source['equilibrium_id'],hold_id=source['hold_id'],
                sg_window=processing.PARAMS['sg_window'],sg_order=processing.PARAMS['sg_order'],
                estimates=estimates,disagree=bool(np.ptp(values)>.10*np.median(values)))


def refine(result,key):
    report,series,path=result
    if key!=report['review_id']:
        raise ValueError('The quick review has changed. Refresh signal quality before refining.')
    if not report['selection']['refinement'] and report['nonlinear_damping']['status']=='ready':
        chosen=report['selection']
    else:
        chosen=selection.refine(report,series)
    nonlinear=nonlinear_damping.refine(report,series)
    history=history_damping.refine(report,series,nonlinear)
    inference=likelihood.refine(report,series,nonlinear,history)
    inverse=nonlinear_inverse.refine(report,series,nonlinear,history,inference)
    restoring=restoring_force.compare(report,series,report['source'],inverse)
    relaxation_fit=relaxation.refine(report,series,chosen)
    if report['source']['kind']=='RAW1':
        chosen['m2_spectral']=_raw_spectral(report,series)
        prepared=topology.raw_wave(report,series)
        chosen['mathlab_topology']=topology.raw_comparison(report,series,prepared)
        chosen['mathlab_knn']=knn.raw_comparison(report['source'],prepared)
        chosen['direct_energy']=direct_energy.raw_comparison(report,series,prepared)
    refined=dict(report,selection=chosen,nonlinear_damping=nonlinear,history_damping=history,
                 likelihood=inference,nonlinear_inverse=inverse,restoring_force=restoring,relaxation=relaxation_fit,quick_id=key)
    losses=refined['mechanical_loss']=mechanical_loss.compare(refined,series,report['source'])
    forces=refined['history_force']=history_force.compare(refined,series,report['source'])
    balance=refined['force_balance']=force_balance.compare(refined,series,report['source'])
    uncertainty=refined['physical_uncertainty']=physical_uncertainty.compare(refined,series,report['source'])
    identifiability=refined['inverse_identifiability']=inverse_identifiability.compare(refined,series,report['source'])
    refined['review_id']=_sha(_encoded([key,chosen,nonlinear,history,inference,inverse,restoring,relaxation_fit,
                                        losses,forces,balance,uncertainty,identifiability]))
    return refined,series,path


def prefix(boot,rid):
    """An already exported prefix is separate evidence. Never consult live state or borrow a later release."""
    folder=raw_recording.latest_prefix(boot,rid)
    meta=raw_recording.verify(folder)
    if ((meta.get('boot_id'),meta.get('recording_id'))!=(boot,rid) or meta.get('transfer_complete') is not False
            or not meta.get('unknown_tail') or not meta.get('events_sha256')):
        raise ValueError('Expected a verified interrupted prefix from this recording.')
    if not meta['rows']:raise ValueError('This interrupted prefix contains no committed measurements.')
    trace=raw_release._Trace()
    trace.begin(meta,[])
    raw_references.read_samples(folder,meta['rows'],set(),trace)
    report,series=preprocessing.process(trace.us,trace.x,trace.flags)
    source=dict(kind='RAW1 prefix',boot_id=boot,recording_id=rid,raw_sha256=meta['sha256'],
                metadata_sha256=raw_recording.file_hash(folder/'metadata.json'),events_sha256=meta['events_sha256'],
                session_complete=False,loss_indicators=meta['loss_indicators'],settings=meta['configuration'],
                release_source='unresolved',unknown_tail=True)
    return _result(report,series,source,folder/'raw.csv')


def recording(boot,rid):
    trace,refs,review=raw_release.evidence(boot,rid)
    release=review['selected_row']
    records=refs['references']
    stable=[r for r in records if r['status']=='estimated']
    eq=next((r for r in stable if r['id']==refs['equilibrium_id']),None)
    holds=[r for r in stable if r['role']!='equilibrium' and eq and r.get('equilibrium_id')==eq['id']
           and (release is None or r['used_stop']<=release+1)]
    hold=holds[-1] if holds else None
    opposite=None
    if hold and hold['role'] in ('positive','negative') and hold['distance_mm']:
        opposite=next((r for r in reversed(holds) if {r['role'],hold['role']}=={'positive','negative'}
                       and r['distance_mm']==hold['distance_mm']
                       and (r['used_stop']<=hold['used_start'] or hold['used_stop']<=r['used_start'])),None)
    # Later review choices take precedence for labels. Keep the entire reference history in the manifest.
    windows=[(r['used_start'],r['used_stop'],r['role']) for r in stable]
    report,series=preprocessing.process(trace.us,trace.x,trace.flags,release=release,windows=windows,
                  eq=eq and eq['xyz'],hold=hold and hold['xyz'],opposite=opposite and opposite['xyz'],
                  sign=-1 if hold and hold['role']=='negative' else 1)
    meta=trace.meta
    source=dict(kind='RAW1',boot_id=boot,recording_id=rid,raw_sha256=meta['sha256'],
                metadata_sha256=review['source_sha256'],events_sha256=meta['events_sha256'],
                session_complete=meta['session_complete'],loss_indicators=meta['loss_indicators'],
                settings=meta['configuration'],release_source=review['selected_source'],
                release_revisions=review['revisions'],reference_history=records,
                equilibrium_id=eq and eq['id'],hold_id=hold and hold['id'],opposite_id=opposite and opposite['id'])
    # Only the sealed sample context can supply the density. Never consult a later edit.
    sample=(meta.get('workflow') or {}).get('sample')
    if sample:
        source['sample_input']={k:sample.get(k) for k in ('kind','density','density_unit','density_source')}
    return _result(report,series,source,raw_recording.directory(boot,rid)/'raw.csv')


def _held_window(tick,flags,m,row):
    """A hardware onset alone does not establish the preceding hold."""
    if row is None or row<20 or m.get('held') is None:return []
    center=np.asarray(m['held'],dtype=float)
    scale=np.maximum(1.,np.asarray(m.get('held_sd',[1]*3)))
    if center.shape!=(3,) or scale.shape!=(3,) or not np.isfinite(center).all():return []
    end=max(0,row-5)
    start=end
    for j in range(end-1,max(-1,end-61),-1):
        if (set(flags[j].split('|')) & (preprocessing.HARD|preprocessing.MISSING|{'SEQUENCE_BREAK'}) or
                not 5000<=tick[j+1,1]-tick[j,1]<=15000 or
                np.any(np.abs(tick[j,2:5]-center)>4*scale)):break
        start=j
    return [(start,end,'positive')] if end-start>=20 else []


def _sample_context(trial):
    """Keep the existing sample-level acceptance, calibration and comparability rules."""
    if (trial['source']!='physical' or not trial['accepted'] or trial['analysis'].get('method')!='direct'
            or not trial['analysis'].get('automated_quality_passed') or trial['features'].get('fatal')):
        return None
    summary=reports.experiment_report(trial['experiment_id'])
    group=summary['completion']
    groups=group['groups']
    if (not summary['complete'] or len(groups)!=1 or not groups[0]['comparable'] or
            groups[0]['label']!='Physical · accepted' or trial['id'] not in groups[0]['trial_ids']):return None
    return dict(group,trial_ids=groups[0]['trial_ids'],density=summary['experiment']['density'])


def buffered_input(name):
    """Recheck one buffered source without running model fits or retrieving other trials."""
    c=capture.load(name)
    m=c.meta
    tick=np.asarray(c.ticks)
    flags=[]
    plateau=magnetic.Plateau()
    for i,r in enumerate(c.ticks):
        if c.origin=='recorded export':
            errors=['FRESHNESS_UNKNOWN']
            if r[5]&2:errors.append('OVERFLOW')
        else:
            info=magnetic.describe(r[1:],m.get('magnetometer'))
            errors=info['flags']
            if i and not 5000<=r[1]-c.ticks[i-1][1]<=15000:plateau.reset()
            if plateau.observe(info):errors.append('POSSIBLE_NONLINEARITY')
        if r[0]!=(c.ticks[i-1][0]+1 if i else 0):errors.append('SEQUENCE_BREAK')
        flags.append('|'.join(errors))
    row=m.get('onset')
    if type(row) is not int or not 0<=row<len(tick):row=None
    if c.origin=='synthetic' and m.get('release_aligned'):row=0
    opposite=m.get('negative') if (c.origin=='synthetic' or
              (m.get('negative_mm') is not None and -m['negative_mm']==m.get('stretch_mm'))) else None
    report,series=preprocessing.process(tick[:,1],tick[:,2:5],flags,release=row,eq=m.get('eq'),
                   windows=_held_window(tick,flags,m,row),
                   hold=m.get('held'),opposite=opposite,sd=m.get('eq_sd'))
    source=dict(kind='buffered',name=c.name,origin=c.origin,capture_sha256=c.digest,raw_sha256=c.raw_sha256,
                restriction=c.reason,release_source='recorded cue' if row is not None else 'unresolved',
                settings=m.get('magnetometer'),capture_id=m.get('capture_id'))
    trial=None
    if name in capture.ARCHIVE_SHA256:
        path=capture.archive_path(name)
        source['archive']=capture.archive_identity(c)
        if name==capture.EXAMPLE:
            source['release_source']='synthetic alignment'
            source['restriction']='Synthetic case 11001. Simulated references and motion only.'
        else:
            source['restriction']='Static references unavailable. Unknown sensor freshness and no probe temperatures.'
    else:
        trial=storage.get_trial(name)
        path=Path(trial['folder'])/'raw.csv'
        saved_hashes=trial['analysis'].get('input_sha256')
        hashes={'raw.csv':c.raw_sha256,'metadata.json':_sha((path.parent/'metadata.json').read_bytes())}
        if saved_hashes is not None and saved_hashes!=hashes:
            raise ValueError('Buffered input checksum mismatch. Preserve the original trial and inspect the archive.')
        source.update(input_sha256=hashes,input_hashes_match=True if saved_hashes is not None else None)
        source.update(experiment_id=trial['experiment_id'],accepted=bool(trial['accepted']),
                      session_complete=m.get('reason')=='COMPLETE' and not m.get('operator_cancelled',False))
        saved=trial['features'].get('ruler')
        if saved and trial['accepted'] and trial['analysis'].get('automated_quality_passed') and c.origin=='physical':
            e=storage.get_experiment(trial['experiment_id'])
            try:
                data,receipt=ruler.track(e,c.origin,'m3/'+saved['revision'],m,c.ticks)
                if receipt!=saved or report['retained']!=len(tick) or report['timing_breaks']:
                    raise ValueError('Ruler evidence or usable rows changed.')
                rig=repository.setup(receipt['setup'])
            except (ValueError,KeyError,TypeError,OverflowError) as exc:
                report['displacement_status']='Withheld. '+str(exc)
            else:
                series['displacement_mm']=np.asarray(data)[:,1]
                report.update(ruler=receipt,displacement_status='Rechecked signed ruler. Positive down from equilibrium.')
                source['experiment_kind']=e['kind']
                source['recorded_speed_m_s']=trial['features'].get('peak_velocity_m_s')
                source['spring_calibration']=spring_tension.calibration(rig,receipt['setup'])
                source['temperature_u_C']=rig.get('temperature_u_C')
                source['oscillator_setup']=dict(setup=receipt['setup'],**{
                    k:rig.get(k) for k in ('mass_g','mass_kg','mass_u_g','k_Nm','k_u_Nm')})
                try:
                    density=fluid_consistency.checked_density(e,trial,source)
                    source['density_input']=dict(density,density_unit=e['metadata']['density_unit'],kind=e['kind'],
                        experiment=e['id'],trial=trial['id'],revision=receipt['revision'])
                except ValueError as exc:
                    source['density_refusal']=str(exc)
                except (KeyError,TypeError,OverflowError):
                    source['density_refusal']='Check the saved sample density, uncertainty and temperature pair.'
                dimensions=('sphere_diameter_mm','length_u_mm','radius_m','vessel_mm','vessel_radius_m',
                            'fill_mm','fill_m','immersion_mm')
                limits=('up_limit_mm','down_limit_mm','radial_clearance_mm','geometry_version','coordinate')
                source['sphere_setup']=dict(setup=receipt['setup'],**{k:rig.get(k) for k in dimensions},
                                           **{k:rig['placement'].get(k) for k in limits})
    source['evidence']=historical_evidence.processed(c,trial,source,series)
    return report,series,source,path,trial


def buffered(name):
    report,series,source,path,trial=buffered_input(name)
    experiment=_sample_context(trial) if trial is not None else None
    return _result(report,series,source,path,experiment,trial)


def preview(result):
    report,series,_=result
    bins=[]
    for k in np.array_split(np.arange(report['rows']),min(280,report['rows'])):
        y=series['signal'][k]
        finite=y[np.isfinite(y)]
        bins.append(dict(first=k[0],last=k[-1],low=finite.min() if finite.size else None,
                    high=finite.max() if finite.size else None,
                    repair=series['reconstructed'][k].any(),gap=finite.size<len(y),
                    edge=series['segment'][k[-1]]!=series['segment'][max(0,k[0]-1)]))
    # Keep the browser payload bounded even if every other sample is bad.
    view={k:v for k,v in report.items() if k not in ('source','intervals','drift','recovery')}
    view['selection']={k:v for k,v in report['selection'].items() if k!='curve_sections'}
    view['turn_timing']=turn_timing.preview(report['turn_timing'])
    view['log_decrement']=log_decrement.preview(report['log_decrement'])
    view['robust_envelope']=robust_envelope.preview(report['robust_envelope'])
    view['linear_damping']=linear_damping.preview(report['linear_damping'])
    view['weak_form']=weak_form.preview(report['weak_form'])
    view['force_balance']=force_balance.preview(report['force_balance'])
    view['energy_loss']=energy_loss.preview(report['energy_loss'])
    view['mechanical_loss']=mechanical_loss.preview(report['mechanical_loss'])
    view['nonlinear_damping']=nonlinear_damping.preview(report['nonlinear_damping'])
    view['history_damping']=history_damping.preview(report['history_damping'])
    view['likelihood']=likelihood.preview(report['likelihood'])
    view['nonlinear_inverse']=nonlinear_inverse.preview(report['nonlinear_inverse'])
    view['frequency_domain']=frequency_domain.preview(report['frequency_domain'])
    view['magnetic_winding']=magnetic_winding.preview(report['magnetic_winding'])
    view['relaxation']=relaxation.preview(report['relaxation'],series)
    if 'archive' in report['source']:
        view['archive']=report['source']['archive']
    if 'evidence' in report['source']:
        view['evidence']=report['source']['evidence']
    recovered=report['recovery']
    view['recovery']=dict(recovered)
    for key in ('sections','mechanical_sections'):
        view['recovery'][key+'_count']=len(recovered[key])
        view['recovery'][key]=[dict(g,turn_rows=len(g['turn_rows'])) for g in recovered[key][:12]]
    view.update(source_type=report['source']['kind'],raw_sha256=report['source']['raw_sha256'],
                release_source=report['source']['release_source'],origin=report['source'].get('origin'),
                restriction=report['source'].get('restriction'),complete=report['source'].get('session_complete'),
                drift={k:v for k,v in report['drift'].items() if k!='windows'},bins=bins,
                intervals=report['intervals'][:12],interval_count=len(report['intervals']))
    return science.safe_json(view)


def bundle(result,key):
    report,series,path=result
    if key!=report['review_id']:
        raise ValueError('Evidence, ruler or interpretation changed. Reopen preprocessing before downloading.')
    original=path.read_bytes()
    if _sha(original)!=report['source']['raw_sha256']:
        raise ValueError('Source CSV changed. Preserve the archive and reopen the review.')
    stream=io.BytesIO()
    digest=hashlib.sha256()
    def cell(value):
        if isinstance(value,np.bool_):return int(value)
        if isinstance(value,float) and not np.isfinite(value):return ''
        return value
    with ZipFile(stream,'w',compression=ZIP_DEFLATED) as z:
        z.writestr('raw.csv',original)
        if report['source'].get('archive',{}).get('name')==capture.EXAMPLE:
            z.writestr('metadata.json',capture.example_metadata())
        with z.open('processed.csv','w') as f:
            class Sink:
                def write(self,text):
                    data=text.encode('utf8')
                    digest.update(data)
                    return f.write(data)
            writer=csv.writer(Sink())
            names=['row','tick_us','segment','stage','flags','observed','retained','reconstructed','reliable',
                   'spike_axes','filter_applied','trend_applied','clean_x','clean_y','clean_z','signal',
                   'weighted','pca','transverse_sigma','quadratic','filtered','detrended',
                   'motion_section','magnetic_turn']
            if 'displacement_mm' in series:names.append('displacement_mm')
            spring=spring_tension.columns(report['spring_tension'],series)
            restoring=restoring_force.columns(report['restoring_force'],series)
            predictions={**spring,**restoring}
            names.extend(predictions)
            writer.writerow(names)
            for values in zip(*(predictions[k] if k in predictions else series[k] for k in names),strict=True):
                writer.writerow(map(cell,values))
        notes=dict(rows='Zero-based original row order. Intervals include start and exclude stop. Blank means unavailable.',
                   tick_us='Microseconds on the source clock. RAW1 timestamps are unwrapped.',
                   observed='Recorded XYZ passing sensor checks. Historical exports have unknown freshness.',
                   retained='Observed and kept after screening. clean_x/y/z contain kept or explicitly reconstructed counts.',
                   reconstructed='Linear bridge on recorded timestamps. Never a measured value.',
                   reliable='At least five consecutive retained vectors within one stage and timing segment. No physical qualification.',
                   signal='Selected signed magnetic coordinate, with no filtering or trend subtraction.',
                   weighted='Noise-weighted hold fraction. PCA and transverse distance use noise units.',
                   quadratic='Dimensionless three-reference comparison, restricted to a monotone compatible path.',
                   motion_section='Observed magnetic support, keyed to recovery.sections. Zero means outside or excluded.',
                   magnetic_turn='Retained extrema used for local cycle timing. No inferred observations.',
                   filtered='Local quadratic candidate on five retained ticks. No interpolation, padding or resampling.',
                   detrended='Candidate between two median rest anchors. A quiet tail may still contain motion.')
        if spring:
            notes.update(spring_extension_mm='Modeled extension from zero preload in mm. Low/high are sensitivity endpoints.',
                         spring_demand_N='Signed linear tension demand in N. Nonpositive values signal possible slack. '
                                         'Low/high are sensitivity endpoints. No force measurement.')
        if restoring:
            notes.update(restoring_N='Linear plus cubic restoring force about measured equilibrium in N, positive down. '
                                     'Low/high vary stiffness, cubic fraction and signed position. No absolute tension.',
                         tangent_N_m='Restoring stiffness in N/m, minus the derivative of restoring force. '
                                     'Low/high are sensitivity endpoints. Blank outside fitted rows.')
        z.writestr('manifest.json',_encoded(dict(report,processed_sha256=digest.hexdigest(),columns=notes)))
    return stream.getvalue()
