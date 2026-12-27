"""Evidence checks for the V6 comparison. Never fit a profile or qualify a trial."""
import csv
import hashlib
import io
import json
import math
from pathlib import Path

from .acquisition import temperature
from . import storage


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def inverse_limits(meta, kind, density, measured_c, seconds):
    """Apply the V6 domain to a real release before any trajectory search."""
    reasons = []
    if kind == 'air':
        reasons.append('A dry control cannot support liquid inference.')
    if not _number(density) or not 700 <= density <= 1500:
        reasons.append('V6 needs independently measured density from 700 to 1,500 kg/m³.')
    mm = meta.get('stretch_mm')
    if not _number(mm) or not 5 <= mm <= 45:
        reasons.append('V6 needs a measured stroke from 5 to 45 mm.')
    # Standalone V6 truncates the scoring grid to the observed span. The M2
    # research comparison has its own stricter 15-second prerequisite.
    if not _number(seconds) or seconds < 10:
        reasons.append('V6 needs at least 10 observed seconds after onset.')
    endpoints = [meta.get(k) for k in ('temp_start', 'temp_end')]
    if any(not _number(x) or temperature(x) is None for x in endpoints):
        reasons.append('Missing valid before and after probe temperatures. A single reading cannot supply the pair.')
    else:
        start, end = endpoints
        if abs(end-start) > 1:
            reasons.append('Probe temperature changed by more than 1 °C.')
        if not _number(measured_c) or not 0 <= measured_c <= 100:
            reasons.append('V6 needs the measured mean temperature from 0 to 100 °C.')
        elif not math.isclose(measured_c, (start+end)/2, rel_tol=0, abs_tol=1e-6):
            reasons.append('Stored temperature does not match the two probe readings.')
    return reasons


def assess(meta, sample, features, measured_c, seconds, *, source, accepted=False):
    """Report independent reasons, with reference checks additional to inverse support."""
    # RAW1 records one probe snapshot, even when a sample has an external temperature.
    if source == 'RAW1':
        meta = dict(meta, temp_start=None, temp_end=None)
    inverse = inverse_limits(meta, sample.get('kind'), sample.get('density'), measured_c, seconds)
    if source not in ('physical', 'RAW1'):
        inverse.append('Practice and synthetic data are restricted to offline replay.')
    if features.get('unavailable'):
        inverse.append(features['unavailable'])
    if features.get('fatal'):
        inverse.extend(features['fatal'])
    if max(features.get('max_field', 0), meta.get('max_field', 0)) >= 18000:
        inverse.append('The magnetic field reached the 18,000-count V6 comparison limit.')

    reference = []
    if source != 'physical' or not accepted:
        reference.append('Reference use requires a physical trial that passed automatic and operator review.')
    if sample.get('kind') != 'known':
        reference.append('Only a known fluid can supply a reference.')
    else:
        cp = sample.get('reference_cp')
        if not _number(cp) or not .3 <= cp <= 10000:
            reference.append('V6 requires known viscosity from 0.3 to 10,000 cP.')
        if not str(sample.get('reference_source') or '').strip():
            reference.append('Identify the independent source of the known viscosity.')
    ratio = features.get('orthogonal_ratio')
    offset = features.get('late_offset_normalized')
    if not _number(ratio) or ratio > .18:
        reference.append('A measured transverse ratio at or below 0.18 is required.')
    if not _number(offset) or abs(offset) > .07:
        reference.append('Final offset must be measured and within 7% of the hold.')
    return dict(inverse_ready=not inverse, inverse_blockers=inverse,
                reference_inputs_ready=not inverse and not reference,
                additional_reference_blockers=reference, observed_seconds=seconds,
                calibrated=False, qualified=False)


def buffered(tid):
    """Recheck the exact buffered bytes that the worker will receive."""
    from engines.v6.analysis import prepare

    trial = storage.get_trial(tid)
    sample = storage.get_experiment(trial['experiment_id'])
    folder = Path(trial['folder'])
    data = {name:(folder/name).read_bytes() for name in ('metadata.json', 'raw.csv')}
    hashes = {name:hashlib.sha256(blob).hexdigest() for name,blob in data.items()}
    saved = trial['analysis'].get('input_sha256')
    if saved is not None and saved != hashes:
        raise ValueError('V6 input checksum mismatch. Preserve the original trial and check the archive.')
    meta = json.loads(data['metadata.json'])
    fields = ('index','t_us','bx','by','bz','qmc_status','fresh_valid')
    raw = [tuple(int(r[k]) for k in fields)
           for r in csv.DictReader(io.StringIO(data['raw.csv'].decode('utf-8-sig')))]
    if meta.get('count') != len(raw) or str(meta.get('capture_id')) != str(trial['capture_id']):
        raise ValueError('V6 input does not match the saved capture.')
    features, waveform = prepare(meta, raw)
    seconds = None
    if waveform is not None:
        first = len(raw)-len(waveform[0])
        seconds = (raw[-1][1]-raw[first][1])/1e6
    features['fatal'] = list(dict.fromkeys(features.get('fatal', [])+trial['features'].get('fatal', [])))
    accepted = trial['accepted'] and trial['analysis'].get('automated_quality_passed')
    checks = assess(meta, sample, features, trial['temperature'], seconds,
                    source=trial['source'], accepted=accepted)
    checks.update(input_sha256=hashes, archived_hashes_verified=saved is not None)
    return trial, sample, meta, raw, checks
