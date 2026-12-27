"""M8.3B point dipole. World +X points toward the radial offset, +Z is up."""
import math
from numbers import Real

import numpy as np
from numpy.polynomial import Polynomial

VERSION = 'M8.3B'
DRIFT_RATES = ('drift_normalized_per_s','drift_ut_per_s')
LATERAL_KEYS = ('lateral_x_mm','lateral_y_mm','lateral_hz')
ORIENTATION_KEYS = ('orientation_axis','orientation_peak_deg','orientation_hz')
HAND_KEYS = ('hand_peak_mm','hand_duration_s','hand_lead_s')
RELEASE_KEYS = ('release_early_ms','release_late_ms')
HOLD_SECONDS = 2
LATERAL_REASON = ('Lateral motion leaves the axial path. The one-dimensional field checks '
                  'and bank profiles apply only to the axial reference.')
# Input guards for simulation, not hardware characteristics.
OPTIONS = {
    'moment_am2': (None, 1e-12, 1e6), 'limit_ut': (None, 1e-9, 1e9),
    'magnet_tilt_deg': (0, 0, 180), 'magnet_azimuth_deg': (0, -180, 180),
    'sensor_roll_deg': (0, -180, 180), 'sensor_pitch_deg': (0, -180, 180),
    'orientation_error_deg': (0, 0, 180), 'field_error_ut': (0, 0, 1e9),
    'separation_mm': (1, .001, 90),
}


def motion_reason(p):
    """Fixed-path projections cannot certify a time-dependent pose."""
    if 'orientation_hz' in p:
        change = 'Magnet rotation and lateral motion are enabled.' if 'lateral_hz' in p else 'Magnet rotation is enabled.'
        return change+' Field checks and bank profiles assume a fixed pose on the axial path.'
    return LATERAL_REASON if 'lateral_hz' in p else None


