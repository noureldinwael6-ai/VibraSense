"""M8.3A. All lengths in mm, from equilibrium, positive down along the vessel axis."""
import math

AXIS = 'Equilibrium 0 mm · positive down · negative up'
VERSION = 'M8.3A'
INPUTS = ('sensor_mount', 'sensor_mm', 'sensor_height_mm', 'bottom_mm', 'sensor_z_mm',
          'magnet_offset_mm', 'magnet_axis', 'sensor_axis', 'angle')


def placement(data, rig, *, illustrative=False):
    """Derive sensor and motion limits. Defaults are for the illustrative simulator only."""
    def number(key, label, default, lo=0, hi=10000):
        raw = data.get(key, default if illustrative else None)
        try:
            n = float(raw)
        except (TypeError, ValueError):
            raise ValueError('Enter '+label+'.') from None
        if isinstance(raw, bool) or not math.isfinite(n) or not lo <= n <= hi:
            raise ValueError('Check '+label+'.')
        return n

    mount = data.get('sensor_mount', 'bottom')
    if mount not in ('bottom', 'side'):
        raise ValueError('Choose bottom or side mounting.')
    bottom = mount == 'bottom'
    axes = {k:data.get(k, 'up' if illustrative else None) for k in ('sensor_axis','magnet_axis')}
    if any(a not in ('up','down') for a in axes.values()):
        raise ValueError('Specify the magnet north pole and positive sensor Z directions.')
    angle = number('angle', 'sensor rotation in degrees', 0, -180, 180)
    offset = number('magnet_offset_mm', 'signed magnet centre offset', 0, -10000)
    radial = number('sensor_mm', 'radial offset', 0 if bottom else 45)
    thickness = number('bottom_mm', 'beaker bottom thickness', 3, .00001) if bottom else None
    height = number('sensor_height_mm', 'sensor depth below the outer base', 5) if bottom else None
    depth, fill = rig['immersion_mm'], rig['fill_mm']
    radius, magnet = rig['sphere_diameter_mm']/2, rig['wet_magnet_radius_mm']
    margin = 2*rig['length_u_mm']
    wall = rig['vessel_mm']/2
    if not bottom and radial <= wall + margin:
        raise ValueError('A side sensor must be outside the vessel radius with clearance.')
    # sensor_z_mm retains the M4 positive-up convention only at the legacy interface.
    sensor_y = fill-depth+thickness+height if bottom else -number(
        'sensor_z_mm', 'side sensor height above equilibrium', 4, -10000)
    axial = sensor_y - offset
    upper = min(rig['clearance_mm'], depth-radius, depth+offset-magnet) - margin
    lower = min(rig['clearance_mm'], fill-depth-radius, fill-depth-offset-magnet) - margin
    lateral = wall-max(radius, magnet, rig['rod_diameter_mm']/2)-margin
    if min(upper, lower, lateral) <= 0:
        raise ValueError('Check sphere, magnet, rod and vessel clearance including length uncertainty.')
    return dict(geometry_version=VERSION, coordinate=AXIS, sensor_mount=mount,
                sensor_mm=radial, sensor_z_mm=-sensor_y, sensor_height_mm=height, bottom_mm=thickness,
                magnet_offset_mm=offset, angle=angle, **axes, axial_mm=axial,
                equilibrium_distance_mm=math.hypot(radial, axial), radial_clearance_mm=lateral,
                up_limit_mm=upper, down_limit_mm=lower, available_mm=min(upper,lower))


def hand_clearance(c, shift):
    """Continuous axial excursion of the held assembly, before the free trajectory."""
    hold = c['positive_hold_mm']
    lo,hi = sorted((hold,hold+shift))
    margin = min(c['up_limit_mm']+lo,c['down_limit_mm']-hi,c['radial_clearance_mm'])
    if margin <= 0:
        raise ValueError('Hand movement reaches a travel limit. Reduce the signed peak or release stroke.')
    gap = max(0.,lo-c['axial_mm'],c['axial_mm']-hi)
    closest = math.hypot(c['sensor_mm'],gap)
    if closest <= c['magnet_radius_mm']:
        raise ValueError('Hand movement reaches the magnetic source envelope.')
    return dict(position_bounds_mm=[lo,hi],minimum_clearance_mm=margin,closest_mm=closest)


def lateral_clearance(c, dx, dy):
    """Bound the entire lateral line segment and signed stroke, independent of phase."""
    amplitude = math.hypot(dx, dy)
    margin = c['radial_clearance_mm'] - amplitude
    if margin <= 0:
        raise ValueError(f"Keep the combined lateral peak below {c['radial_clearance_mm']:g} mm for vessel clearance.")
    # Project the sensor's XY position (d,0) onto the segment from -peak to +peak.
    d = c['sensor_mm']
    ux,uy = (dx/amplitude,dy/amplitude) if amplitude else (0.,0.)
    along = min(amplitude, max(-amplitude, d*ux))
    axial = max(0., abs(c['axial_mm'])-c['stroke_mm'])
    nearest = math.hypot(d-along*ux, along*uy, axial)
    if nearest <= c['magnet_radius_mm']:
        raise ValueError('Lateral motion could reach the magnetic source envelope.')
    return dict(peak_mm=amplitude, vessel_margin_mm=margin, distance_lower_bound_mm=nearest)


def ruler_position(rig, z):
    if 'placement' not in rig:
        if not 0 <= z <= 300:
            raise ValueError('Legacy ruler positions must be within 0–300 mm.')
        return z
    p = rig['placement']
    if not -p['up_limit_mm'] < z < p['down_limit_mm']:
        raise ValueError('Signed ruler position exceeds the measured travel limits.')
    return z


def describe(p):
    if not p:
        return 'Legacy setup · placement and ruler origin unverified'
    base = (f"base {p['bottom_mm']:g} mm · sensor {p['sensor_height_mm']:g} mm below base"
            if p['sensor_mount']=='bottom' else f"sensor height above rest {p['sensor_z_mm']:g} mm")
    return (f"{p['sensor_mount'].capitalize()} mount · {p['coordinate']} · {base} · "
            f"magnet offset {p['magnet_offset_mm']:g} mm · "
            f"equilibrium distance {p['equilibrium_distance_mm']:.4g} mm · "
            f"radial offset {p['sensor_mm']:g} mm · magnet north {p['magnet_axis']} · "
            f"sensor +Z {p['sensor_axis']} · rotation {p['angle']:g}°")
