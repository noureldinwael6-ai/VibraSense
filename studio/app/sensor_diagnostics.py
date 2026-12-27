"""Read-only self-test. Keep STATUS, cached register snapshots and sealed runs distinct."""
import math

from . import magnetic, raw_recording


BUS_GUIDANCE = ('An electrical fault is only a possibility. Preserve pending data first. '
                'Check shared ground, supply stability, SDA GPIO21, SCL GPIO22 '
                'and the LCD bus levels before changing wiring.')


def _settings(check, code, title, cfg):
    if not cfg:
        check(code,title,'warning','No register snapshot was reported.',
              'Check the installed sensor and firmware separately.')
        return
    registers=cfg['registers']
    values=[]
    for address in ('0x0D','0x09','0x0A','0x0B'):
        value=registers[address]
        values.append(f'{address}=' + ('unavailable' if value is None else f'0x{value:02X}'))
    detail=', '.join(values)+'. '
    if cfg['odr_hz'] is not None:
        span=cfg['range_gauss']
        detail+=(f"QMC decoding gives {cfg['odr_hz']} Hz conversions, {cfg['sample_target_hz']} Hz sampling target, "
                 f"OSR {cfg['osr']}, {cfg['mode']}, " + (f'±{span} G.' if span else 'range unknown.'))
    if cfg['configuration_matches']:
        check(code,title,'pass',detail+' Compatible pattern only. Chip identity remains unverified.')
    elif None in registers.values():
        check(code,title,'warning',detail+' Incomplete register readback.',BUS_GUIDANCE)
    else:
        check(code,title,'fail',detail+' Register pattern differs from the expected profile.',
              'Preserve raw evidence. Verify the installed part and firmware before interpreting counts.')


def _boot(check, current):
    event=current['last_restart']
    boot=(current['identity'] or {}).get('boot_id')
    if event:
        signals=[]
        if event['banner']:
            signals.append('startup banner received')
        if event['observed'] is not None and event['previous']!=event['observed']:
            signals.append(f"boot ID changed from {event['previous']} to {event['observed']}")
        detail=f"Last restart evidence at {event['detected_at']} — "+', '.join(signals)+'.'
        if current['connection_state']=='connected' and boot is not None:
            detail+=f' Current boot ID {boot}.'
        check('boot','Board restart','warning',detail+' Reset cause unknown.',
              'Check the remaining buffer. Repeat references taken before the restart.')
    elif current['connection_state']!='connected':
        check('boot','Board restart','warning','Current boot unavailable. A communication failure alone cannot establish a restart.')
    elif boot is None:
        check('boot','Board restart','warning','No boot ID reported. Only a startup banner can indicate a restart on this link.')
    else:
        check('boot','Board restart','pass',f'Boot ID {boot}. No restart detected since connection.')


def _number(value, scale, unit):
    if value is None:
        return 'unavailable'
    if not math.isfinite(value) or value<0:
        raise ValueError('Invalid recording timing')
    return f'{value*scale:.2f} {unit}'


def _count(n, label, plural=None):
    return f"{n} {label if n==1 else plural or label+'s'}"