def options(raw, stroke_mm):
    def number(name, v, low, high):
        if isinstance(v,bool) or not isinstance(v,Real) or not low <= v <= high:
            raise ValueError(f'Check {name} ({low:g} to {high:g}).')
        return float(v)

    extra = {'background_ut','bias_ut','clipping','jitter_us','conversion_hz','conversion_loss_pct',
             *DRIFT_RATES,*LATERAL_KEYS,*ORIENTATION_KEYS,*HAND_KEYS,*RELEASE_KEYS}
    if not isinstance(raw, dict) or raw.keys() - OPTIONS.keys() - extra:
        raise ValueError('Check magnetic scenario fields.')
    out = {}
    for key, (default, low, high) in OPTIONS.items():
        x = raw.get(key, default)
        out[key] = None if x is None and default is None else number(key, x, low, high)
    for key in ('background_ut','bias_ut',*DRIFT_RATES):
        vector = raw.get(key, [0,0,0])
        if not isinstance(vector, (list,tuple)) or len(vector)!=3:
            raise ValueError('Supply three components for '+key)
        values = [number(key, v, -1e9, 1e9) for v in vector]
        if key in DRIFT_RATES:
            if not any(values):
                continue  # Keep disabled scenarios identical to earlier exports.
            expected = DRIFT_RATES[0] if out['moment_am2'] is None else DRIFT_RATES[1]
            if key!=expected:
                raise ValueError('Use normalized drift without a moment and µT/s with a moment.')
        out[key] = values
    if out['moment_am2'] is None and any([out['limit_ut'],out['field_error_ut'],
                                         *out['background_ut'],*out['bias_ut']]):
        raise ValueError('Enter a magnetic moment to use field inputs in µT.')
    if out['separation_mm'] > 2*stroke_mm:
        raise ValueError('Test separation exceeds the full signed stroke.')
    clipping = raw.get('clipping',False)
    if type(clipping) is not bool:
        raise ValueError('Clipping must be enabled or disabled.')
    if clipping:
        if out['moment_am2'] is None or out['limit_ut'] is None:
            raise ValueError('Enter a magnetic moment and axis limit in µT to simulate clipping.')
        out['clipping'] = True
    dx,dy = (number(k,raw.get(k,0),-300,300) for k in LATERAL_KEYS[:2])
    hz = number('lateral_hz',raw.get('lateral_hz',1),0,100)
    if dx or dy:
        out.update(lateral_x_mm=dx,lateral_y_mm=dy,lateral_hz=hz)
    axis = raw.get('orientation_axis','Y')
    if axis not in ('X','Y','Z'):
        raise ValueError('Choose world X, Y or Z for the orientation axis.')
    peak = number('orientation_peak_deg',raw.get('orientation_peak_deg',0),-180,180)
    frequency = number('orientation_hz',raw.get('orientation_hz',1),0,100)
    if peak:
        out.update(orientation_axis=axis,orientation_peak_deg=peak,orientation_hz=frequency)
    shift = number('hand_peak_mm',raw.get('hand_peak_mm',0),-45,45)
    duration = number('hand_duration_s',raw.get('hand_duration_s',.4),0,HOLD_SECONDS)
    lead = number('hand_lead_s',raw.get('hand_lead_s',.5),0,HOLD_SECONDS)
    if shift:
        if duration+lead>HOLD_SECONDS:
            raise ValueError('Hand movement and the final hold must fit in the two seconds before release.')
        out.update(hand_peak_mm=shift,hand_duration_s=duration,hand_lead_s=lead)
    jitter = number('jitter_us',raw.get('jitter_us',0),0,20000)
    if not jitter.is_integer():
        raise ValueError('Use whole microseconds for timing jitter.')
    if jitter:
        out['jitter_us'] = int(jitter)
    rate = number('conversion_hz',raw.get('conversion_hz',0),0,200)
    loss = number('conversion_loss_pct',raw.get('conversion_loss_pct',0),0,100)
    if not rate.is_integer() or (loss and not rate):
        raise ValueError('Use a whole conversion rate from 1 to 200 Hz, or zero with no conversion loss.')
    if rate:
        out.update(conversion_hz=int(rate),conversion_loss_pct=loss)
    early,late = (number(k,raw.get(k,0),0,HOLD_SECONDS*1000) for k in RELEASE_KEYS)
    if any(round(ms,3)!=ms for ms in (early,late)):
        raise ValueError('Use at most three decimal places for release bounds in milliseconds.')
    if early or late:
        out.update(release_early_ms=early,release_late_ms=late)
    return out


def dipole_ut(r_m, moment_am2):
    """Field at the sensor. r points from magnet to sensor. SI factor 1e-7 times 1e6 µT/T."""
    r = np.asarray(r_m, dtype=float)
    m = np.asarray(moment_am2, dtype=float)
    if r.shape[-1:]!=(3,) or m.shape not in ((3,),r.shape) or not np.isfinite(r).all() or not np.isfinite(m).all():
        raise ValueError('Expected finite XYZ position and moment vectors.')
    distance = np.linalg.norm(r, axis=-1, keepdims=True)
    if np.any(distance <= 0):
        raise ValueError('Sensor coincides with the dipole.')
    direction = r/distance
    return .1*(3*direction*np.sum(direction*m,axis=-1,keepdims=True)-m)/distance**3


def rotation(axis, degrees):
    """Right-handed rotation about coordinate axis 0, 1 or 2, scalar or per sample."""
    a, b = (axis+1)%3, (axis+2)%3
    if np.ndim(degrees)==0:
        v = math.radians(degrees)
        cosine,sine = math.cos(v),math.sin(v)
        matrix = np.eye(3)
    else:
        v = np.radians(degrees)
        cosine,sine = np.cos(v),np.sin(v)
        matrix = np.broadcast_to(np.eye(3),v.shape+(3,3)).copy()
    matrix[...,a,a] = matrix[...,b,b] = cosine
    matrix[...,b,a], matrix[...,a,b] = sine, -sine
    return matrix


