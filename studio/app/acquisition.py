"""Host-side integrity and provenance checks for a single buffered release."""
import csv
import json
import math
import statistics
import uuid

import numpy as np
from scipy.optimize import least_squares

from . import science, storage, magnetic


def temperature(value):
    if value is None or not math.isfinite(value) or value == 85 or not -55 <= value <= 125:
        return None
    return value


def check_reference(values, *, verified_window=False):
    if len(values) != 6 or not all(map(math.isfinite, values)):
        raise ValueError("Incomplete static reference. Reacquire equilibrium.")
    if any(v<=-32768 or v>=32767 for v in values[:3]):
        raise ValueError("Static reference reaches a digital rail. Check the original recording.")
    if min(values[3:]) < 0 or max(values[3:]) > (40.01 if verified_window else 25.01):
        raise ValueError("Reference unstable. Hold still for one second and repeat.")


def bind_condition(e, source, firmware, sensor=None):
    """Freeze the apparatus and data origin on the first guided reference."""
    metadata = e['metadata']
    setup = science._apparatus_signature(e['apparatus'])
    if setup is None:
        raise ValueError("Choose an existing apparatus.")
    condition = dict(source=source, apparatus=setup, firmware=firmware)
    if e['method'] == 'displacement':
        from .m3 import repository, ruler, service
        rig=repository.setup(e['apparatus'])
        if source!='physical' or firmware!=rig['firmware']:
            raise ValueError('Use a physical instrument with matching firmware or choose direct magnetic analysis.')
        ruler.check_sensor(rig,sensor)
        revision=metadata.get('ruler_revision')
        if 'placement' not in rig:
            revision=service.active(e['apparatus']).get('ruler')
        v=service.approved_ruler(e['apparatus'],revision)
        condition['profile']='m3/'+revision
        if 'placement' in rig:
            condition['ruler_session']=v['ruler_scope']['training_session']['id']
    previous = metadata.get("condition")
    if previous and previous != condition:
        raise ValueError("Source, firmware or apparatus changed. Start a new condition and remeasure references.")
    if not previous:
        trials = storage.list_trials(e['id'])
        if any(t['source'] != source for t in trials):
            raise ValueError("This sample belongs to another data source. Create a separate sample.")
        metadata["condition"] = condition
        with storage.connect() as db:
            db.execute("UPDATE experiments SET metadata=? WHERE id=?", (json.dumps(metadata), e['id']))
    return condition


def timing(rows):
    """Keep each instrument tick. Derive fresh-sample intervals from valid DRDY rows only."""
    timestamps = [r[1] for r in rows]
    intervals = np.diff(timestamps)
    fresh = [r[1] for r in rows if r[6] == 1 and r[5] & 1 and not r[5] & 2 and not magnetic.rail(r[2:5])]
    gaps = np.diff(fresh)
    rate = None
    if len(fresh) >= 2 and min(intervals) > 0:
        rate = (len(fresh)-1)*1e6/(fresh[-1]-fresh[0])
    return dict(ticks=len(rows), fresh=len(fresh), fresh_hz=rate,
                sequence_errors=sum(i != row[0] for i, row in enumerate(rows)),
                timestamp_errors=int(np.count_nonzero(intervals <= 0)),
                stale=sum(r[6] == 0 or (r[6] == 1 and not r[5] & 1) for r in rows),
                bus_errors=sum(r[6] == 2 for r in rows),
                overflow=sum(r[6] == 3 or bool(r[5] & 2) for r in rows),
                ovl_flags=sum(bool(r[5]&2) for r in rows),
                digital_rails=sum(any(v in (-32768,32767) for v in r[2:5]) for r in rows),
                strong_ticks=sum(max(map(abs,r[2:5]))>=18000 for r in rows),
                overrun_flags=sum(bool(r[5] & 4) for r in rows),
                late_ticks=int(np.count_nonzero(intervals > 15000)),
                max_fresh_gap_ms=float(max(gaps))/1000 if len(gaps) else None,
                jitter_ms=statistics.pstdev([int(g) for g in gaps])/1000 if len(gaps) else None)


