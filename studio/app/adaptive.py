"""PC-assisted references and releases. RAW1 remains the authoritative wire journal."""
from __future__ import annotations

import json
import math
import statistics
from collections import deque
import numpy as np
from .bench.signal import stable
import time
from . import magnetic, storage

PROTOCOL = 'VS5-RAW1-HOLD'
PRE_SECONDS = 1.5
HOLD_ROWS = 120
# At 100 Hz a normal reference ends in ~1.2 s. This watchdog includes
# Windows configuration sync and packet delivery stalls after START.
HOLD_TIMEOUT = 10


def supported(caps):
    return {'HOLD2', 'RAW1', 'EVID1'} <= set(caps)


def recent_temperature(settings):
    tick = settings.get('temperature_read_us')
    if tick is not None and (settings['configuration_tick_us'] - tick) % 2**32 < 5000000:
        return settings.get('temperature_c')
    return None


def cue_check(data, eq, sigma, direction):
    """PC guidance only. The separate scientific hold screen stays unchanged."""
    check = stable(data, eq, sigma, direction)
    if len(data)<60:
        return check
    window = np.asarray(data[-60:],float)-eq
    center = np.median(window,axis=0)
    distance = float(np.linalg.norm(center))
    if direction is not None:
        # Same 12% vector shift as the offline STRETCH_SHIFT screen.
        shift = float(np.linalg.norm(center-direction)/max(1,np.linalg.norm(direction)))
        if shift>.12:
            return dict(check,ready=False,shift_fraction=shift,tip='Return to the saved mark and hold.')
    if check['ready'] or distance<=max(300,12*np.linalg.norm(sigma)):
        return check
    # Permit modest transverse sway only when every fresh reading stays
    # close to a distinct plateau along the rest-to-hold vector. These are
    # heuristic cue limits, never a validated displacement or acceptance rule.
    axis = center/distance
    delta = (window-center)/distance
    along = delta@axis
    transverse = np.linalg.norm(delta-np.outer(along,axis),axis=1)
    drift = abs(np.median(along[:20])-np.median(along[-20:]))
    if (np.max(np.abs(along))<=.025 and drift<=.015 and np.max(transverse)<=.06
            and check['direction_cos']>.98):
        return dict(check,ready=True,mode='projected_diagnostic',tip='Hold for the PC cue.',
                    axial_span=float(np.ptp(along)),side_peak=float(max(transverse)))
    return check


# Bound preparation independently from the requested decay recording.
ARM_WAIT, FLOW_WAIT, RETURN_WAIT = 15, 30, 12
STRETCH_WAIT, RELEASE_WAIT = 90, 45


def observed_capture(meta):
    wire=meta.get('raw_recording') or {}
    detected=wire.get('return_s')
    return (meta.get('protocol')==PROTOCOL and meta.get('reason')=='RAW_HOLD_OBSERVED'
            and meta.get('cue_s') is None and not meta.get('operator_cancelled') and not meta.get('unbound')
            and wire.get('stop_reason')=='POST_MARK' and wire.get('end_reason')=='USER'
            and (wire.get('settings') or {}).get('configuration_matches') is True
            and isinstance(detected,(int,float)) and math.isfinite(detected) and detected>0
            and bool((meta.get('references') or {}).get('observed_plateau')))


def early_return(data, eq, sigma, saved):
    """Recording trigger only. Confirm motion again from the whole trace offline."""
    if len(data)<80:
        return None
    # A release can occur between packets, or while the live hold disagrees
    # with the saved mark. Compare against the observed plateau, never a plan.
    tail=data[-12:]-eq
    floor=max(100.,12*np.linalg.norm(sigma))
    for lag in (20,32,44,56,68,80):
        if len(data)<60+lag:
            break
        window=data[-60-lag:-lag]
        hold=np.median(window,axis=0)
        axis=hold-eq
        size=np.linalg.norm(axis)
        if size<floor or (saved is not None and
                (np.linalg.norm(saved)<floor or axis@saved<.88*size*np.linalg.norm(saved)
                 or size<.65*np.linalg.norm(saved))):
            continue
        # Sustained approach in both projection and XYZ distance rejects
        # isolated glitches and sideways deflections at constant radius.
        if np.count_nonzero(np.linalg.norm(tail,axis=1)<.72*size)<10 or np.median(tail@axis)>.55*size**2:
            continue
        delta=(window-hold)/size
        if (np.max(np.abs(delta@axis/size))>.08 or np.max(np.linalg.norm(delta,axis=1))>.20
                or abs((np.median(delta[:20],0)-np.median(delta[-20:],0))@axis/size)>.05):
            continue
        return lag,np.r_[hold,np.std(window,axis=0)].tolist()
    return None


