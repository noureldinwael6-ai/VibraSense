"""Read-only MathLab kNN input comparison. RAW1 cannot support the fluid estimate."""
from hashlib import sha256
from io import BytesIO

import numpy as np


MODEL_SHA256 = '062bbe5723686a5b0eac642ba2d3c7ba0ab1164e0833252becfd21ab57327d11'


def neighbours(y, density, stroke_mm):
    """Mirror the distance calculation in surrogate.predict without loading any targets."""
    from engines.mathlab import banks, surrogate

    try:
        data = (banks.ROOT/'synthetic_priors.npz').read_bytes()
    except OSError as exc:
        raise ValueError('The M2 synthetic model is missing or unreadable.') from exc
    if sha256(data).hexdigest() != MODEL_SHA256:
        raise ValueError('The synthetic model differs from the verified M2 archive.')
    with np.load(BytesIO(data), allow_pickle=False) as weights:
        mean, scale, train = (weights[key] for key in ('mean','scale','train'))
    # The original prior uses the uncorrected magnetic grid even with a third anchor.
    x = surrogate.design(y[None], np.array([density]), np.array([stroke_mm]))[0]
    z = (x-mean)/scale
    if not np.isfinite(z).all():
        raise ValueError('Nonfinite MathLab descriptors.')
    q = np.clip(z, -8, 8)
    squared = np.sum((q-train)**2, axis=1)
    idx = np.argsort(squared)[:24]
    return dict(model_sha256=MODEL_SHA256, training_rows=len(train), feature_count=len(q),
                clipped_count=int(np.count_nonzero(q != z)),
                outside_count=int(np.count_nonzero((z < train.min(0)) | (z > train.max(0)))),
                training_indices=idx.tolist(), distances=np.sqrt(squared[idx]).tolist())


def raw_comparison(source, prepared):
    """Use the original M2 liquid, density and stroke limits for a distance check only."""
    info, wave = prepared
    result = dict(info, method='MathLab kNN prior', training='synthetic', qualified=False,
                  weight=0, withhold=True, candidate_cP=None,
                  withhold_reason='RAW1 lacks the paired probe temperatures required for fluid inference.')
    if wave is None:
        return result
    sample = source.get('sample_input') or {}
    if sample.get('kind') == 'air':
        return dict(result, unavailable='Dry controls cannot supply a liquid comparison.')
    if sample.get('kind') not in ('known','blind','unknown'):
        return dict(result, unavailable='Choose a liquid sample before recording.')
    rho = sample.get('density')
    if (sample.get('density_source') != 'independent entry' or sample.get('density_unit') != 'kg/m³'
            or type(rho) not in (int, float) or not 700 <= rho <= 1600):
        return dict(result, unavailable='An independent sample density from 700 to 1,600 kg/m³ is required.')
    hold = next(r for r in source['reference_history'] if r['id'] == info['hold_id'])
    mm = hold.get('distance_mm')
    if type(mm) not in (int, float) or not 3 <= mm <= 45:
        return dict(result, unavailable='Measure the selected hold distance from 3 to 45 mm.')
    try:
        details = neighbours(wave[0], rho, mm)
    except (ArithmeticError, ImportError, OSError, RuntimeError, ValueError, np.linalg.LinAlgError) as exc:
        return dict(result, unavailable='Synthetic neighbour comparison unavailable. '+str(exc))
    return dict(result, density_kg_m3=rho, stroke_mm=mm, **details)
