"""CPU digital twin using the production MathLab forward kernel."""
from functools import lru_cache

import numpy as np
from engines.mathlab import forward
from . import geometry, storage, twin_bank, twin_conversions, twin_release, twin_timing, twin_waveform, vector_field
from .m3 import repository, virtual
from .m2.capture import ARCHIVE_SHA256, load, load_trial
from .m2.inverse import profile_loss

VERSION=vector_field.VERSION  # Scenario file schema, also read by the M8.3B importer.
OBSERVATION_VERSION='M8.6B-XYZ-1'
DRIFT_VERSION='M8.6B-drift-1'
CLIP_VERSION='M8.6B-clipping-1'
LATERAL_VERSION='M8.6B-lateral-1'
ORIENTATION_VERSION='M8.6B-orientation-1'
HAND_VERSION='M8.6B-hand-1'
LIMITS={
 'mass_g':(51.5,2,800),'radius_mm':(9,2,50),'k':(13,.5,100),'vessel_mm':(80,15,600),
 'fill_mm':(110,10,600),'depth_mm':(50,1,599),'clearance_mm':(35,1,150),
 'rod_mm':(35,0,300),'rod_radius_mm':(.35,.1,8),'magnet_radius_mm':(2,0,20),
 'rho':(998,400,2000),'cp':(10,.1,30000),'other_cp':(120,.1,30000),'temperature':(25,10,40),
 'stroke_mm':(12,1,45),'seconds':(12,2,60),'fs':(100,25,200),'dry':(.012,0,.8),
 'friction':(0,0,.05),'cubic':(0,-500,1000),'history':(1,0,2),'added':(1,0,2),
 'wall':(1,0,2),'noise':(0,0,.15),'offset':(0,-1,1),'spikes':(0,0,.05),
 'gaps':(0,0,.15),'seed':(2718,0,2**32-1)}

COLUMNS=['time_s','x_mm','velocity_m_s','acceleration_m_s2','mechanical_energy_J','spring_N',
         'steady_drag_N','dry_loss_N','history_force_N','gravity_N','buoyancy_N','Re','KC','Womersley',
         'Bx_normalized','By_normalized','Bz_normalized','sensor_valid']

def setup_fields(g):
    return dict(mass_g=g['mass_g'],radius_mm=g['sphere_diameter_mm']/2,k=g['k_Nm'],vessel_mm=g['vessel_mm'],
                fill_mm=g['fill_mm'],depth_mm=g['immersion_mm'],clearance_mm=g['clearance_mm'],rod_mm=g['rod_length_mm'],
                rod_radius_mm=g['rod_diameter_mm']/2,magnet_radius_mm=g['wet_magnet_radius_mm'],
                **g.get('placement',{}))


def config(data):
    c={key:repository.value(data.get(key,default),lo,hi,key) for key,(default,lo,hi) in LIMITS.items()}
    for key in ('seed','fs'):
        if not c[key].is_integer():raise ValueError(key+' must be a whole number.')
        c[key]=int(c[key])
    c['seconds']=round(c['seconds']*c['fs'])/c['fs']
    if c['fs']*c['seconds']>6000:raise ValueError('Use at most 6,000 output intervals. Reduce duration or sample rate.')
    c['setup']=str(data.get('setup',''))
    c['law']=data.get('law','finite')
    c['compare']=data.get('compare','fluid')
    c['recording']=str(data.get('recording',''))
    c['water']=data.get('water') is True
    c['memory_limited']=data.get('memory_limited') is True
    if c['law'] not in ('finite','stokes') or c['compare'] not in ('none','fluid','law'):
        raise ValueError('Choose a supported drag law and comparison.')
    c['origin']='Illustrative geometry'
    c['geometry_uncertainty_mm']=0.
    c['measured_gap_mm']=None
    g=None
    if c['setup']:
        g=repository.setup(c['setup'])
        for key,number in setup_fields(g).items():
            if key not in LIMITS:continue
            _,lo,hi=LIMITS[key]
            c[key]=repository.value(number,lo,hi,key)
        c.update(measured_gap_mm=g.get('gap_mm'),geometry_uncertainty_mm=g['length_u_mm'],
                 origin='Measured setup geometry' if 'placement' in g else 'Legacy setup · illustrative side sensor')
    if g and 'placement' in g:
        c.update(g['placement'])
    else:
        # Old setups have no sensor pose. Keep their historical side simulation separate.
        pose=dict(data)
        if g or ('sensor_z_mm' in data and 'sensor_mount' not in data):
            pose['sensor_mount']='side'
        rig=dict(immersion_mm=c['depth_mm'],sphere_diameter_mm=2*c['radius_mm'],
                 wet_magnet_radius_mm=c['magnet_radius_mm'],rod_diameter_mm=2*c['rod_radius_mm'],
                 length_u_mm=c['geometry_uncertainty_mm'],vessel_mm=c['vessel_mm'],fill_mm=c['fill_mm'],
                 clearance_mm=min(c['clearance_mm'],c['measured_gap_mm'] or c['clearance_mm']))
        c.update(geometry.placement(pose,rig,illustrative=True))
    if c['water']:
        from engines.v6.analysis_v5 import water_props
        c['cp'],c['rho']=water_props(c['temperature'])
    radius=max(c['radius_mm'],c['magnet_radius_mm'])
    available=c['available_mm']
    if (c['radius_mm']/(c['vessel_mm']/2)>.48 or c['stroke_mm']>=available or
            radius>=c['vessel_mm']/2 or c['rod_mm']>c['fill_mm'] or
            c['rod_radius_mm']>=c['vessel_mm']/2):
        raise ValueError(f'Check sphere confinement and rod length. Both holds need travel below {available:.4g} mm.')
    if c['k']+3*c['cubic']*(available/1000)**2<=0:raise ValueError('Spring loses restoring stiffness within the available travel.')
    displaced_g=1000*c['rho']*4*np.pi*(c['radius_mm']/1000)**3/3
    if displaced_g>=c['mass_g']:
        raise ValueError('Positive spring tension requires assembly weight greater than sphere buoyancy.')
    frequency=np.sqrt(c['k']*1000/(c['mass_g']+.5*c['added']*displaced_g))/(2*np.pi)
    if c['fs']<8*frequency:
        raise ValueError('Increase the sample rate to at least eight samples per nominal period.')
    c.update(negative_hold_mm=-c['stroke_mm'],positive_hold_mm=c['stroke_mm'],
             minimum_clearance_mm=min(c['radial_clearance_mm'],available-c['stroke_mm']))
    c['magnetic']=vector_field.options(data.get('magnetic',{}),c['stroke_mm'])
    p=c['magnetic']
    if p.get('jitter_us',0)*2*c['fs']>=1_000_000:
        raise ValueError('Timing jitter must be below half the sample interval.')
    if 'hand_peak_mm' in p:
        if p['hand_duration_s']<4/c['fs']:
            raise ValueError('Hand movement needs at least four sample intervals. Increase duration or sample rate.')
        c['hand_clearance']=geometry.hand_clearance(c,p['hand_peak_mm'])
        c['minimum_clearance_mm']=min(c['minimum_clearance_mm'],c['hand_clearance']['minimum_clearance_mm'])
    if 'orientation_hz' in p and not 0<p['orientation_hz']<c['fs']/2:
        raise ValueError('Use a positive orientation frequency below half the sample rate.')
    if 'lateral_hz' in p:
        if not 0<p['lateral_hz']<c['fs']/2:
            raise ValueError('Use a positive lateral frequency below half the sample rate.')
        c['lateral_clearance']=geometry.lateral_clearance(c,p['lateral_x_mm'],p['lateral_y_mm'])
        c['minimum_clearance_mm']=min(c['minimum_clearance_mm'],c['lateral_clearance']['vessel_margin_mm'])
    return c

