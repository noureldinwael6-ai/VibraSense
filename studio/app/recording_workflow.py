"""Continuous guided capture. Keep the M8 evidence path separate from accepted trials."""
import json

import numpy as np

from . import raw_recording as raw, science, storage, v6_requirements


VERSION = 'M8.2C-1'


def snapshot(request):
    """Resolve profile data on the calling thread before taking the serial owner."""
    if request is None:
        return None
    if not isinstance(request,dict) or request.keys()-{'experiment_id','repeat_of'}:
        raise ValueError('Choose an existing sample and apparatus.')
    eid = request.get('experiment_id')
    if not isinstance(eid,str) or not eid:
        raise ValueError('Choose a sample.')
    e = storage.get_experiment(eid)
    setup = storage.get_apparatus(e['apparatus'])
    if not setup:
        raise ValueError('Choose an existing apparatus.')
    m = e['metadata']
    prior = m.get('condition') or {}
    signature = {k:setup.get(k) for k in ('geometry','k','mass_kg','radius_m','vessel_mm')}
    if prior and (prior.get('source')!='physical' or prior.get('apparatus')!=signature):
        raise ValueError('This sample belongs to another source or setup. Create a new sample.')
    with storage.connect() as db:
        if db.execute("SELECT 1 FROM trials WHERE experiment_id=? AND source!='physical' LIMIT 1",
                      (eid,)).fetchone():
            raise ValueError('Keep practice data separate. Create a new sample.')
    sample = {k:e[k] for k in ('kind','label','fluid','density','temperature','reference_cp',
                               'reference_source','method','target_trials')}
    sample.update({k:m.get(k) for k in ('density_unit','density_source','density_uncertainty',
                                       'temperature_origin','notes')})
    context = dict(version=VERSION, experiment_id=eid, sample=sample, apparatus=setup,
                   sensor_position='below_beaker', planned_mm=m.get('release_mm'),
                   enhanced=m.get('enhanced') is True, qualified=False)
    if e['apparatus'].startswith('rig-'):
        from .m3.repository import setup as measured
        rig = measured(e['apparatus'])
        p = rig.get('placement')
        context['sensor_position'] = ('below_beaker' if p['sensor_mount']=='bottom' else 'side') if p else 'unverified'
        if p:
            context['placement'] = p
            context['vessel'] = {k:rig[k] for k in ('vessel_mm','fill_mm','immersion_mm','clearance_mm','length_u_mm')}
    previous = request.get('repeat_of')
    if previous is not None:
        if not isinstance(previous,dict):
            raise ValueError('Choose a saved recording to repeat.')
        boot, rid = previous['boot_id'], previous['recording_id']
        folder = raw.directory(boot,rid)
        meta = raw.verify(folder)
        old = meta.get('workflow',{})
        if (not meta.get('transfer_complete') or (meta['boot_id'],meta['recording_id'])!=(boot,rid)
                or any(old.get(k)!=v for k,v in context.items())):
            raise ValueError('The previous run belongs to a different condition. Start a new recording.')
        context['repeat_of'] = dict(boot_id=boot,recording_id=rid,
                                    source_sha256=raw.file_hash(folder/'metadata.json'))
    return context


def advance(state, label, item):
    """Only committed operator events advance the guide. Never infer a release."""
    state = dict(state)
    choice = item.get('reference',{})
    if label=='EQUILIBRIUM':
        state['equilibrium'] = choice.get('id')
    elif label=='HOLD':
        role = choice.get('role','hold')
        state[role] = choice.get('id')
        state['last_hold'] = role
        state['distance_mm'] = choice.get('distance_mm')
    elif label=='RELEASE':
        state['released'] = True
    if state.get('released'):
        state['step'] = 'damping'
    elif label=='HOLD':
        state['step'] = 'return' if role=='negative' and state['enhanced'] else 'cue'
    elif label=='EQUILIBRIUM':
        state['step'] = 'negative' if state['enhanced'] and not state.get('negative') else 'positive'
    return state


