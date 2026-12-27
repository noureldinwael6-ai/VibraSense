"""Optional historical starting frequency for one diagnostic magnetic fit."""
import csv
import math

from . import historical_comparison as comparison, science, selection
from .m3 import repository

VERSION = 'M8.6A-initialization-1'
MODEL = 'Damped sinusoid'
SCOPE = ('Only the starting frequency can come from history. The selected release supplies every fit row, '
         'bound and validation check. This diagnostic cannot establish mechanical damping or viscosity.')


def _historical_start(current, quick, ordinary, historical, comparison_id):
    """Rebuild the reviewed pair on the server. Never take a numeric seed from the client."""
    if not historical:
        return None,None,'No historical start requested.'
    if historical==current['evidence']['source_id']:
        return None,None,'The same release cannot supply independent historical evidence.'
    if not comparison_id:
        return None,None,'Review this pair before using a historical start.'
    try:
        pair = comparison.compare_selected(current,historical)
    except (OSError,ValueError,KeyError,TypeError,IndexError,OverflowError,StopIteration,csv.Error):
        return None,None,'Historical data are missing, damaged or could not be verified. Review the recording again.'
    if pair['comparison_id']!=comparison_id:
        return None,pair,'The reviewed evidence changed. Compare the recordings again.'
    if pair['limits'] or pair['conditions']['status']!='recorded conditions match':
        return None,pair,'The pair did not pass the comparison checks.'
    frequency = pair['historical']['observations']['frequency']
    row = next(r for r in pair['rows'] if r['key']=='frequency')
    value = frequency['value']
    if (row['difference'] is None or frequency['status']!='diagnostic' or frequency['unit']!='Hz'
            or value is None or not math.isfinite(value) or value<=0):
        return None,pair,'Both recordings must support magnetic frequency in Hz.'
    if quick['coordinate']!='weighted' or quick['selected']!='Observed turns':
        return None,pair,'Use the ordinary start for alternative coordinates or spectral timing.'
    if abs(value-ordinary)>selection.LIMITS['max_disagreement']*ordinary:
        return None,pair,'The historical frequency is outside the selected release’s timing tolerance.'
    return value,pair,'The reviewed pair matches and its observed magnetic frequencies agree within the timing tolerance.'


def fit(eid, trial, historical=None, comparison_id=None):
    """Always determine eligibility and support on the selected release before consulting history."""
    current,report,series = comparison.load_recording(trial,eid)
    quick = report['selection'] = selection.quick(report,series)
    pair = candidate = window = ordinary = start = None
    mode = 'withheld'
    reason = 'No eligible damped sinusoid on the selected release. '+quick['reason']
    if quick['refinement']==MODEL:
        chosen = next(c for c in quick['candidates'] if c['status']=='selected')
        ordinary = chosen['frequency_hz']
        value,pair,reason = _historical_start(current,quick,ordinary,historical,comparison_id)
        mode = 'ordinary' if value is None else 'historical'
        start = ordinary if value is None else value
        window = dict(source_id=trial,start=quick['start'],stop=quick['stop'],rows=quick['stop']-quick['start'])
        refined = selection.refine(report,series,initial_frequency_hz=value)
        candidate = refined['candidates'][-1]

    previous = pair['historical'] if pair else None
    result = science.safe_json(dict(
        version=VERSION,model=MODEL,qualified=False,automatic_calibration=False,scope=SCOPE,
        current=current,historical=previous,requested_source=historical,reviewed_comparison_id=comparison_id,
        comparison_id=pair['comparison_id'] if pair else None,conditions=pair['conditions'] if pair else None,
        limits=pair['limits'] if pair else [],selection_version=quick['version'],coordinate=quick['coordinate'],
        quick_method=quick['selected'],window=window,candidate=candidate,
        initialization=dict(mode=mode,reason=reason,unit='Hz',value=start,ordinary_hz=ordinary,
                            source_id=historical if mode=='historical' else trial if mode=='ordinary' else None,
                            max_relative_difference=selection.LIMITS['max_disagreement'])))
    return dict(result,fit_id=repository.identifier(result))