def params(c,cp,law):
    r=c['radius_mm']/1000
    wall_ratio=2*c['radius_mm']/c['vessel_mm']
    # A wall slider interpolates from unconfined to the kernel correction, with room for sensitivity.
    uncorrected=1-2.1044*wall_ratio+2.0888*wall_ratio**3-.948*wall_ratio**5
    p=forward.params(cp/1000,c['rho'],mass_kg=c['mass_g']/1000,k_Nm=c['k'],radius_m=r,
       vessel_radius_m=c['vessel_mm']/2000,rod_length_m=c['rod_mm']/1000,rod_radius_m=c['rod_radius_mm']/1000,
       c0_Nsm=c['dry'],amplitude_m=c['stroke_mm']/1000,history_scale=c['history'],
       added_scale=c['added'],coulomb_N=c['friction'],cubic_Nm3=c['cubic'],
       end_wall_factor=uncorrected**(1-c['wall']))
    return p,law=='stokes'

def sensor(x,c,faults=True):
    """Uniform samples at c['fs']. Use observe_trajectory for an explicit time grid."""
    return _observation_mm(1000*np.asarray(x),c,vector_field.Dipole(c),faults)[:2]


def _drift_rate(model):
    key=vector_field.DRIFT_RATES[1 if model.absolute else 0]
    return model.p.get(key)


def _sensor_drift(t,model,rate,nominal,b,good,*,origin):
    """Apply a linear bias in the sensor frame, anchored to the release epoch."""
    with np.errstate(over='raise',invalid='raise'):
        try:
            delta=(t-origin)[:,None]*np.asarray(rate)
            in_range=None
            if model.absolute and model.p['limit_ut'] is not None:
                in_range=np.all(np.abs(nominal+delta)<model.p['limit_ut'],axis=1)
                good &= in_range  # Never restore an already invalid sample.
            if model.has_reference:
                b+=delta/model.contrast if model.absolute else delta
        except FloatingPointError as exc:
            raise ValueError('Drift exceeds the numerical range for this time grid.') from exc
    return dict(drift_xyz=delta,drift_units='µT' if model.absolute else 'normalized',
                drift_in_range=in_range)


