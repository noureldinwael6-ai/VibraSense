"""Separate capture integrity, evidence of sensor faults and model applicability."""
import struct

# Historical calibration/model envelope only. No chip-independent field cutoff exists.
ADVISORY = 18000


def strong(xyz):
    return any(x is not None and abs(x)>=ADVISORY for x in xyz)


def rail(xyz):
    return any(x in (-32768,32767) for x in xyz)


def describe(row, settings):
    """Decode one conversion attempt without substituting zero or a previous sample."""
    tick,x,y,z,flags,valid,*extra = row
    n = extra[0] if extra else (6 if valid in (1,3) else None)
    errors = []
    if n==254:
        errors.append('CONFIG_UNVERIFIED')
    elif n==255:
        errors.append('STATUS_IO_ERROR')
    elif valid==2:
        errors.append('AXIS_IO_ERROR' if extra else 'IO_ERROR')
    status = flags if n not in (254,255) and not (not extra and valid==2 and not flags) else None
    size = n if n in range(7) else 0
    xyz = tuple(v if size>=2*(i+1) else None for i,v in enumerate((x,y,z)))
    wire = struct.pack('<hhh',x,y,z)[:size].hex()
    if status is not None:
        if not status&1 or valid==0:
            errors.append('STALE')
        if status&2:
            errors.append('OVERFLOW')
        if status&4:
            errors.append('SKIPPED_CONVERSION')
    if rail(xyz):
        errors.append('DIGITAL_RAIL')
    if valid==3 and 'OVERFLOW' not in errors and not rail(xyz):
        errors.append('DEVICE_REJECTED')
    if strong(xyz):
        errors.append('STRONG_FIELD')
    if settings and not settings['configuration_matches'] and 'CONFIG_UNVERIFIED' not in errors:
        errors.append('CONFIG_UNVERIFIED')
    fresh = size==6 and valid==1 and status is not None and status&3==1 and not rail(xyz)
    usable = fresh and 'CONFIG_UNVERIFIED' not in errors
    # No RAW1 firmware provides an independently qualified physical field calibration.
    return dict(axes=xyz,status=status,axis_bytes=wire,flags=errors,fresh=bool(fresh),
                in_model_range=bool(usable and settings and not strong(xyz)))


class Plateau:
    """Flag a possible strong-field flat top with cross-axis motion for review only."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.runs=[None]*3

    def observe(self, info):
        if not info['fresh']:
            self.reset()
            return False
        suspect=False
        xyz=info['axes']
        for i,x in enumerate(xyz):
            run=self.runs[i]
            if run is None or x!=run[0][i]:
                self.runs[i]=[xyz,1]
            else:
                run[1]+=1
                if (abs(x)>=ADVISORY and run[1]>=4 and
                        max(abs(a-b) for a,b in zip(run[0],xyz))>=64):
                    suspect=True
        return suspect