def restore(journal, context, resume):
    """Persist the full snapshot separately from the short transport messages."""
    prior = journal.db.execute("SELECT detail FROM events WHERE kind='workflow' LIMIT 1").fetchone()
    if prior:
        saved = json.loads(prior[0])
        if not resume and saved != context:
            raise ValueError('This recording already belongs to a different sample.')
        context = saved
    elif context is not None:
        with journal.db:
            journal.db.execute("INSERT INTO events VALUES(?, 'workflow', ?)",
                               (storage.now(),json.dumps(context,sort_keys=True,allow_nan=False)))
    if not context:
        return None
    journal.origin['workflow'] = context
    state = dict(enhanced=context['enhanced'],step='settle')
    for detail, in journal.db.execute("SELECT detail FROM events WHERE kind='operator' ORDER BY rowid"):
        item = json.loads(detail)
        state = advance(state,item['label'],item)
    return state


def _legacy(trace, row, window, eq, hold):
    """Use real status bytes and elapsed milliseconds only within FINAL4's scope."""
    reason = None
    if not trace.meta['session_complete']:
        reason = 'Recording ended early.'
    elif not (trace.meta.get('configuration') or {}).get('configuration_matches'):
        reason = 'No verified recording settings.'
    elif row is None or not window:
        reason = 'Review the release row first.'
    elif not eq or not hold or any(r['status']!='estimated' for r in (eq,hold)):
        reason = 'Review the equilibrium and initial hold.'
    elif hold.get('equilibrium_id') != eq['id']:
        reason = 'The hold was estimated against a different equilibrium.'
    elif not (eq['used_stop'] <= hold['used_start'] < hold['used_stop'] <= row+1):
        reason = 'Reference windows do not precede this release in order.'
    if reason:
        return dict(unavailable=reason)
    a = max(window['start'],row-100,hold['used_start'])
    b = min(window['stop'],row+1500)
    values, status = trace.x[a:b], trace.status[a:b]
    # Require fresh data with no overflow. Bit 2 alone reports skipped conversions
    # and must stay in the original status byte passed to FINAL4.
    if (b-row < 50 or not np.isfinite(values).all() or np.any(status < 0)
            or np.any((status & 3) != 1)):
        return dict(unavailable='Need at least 50 post-release rows and a continuous fresh window.')
    if any('POSSIBLE_NONLINEARITY' in flags for flags in trace.flags[a:b]):
        return dict(unavailable='Check the possible field plateau before using FINAL4.')
    if max(np.max(np.abs(values)),np.max(np.abs(eq['xyz'])),np.max(np.abs(hold['xyz']))) >= 18000:
        return dict(unavailable='Outside the historical magnetic model range.')
    # Test the RAW1 boundary before quantization. Subtract the first unwrapped
    # tick before converting to FINAL4's elapsed whole milliseconds.
    elapsed = trace.us[a:b]-trace.us[a]
    if np.any(np.diff(elapsed)>15000):
        return dict(unavailable='FINAL4 cannot span a RAW1 timing gap.')
    ms = elapsed//1000
    if np.any(np.diff(ms)<=0):
        return dict(unavailable='Timing cannot be represented at whole millisecond resolution.')
    rows = [(int(t), *map(int,v), int(s)) for t,v,s in zip(ms,values,status)]
    try:
        f = science.final4.analyze(rows,eq['xyz'])
    except (ValueError, TypeError, ArithmeticError, IndexError, RuntimeError, OSError) as exc:
        return dict(unavailable='FINAL4 diagnostic unavailable. '+str(exc))
    return dict(start=a,stop=b,selected_row=row,qualified=False,equilibrium_id=eq['id'],hold_id=hold['id'],
                **science.safe_json({k:f.get(k) for k in
                ('model','quality_flags','flags','frequency_screened','sample_rate_hz',
                 'period_s','frequency_hz','observed_decay_index_per_s')}))


def _v5(trace, row, window, eq, hold):
    """Replay the original V5 magnetic preparation on a bounded, observed RAW1 slice."""
    return _magnetic_preparation(trace, row, window, eq, hold, v6=False)


def _v6(trace, row, window, eq, hold):
    """V6 waveform preparation only. Never call the inverse or supply a temperature pair."""
    result = _magnetic_preparation(trace, row, window, eq, hold, v6=True)
    sample = (trace.meta.get('workflow') or {}).get('sample', {})
    seconds = None
    if 'v6_release_row' in result:
        seconds = int(trace.us[result['stop']-1]-trace.us[result['v6_release_row']])/1e6
    meta = dict(stretch_mm=hold.get('distance_mm') if hold else None)
    result['requirements'] = v6_requirements.assess(meta, sample, result, None, seconds, source='RAW1')
    return result