def _recording(current):
    """Verify only on explicit self-test, outside the serial owner and state lock."""
    raw=current['raw']
    folder=raw_recording.directory(raw['boot_id'],raw['recording_id'])
    if not (folder/'metadata.sha256').is_file():
        raise ValueError('No seal')
    meta=raw_recording.verify(folder)
    expected=(raw['boot_id'],raw['recording_id'],current['port'],current['identity']['firmware'],raw['produced'])
    if (tuple(meta[key] for key in ('boot_id','recording_id','port','firmware','rows'))!=expected
            or not meta['transfer_complete'] or meta['end_reason']!=raw['reason']
            or str(raw['boot_id'])!=current['identity']['boot_id']):
        raise ValueError('Recording identity or transfer mismatch')

    checks=[]
    def add(*args):
        checks.append(args)
    title=f"Recording {raw['recording_id']}"
    cfg=meta['configuration']
    if meta['layout']=='EVID1':
        _settings(add,'recorded_settings',title+' · start settings',cfg)
    flags=meta['flag_counts']
    failed=sum(flags.get(key,0) for key in ('AXIS_IO_ERROR','STATUS_IO_ERROR','IO_ERROR'))
    if cfg:
        detail=(f"{_count(flags.get('STATUS_IO_ERROR',0),'status read error')}, "
                f"{_count(flags.get('AXIS_IO_ERROR',0),'incomplete axis read')}. "
                f"{_count(flags.get('CONFIG_UNVERIFIED',0),'row')} with unverified settings.")
    else:
        detail=f"{_count(failed,'read error')}. Legacy RAW1 cannot separate status and axis failures."
    add('recorded_io',title+' · I²C reads','warning' if failed or not meta['rows'] or flags.get('CONFIG_UNVERIFIED') else 'pass',
        detail,BUS_GUIDANCE if failed else 'Review the recording settings and raw flags.')

    timing=meta.get('sampling_timing') or {}
    breaks=timing.get('clock_discontinuities')
    ticks=timing.get('tick_hz') if not breaks else None
    fresh=timing.get('fresh_xyz_hz') if not breaks else None
    skipped=flags.get('SKIPPED_CONVERSION',0)
    rates=(f"{meta['fresh_rows']} of {meta['rows']} attempts returned fresh XYZ. "
           f"Observed sampling {_number(ticks,1,'Hz')}, fresh XYZ {_number(fresh,1,'Hz')}.")
    if skipped:
        rates+=f" {_count(skipped,'skip flag')}. Faster conversion than sampling can produce these flags. The missed count is unknown."
    if not meta['session_complete']:
        rates+=f" Run ended with {meta['end_reason']}."
    warn=skipped or fresh is None or meta['invalid_rows'] or not meta['session_complete']
    add('freshness',title+' · observed rates','warning' if warn else 'pass',rates,
        'Inspect the raw flags. Display polling and configured conversions cannot measure fresh XYZ throughput.')
    gaps=meta['timing_flags']
    detail=(f"{_count(gaps,'timing flag')}, {_count(meta['wraps'],'clock wrap')}. "
            f"Longest sampling interval {_number(timing.get('max_tick_gap_us'),.001,'ms')}, "
            f"longest fresh XYZ interval {_number(timing.get('max_fresh_gap_us'),.001,'ms')}.")
    if breaks:
        detail+=f" {_count(breaks,'clock discontinuity','clock discontinuities')}. Intervals are measured within segments only."
    add('gaps',title+' · timing','warning' if gaps or ticks is None else 'pass',detail,
        'Review the CSV timing column for intervals over 15 ms and clock breaks. A gap alone cannot establish a reset.')
    return checks


def add_checks(current, check):
    identity=current['identity'] or {}
    device=current['device'] or {}
    if current['demo'] or not current['connected']:
        check('qmc','Three-axis magnetometer','warning',
              'Synthetic signals only.' if current['demo'] else 'No connected sensor to check.')
        return
    _boot(check,current)
    if current['connection_state']!='connected':
        pending=(current['raw'] or {}).get('state') in ('LIVE','STOPPED')
        check('qmc','Three-axis magnetometer','warning','Live readings and settings unavailable.',
              'Keep power on and resume the pending transfer.' if pending else 'Wait for fresh telemetry and repeat this check.')
        return
    initial=identity.get('sensor_ok')
    ready=device.get('sensor_ok')
    check('initialization','Magnetometer initialization','fail' if not ready else 'pass' if initial else 'warning',
          'Firmware reported the sensor '+('ready' if initial else 'unavailable')+' at handshake and '
          +('ready' if ready else 'unavailable')+' on the latest status check.',
          'Verify the device at address 0x0D and inspect register readback. '+BUS_GUIDANCE)
    _settings(check,'settings','Connection · cached settings',identity.get('magnetometer'))
    state=current['sensor_state']
    if state=='ready':
        strong=magnetic.strong(device['xyz'])
        check('qmc','Live magnetic sample','warning' if strong else 'pass',
              'Fresh XYZ at or above the 18,000-count advisory. Raw recording remains available.' if strong
              else 'Fresh signed XYZ below the 18,000-count advisory.',
              'Check field linearity across the full stroke before using a model.')
    elif state=='bus_error':
        check('qmc','Live magnetic sample','fail','Firmware reported an I²C read failure. XYZ unavailable.',BUS_GUIDANCE)
    elif state=='not_ready':
        check('qmc','Live magnetic sample','warning','No fresh conversion on this attempt.',
              'Repeat the check and inspect fresh XYZ in a saved recording.')
    elif state=='overflow_or_rail':
        check('qmc','Live magnetic sample','warning','Sample rejected for overflow, clipping or a digital rail.',
              'Inspect the retained axes and flags. Check the magnet path and sensor gap.')
    else:
        check('qmc','Live magnetic sample','fail','Sensor unavailable. No valid XYZ observation.')

    if (current['raw'] or {}).get('state')!='SAVED':
        check('freshness','Recording rates and gaps','warning','No saved run on this connection. Preview polling cannot establish sampling cadence.',
              'Use Sensors & distance to save a raw recording on a compatible board.')
        return
    try:
        checks=_recording(current)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
        check('recording','Recording evidence','warning','No matching verified recording. Rates and read counts withheld.',
              'Preserve the journal and check the recording identity, CSV and event seal.')
    else:
        for row in checks:
            check(*row)