class Dipole:
    """Simulation parameters never change the measured setup or the serial data."""

    def __init__(self, c):
        p = self.p = c['magnetic']
        self.stroke = c['stroke_mm']
        self.d, self.h = c['sensor_mm'], c['axial_mm']
        self.nearest = math.hypot(self.d, max(0.,abs(self.h)-self.stroke))
        if self.nearest <= c['magnet_radius_mm']:
            raise ValueError('The stroke reaches the source envelope. Check geometry.')
        self.absolute = p['moment_am2'] is not None
        # The unit factor cancels in relative mode. Never publish it as an absolute scale.
        self.moment = p['moment_am2'] if self.absolute else 1.
        tilt, azimuth = np.radians([p['magnet_tilt_deg'],p['magnet_azimuth_deg']])
        pole = 1 if c['magnet_axis']=='up' else -1
        self.axis = np.array([np.sin(tilt)*np.cos(azimuth), np.sin(tilt)*np.sin(azimuth),
                              pole*np.cos(tilt)])
        z = 1 if c['sensor_axis']=='up' else -1
        # Passive rotation from world coordinates to sensor coordinates.
        self.transform = (rotation(0,-p['sensor_roll_deg']) @ rotation(1,-p['sensor_pitch_deg'])
                          @ rotation(2,c['angle']) @ np.diag([1,z,z]))
        self.constant = self.transform @ p['background_ut'] + p['bias_ut']
        self.rest, start = self.signal([0,self.stroke])
        delta = start-self.rest
        self.contrast = float(np.linalg.norm(delta))
        self.has_reference = self.contrast > 1e-12*max(np.linalg.norm(self.rest),np.linalg.norm(start))
        self.chord = delta/self.contrast if self.has_reference else None

    def signal(self, x_mm, lateral_xy_mm=None, orientation_deg=None):
        x = np.atleast_1d(np.asarray(x_mm,dtype=float))
        r = np.column_stack((np.full_like(x,self.d), np.zeros_like(x), x-self.h))
        if lateral_xy_mm is not None:
            # Magnet motion is in world coordinates. r points from magnet to sensor.
            if np.shape(lateral_xy_mm)!=(len(x),2):
                raise ValueError('Supply one world XY displacement pair per axial position.')
            r[:,:2] -= lateral_xy_mm
        direction = self.axis
        if orientation_deg is not None:
            if np.shape(orientation_deg)!=(len(x),):
                raise ValueError('Supply one orientation angle per axial position.')
            # Active rotation of the configured magnet in the world frame. The sensor stays fixed.
            axis = 'XYZ'.index(self.p['orientation_axis'])
            direction = rotation(axis,orientation_deg) @ self.axis
        return dipole_ut(r/1000,direction*self.moment) @ self.transform.T

    def observe(self, x_mm, lateral_xy_mm=None, orientation_deg=None):
        field = self.signal(x_mm,lateral_xy_mm,orientation_deg)
        nominal = field+self.constant
        valid = np.ones(len(field),dtype=bool)
        if self.p['limit_ut'] is not None:
            valid = np.all(np.abs(nominal)<self.p['limit_ut'],axis=1)
        # Subtract the fixed background analytically to avoid cancellation at weak contrast.
        normalized = (field-self.rest)/self.contrast if self.has_reference else np.zeros_like(field)
        return normalized, valid, nominal

    def _projection(self, direction):
        """Find extrema of the projection and its slope over the full continuous stroke."""
        length = max(self.d, abs(self.h), self.stroke)
        d = self.d/length
        lo, hi = (-self.stroke-self.h)/length, (self.stroke-self.h)/length
        u = Polynomial([0.,1.])
        radius2 = d*d+u*u
        m, v = self.axis, direction @ self.transform
        numerator = 3*(d*m[0]+u*m[2])*(d*v[0]+u*v[2]) - radius2*(v @ m)
        # B = k N/R^(5/2), R = d²+u². Denominators are positive on the allowed stroke.
        first = numerator.deriv()*radius2 - 5*u*numerator
        second = first.deriv()*radius2 - 7*u*first
        k = .1*self.moment/(length/1000)**3

        def roots(poly):
            return [float(r.real) for r in poly.roots() if abs(r.imag)<1e-8 and lo<r.real<hi]

        turning = roots(first)
        points = np.array([lo,hi,*turning])
        values = k*numerator(points)/radius2(points)**2.5 + direction @ self.constant
        critical = np.array([lo,hi,*roots(second)])
        slope = k/length*first(critical)/radius2(critical)**3.5
        low, high = float(min(slope)),float(max(slope))
        tol = 1e-12*k/length
        trend = ('increasing' if low>tol else 'decreasing' if high < -tol else
                 'flat' if max(abs(low),abs(high))<=tol else 'turning or stationary')
        minimum = max(0.,low,-high) if trend in ('increasing','decreasing') else 0.
        return dict(trend=trend, stationary_mm=[t*length+self.h for t in turning],
                    minimum_slope=minimum, maximum_slope=max(abs(low),abs(high)),
                    bounds=[float(min(values)),float(max(values))])

    def screen(self):
        """Conservative separation test on the known 1-D path, never a 3-D inverse."""
        projections = {label:self._projection(v) for label,v in zip('XYZ',np.eye(3))}
        peak = max(abs(b) for item in projections.values() for b in item['bounds'])
        if self.has_reference:
            projections['release'] = self._projection(self.chord)
        # For either rotation, ||delta v|| <= 2 sin(error/2) ||v||. The dipole
        # tensor has spectral norm 2. Bound both motions independently, including
        # the rotation of the background but excluding the sensor-fixed bias.
        max_field = .2*self.moment/(self.nearest/1000)**3
        factor = 2*math.sin(math.radians(self.p['orientation_error_deg'])/2)
        error = float(factor*(2*max_field+np.linalg.norm(self.p['background_ut']))+self.p['field_error_ut'])
        limit = self.p['limit_ut']
        range_state = ('unchecked' if limit is None else 'exceeded' if peak>=limit else
                       'uncertain' if peak+error>=limit else 'within')
        separation = self.p['separation_mm']
        for item in projections.values():
            item['separated'] = item['minimum_slope']*separation > 2*error
        best = max(projections,key=lambda name:projections[name]['minimum_slope'])
        reason = None
        if range_state in ('exceeded','uncertain'):
            reason = 'The signed stroke reaches or may reach the selected sensor limit.'
        elif not self.has_reference:
            reason = 'Rest and positive release have indistinguishable field vectors.'
        elif projections[best]['minimum_slope']==0:
            reason = 'No tested projection separates the whole stroke. Multiple positions may fit.'
        elif not projections[best]['separated']:
            reason = 'The error envelopes cannot establish separation at the requested spacing.'
        moving = motion_reason(self.p)
        if moving:
            reason = moving
            for item in projections.values():
                item['separated'] = False
        # No absolute field or sensitivity is reported for the unit-moment calculation.
        scale = 1. if self.absolute else self.contrast if self.has_reference else None
        for item in projections.values():
            for name in ('minimum_slope','maximum_slope'):
                item[name] = item[name]/scale if scale else None
            if not self.absolute:
                del item['bounds']
        return dict(units='µT' if self.absolute else 'normalized', range_state=range_state,
                    moment_direction_world=self.axis.tolist(), world_to_sensor=self.transform.tolist(),
                    closest_mm=self.nearest, separation_mm=separation, error_bound=error/scale if scale else None,
                    release_contrast_ut=self.contrast if self.absolute else None,
                    reference_available=bool(self.has_reference), projections=projections,
                    best_projection=best if not reason else None, inverse_status='unsupported' if reason else 'conditional',
                    reason=reason, chord_supported=bool(not reason and projections['release']['separated']))