def relaxation(t, y):
    """Fit both real poles over the entire observed interval, with a zero initial slope."""
    def residual(log_rates):
        slow, delta = np.exp(log_rates)
        return np.exp(-slow*t)*(1-slow*np.expm1(-delta*t)/delta)-y

    fit = least_squares(residual, np.log([.35, 3.]), bounds=(-7., 7.), max_nfev=60)
    slow, delta = np.exp(fit.x)
    return dict(model="two real poles, normalized field", slow_per_s=float(slow),
                fast_per_s=float(slow+delta), duration_s=float(t[-1]),
                rms=float(np.sqrt(np.mean(fit.fun**2))), converged=bool(fit.success))


def analyze(e, meta, rows, source):
    """Analyze a copy of the mask. Original XYZ, status and flags stay byte-for-byte recoverable."""
    quality = timing(rows)
    inputs = [(*r[:6], 3 if r[6]==1 and (r[5]&2 or magnetic.rail(r[2:5])) else
               0 if r[6]==1 and not r[5]&1 else r[6]) for r in rows]
    if quality['sequence_errors'] or quality['timestamp_errors'] or len(rows)<100 or len(rows)!=meta['count']:
        # Preserve checksum-valid but unusable recordings as rejected trials.
        # Requesting the same board buffer again cannot fix the original time base.
        features, chart, observed = {'fatal':['Incomplete or invalid sample sequence.']}, [], None
    else:
        pid=(e['metadata'].get('condition') or {}).get('profile')
        features, chart, observed = science.direct_features(meta, inputs, e['method']=='displacement',pid,
            full_trace=True,experiment=e,source=source)
    features['timing'] = quality
    features['tick_rate_hz'] = features.get('sample_rate_hz')
    features['sample_rate_hz'] = quality['fresh_hz']
    features['measured_release_mm'] = meta.get('stretch_mm')
    fatal = features.setdefault('fatal', [])
    if quality['sequence_errors'] or quality['timestamp_errors']:
        fatal.append("Sequence or timestamp discontinuity.")
    if quality['overflow'] or quality['digital_rails']:
        fatal.append("Device flagged invalid field, overflow or digital rail. Inspect sample flags.")
    if max(meta.get('max_field',0), max((abs(v) for r in rows for v in r[2:5]), default=0)) >= 18000:
        fatal.append("Outside the historical model envelope. Raw field retained. Linearity requires verification.")
    if (quality['max_fresh_gap_ms'] or 0) > 55:
        fatal.append("Fresh readings are separated by more than 55 ms.")
    planned = float(e['metadata']['release_mm'])
    if abs(planned-meta['stretch_mm']) > max(.25,.05*planned):
        fatal.append("Displacement differs from the sample condition.")
    if e['method']=='displacement' and features.get('distance_mode_status')!='POSITION_TRACKING':
        fatal.append("Verify the distance profile with independent ruler positions.")
    if observed is None:
        chart = []  # A raw axis must never be labelled a normalized trace.
    else:
        # A slow, unfinished decay can resemble a static offset in the V6 tail window.
        # Fit it for diagnostics only. Keep any existing rejection and withhold E5.
        if not features.get('period_s') and not quality['overflow'] and not quality['timestamp_errors']:
            features['relaxation'] = relaxation(*observed)
        if features.get('settle5pct_s') is None:
            fatal.append("No observed quiet tail. Repeat with a longer supported capture.")
            features['E5_signal_s'] = None
    start, end = map(temperature, (meta.get('temp_start'), meta.get('temp_end')))
    measured = (start+end)/2 if start is not None and end is not None else None
    if measured is None:
        features.setdefault('warnings',[]).append("Missing before/after temperature. Fluid inference withheld.")
    if source=='physical' and e['kind']!='air':
        if measured is None:
            fatal.append("Check the DS18B20 and repeat at a measured temperature.")
        else:
            prior = next((t['temperature'] for t in storage.list_trials(e['id'])
                          if t['accepted'] and t['source']=='physical' and t['temperature'] is not None), None)
            if abs(start-end)>2 or (prior is not None and abs(prior-measured)>2):
                fatal.append("Temperature changed by more than 2 °C. Stabilize or create a new condition.")
    if source=='physical' and meta.get('references',{}).get('hold_windows'):
        windows=meta.get('references',{}).get('hold_windows',{})
        if any(max(w['sd_counts'])>25.01 for w in windows.values()) or max(meta['held_sd'])>25.01:
            fatal.append('High static reference noise. Diagnostic capture only. Steady the apparatus and repeat.')
    if source=='physical' and meta.get('unbound'):
        fatal.append("Recovered without matching host references. Diagnostic recording only.")
    condition=e['metadata'].get('condition')
    if source=='physical' and condition and condition['apparatus']!=science._apparatus_signature(e['apparatus']):
        fatal.append("Apparatus changed during acquisition. Start a new condition.")
    if e['metadata'].get('enhanced') and not meta.get('negative'):
        fatal.append("Missing independent negative-stretch reference.")
    yes, reason = science.acceptability(features,meta)
    analysis = dict(source=source, method=e['method'], chart=chart, viscosity=None,
                    interpolated_indices=[r[0] for r in inputs if r[6]!=1] if observed is not None else [],
                    repaired_axes=features.get('repair_indices',{}),
                    temperature_c=measured if source=='physical' else None,
                    temperature_source=('DS18B20 pair' if measured is not None else 'missing')
                                       if source=='physical' else source,
                    temperature_before_c=start, temperature_after_c=end, raw_data_immutable=True,
                    metadata_version='M1.1', quality_version='VS5-M1.1',
                    practice_passed=source=='demo' and yes)
    if source=='demo' and yes:
        reason = "Demo release saved for practice. Physical acceptance stays at zero."
    return features, analysis, yes and source=='physical', reason