def swinging(data, eq, sigma, direction):
    # No held plateau: retain a decay if strong excursions in both directions
    # repeat about the saved rest. This does NOT locate the original release.
    if direction is None or len(data)<120:
        return False
    distance=np.linalg.norm(direction)
    if distance<max(100.,12*np.linalg.norm(sigma)):
        return False
    n=len(data)//5
    level=np.median(((data[-5*n:]-eq)@direction/distance).reshape(n,5),axis=1)
    lobes=np.sign(level[abs(level)>max(.09*distance,8*np.linalg.norm(sigma),40.)])
    return bool(len(lobes)>=6 and np.count_nonzero(np.diff(lobes))>=3)


class Run:
    """One fresh reference window or one independent held-release recording."""
    def __init__(self, exp, refs, step, mm, trigger, guided=False):
        self.exp, self.refs, self.step = exp, refs, step
        self.flow = step == 'FLOW'
        self.guided = guided
        self.stage = 'equilibrium'
        self.auto_release = False
        self.release = self.flow or step == 'ARM'
        self.buffer = deque(maxlen=200)
        self.check = None
        self.detected = None
        self.finish_reason = None
        self.motion_only = False
        self.entered = time.monotonic()
        self.post = exp['metadata'].get('post_seconds', 20)
        # Reserve the maximum disk budget before START. Short explicit protocols
        # keep their requested duration. Extension uses fresh device ticks only.
        self.extensible=self.release and self.post==20
        self.target=self.post
        self.checked=0.
        self.wait = FLOW_WAIT if self.flow else ARM_WAIT
        budget = self.wait + RETURN_WAIT + 5 + (60 if self.extensible else self.post)
        if guided:
            budget += STRETCH_WAIT + RELEASE_WAIT
        self.plan = dict(duration_s=budget if self.release else HOLD_TIMEOUT,
                         pre_s=PRE_SECONDS if self.release else 0,
                         post_s=self.post if self.release else 1,
                         stop_after_mark=self.release)
        self.context = dict(experiment_id=exp['id'], step=step, measured_mm=mm,
                            qualified=False, trigger=trigger)
        if guided:
            self.context['guided'] = True
        self.cue = None
        self.first = None
        self.latest_fresh = False

    def steps(self):
        """Small immutable-by-replacement snapshot for the display and command gate."""
        return dict(stage=self.stage, fresh=self.latest_fresh, equilibrium=self.refs.get('eq', [])[:3],
                    stretch=self.refs.get('stretch', [])[:3],
                    measured_mm=self.context['measured_mm'], auto_release=self.auto_release,
                    remaining_s=getattr(self,'remaining',self.wait))

    def update(self, host, journal, board, command=None):
        # Use instrument ticks for the cue, never the number of browser polls.
        if board.count:
            rows = list(journal.codec.iter_unpack(board.payload))
            if self.first is None:
                self.first = rows[0][0]
            for row in rows:
                self.latest_fresh = magnetic.describe(row,journal.settings)['fresh'] and journal.settings['configuration_matches']
                if not self.latest_fresh or (self.buffer and not 0<(row[0]-self.buffer[-1][0])%2**32<=65000):
                    self.buffer.clear()
                if self.latest_fresh:
                    self.buffer.append(row)
        if not self.release:
            host.hold_status.update(fraction=min(1., journal.next/HOLD_ROWS),
                                    message=f'Keep holding · {journal.next} of {HOLD_ROWS} raw readings saved')
            return
        if (self.first is None or self.finish_reason or host.stop.is_set() or board.state!='LIVE'
                or host._raw_limits.reason):
            return
        elapsed = ((journal.last_tick-self.first) % 2**32) / 1e6
        limits = host._raw_limits
        if self.guided:
            host.progress = (min(97.,97*(elapsed-self.detected)/self.target) if self.detected is not None
                             else min(99., 100*elapsed/2) if self.stage=='equilibrium' else 0.)
            self.remaining = max(0, math.ceil(self.wait-elapsed))
        else:
            host.progress = min(97., 97*elapsed/(self.post+PRE_SECONDS))
        data=np.asarray([r[1:4] for r in self.buffer],float)
        deadline=self.wait
        if self.detected is None:
            if self.cue is None and elapsed>deadline:
                self.finish_reason=('NO_RELEASE_REQUEST' if self.guided and self.stage=='ready'
                                    else 'NO_HOLD' if 'eq' in self.refs else 'NO_REST')
                host.progress_message='No clear hold and return · saving available readings'
                return
            if self.cue is not None and elapsed-self.cue>RETURN_WAIT:
                self.finish_reason='NO_RETURN'
                host.progress_message='No clear return after the cue · saving available readings'
                return
        if self.guided and command:
            if command['action']=='stretch' and self.stage=='stretch':
                self.stage='checking'
                self.auto_release=command['auto_release']
                self.context['measured_mm']=command['mm']
                self.refs['stretch_requested_s']=elapsed
                # No part of the approach or an earlier pause can be the new hold.
                self.buffer.clear()
                host.progress_message='Checking initial stretch · hold at your mark'
                journal.event('stretch_requested',json.dumps(dict(command,index=journal.next)))
                return
            if command['action']=='release' and self.stage=='ready':
                self.stage='arming'
                journal.event('release_requested',json.dumps(dict(index=journal.next)))
        if self.guided and self.stage=='stretch':
            host.progress_message='Pull down to your mark · hold steady'
            return
        if len(data)<60:
            if self.cue is None and self.flow and 'eq' not in self.refs:
                host.progress_message='Let the ball hang freely · checking equilibrium'
            elif self.guided and self.detected is None and self.cue is None:
                host.progress_message='Checking fresh readings · keep holding'
            return
        if self.flow and 'eq' not in self.refs:
            if elapsed<2 or len(data)<150 or (self.guided and journal.next!=board.tail):
                return
            eq=np.median(data,axis=0)
            sd=1.4826*np.median(abs(data-eq),axis=0)
            drift=np.linalg.norm(np.median(data[:50],0)-np.median(data[-50:],0))
            if max(sd)>180 or drift>max(140,3*np.linalg.norm(sd)):
                host.progress_message='Let the swing settle at rest · equilibrium still shifting'
                return
            self.refs['eq']=np.r_[eq,sd].tolist()
            self.refs['rest_window']=[journal.next-len(data),journal.next]
            self.buffer.clear()
            if self.guided:
                self.stage='stretch'
                self.wait=elapsed+STRETCH_WAIT
                self.remaining=STRETCH_WAIT
                journal.event('equilibrium_saved',json.dumps(self.refs))
            host.progress_message='Pull down to your mark · hold steady'
            return
        rest=self.refs.get('return',self.refs['eq'])
        eq=np.array(rest[:3])
        held=self.refs.get('stretch')
        if self.cue is None and self.detected is None:
            direction=np.array(held[:3])-eq if held else None
            observed=early_return(data,eq,rest[3:],direction)
            if observed:
                lag,plateau=observed
                # Keep a separately recorded stretch intact. FLOW has no
                # separate reference, so preserve the actual indexed window.
                if self.flow and not held:
                    self.refs['stretch']=plateau
                self.refs['hold_window']=[journal.next-lag-60,journal.next-lag]
                self.refs['observed_plateau']=plateau
                self.mark_return(host,journal,elapsed)
                return
            if swinging(data,eq,rest[3:],direction):
                self.motion_only=True
                self.mark_return(host,journal,elapsed)
                return
            check=cue_check(data,eq,rest[3:],direction)
            # Let the operator correct a shift first. If a nearby mark is
            # independently stable over two full windows, cue a diagnostic
            # recording without replacing the measured reference.
            if (not self.guided and direction is not None and elapsed>=4 and len(data)>=120
                    and .12<check.get('shift_fraction',0)<=.20 and check['direction_cos']>.98):
                previous=cue_check(data[-120:-60],eq,rest[3:],None)
                current=cue_check(data[-60:],eq,rest[3:],None)
                drift=np.linalg.norm(np.median(data[-120:-60],0)-np.median(data[-60:],0))
                if (previous['ready'] and current['ready'] and drift<=.025*np.linalg.norm(direction)
                        and np.linalg.norm(direction)>max(300,12*np.linalg.norm(rest[3:]))):
                    check=dict(check,ready=True,mode='shifted_diagnostic')
            self.check=check
            lo,hi=check['allowed']
            host.progress_message=(f"Hold steady · {check['axis']} {check['actual']:.0f} counts "
                f"({lo:.0f} to {hi:.0f}) · {max(0,deadline-elapsed):.0f} s left · {check['tip']}")
            # A median can still look steady just after a release begins.
            axis=np.median(data[-60:],axis=0)-eq
            leaving=np.median((data[-5:]-eq)@axis)<.90*(axis@axis)
            if self.guided:
                if self.stage=='checking':
                    host.progress_message='Checking initial stretch · '+check['tip']
                elif self.stage=='ready':
                    host.progress_message='Keep holding at the saved mark · '+check['tip']
                else:
                    host.progress_message='Checking the hold before release · '+check['tip']
            if not (check['ready'] and not leaving and PRE_SECONDS<=elapsed and journal.next==board.tail
                    and board.state=='LIVE' and not host.stop.is_set() and (not self.guided or board.count)):
                return
            if self.guided:
                if self.stage=='checking':
                    self.refs['stretch']=np.r_[np.median(data[-60:],0),np.std(data[-60:],axis=0)].tolist()
                    self.refs['stretch_window']=[journal.next-60,journal.next]
                    self.refs['positive_mm']=self.context['measured_mm']
                    self.wait=elapsed+RELEASE_WAIT
                    self.remaining=RELEASE_WAIT
                    self.stage='arming' if self.auto_release else 'ready'
                    journal.event('stretch_saved',json.dumps(dict(window=self.refs['stretch_window'],
                                  xyz=self.refs['stretch'],mm=self.refs['positive_mm'])))
                if self.stage=='ready':
                    host.progress_message='Initial stretch saved · keep holding and press Record release'
                    return
                self.stage='cue'
            self.cue=elapsed
            if self.flow and not self.guided:
                self.refs['stretch']=np.r_[np.median(data[-60:],0),np.std(data[-60:],axis=0)].tolist()
            self.refs['cue_check']=check
            self.refs['hold_window']=[journal.next-60,journal.next]
            host.progress_message=('Release now · shifted hold, comparison only' if check.get('mode')=='shifted_diagnostic'
                                   else 'Release now · gently, without pushing')
            journal.event('computer_cue',json.dumps(dict(index=journal.next-1,tick=journal.last_tick,check=check)))
        elif self.detected is None:
            direction=np.asarray(held[:3])-eq
            fraction=(data[-32:]-eq)@direction/max(1,direction@direction)
            noise=max(1.,np.linalg.norm(rest[3:]))/max(1.,np.linalg.norm(direction))
            slow=(elapsed-self.cue>=1.5 and np.median(fraction)<1-max(.06,6*noise)
                  and np.median(fraction)>.15 and np.median(fraction[:12])>np.median(fraction[-12:]))
            if (np.sum(fraction<.75)>=10 and fraction.min()<.55) or slow:
                self.mark_return(host,journal,elapsed)
        elif elapsed-self.detected>.5:
            if self.extensible and elapsed-self.checked>.5:
                self.checked=elapsed
                direction=np.asarray(self.refs['stretch'][:3])-eq
                distance=max(1.,np.linalg.norm(direction))
                along=(data-eq)@direction/(distance*distance)
                age=elapsed-self.detected
                self.target,why=extend(self.target,age,along,np.linalg.norm(rest[3:])/distance)
                if self.target>limits.plan['post_s']:
                    limits.plan=dict(limits.plan,post_s=self.target)
                    journal.event('adaptive_extension',json.dumps(dict(seconds=self.target,reason=why)))
            label='Extended observation' if self.target>self.post else 'Recording decay'
            host.progress_message=f'{label} · keep clear · {limits.progress()["remaining_s"]:.0f} s left'

    def mark_return(self, host, journal, elapsed):
        self.stage='decay'
        self.detected=elapsed
        host._raw_limits.release(time.monotonic())
        journal.event('observed_motion' if self.motion_only else 'observed_return',json.dumps(dict(tick=journal.last_tick,index=journal.next-1,
                                                        before_cue=self.cue is None)))
        if self.motion_only:
            host.progress_message='Already swinging · saving motion only · keep clear'
            return
        host.progress_message=('Return before cue · recording decay for review · keep clear'
                               if self.cue is None else 'Recording decay · keep clear')

    def collect(self, journal, receipt):
        self.wire = [row for _, payload in journal.packets() for row in journal.codec.iter_unpack(payload)]
        self.settings = journal.settings
        self.info = dict(self.context, boot_id=receipt['boot_id'], recording_id=receipt['recording_id'],
                         raw_sha256=receipt['sha256'], settings=self.settings,
                         adaptive_post_s=self.target, return_s=None if self.motion_only else self.detected,
                         motion_only_s=self.detected if self.motion_only else None, elapsed_s=time.monotonic()-self.entered,
                         confirmed_epoch=journal.origin.get('confirmed_epoch'),
                         stop_reason=receipt['host_stop_reason'], end_reason=receipt['end_reason'])
        self.key = "raw1-%08x-%08x" % (receipt['boot_id'], receipt['recording_id'])

    def reference(self):
        fresh = [r for r in self.wire if magnetic.describe(r, self.settings)['fresh']]
        issues = []
        if not self.settings['configuration_matches']:
            issues.append('Sensor configuration changed.')
        if len(fresh)<40 or len(fresh)<.75*len(self.wire):
            issues.append(f'Too few fresh readings. {len(fresh)} fresh of {len(self.wire)} received. '
                          'Check the sensor stream and connection before retrying.')
        if any(r[5]==3 or r[4]&2 or magnetic.rail(r[1:4]) for r in self.wire):
            issues.append('Overflow or clipping.')
        if any(not 0 < (b[0]-a[0]) % 2**32 <= 65000 for a,b in zip(fresh,fresh[1:])):
            issues.append('Sampling gap.')
        if self.info['stop_reason'] not in ('WINDOW','DURATION') or self.info['end_reason']!='USER':
            issues.append('Window interrupted.')
        # Keep every row. Use the median for the working reference, never for an accepted standard.
        axes = list(zip(*fresh))[1:4]
        center = [statistics.median(a) for a in axes]
        spread = [statistics.stdev(a) for a in axes] if len(fresh)>1 else []
        window = dict(self.info, columns=['micros_u32','x','y','z','status','valid','bytes_received'],
                      rows=self.wire, fresh=len(fresh), median_counts=center, sd_counts=spread,
                      overwrites=sum(bool(x[4]&4) for x in self.wire), issues=issues)
        folder = storage.run_folder(self.exp['id'])/'reference_windows'
        folder.mkdir(exist_ok=True)
        with (folder/(self.key+'.json')).open('x',encoding='utf8') as f:
            json.dump(dict(window=window,previous_windows=self.refs.get('hold_windows',{})),
                      f,allow_nan=False)
        if issues:
            raise ValueError('Raw readings saved for review. '+' '.join(issues)+' Repeat from equilibrium.')
        return center+spread, window

    def save_release(self, identity, end_probe):
        from . import motion
        # Keep device time relative to the first tick, including gaps and rollover.
        rows = [(i,(r[0]-self.first) % 2**32,*r[1:6]) for i,r in enumerate(self.wire)]
        complete = (self.info['stop_reason']=='POST_MARK' and self.info['end_reason']=='USER'
                    and self.detected is not None and self.settings['configuration_matches'])
        reason='RAW_HOLD_DONE' if self.cue is not None else 'RAW_HOLD_OBSERVED'
        if self.motion_only:
            reason='RAW_MOTION_ONLY'
        meta = dict(protocol=PROTOCOL, identity=identity, capture_id=self.key, count=len(rows),
                    reason=reason if complete else 'RAW_HOLD_INCOMPLETE',
                    cue_s=self.cue, onset=-1, raw_recording=self.info, first_tick=self.first,
                    bytes_received=[r[6] for r in self.wire], references=self.refs,
                    stretch_mm=self.refs['positive_mm'], temp_start=recent_temperature(self.settings),
                    temp_end=recent_temperature(end_probe) if end_probe else None, end_probe=end_probe,
                    operator_cancelled=self.info['stop_reason']=='MANUAL')
        try:
            result = motion.analyze(self.exp,meta,rows)
            json.dumps(result,allow_nan=False)
        except Exception as exc:
            msg='Raw release saved. Analysis unavailable · '+type(exc).__name__
            result=({'fatal':[msg]},dict(source='physical',chart=[],temperature_c=None,
                    motion=dict(usable=False,message=msg,ticks_sha256=motion.fingerprint(rows))),False,msg)
        return storage.save_trial(self.exp['id'],'physical',meta,rows,*result,self.key)


def extend(target,elapsed,projection,noise):
    # Two seconds of original timestamps. Do not mistake the noise floor for motion.
    if elapsed<target-4 or target>=60 or len(projection)<150:
        return target,None
    lo,hi=np.quantile(projection,[.05,.95])
    jitter=max(noise,1.4826*np.median(abs(np.diff(projection,2)))/math.sqrt(6))
    if hi-lo>max(.055,10*jitter) and lo<0<hi:
        return min(60,target+15),'persistent oscillations'
    if (np.median(projection)>max(.035,6*jitter)
            and np.median(projection[:50])-np.median(projection[-50:])>max(.002,jitter*.4)):
        return min(60,target+10),'relaxation still approaching rest'
    return target,None