def _magnetic_preparation(trace, row, window, eq, hold, *, v6):
    label = 'V6' if v6 else 'V5'
    result = dict(engine='analysis.prepare' if v6 else 'analysis_v5.prepare', qualified=False)
    if v6:
        result.update(temperature_pair_available=False, viscosity_available=False)

    def unavailable(reason):
        return dict(result, unavailable=reason)

    if not trace.meta['session_complete'] or not (trace.meta.get('configuration') or {}).get('configuration_matches'):
        return unavailable(label+' needs a completed recording with verified settings.')
    if row is None or not window:
        return unavailable('Review the release row first.')
    if (not eq or not hold or any(r['status'] != 'estimated' for r in (eq, hold))
            or hold.get('equilibrium_id') != eq['id']
            or not eq['used_stop'] <= hold['used_start'] < hold['used_stop'] <= row+1):
        return unavailable(label+' needs a stable equilibrium and matching hold before release.')

    # V5 examines up to 50 preceding ticks. V6 also retains the buffered protocol's
    # 80-tick context when available. Never extend the requested post-release span.
    before, limit_us = (80, 20_000_000) if v6 else (50, 15_000_000)
    a = max(hold['used_start'], row-before)
    b = row+int(np.searchsorted(trace.us[row:window['stop']]-trace.us[row], limit_us, side='right'))
    result.update(start=a, stop=b, selected_row=row, equilibrium_id=eq['id'], hold_id=hold['id'])
    if row-a < 28 or b <= row or trace.us[b-1]-trace.us[row] < 10_000_000:
        return unavailable(label+' needs 28 preceding hold samples and at least 10 seconds after release.')
    if v6 and b-a > 3200:
        return unavailable('The selected interval exceeds the 3,200-row buffered format.')
    us = trace.us[a:b]-trace.us[a]
    values, status = trace.x[a:b], trace.status[a:b]
    if (not np.isfinite(values).all() or np.any(status < 0) or np.any((status & 3) != 1)
            or np.any(np.diff(us) < 5000) or np.any(np.diff(us) > 15000)):
        return unavailable(label+' needs fresh XYZ and continuous timing throughout its input.')
    if any('POSSIBLE_NONLINEARITY' in flags for flags in trace.flags[a:b]):
        return unavailable('Check the possible field plateau before using '+label+'.')
    # Native prepare subtracts two floating second values. At exactly 10 s,
    # 10.8 - 0.8 can fall below its cutoff after microsecond conversion. Choose
    # the earliest representable origin in the optional lead-in, retaining all
    # 50 ticks used by the hold check and every post-release observation.
    if v6 and us[-1]-us[row-a] == 10_000_000:
        for trim in range(row-a-50+1):
            if (us[-1]-us[trim])*1e-6 - (us[row-a]-us[trim])*1e-6 >= 10:
                if trim:
                    a += trim
                    us = us[trim:]-us[trim]
                    values, status = values[trim:], status[trim:]
                    result.update(start=a, context_trimmed_rows=trim)
                break
    eq_rows = trace.x[eq['used_start']:eq['used_stop']]
    if len(eq_rows) < 2 or not np.isfinite(eq_rows).all():
        return unavailable('The equilibrium scatter cannot be determined.')
    # read_samples exposes XYZ only for fresh_valid == 1. Keep the actual status
    # bytes, elapsed microseconds and row order. Never substitute a temperature.
    meta = dict(count=b-a, onset=row-a, eq=eq['xyz'], held=hold['xyz'],
                eq_sd=np.std(eq_rows, axis=0, ddof=1).tolist(),
                reason='COMPLETE', temp_start=None, temp_end=None)
    if v6:
        stroke = hold.get('distance_mm')
        if type(stroke) not in (int,float) or not np.isfinite(stroke) or stroke <= 0:
            return unavailable('V6 needs a measured hold distance. The planned stroke cannot replace it.')
        held_rows = trace.x[hold['used_start']:hold['used_stop']]
        if len(held_rows)<2 or not np.isfinite(held_rows).all():
            return unavailable('The initial hold scatter cannot be determined.')
        # V6.prepare requires finite wire fields. The buffered firmware uses -999
        # for missing probe readings. A RAW1 snapshot cannot establish either endpoint.
        meta.update(stretch_mm=stroke,held_sd=np.std(held_rows,axis=0,ddof=1).tolist(),
                    temp_start=-999,temp_end=-999)
        result.update(stretch_mm=stroke,held_sd_counts=meta['held_sd'])
    rows = np.column_stack((np.arange(b-a), us, values, status, np.ones(b-a)))
    try:
        if v6:
            from engines.v6.analysis import prepare
        else:
            from engines.v6.analysis_v5 import prepare
        features, observed = prepare(meta, rows)
    except (ImportError, OSError, ValueError, ArithmeticError, IndexError, RuntimeError) as exc:
        return unavailable(label+' diagnostic unavailable. '+str(exc))
    result.update(warnings=list(features['warnings']), eq_sd_counts=meta['eq_sd'])
    if result.get('context_trimmed_rows'):
        result['warnings'].append('V6 used a shorter lead-in to represent exactly 10 seconds after release.')
    if np.any(status & 4):
        result['warnings'].append('Sensor reported skipped conversions.')
    if features['fatal'] or observed is None:
        return unavailable(' '.join(features['fatal']) or 'No usable '+label+' projection.')
    # The original detector can refine the onset locally. Preserve both row IDs.
    result[label.lower()+'_release_row'] = b-len(observed[0])
    result['repair_rows'] = {k:[a+i for i in indices] for k,indices in features['repair_indices'].items()}
    result.update(science.safe_json({k:features[k] for k in
                  ('sample_rate_hz','period_s','frequency_hz','magnetic_decay_index_per_s','E5_signal_s')}))
    if v6:
        result.update(science.safe_json({k:features[k] for k in
                      ('model_version','max_field','stretch_snr','orthogonal_ratio','late_offset_normalized',
                       'tail_robust_peak_to_peak','late_envelope_growth_fraction','settle5pct_s')}))
    return result


