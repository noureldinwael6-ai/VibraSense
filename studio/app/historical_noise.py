"""Descriptive magnetic scatter from two independently screened, observed pre-release holds."""
import numpy as np

from . import historical_comparison as comparison, historical_evidence as evidence, science
from .m3 import repository

VERSION = 'M8.6A-noise-1'
AXES = 'XYZ'
# Local interpretation rules only. Never feed these or the resulting scatter into preprocessing.
LIMITS = dict(min_rows=20, max_rows=60, guard_rows=5, blocks=4, min_scale_counts=1.,
              max_shift_scales=3., max_scatter_scales=2., max_relative_tick_difference=.05)
BASIS = ('Sample standard deviation of original XYZ counts in the screened pre-release hold. '
         'Differences are selected minus historical. A flat axis cannot resolve noise below one count.')
SCOPE = ('The hold screen selects quiet rows. Motion, field variation and quantization can affect scatter. '
         'This short window cannot establish the sensor noise floor or accuracy. '
         'No acquisition, calibration or quality settings change.')


def _profile(side,report,s):
    item = side['evidence']
    out = dict(source_id=item['source_id'],status='withheld',window=None,axes={},rows_used=0,
               stages=report['stages'],reconstructed_rows=report['reconstructed'],
               unavailable_rows=report['unavailable'],preprocessing_noise_source=report['noise']['source'])

    def refuse(reason):
        return dict(out,reason=reason)

    if item.get('origin')!='physical' or item['classification']!=evidence.MEASURED or not item.get('input_hashes_match'):
        return refuse('Need a checksum-verified physical release with observed hold samples.')
    if not (item.get('sensor') or {}).get('configuration_matches'):
        return refuse('The sensor configuration could not be verified.')
    # Only the buffered preprocessor's reference-matched hold. No inferred rest or motion residuals.
    rows = np.flatnonzero(s['stage']=='positive')
    hold = report['references']['hold']
    release = report['release_row']
    if (hold is None or release is None or not LIMITS['min_rows']<=len(rows)<=LIMITS['max_rows']
            or rows[-1]+1!=release-LIMITS['guard_rows'] or np.any(np.diff(rows)!=1)):
        return refuse('Need one reference-matched hold of 20 to 60 consecutive rows ending five rows before release.')
    ticks = s['tick_us'][rows]
    steps = np.diff(ticks)
    flags = [set(filter(None,s['flags'][i].split('|'))) for i in rows]
    out['window'] = dict(start=rows[0],stop=rows[-1]+1,rows=len(rows),first_tick_us=ticks[0],
                         last_tick_us=ticks[-1],span_s=(ticks[-1]-ticks[0])*1e-6,
                         median_step_us=np.median(steps),min_step_us=steps.min(),max_step_us=steps.max(),
                         skipped_conversion_flags=sum('SKIPPED_CONVERSION' in row for row in flags))
    if (not (s['observed'][rows] & s['retained'][rows] & s['reliable'][rows] & ~s['reconstructed'][rows]).all()
            or any(row-{'SKIPPED_CONVERSION'} for row in flags)
            or np.ptp(s['segment'][rows]) or steps.min()<=0):
        return refuse('The hold contains an unsupported sample, field warning or timing break.')

    # Preprocessing copies the raw values exactly for retained rows. Never use a repaired or filtered value.
    xyz = np.column_stack([s['clean_'+axis][rows] for axis in 'xyz'])
    if not np.isfinite(xyz).all():
        return refuse('The hold contains missing counts.')
    center = np.median(xyz,axis=0)
    scatter = np.std(xyz,axis=0,ddof=1)
    steps_rms = np.sqrt(np.mean(np.diff(xyz,axis=0)**2,axis=0))
    block_centers = np.array([np.median(block,axis=0) for block in np.array_split(xyz,LIMITS['blocks'])])
    shift = np.ptp(block_centers,axis=0)
    offset = np.abs(center-hold)
    # Reject changing levels rather than detrending them into apparently quiet observations.
    scale = np.maximum(LIMITS['min_scale_counts'],steps_rms/np.sqrt(2.))
    unstable = ((np.maximum(shift,offset)>LIMITS['max_shift_scales']*scale)
                | (scatter>LIMITS['max_scatter_scales']*scale))
    out['stability'] = dict(block_medians_counts=block_centers,reference_counts=hold,
                            shift_counts=shift,offset_counts=offset,screen_scale_counts=scale)
    if unstable.any():
        axes = ', '.join(AXES[i] for i in np.flatnonzero(unstable))
        return refuse('Possible reference motion or drift on '+axes+'. Hold scatter withheld.')

    mad = np.median(abs(xyz-center),axis=0)
    span = np.ptp(xyz,axis=0)
    for i,axis in enumerate(AXES):
        out['axes'][axis] = dict(resolved=bool(span[i]>0),median_counts=center[i],sd_counts=scatter[i],
                                 mad_counts=mad[i],step_rms_counts=steps_rms[i],span_counts=span[i])
    if not span.any():
        return dict(out,status='flat',rows_used=len(rows),reason='All axes are constant at the recorded resolution.')
    return dict(out,status='observed',rows_used=len(rows),reason='Observed variation in a continuous screened hold.')


def characterize(eid,trial,historical,comparison_id):
    pair,selected,earlier = comparison.reviewed_pair(eid,trial,historical,comparison_id)
    current = _profile(*selected)
    previous = _profile(*earlier)
    limits = list(pair['limits'])
    for label,profile in (('Selected',current),('Historical',previous)):
        if profile['status']!='observed':
            limits.append(label+' · '+profile['reason'])
    if not limits:
        a,b = current['window'],previous['window']
        if a['rows']!=b['rows']:
            limits.append('The observed holds have different sample counts.')
        if abs(a['median_step_us']-b['median_step_us'])>LIMITS['max_relative_tick_difference']*min(
                a['median_step_us'],b['median_step_us']):
            limits.append('Median sample spacings differ by more than 5%.')
    differences = dict.fromkeys(AXES)
    if not limits:
        for axis in AXES:
            x,y = current['axes'][axis],previous['axes'][axis]
            if x['resolved'] and y['resolved']:
                differences[axis] = x['sd_counts']-y['sd_counts']
        if all(value is None for value in differences.values()):
            limits.append('No axis resolves variation on both recordings.')
    result = science.safe_json(dict(version=VERSION,qualified=False,automatic_calibration=False,
        status='withheld' if limits else 'diagnostic',unit='counts',basis=BASIS,scope=SCOPE,
        criteria=LIMITS,limits=limits,comparison=pair,selected=current,historical=previous,
        sd_difference_counts=differences))
    return dict(result,noise_id=repository.identifier(result))