def receipt(folder, data):
    """Update the transfer journal atomically. Partial blocks live beside this file."""
    file = folder/'attempt.json'
    temp = folder/'attempt.tmp'
    temp.write_text(json.dumps(data,indent=2,allow_nan=False),encoding='utf8')
    temp.replace(file)


def begin(eid, cid, port, identity, refs, unbound=False):
    folder = storage.run_folder(eid)/'transfers'/str(uuid.uuid4())
    folder.mkdir(parents=True)
    data = dict(experiment_id=eid,capture_id=cid,port=port,identity=identity,
                references=refs,unbound=unbound,started=storage.now(),state='receiving')
    receipt(folder,data)
    return folder, data


def pending(cid):
    for file in (storage.HOME/'experiments').glob('*/transfers/*/attempt.json'):
        data=json.loads(file.read_bytes())
        if data['capture_id']==cid and data['state'] not in ('saved','superseded'):
            yield file.parent,data


def failed_transfers(eid):
    records=[]
    for file in (storage.HOME/'experiments'/eid/'transfers').glob('*/attempt.json'):
        data=json.loads(file.read_bytes())
        if data['state'] not in ('saved','superseded'):
            records.append(dict(capture_id=data['capture_id'],state=data['state'],
                                reason=data.get('error','Transfer incomplete. Check the device buffer.'),
                                path=file.parent.relative_to(storage.HOME/'experiments'/eid).as_posix()))
    return records


def verify_recovery(folder, meta, rows):
    """Never combine attempts. Check identity and the entire previously verified prefix."""
    path=folder/'metadata.json'
    if path.exists():
        original=json.loads(path.read_bytes())
        for key in ('capture_id','count','eq','eq_sd','held','held_sd','stretch_mm','onset',
                    'temp_start','temp_end','reason','max_field'):
            if original[key]!=meta[key]:
                raise ValueError("Metadata changed between downloads. Keep both transfers for review.")
    for name in ('raw_partial.csv','raw.csv'):
        path=folder/name
        if path.exists():
            with path.open(newline='') as file:
                reader=csv.reader(file)
                next(reader,None)
                for i,row in enumerate(reader):
                    if i>=len(rows) or tuple(map(int,row))!=tuple(rows[i]):
                        raise ValueError("Previously received data differs. Recovery refused.")