def analyze(trace, refs, report):
    """Versioned read-only diagnostic adapter. No storage.save_trial or qualification."""
    context = trace.meta.get('workflow')
    if not context or context.get('version')!=VERSION:
        raise ValueError('This recording has no guided sample snapshot.')
    row = report['selected_row']
    eq = next((r for r in refs['references'] if r['id']==refs['equilibrium_id']),None)
    hold = next((r for r in reversed(refs['references']) if r['role']!='equilibrium'
                 and 'xyz' in r and (row is None or r['used_stop']<=row+1)),None)
    summary = dict(version=VERSION, workflow=context, qualified=False, rows=len(trace.us),
                   timing=trace.meta['sampling_timing'], losses=trace.meta['loss_indicators'],
                   session_complete=trace.meta['session_complete'], source_sha256=report['source_sha256'],
                   marks=trace.marks, references=refs['references'], equilibrium_id=refs['equilibrium_id'],
                   hold_id=hold['id'] if hold else None, selected_row=row,
                   selected_source=report['selected_source'], window=report['window'],
                   automatic=report['automatic']['status'], revisions=report['revisions'],
                   final4=_legacy(trace,row,report['window'],eq,hold),
                   v5=_v5(trace,row,report['window'],eq,hold),
                   v6=_v6(trace,row,report['window'],eq,hold))
    # Use the operator's whole post-release span, including slow motion after the
    # requested window. Report only observed fresh vectors. Keep gaps visible.
    if row is not None:
        x = trace.x[row:]
        fresh = np.isfinite(x).all(axis=1)
        if np.any(fresh):
            summary['motion'] = dict(fresh=int(fresh.sum()), rows=len(x),
                                     peak_to_peak=np.ptp(x[fresh],axis=0).tolist())
        if (np.any(fresh) and eq and hold and hold.get('equilibrium_id')==eq['id']
                and eq['used_stop']<=hold['used_start'] and hold.get('snr',0)>=3):
            d = np.subtract(hold['xyz'],eq['xyz'])
            y = (x-eq['xyz']) @ d / (d @ d)
            # Min/max bins retain excursions without drawing across a missing tick.
            breaks = np.r_[False,(np.diff(trace.us[row:])<=0)|(np.diff(trace.us[row:])>15000)]
            bins = []
            for indices in np.array_split(np.arange(len(y)),min(len(y),300)):
                valid = fresh[indices]
                values = y[indices[valid]]
                bins.append(dict(first=int(indices[0])+row,last=int(indices[-1])+row,
                                 low=float(values.min()) if len(values) else None,
                                 high=float(values.max()) if len(values) else None,
                                 gap=bool(not valid.all() or breaks[indices].any())))
            summary['projection'] = bins
    return summary
