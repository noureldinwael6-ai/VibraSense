"""Read-only scientific tools. All displayed quantities originate in a resolved Studio result."""
import math
import re
import sqlite3

import numpy as np

from ..m2.processing import fit_baseline
from .retrieval import retrieve_reference
from .sources import check_setup

# Each entry pairs a plausible limitation with an operator action.
ISSUES = {
    'SETUP_CHANGED': ('The apparatus signature differs from the saved geometry.',
                      'Measure the current assembly and validate a separate setup before reusing references.'),
    'OVERFLOW_OR_CLIP': ('A saturated axis can flatten peaks and distort decay.',
                         'Check the sensor range and gap. Inspect raw XYZ before repeating with fresh holds.'),
    'FIELD_RANGE': ('Strong readings exceed the historical model envelope. Check sensor flags and linearity.',
                    'Check the sensor range and gap at both holds. Verify linearity with independent measurements.'),
    'DATA_GAPS': ('Missing or stale readings break the timing needed to follow the release.',
                  'Inspect sample freshness and communication, then repeat the capture.'),
    'INVALID_SEQUENCE_OR_TIME': ('Tick order or timing is inconsistent.',
                                 'Inspect the transfer and raw timestamps before repeating.'),
    'TIMESTAMP_GAP': ('A timing gap can hide a turning point.', 'Check the raw time axis and repeat the capture.'),
    'INCOMPLETE_OR_UNBOUND': ('The recording is incomplete or unbound.',
                              'Finish recovery or begin a new capture with fresh references.'),
    'UNFINISHED_RELAXATION': ('The signal was still settling. A slow nonoscillatory return is plausible.',
                              'Allow more settling time and record a longer tail before interpreting decay.'),
    'DRIFT_OR_OFFSET': ('The final window differs from equilibrium. Drift or incomplete settling is possible.',
                        'Check stationary drift, then record fresh equilibrium and a longer tail.'),
    'MISSING_ANCHORS': ('Rest and hold vectors are missing. The counts remain useful for inspecting faults.',
                        'Acquire both static references on the same setup before a fresh release.'),
    'INVALID_ANCHORS': ('The anchor span or field range failed the reference check.',
                        'Recheck sensor placement and repeat the rest and held readings.'),
    'MISSING_TEMPERATURE': ('Temperature is missing, so a property comparison lacks thermal context.',
                            'Record an independent temperature with the next condition.'),
    'MISSING_DENSITY': ('Density is missing. A viscosity conversion needs independent fluid properties.',
                        'Measure density and its uncertainty at the recorded temperature.'),
    'ARCHIVED_CLI_STROKE_UNIT_MISMATCH': ('The archived CLI mixed stroke units in synthetic case 11001. Its weak estimate conflicts with the campaign calculation.',
                                         'Use the SI-converted comparison and inspect the compatibility bands. Keep this case in the synthetic audit.'),
    'MODEL_DISAGREEMENT': ('The conditional candidates differ by more than a factor of two. Model assumptions matter.',
                           'Check stroke units, dry loss and geometry against independent standards before selecting a model.'),
    'BROAD_OR_BOUNDARY_SOLUTION': ('Compatible values are broad or reach the search boundary.',
                                   'Check an independent intermediate standard or compare a second verified stroke.'),
    'SOURCE_RESTRICTION': ('The source carries a restriction. Inspect its original review.',
                           'Review the saved disposition and repeat any rejected release with new references.'),
}


def fact(name, value, unit=''):
    if value is None or isinstance(value, float) and not math.isfinite(value):
        return None
    return dict(label=name, value=value, unit=unit)


def card(title, text, *facts):
    return dict(title=title, text=text, facts=[f for f in facts if f])