def _gap_slice(n,fraction):
    return slice(n//3,n//3+round(fraction*n))


def _clipped_sensor(nominal,drift,limit,gaps,fresh=None):
    """Separate µT output. Normalized faults have no assumed sensor transfer scale."""
    field=nominal+drift['drift_xyz'] if drift else nominal
    missing=np.zeros(field.shape,dtype=bool)
    missing[_gap_slice(len(field),gaps)]=True
    if fresh is not None:
        missing[~fresh]=True
    state=(field>=limit).astype(np.int8)-(field<=-limit).astype(np.int8)
    state[missing]=0
    summary=dict(missing=int(missing[:,0].sum()),at_limit=int(np.any(state,axis=1).sum()),
                 beyond_limit=int(np.any((np.abs(field)>limit)&~missing,axis=1).sum()),
                 positive_xyz=(state>0).sum(axis=0).tolist(),negative_xyz=(state<0).sum(axis=0).tolist())
    return dict(clipped_xyz_ut=np.ma.array(np.clip(field,-limit,limit),mask=missing),
                clip_state_xyz=np.ma.array(state,mask=missing),clip_summary=summary)


def _observation_mm(x,c,model,faults,t=None,*,pre_release=False,**pose):
    b,good,nominal=model.observe(x,**pose)
    if not model.has_reference:
        good[:]=False
    elif faults:
        # Independent lead-in stream. Adding a hold must never shift post-release noise.
        rng=np.random.default_rng([c['seed'],1] if pre_release else c['seed'])
        b+=c['offset']+rng.normal(0,c['noise'],b.shape)
        spikes=rng.choice(len(x),round(c['spikes']*len(x)),replace=False)
        b[spikes,0]+=rng.choice([-1.,1.],len(spikes))*.65
        if c['gaps']:
            # Preserve time and validity of the deliberately missing interval.
            good[_gap_slice(len(x),c['gaps'])]=False
    drift={}
    rate=_drift_rate(model)
    if faults and rate is not None:
        if t is None:
            t=np.arange(len(b))/c['fs']
        drift=_sensor_drift(t,model,rate,nominal,b,good,origin=0. if pre_release else t[0])
    return b,good,nominal if model.absolute else None,drift


def observe_trajectory(time_s,x_mm,data,*,faults=True):
    """Keep the supplied path intact. Optional jitter adds a separately sampled observation."""
    c=config(data)  # Re-derive geometry, including any locked measured placement.
    t,x=np.asarray(time_s),np.asarray(x_mm)
    if (t.ndim!=1 or t.shape!=x.shape or len(t)<2 or
            t.dtype.kind not in 'iuf' or x.dtype.kind not in 'iuf'):
        raise ValueError('Supply matching time (s) and signed displacement (mm) vectors.')
    t,x=t.astype(float),x.astype(float)
    if not np.isfinite(t).all() or np.any(t[1:]<=t[:-1]) or not np.isfinite(x).all():
        raise ValueError('Use increasing finite times and finite displacements.')
    return _project(t,x,c,vector_field.Dipole(c),faults)


def _path_observation(t,x,c,model,faults,*,fresh=None,**pose):
    # All paths use the same seeded perturbations, but their range masks are independent.
    b,valid,nominal,drift=_observation_mm(x,c,model,faults,t,**pose)
    clip={}
    if faults and model.p.get('clipping'):
        clip=_clipped_sensor(nominal,drift,model.p['limit_ut'],c['gaps'],fresh)
    return dict(normalized_xyz=b,sensor_valid=valid,nominal_xyz_ut=nominal,**drift,**clip)


def _motion_sine(t,rate,kind):
    with np.errstate(over='raise',invalid='raise'):
        try:
            if np.max(np.diff(t))*2*rate>=1:
                raise ValueError(f'Use more than two samples per {kind} cycle across every time interval.')
            phase=2*np.pi*rate*(t-t[0])
        except FloatingPointError as exc:
            raise ValueError(f'{kind.capitalize()} motion exceeds the numerical range for this time grid.') from exc
    return np.sin(phase)


def _active_path(obs):
    """The most complete motion, before any acquisition-time perturbation."""
    return obs.get('orientation',obs.get('lateral',obs))


def _conversion_path(t,x,c,model,obs,*,hold=False):
    """Evaluate the sensor at conversion completion, keeping one row per read attempt."""
    p=model.p
    attempts=obs['jitter']['time_s'] if 'jitter' in obs else t
    path=twin_conversions.schedule(attempts,p['conversion_hz'],p['conversion_loss_pct'],
                                   c['seed'],_gap_slice(len(t),c['gaps']),hold=hold)
    sample=path['time_s'].data
    pose={}
    if hold:
        position=c['positive_hold_mm']+_hand_shift(sample,p)
    else:
        position=np.interp(sample,t,x)
        elapsed=sample-t[0]
        if 'lateral_hz' in p:
            phase=2*np.pi*p['lateral_hz']*elapsed
            pose['lateral_xy_mm']=np.sin(phase)[:,None]*[p['lateral_x_mm'],p['lateral_y_mm']]
        if 'orientation_hz' in p:
            pose['orientation_deg']=p['orientation_peak_deg']*np.sin(2*np.pi*p['orientation_hz']*elapsed)
    readings=_path_observation(sample,position,c,model,True,pre_release=hold,fresh=path['fresh_xyz'],**pose)
    path.update(readings,x_mm=position)
    twin_conversions.mask_readings(path)
    return path


def _conversion_summary(obs):
    reference=obs['jitter'] if 'jitter' in obs else _active_path(obs)
    return twin_conversions.summary(obs['conversion'],reference)


def _project(t,x,c,model,faults):
    obs=_project_at_times(t,x,c,model,faults)
    if faults and 'jitter_us' in model.p:
        clock=twin_timing.acquisition_clock(t,c['seed'],model.p['jitter_us'])
        # Interpolate the signed position, never the sensor response or its validity mask.
        sampled=clock['time_s']
        position=np.interp(sampled,t,x)
        shifted=_project_at_times(sampled,position,c,model,faults)
        path=dict(_active_path(shifted))
        path.update(clock,x_mm=position)
        if 'lateral' in shifted:
            path['xy_mm']=shifted['lateral']['xy_mm']
        obs.update(version=twin_timing.VERSION,jitter=path)
    if faults and 'conversion_hz' in model.p:
        obs.update(version=twin_conversions.VERSION,conversion=_conversion_path(t,x,c,model,obs))
    if 'release_early_ms' in model.p:
        obs['release']=twin_release.assess(t,t[0],model.p,obs,_active_path(obs))
        obs['version']=twin_release.VERSION
    return obs


def _project_at_times(t,x,c,model,faults):
    # MathLab stores positions as float32 metres. Allow one last-place step
    # at the release, but never round away the physical clearance limits.
    tolerance=1000*float(np.spacing(np.float32(c['stroke_mm']/1000)))
    if (x.min()<=-c['up_limit_mm'] or x.max()>=c['down_limit_mm'] or
            np.max(abs(x))>c['stroke_mm']+tolerance):
        raise ValueError('Trajectory exceeds the signed travel or screened release stroke.')
    # x increases downward. World +Z is up, so r_z from magnet to sensor is -gap.
    gap=model.h-x
    distance=np.hypot(model.d,gap)
    if np.any(distance<=c['magnet_radius_mm']):
        raise ValueError('Trajectory reaches the magnetic source envelope.')
    obs=_path_observation(t,x,c,model,faults)
    version=CLIP_VERSION if 'clip_summary' in obs else DRIFT_VERSION if 'drift_xyz' in obs else OBSERVATION_VERSION
    p=model.p
    xy=None
    actual=distance
    if 'lateral_hz' in p:
        xy=_motion_sine(t,p['lateral_hz'],'lateral')[:,None]*[p['lateral_x_mm'],p['lateral_y_mm']]
        distance_xy=np.hypot(model.d-xy[:,0],xy[:,1])
        actual=np.hypot(distance_xy,gap)
        if np.any(actual<=c['magnet_radius_mm']):
            raise ValueError('Lateral trajectory reaches the magnetic source envelope.')
        obs['lateral']=dict(xy_mm=xy,distance_mm=actual,**_path_observation(t,x,c,model,faults,lateral_xy_mm=xy))
        version=LATERAL_VERSION
    if 'orientation_hz' in p:
        angle=p['orientation_peak_deg']*_motion_sine(t,p['orientation_hz'],'orientation')
        moving=_path_observation(t,x,c,model,faults,lateral_xy_mm=xy,orientation_deg=angle)
        obs['orientation']=dict(angle_deg=angle,distance_mm=actual,**moving)
        version=ORIENTATION_VERSION
    return dict(version=version,origin='synthetic',qualified=False,
                time_s=t,x_mm=x,axial_gap_mm=gap,distance_mm=distance,**obs)


@lru_cache(maxsize=6)
def _integrate(parameters,stokes,seconds,fs,skip,nmem):
    """Cache one full sweep of dynamics only. The key is the complete forward input."""
    p=np.asarray(parameters)
    mu,rho,m,k,r,_,rod,rr,dry,A,_,steady,added,fr,cubic,*_=p
    volume=4*np.pi*r**3/3
    M=m+.5*added*rho*volume
    t,X,V,peak,wall,H=forward.simulate_with_memory(p,seconds,fs,skip,nmem,stokes)
    x,v,h=X[0].astype(float),V[0].astype(float),H[0]
    if not np.isfinite([x,v,h]).all():
        raise ValueError('Trajectory exceeded solver bounds.')
    re=2*r*rho*abs(v)/mu
    corr=np.ones_like(re) if stokes else np.where(re<=1000,1+.15*re**.687,.44*re/24)
    rodcoef=2*np.pi*rod/max(np.log(max(2*rod/rr,2.))-.5,.6) if rod else 0.
    drag=-(6*np.pi*mu*r*wall[0]*steady*p[-1]*corr+rodcoef*mu)*v
    spring=-k*x-cubic*x**3
    dry_force=-dry*v-fr*v/np.maximum(abs(v),.0002)
    acc=(spring+drag+dry_force-h)/M
    E=.5*M*v*v+.5*k*x*x+.25*cubic*x**4
    freq=np.sqrt(k/M)/(2*np.pi)
    arr=np.column_stack([t,1000*x,v,acc,E,spring,drag,dry_force,-h,np.full(len(t),m*9.80665),
       np.full(len(t),-rho*volume*9.80665),re,np.full(len(t),np.pi*A/r),
       np.full(len(t),r*np.sqrt(2*np.pi*freq*rho/mu))])
    if not np.isfinite(arr).all():raise ValueError('Solver returned nonfinite diagnostics.')
    arr.setflags(write=False)
    zeta=(dry+6*np.pi*mu*r*wall[0]*steady*p[-1]+rodcoef*mu)/(2*np.sqrt(k*M))
    return arr,dict(zeta_low_Re=zeta,peak_Re=float(peak[0]),effective_mass_kg=M,
        model_frequency_hz=freq,static_extension_mm=(m-rho*volume)*9.80665/k*1000,
        peak_energy_gain_J=max(0.,float(np.max(np.diff(E)))),
        tail_fraction=float(np.max(np.abs(x[t>=t[-1]-.5]))/A))


def _mechanics(c,cp,law,skip,nmem):
    p,stokes=params(c,cp,law)
    rows,stats=_integrate(tuple(p),stokes,c['seconds'],c['fs'],skip,nmem)
    # Geometry may have changed since this trajectory was integrated.
    if np.max(abs(rows[:,1]))>=c['available_mm']:
        raise ValueError('Trajectory exceeded the available travel.')
    return rows,dict(cp=cp,law=law,**stats)


def solve(c,cp,law,skip,nmem):
    """Return the existing combined columns, always separate from the cached motion."""
    rows,stats,obs=_scenario(c,vector_field.Dipole(c),cp,law,skip,nmem)
    return _output_rows(rows,obs),stats


def _motion_columns(kind,path):
    """Column names and values travel together for relative, absolute and clipped paths."""
    if kind=='conversion':
        columns={f'conversion_{key}':path[key] for key in
                 ('due','gap','stale','unavailable','fresh_xyz','time_s','age_us','x_mm')}
    elif kind=='jitter':
        columns={f'jitter_{key}':path[key] for key in
                 ('time_s','offset_us','to_next_us','over_15ms','x_mm','distance_mm')}
        if 'xy_mm' in path:
            columns.update(jitter_lateral_x_mm=path['xy_mm'][:,0],jitter_lateral_y_mm=path['xy_mm'][:,1])
        if 'angle_deg' in path:
            columns['jitter_orientation_angle_deg']=path['angle_deg']
        if 'hand_shift_mm' in path:
            columns['jitter_hand_shift_mm']=path['hand_shift_mm']
        if 'drift_xyz' in path:
            units='uT' if path['nominal_xyz_ut'] is not None else 'normalized'
            for axis,values in zip('xyz',path['drift_xyz'].T):
                columns[f'jitter_B{axis}_drift_{units}']=values
    elif kind=='orientation':
        columns=dict(orientation_angle_deg=path['angle_deg'])
    else:
        columns=dict(lateral_x_mm=path['xy_mm'][:,0],lateral_y_mm=path['xy_mm'][:,1],
                     lateral_distance_mm=path['distance_mm'])
    for key,suffix in [('normalized_xyz','normalized'),('nominal_xyz_ut','model_uT'),
                       ('clipped_xyz_ut','clipped_uT'),('clip_state_xyz','limit_state')]:
        if path.get(key) is not None:
            for axis,values in zip('xyz',path[key].T):
                columns[f'{kind}_B{axis}_{suffix}']=values
    columns[kind+'_sensor_valid']=path['sensor_valid']
    if path.get('drift_in_range') is not None:
        columns[kind+'_drift_in_range']=path['drift_in_range']
    return columns


def _motion_summary(obs,kind):
    path=obs[kind]
    # Isolate the effect of rotation by pairing positions on the same path.
    reference=obs.get('lateral',obs) if kind=='orientation' else obs
    if kind=='jitter':
        reference=_active_path(obs)
    valid=path['sensor_valid']
    paired=valid & reference['sensor_valid']
    delta=path['normalized_xyz'][paired]-reference['normalized_xyz'][paired]
    timing=twin_timing.statistics(path) if kind=='jitter' else {}
    return dict(closest_sample_mm=float(path['distance_mm'].min()),samples=len(valid),**timing,
                valid_samples=int(valid.sum()),paired_samples=len(delta),
                peak_delta_normalized=float(np.linalg.norm(delta,axis=1).max()) if len(delta) else None,
                clipping=path.get('clip_summary'))


def _output_rows(rows,obs):
    # Only append after numerical analysis. Masked cells become null in JSON and blank in CSV.
    extra=[]
    if 'clipped_xyz_ut' in obs:
        extra.extend([obs['clipped_xyz_ut'],obs['clip_state_xyz']])
    for kind in ('lateral','orientation','jitter','conversion'):
        if kind in obs:
            extra.extend(_motion_columns(kind,obs[kind]).values())
    if 'release' in obs:
        extra.extend(obs['release']['columns'].values())
    if not extra:return rows
    stack=np.ma.column_stack if any(np.ma.isMaskedArray(a) for a in extra) else np.column_stack
    return stack([rows,*extra])


def _sensor_rows(rows,observation):
    parts=[rows,observation['normalized_xyz'],observation['sensor_valid']]
    if observation['nominal_xyz_ut'] is not None:
        parts.append(observation['nominal_xyz_ut'])
    if 'drift_xyz' in observation:
        parts.append(observation['drift_xyz'])
        if observation['drift_in_range'] is not None:
            parts.append(observation['drift_in_range'])
    combined=np.column_stack(parts)
    if not np.isfinite(combined).all():raise ValueError('Solver returned nonfinite diagnostics.')
    return combined


def _scenario(c,model,cp,law,skip,nmem):
    rows,stats=_mechanics(c,cp,law,skip,nmem)
    observation=_project(rows[:,0],rows[:,1],c,model,True)
    return _sensor_rows(rows,observation),stats,observation


def _hand_shift(t,p):
    # Evaluate backwards from the return time. The raised cosine has zero endpoint velocity.
    phase=np.clip((-t-p['hand_lead_s'])/p['hand_duration_s'],0.,1.)
    return p['hand_peak_mm']*(.5-.5*np.cos(2*np.pi*phase))


def _hand_hold(c,model,columns):
    """One common prescribed hold. Free motion owns t=0 and every later timestamp."""
    p=model.p
    duration,lead=p['hand_duration_s'],p['hand_lead_s']
    t=np.arange(-vector_field.HOLD_SECONDS*c['fs'],0)/c['fs']
    shift=_hand_shift(t,p)
    held=np.full_like(t,c['positive_hold_mm'])
    x=held+shift
    distance=np.hypot(model.d,model.h-x)
    obs=_path_observation(t,x,c,model,True,pre_release=True)
    steady=_path_observation(t,held,c,model,True,pre_release=True)
    moving=shift!=0
    valid=obs['sensor_valid']
    paired=moving & valid & steady['sensor_valid']
    delta=obs['normalized_xyz'][paired]-steady['normalized_xyz'][paired]
    # Reuse axial sensor units, masks and clipping. No simulated forces during the grip.
    sensor_start=columns.index('Bx_normalized')
    names=['time_s','x_mm','hand_shift_mm','hand_distance_mm',*columns[sensor_start:]]
    rows=_sensor_rows(np.column_stack((t,x,shift,distance)),obs)
    diagnostics={}
    if 'jitter_us' in p:
        clock=twin_timing.acquisition_clock(t,c['seed'],p['jitter_us'],hold=True)
        sampled=clock['time_s']
        offset=_hand_shift(sampled,p)
        position=held+offset
        shifted=_path_observation(sampled,position,c,model,True,pre_release=True)
        obs['jitter']=dict(**clock,**shifted,x_mm=position,hand_shift_mm=offset,
                           distance_mm=np.hypot(model.d,model.h-position))
        names.extend(_motion_columns('jitter',obs['jitter']))
        diagnostics['jitter']=_motion_summary(obs,'jitter')
    if 'conversion_hz' in p:
        obs['conversion']=_conversion_path(t,x,c,model,obs,hold=True)
        names.extend(_motion_columns('conversion',obs['conversion']))
        diagnostics['conversion']=_conversion_summary(obs)
    if 'release_early_ms' in p:
        obs['release']=twin_release.assess(t,0.,p,obs,obs)
        names.extend(obs['release']['columns'])
        diagnostics['release']=obs['release']['summary']
    trace=dict(columns=names,series=_output_rows(rows,obs).tolist())
    summary=dict(origin='synthetic',qualified=False,frame='Vessel axis, positive down from the positive hold',
                 motion='One raised cosine excursion, returning to the original hold before free motion.',
                 hold_mm=c['positive_hold_mm'],peak_mm=p['hand_peak_mm'],start_s=-(duration+lead),
                 return_s=-lead,release_s=0.,duration_s=duration,lead_s=lead,window_s=vector_field.HOLD_SECONDS,
                 sampled_peak_mm=float(shift[np.argmax(abs(shift))]),**c['hand_clearance'],
                 samples=len(t),valid_samples=int(valid.sum()),moving_samples=int(moving.sum()),
                 paired_moving_samples=len(delta),
                 peak_delta_normalized=float(np.linalg.norm(delta,axis=1).max()) if len(delta) else None,
                 clipping=obs.get('clip_summary'),inverse_status='unsupported',bank_status='excluded',
                 reason='The hand prescribes the hold. Field screening and bank comparison cover the free trajectory only.')
    return trace,summary,diagnostics


def replay(name):
    if not name:return None
    return _replay(load(name))


def _replay(c):
    name=c.name
    raw=np.asarray(c.ticks)
    meta=c.meta
    if c.origin=='recorded export':
        start=0
        aligned='First recorded tick · historical freshness unknown'
    else:
        start=meta.get('onset',0)
        if type(start)!=int or not 0<=start<len(raw):raise ValueError('Recording has no usable release index.')
        aligned='Recorded release cue' if 'onset' in meta else 'First recorded tick'
    if np.any(np.diff(raw[:,1])<=0):raise ValueError('Replay time must increase between samples.')
    valid=(raw[:,6]==1)&((raw[:,5]&2)==0)&(np.max(abs(raw[:,2:5]),axis=1)<18000)
    if c.origin!='recorded export':
        valid&=(raw[:,5]&1)!=0
    eq=meta.get('eq')
    held=meta.get('held')
    if eq is None or held is None:
        return dict(id=name,source=c.origin,hash=c.raw_sha256,alignment=aligned,
                    quality=c.reason,reason='Missing rest and hold vectors. Showing archived XYZ counts on their own scale.',
                    rows=np.c_[(raw[:,1]-raw[start,1])/1e6,raw[:,2:5],valid].tolist())
    eq=np.asarray(eq,dtype=float)
    held=np.asarray(held,dtype=float)
    if eq.shape!=(3,) or held.shape!=(3,) or not np.isfinite([eq,held]).all():
        raise ValueError('Replay requires finite three-axis references.')
    d=held-eq
    scale=np.linalg.norm(d)
    if scale<250:raise ValueError('Recording has insufficient magnetic reference span.')
    return dict(id=name,source=c.origin,hash=c.raw_sha256,alignment=aligned,reason=None,quality=c.reason,
                rows=np.c_[(raw[:,1]-raw[start,1])/1e6,(raw[:,2:5]-eq)/scale,valid].tolist())

def run(c,update):
    model=vector_field.Dipole(c)
    magnetic=model.screen()
    magnetic.update(observation_version=OBSERVATION_VERSION,origin='synthetic',qualified=False)
    # Uniform samples are for drawing only. Decisions use continuous extrema.
    positions=np.linspace(-c['stroke_mm'],c['stroke_mm'],201)
    relative,usable,nominal=model.observe(positions)
    curve=nominal if model.absolute else relative
    profile=np.column_stack([positions,curve,usable]).tolist() if model.absolute or model.has_reference else []
    columns=COLUMNS+(['Bx_model_uT','By_model_uT','Bz_model_uT'] if model.absolute else [])
    rate=_drift_rate(model)
    if rate is not None:
        drift_start=len(columns)
        suffix='uT' if model.absolute else 'normalized'
        columns.extend(f'B{axis}_drift_{suffix}' for axis in 'xyz')
        if model.p['limit_ut'] is not None:
            columns.append('drift_in_range')
    skip,nmem=(8,24) if c['memory_limited'] else (16,48)
    update('Integrating base case and checking finer steps',.12)
    base,stats,base_obs=_scenario(c,model,c['cp'],c['law'],skip,nmem)
    coarse,_=_mechanics(c,c['cp'],c['law'],skip//2,nmem)
    err=float(np.max(abs(base[:,1]-coarse[:,1]))/c['stroke_mm'])
    update('Evaluating comparison and viscosity sensitivity',.45)
    comparison=None
    second=None
    if c['compare']!='none':
        cp=c['other_cp'] if c['compare']=='fluid' else c['cp']
        law=('stokes' if c['law']=='finite' else 'finite') if c['compare']=='law' else c['law']
        comparison,second,compare_obs=_scenario(c,model,cp,law,skip,nmem)
        rough,_=_mechanics(c,cp,law,skip//2,nmem)
        second['max_dx_over_stroke']=float(np.max(abs(comparison[:,1]-rough[:,1]))/c['stroke_mm'])
    low,_=_mechanics(c,c['cp']*.9,c['law'],skip,nmem)
    high,_=_mechanics(c,c['cp']*1.1,c['law'],skip,nmem)
    sensitivity=np.column_stack([base[:,0],low[:,1],high[:,1]])
    if rate is not None:
        def outside(rows):
            if rows is None or model.p['limit_ut'] is None:
                return None
            return int(np.count_nonzero(rows[:,drift_start+3]==0))
        magnetic.update(observation_version=DRIFT_VERSION,drift=dict(
            frame='sensor XYZ',units='µT' if model.absolute else 'normalized',rate_xyz_per_s=rate,
            elapsed_s=float(base[-1,0]-base[0,0]),end_xyz=base[-1,drift_start:drift_start+3].tolist(),
            base_outside_range=outside(base),comparison_outside_range=outside(comparison)))
    update('Preparing replay and bank compatibility',.78)
    losses=None
    search_key=None
    bank_note=None
    bank_support=twin_bank.provenance()
    if 'conversion_hz' in model.p:
        bank_note=twin_conversions.BANK_REASON
    elif vector_field.motion_reason(model.p):
        bank_note=magnetic['reason']
    elif c['memory_limited']:
        bank_note='Bank lookup disabled in low-memory mode.'
    elif not magnetic['chord_supported']:
        bank_note=magnetic['reason'] or 'The release projection cannot separate positions across this stroke.'
    elif base[-1,0]<8:
        bank_note='Bank comparison needs eight seconds.'
    else:
        try:
            source=twin_bank.projection_key(c) if c['recording'] else None
            grid,mu,pred,support=twin_bank.lookup(c,model)
            # Project the simulated XYZ response onto the clean release chord.
            chord=model.chord
            target=np.interp(grid,base[:,0],base[:,14:17]@chord)
            valid=np.interp(grid,base[:,0],base[:,17])>=1
            if not valid.any():raise ValueError('No usable magnetic samples for comparison.')
            errors=np.mean((pred[...,valid]-target[valid])**2,axis=-1)
            result=profile_loss(mu,errors)
            bank_support.update(support)
            bank_support.update(time_s=[float(grid[0]),float(grid[-1])],samples=len(grid),
                                closest_profile_ids=np.asarray(support['profile_ids'])[errors.argmin(axis=0)].tolist())
            losses=dict(mu=result['loss_mu_cP'].tolist(),loss=result['loss'].tolist(),bands=result['bands_cP'],
                        boundary=result['boundary'],mismatch=bool(result['minimum']>.06**2),bank=twin_bank.WAVE_SHA,
                        valid_ticks=int(valid.sum()),basis=support['basis']+' Valid release-chord samples only, conditional 0.04 tolerance.')
            search_key=source
        except (ValueError,OSError) as exc:bank_note=str(exc)
    bank_support.update(status='projected' if losses else 'withheld',reason=bank_note)
    if rate is not None and losses:
        losses['basis']+=' Synthetic target includes drift. Bank projections are clean.'
        bank_support.update(target_drift=True,bank_drift=False)
    warnings=[]
    stats['max_dx_over_stroke']=err
    for title,metrics in [('Base',stats),('Comparison',second)]:
        if metrics is None:continue
        if metrics['max_dx_over_stroke']>.02:
            warnings.append(title+' step refinement changed displacement by more than 2% of the release stroke.')
        if metrics['tail_fraction']>.05:
            warnings.append(title+' displacement exceeds 5% of the stroke in the final half-second. Extend the duration.')
        if metrics['law']=='stokes' and metrics['peak_Re']>1:
            warnings.append(title+' Stokes drag is outside its low-Reynolds regime.')
        if metrics['law']=='finite' and metrics['peak_Re']>1000:
            warnings.append(title+' sphere drag switches to a high-Reynolds approximation.')
    if stats['static_extension_mm']<=c['stroke_mm']:
        warnings.append('The negative hold could slacken a tension spring. This model assumes a bidirectional restoring force.')
    if c['history']:warnings.append('History can temporarily return energy to the assembly. Mechanical energy excludes the fluid memory state.')
    if c['water']:warnings.append('Water properties use the packaged 10–40 °C correlation. Temperature otherwise describes the entered properties.')
    version=DRIFT_VERSION if rate is not None else VERSION
    if model.p.get('clipping'):
        version=CLIP_VERSION
        columns.extend(f'B{axis}_clipped_uT' for axis in 'xyz')
        columns.extend(f'B{axis}_limit_state' for axis in 'xyz')
        magnetic.update(observation_version=version,clipping=dict(
            origin='synthetic',qualified=False,limit_ut=model.p['limit_ut'],
            input='Nominal sensor XYZ plus any drift in µT. Normalized faults are separate.',
            states='−1 at or below the negative limit, 0 inside, +1 at or above the positive limit. Missing samples are blank.',
            base=base_obs['clip_summary'],comparison=None if comparison is None else compare_obs['clip_summary']))
    extra={}
    hold_diagnostics={}
    if 'hand_peak_mm' in model.p:
        extra['pre_release'],magnetic['hand'],hold_diagnostics=_hand_hold(c,model,columns)
    if 'lateral' in base_obs:
        version=LATERAL_VERSION
        columns.extend(_motion_columns('lateral',base_obs['lateral']))
        magnetic.update(observation_version=version,screen_scope='axial reference only',lateral=dict(
            origin='synthetic',qualified=False,frame='World +X toward radial sensor offset, +Z up, right-handed Y',
            motion='Signed XY peak times sin(2π f (t − t0)). Fixed orientation and unchanged axial mechanics.',
            peak_xy_mm=[model.p['lateral_x_mm'],model.p['lateral_y_mm']],frequency_hz=model.p['lateral_hz'],
            **c['lateral_clearance'],base=_motion_summary(base_obs,'lateral'),
            comparison=None if comparison is None else _motion_summary(compare_obs,'lateral')))
    if 'orientation' in base_obs:
        version=ORIENTATION_VERSION
        columns.extend(_motion_columns('orientation',base_obs['orientation']))
        magnetic.update(observation_version=version,screen_scope='axial reference only',orientation=dict(
            origin='synthetic',qualified=False,frame='world',axis=model.p['orientation_axis'],
            peak_deg=model.p['orientation_peak_deg'],frequency_hz=model.p['orientation_hz'],
            motion='Right-handed magnet rotation from fixed pose by peak_deg × sin(2π f (t − t0)). Sensor stays fixed.',
            reference_path='lateral' if 'lateral' in base_obs else 'axial',
            base=_motion_summary(base_obs,'orientation'),
            comparison=None if comparison is None else _motion_summary(compare_obs,'orientation')))
    if 'pre_release' in extra:
        magnetic['hand']['post_release_version']=version
        version=HAND_VERSION
        magnetic.update(observation_version=version)
    if 'jitter' in base_obs:
        columns.extend(_motion_columns('jitter',base_obs['jitter']))
        magnetic.update(observation_version=twin_timing.VERSION,jitter=dict(
            origin='synthetic',qualified=False,nominal_version=version,seed=c['seed'],
            bound_us=model.p['jitter_us'],interval_threshold_us=twin_timing.BREAK_US,
            clock='Independent uniform integer offsets in µs. Window endpoints and release stay fixed.',
            position='Linear interpolation of signed free motion. Analytic hold before release.',
            bank_status='excluded',pre_release=hold_diagnostics.get('jitter'),base=_motion_summary(base_obs,'jitter'),
            comparison=None if comparison is None else _motion_summary(compare_obs,'jitter')))
        version=twin_timing.VERSION
        bank_support['clock_scope']='Nominal grid only. Jittered observations are excluded.'
    if 'conversion' in base_obs:
        columns.extend(_motion_columns('conversion',base_obs['conversion']))
        magnetic.update(observation_version=twin_conversions.VERSION,conversions=dict(
            origin='synthetic',qualified=False,reference_version=version,seed=c['seed'],
            rate_hz=model.p['conversion_hz'],loss_pct=model.p['conversion_loss_pct'],
            attempt_clock='jitter_time_s' if 'jitter' in base_obs else 'time_s',
            policy='Newest successful conversion since the previous attempt. No stale reuse or gap filling.',
            bank_status='withheld',pre_release=hold_diagnostics.get('conversion'),base=_conversion_summary(base_obs),
            comparison=None if comparison is None else _conversion_summary(compare_obs)))
        version=twin_conversions.VERSION
    if 'release' in base_obs:
        columns.extend(base_obs['release']['columns'])
        magnetic['release']=twin_release.report(model.p,version,base_obs['release']['summary'],
            None if comparison is None else compare_obs['release']['summary'],hold_diagnostics.get('release'))
        version=twin_release.VERSION
        magnetic.update(observation_version=version)
        bank_support['release_scope']=twin_release.SCOPE
    base=_output_rows(base,base_obs)
    if comparison is not None:
        comparison=_output_rows(comparison,compare_obs)
    recording=None
    if c['recording']:
        name=c['recording']
        if name in ARCHIVE_SHA256:
            capture=load(name)
            trial=hashes=None
        else:
            trial=storage.get_trial(name)
            capture,hashes=load_trial(trial)
        try:
            recording=_replay(capture)
        except ValueError as exc:
            extra['waveform']=dict(version=twin_waveform.VERSION,status='withheld',qualified=False,
                                   recording=name,source=capture.origin,reason=str(exc),capture_sha256=capture.digest)
        else:
            extra['waveform']=twin_waveform.compare(c,capture,trial,hashes,recording,base_obs,magnetic)
        from . import twin_search
        update('Screening synthetic XYZ against the recorded cue',.82)
        extra['search']=twin_search.compare(c,extra['waveform'],model,search_key,bank_note,skip,nmem,update)
    return dict(version=version,config=c,columns=columns,series=base.tolist(),stats=stats,**extra,
                magnetic=magnetic,field_profile=profile,bank_support=bank_support,
                compare=None if comparison is None else comparison.tolist(),compare_stats=second,
                sensitivity=sensitivity.tolist(),losses=losses,bank_note=bank_note,recording=recording,
                convergence=dict(stride=skip,coarse_stride=skip//2,memory_terms=nmem,max_dx_over_stroke=err),
                warnings=warnings)