def intent(question):
    q = question.lower()
    if re.search('calibrat|next|standard|stroke|repeat|improve', q):
        return 'recommend_next_experiment'
    if re.search('reject|clip|fault|saturat|missing|error|drift|why|gap', q):
        return 'diagnose_measurement_errors'
    if re.search('uncertain|interval|precision|confidence|band|range', q):
        return 'calculate_uncertainty'
    if re.search('compare|model|estimator|conflict|disagree', q):
        return 'compare_estimators'
    if re.search('damp|decay|frequency|oscillat|energy', q):
        return 'estimate_damping'
    if re.search('viscos|centipoise|\\bcp\\b', q):
        return 'estimate_viscosity'
    if re.search('fit|regime|relax', q):
        return 'fit_physics_model'
    if re.search('paper|reference|report|citation|source', q):
        return 'retrieve_reference'
    return 'validate_sensor_data'


class Review:
    def __init__(self, kind, data, setup, question, refit=False):
        self.kind = kind
        self.data = data
        self.question = question
        self.setup = setup
        self.signal = data.get('processing', {})
        self.rows = data.get('rows', [])
        self.flags = list(data.get('reasons', []))
        self.refit = refit
        self.reference_error = False
        if kind == 'analysis':
            if data['density_kgm3'] is None:
                self.flags.append('MISSING_DENSITY')
            if data['temperature_C'] is None:
                self.flags.append('MISSING_TEMPERATURE')
            profile = data.get('supplied_profile') or {}
            if profile.get('setup_id', setup) != setup or any(
                    'Setup differs' in flag for row in self.rows for flag in row['flags']):
                self.flags.append('SETUP_CHANGED')
            self.gate = 'Physical viscosity withheld'
            self.origin = data['source'] + ' · ' + data['mode']
        elif kind == 'twin':
            self.gate = 'Simulation only'
            self.origin = data['config']['origin']
            if data['stats']['tail_fraction'] > .05:
                self.flags.append('UNFINISHED_RELAXATION')
        else:
            self.gate = data.get('status', 'Virtual stroke planning')
            self.origin = 'Calibration hub · saved decision at evaluation time'
        if not check_setup(setup):
            self.flags.append('SETUP_CHANGED')
        self.changed = 'SETUP_CHANGED' in self.flags
        if self.changed:
            self.gate = 'Withheld · configuration changed'
        self.issues = [k for k in ISSUES if k in self.flags]
        self.tools = {
            'validate_sensor_data': self.validate_sensor_data,
            'estimate_damping': self.estimate_damping,
            'fit_physics_model': self.fit_physics_model,
            'estimate_viscosity': self.estimate_viscosity,
            'calculate_uncertainty': self.calculate_uncertainty,
            'compare_estimators': self.compare_estimators,
            'retrieve_reference': self.references,
            'diagnose_measurement_errors': self.diagnose_measurement_errors,
            'recommend_next_experiment': self.recommend_next_experiment,
        }
        self.cache = {}

    def call(self, name):
        if name not in self.tools:
            raise ValueError('Unknown scientific tool.')
        if name not in self.cache:
            self.cache[name] = self.tools[name]()
        return self.cache[name]

    def validate_sensor_data(self):
        d = self.data
        if self.kind == 'twin':
            c = d['config']
            return card('Computed release', 'Sensor faults here are generated from the scenario seed.',
                        fact('Stroke', c['stroke_mm'], 'mm'), fact('Rate', c['fs'], 'Hz'),
                        fact('Seed', c['seed']), fact('Masked', sum(not r[17] for r in d['series']), 'ticks'))
        if self.kind == 'calibration':
            return card('Calibration record', d.get('reason', d.get('interpretation', 'Review the saved conditions.')),
                        fact('Releases', d.get('releases')), fact('Revision', d.get('revision')))
        valid = self.signal['valid']
        text = 'The original counts and validity mask are available in the raw plot.'
        if d['source'] == 'recorded export':
            text = 'The archived counts support fault review. Freshness is unknown.'
        elif d['source'] in ('demo', 'synthetic'):
            text = 'This simulated recording can test the analysis workflow only.'
        high = sum(max(map(abs, xyz)) >= 18000 for xyz in self.signal['xyz_counts'])
        return card('Capture quality', text, fact('Disposition', d.get('disposition')),
                    fact('Samples', len(valid), 'ticks'), fact('Masked by status', valid.count(False), 'ticks'),
                    fact('Axis magnitude ≥ 18,000 counts', high, 'ticks'),
                    fact('Fresh rate', self.signal['timing'].get('fresh_hz'), 'Hz'),
                    fact('Temperature', d.get('temperature_C'), '°C'), fact('Density', d.get('density_kgm3'), 'kg/m³'),
                    fact('Reference inputs', len(d['reference_hashes'])))

    def estimate_damping(self):
        if self.kind == 'twin':
            stats = self.data['stats']
            return card('Model dynamics', 'The low-Reynolds ratio describes the nominal linear limit.',
                        fact('Damping ratio', stats['zeta_low_Re']), fact('Frequency', stats['model_frequency_hz'], 'Hz'),
                        fact('Tail / stroke', stats['tail_fraction']))
        p = self.signal
        if 'FIELD_RANGE' in self.flags:
            return card('Damping withheld', 'Verify the sensor response over this field range first.')
        if not p or 'OVERFLOW_OR_CLIP' in self.flags:
            return card('Damping unavailable', 'Use a complete, unclipped recording to review the magnetic response.')
        legacy = p.get('final4') or {}
        return card('Magnetic decay', 'D describes field decay. E5 integrates squared normalized response. Both are magnetic proxies.',
                    fact('D', legacy.get('observed_decay_index_per_s'), 's⁻¹'),
                    fact('E5', p.get('e5_s'), 's'), fact('Same-phase frequency', p['features'].get('extrema_hz'), 'Hz'))

    def fit_physics_model(self):
        p = self.signal
        if not p.get('baseline') or self.changed:
            return card('Field fit unavailable', 'Use the analysis view with valid anchors and a usable release.')
        fit = p['baseline']['best']
        if self.refit:
            # Only the explicit operator control can request this fixed M2 diagnostic.
            if not 10 <= len(p['grid_s']) <= 3200 or len(p['filtered']) != len(p['grid_s']):
                raise ValueError('Unsupported fit length.')
            fit = fit_baseline(np.asarray(p['grid_s']), np.asarray(p['filtered']), p['features'].get('extrema_hz'))['best']
        if not fit['converged']:
            return card('Field fit unavailable', 'The robust fit did not converge.')
        return card('Refitted field response' if self.refit else 'Saved field fit',
                    'A fixed linear response fit characterizes the field waveform. Mechanical interpretation requires ruler evidence.',
                    fact('Regime', fit['regime']), fact('Field rate', fit['field_rate_per_s'], 's⁻¹'),
                    fact('Residual RMS', fit['rms'], 'normalized'))

    def estimate_viscosity(self):
        if self.changed:
            return card('Estimate withheld', ISSUES['SETUP_CHANGED'][0])
        if self.kind == 'twin':
            return card('Scenario input', 'Viscosity was an input to the forward solver.',
                        fact('Specified viscosity', self.data['config']['cp'], 'cP'))
        if self.kind == 'calibration':
            return card(self.gate, self.data.get('reason', 'Virtual information guides a future experiment.'),
                        fact('Hub candidate', self.data.get('candidate_cP'), 'cP'))
        return card(self.gate, 'Comparison candidates have zero physical decision weight. Use a reviewed revision and independent holdouts in Calibration hub.')

    def calculate_uncertainty(self):
        d = self.data
        if self.changed:
            return card('Uncertainty withheld', ISSUES['SETUP_CHANGED'][0])
        if self.kind == 'twin':
            return card('Numerical sensitivity', 'Step refinement measures numerical agreement. The plot also varies viscosity by ±10%.',
                        fact('Maximum step change', d['convergence']['max_dx_over_stroke']*100, '% of stroke'))
        if self.kind == 'calibration':
            return card('Conditional uncertainty', 'Check independent coverage and domain limits in the hub.',
                        fact('Hub interval', d.get('interval_cP'), 'cP'), fact('Compatible bands', d.get('bands_cP'), 'cP'),
                        fact('Relative uncertainty', d.get('relative_u')))
        bands = [fact(r['name'], r['bands_cP'] or r['range_cP'], 'cP') for r in self.rows
                 if r['candidate_cP'] and (r['bands_cP'] or r['range_cP'])]
        return card('Model ranges', 'Each range depends on the selected model. Disjoint bands remain separate. Bayesian weights are heuristic.'
                    if bands else 'A qualified interval is unavailable for this result.', *bands)

    def compare_estimators(self):
        if self.changed:
            return card('Comparison withheld', ISSUES['SETUP_CHANGED'][0])
        if self.kind == 'twin':
            second = self.data['compare_stats']
            if second:
                return card('Computed comparison', 'Compare the two curves on the same time axis.',
                            fact('Base peak Re', self.data['stats']['peak_Re']),
                            fact('Second peak Re', second['peak_Re']), fact('Second law', second['law']))
            return card('Single response', 'Select a second viscosity or drag law and run the scenario.')
        if not self.rows:
            return self.estimate_viscosity()
        facts = [fact(row['name'], row['candidate_cP'], 'cP') for row in self.rows if row['candidate_cP']]
        if not facts:
            return card('Method comparison', 'Review method prerequisites in the table. Select Full analysis explicitly for conditional estimates.',
                        *[fact(r['name'], r['status']) for r in self.rows[:4]])
        return card('Research candidates', 'Compare compatibility bands before interpreting differences. Synthetic priors have zero decision weight.', *facts)

    def diagnose_measurement_errors(self):
        reasons = [ISSUES[k][0] for k in self.issues]
        if self.kind == 'twin':
            reasons.extend(self.data['warnings'])
        if self.kind == 'calibration' and not self.changed and self.data.get('reason'):
            reasons.append(self.data['reason'])
        if not reasons:
            reasons.append('Review the original quality checks and disposition. A withheld physical estimate alone does not identify a rejected capture.')
        return card('What limits this result', ' '.join(reasons[:4]),
                    *[fact('Flag', k.replace('_', ' ').lower()) for k in self.flags[:10]])

    def recommend_next_experiment(self):
        if self.issues:
            return card('Next experiment', ISSUES[self.issues[0]][1])
        if self.kind == 'calibration':
            d = self.data
            if 'recommended' in d:
                return card('Virtual design', d['interpretation'], fact('Suggested stroke', d['recommended']['stroke_mm'], 'mm'),
                            fact('Intermediate reference', d.get('next_reference_cP'), 'cP'))
            if self.gate == 'WITHHOLD / RETEST':
                return card('Next check', d['reason'])
        if self.kind == 'twin':
            return card('Next experiment', 'Compare candidate strokes in the planner, then verify both holds against measured clearance.')
        return card('Next experiment', 'Record a dry baseline and independent low, intermediate and high reference fluids at measured temperature. Reserve separate fluids, batches and days for validation.')

    def references(self):
        query = self.question
        if self.issues:
            query += ' ' + self.issues[0].replace('_', ' ')
        try:
            refs = retrieve_reference(query)
        except (OSError, sqlite3.Error, ValueError):
            self.reference_error = True
            refs = []
        text = 'Local excerpts are source material only.' if refs else 'No matching local excerpt.'
        if self.reference_error:
            text = 'The packaged reference index is unavailable. Check its integrity.'
        return dict(card('Local references', text), sources=refs)

    def report(self):
        focus = 'fit_physics_model' if self.refit else intent(self.question)
        names = [focus, 'validate_sensor_data', 'diagnose_measurement_errors']
        if focus == 'compare_estimators' or 'viscosity' in focus or self.kind == 'calibration':
            names.append('calculate_uncertainty')
        elif focus == 'validate_sensor_data':
            names.append('estimate_damping' if self.kind != 'calibration' else 'estimate_viscosity')
        names.extend(['recommend_next_experiment', 'retrieve_reference'])
        return {name: self.call(name) for name in dict.fromkeys(names)}
