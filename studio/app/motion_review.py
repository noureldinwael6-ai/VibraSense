"""Evidence-bound multi-attempt review using the installed Studio scientist."""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
from statistics import median
from . import storage
from .motion import fingerprint
from .m5.runtime import select_tools

def fact(label,value,unit=''):
    return dict(label=label,value=value,unit=unit)

def card(title,text,facts):
    return dict(title=title,text=text,facts=facts)

class MotionReview:
    origin='physical motion recordings • estimates only'
    gate='WITHHOLD_PHYSICAL_RESULT'
    question='Review repeatability, measurement problems and disagreement with simulated magnetic waveforms.'
    def __init__(self,eid):
        exp=storage.get_experiment(eid)
        attempts=[t for t in storage.list_trials(eid) if t['source']=='physical' and t['analysis'].get('motion')]
        if not attempts:
            raise ValueError('No continuous recordings in this experiment.')
        verified=[]
        diagnostics=Counter()
        self.history=[]
        self.rows=[]
        for i,t in enumerate(attempts,1):
            m=t['analysis']['motion']
            f=t['features']
            row=dict(attempt=i,trial=t['id'],message=m['message'],usable=False)
            self.history.append(row)
            try:
                folder=Path(t['folder'])
                hashes=t['analysis'].get('input_sha256',{})
                if any(hashlib.sha256((folder/name).read_bytes()).hexdigest()!=hashes.get(name)
                       for name in ('raw.csv','metadata.json')):
                    raise ValueError()
                with (folder/'raw.csv').open(newline='') as file:
                    reader=csv.reader(file)
                    next(reader)
                    ticks=[list(map(int,x)) for x in reader]
                if not ticks or fingerprint(ticks)!=m.get('ticks_sha256'):
                    raise ValueError()
            except (OSError,ValueError,StopIteration,csv.Error):
                row['message']='Unverified raw file or interrupted attempt. Check the archive.'
                diagnostics[row['message']]+=1
                continue
            row.update(rest=m.get('rest_xyz'),hold=m.get('hold_xyz'),mm=m.get('measured_mm'),
                       temperature=t.get('temperature'),ticks_sha256=m['ticks_sha256'],usable=bool(m['usable']),release=m.get('release_s'),
                       frequency=f.get('frequency_hz'),decay=f.get('magnetic_decay_index_per_s'),
                       warnings=m.get('warnings',[]),virtual=m.get('virtual',{}))
            if not m['usable']:
                diagnostics[m['message']]+=1
                continue
            diagnostics.update(m['warnings'])
            verified.append(t)
            for v in m.get('virtual',{}).get('rows',[]):
                self.rows.append(dict(name=v['bank']+' #'+str(i),status='synthetic shape only',
                                      candidate_cP=v.get('nearest_cP'),range_cP=v.get('span_cP'),flags=[]))
        payload=json.dumps([eid,self.history],allow_nan=False,sort_keys=True).encode()
        self.ident=hashlib.sha256(payload).hexdigest()[:32]
        self.flags=['MOTION_ESTIMATES','SYNTHETIC_COMPARISON_ONLY']
        if diagnostics:
            self.flags.append('REVIEW_WARNINGS')
            self.flags.extend(reason[:110] for reason,_ in diagnostics.most_common(4))
        self.data=dict(reference_hashes=[self.ident])
        count=len(verified)
        target=exp['target_trials']
        facts=[fact('Saved',len(attempts)),fact('Descriptive traces',count),fact('Repeat target',target)]
        metrics=[]
        # Aggregate only under comparable recorded conditions. Unknown stroke or
        # temperature precludes pooling, but every attempt is still shown.
        mm=[t['analysis']['motion']['measured_mm'] for t in verified]
        temps=[t['temperature'] for t in verified]
        comparable=(count>1 and None not in mm and None not in temps and
                    max(mm)-min(mm)<=max(.25,.05*min(mm)) and max(temps)-min(temps)<=2)
        if comparable:
            for key,label,unit in [('frequency_hz','Frequency','Hz'),('magnetic_decay_index_per_s','Magnetic decay','1/s'),
                                   ('E5_signal_s','Magnetic E5','s')]:
                values=[t['features'][key] for t in verified if t['features'].get(key) is not None]
                if len(values)>1:
                    metrics.append(fact(label+' median, n='+str(len(values)),round(median(values),5),unit))
                    metrics.append(fact(label+' range',[round(min(values),5),round(max(values),5)],unit))
        errors=[fact(k,n,'attempts') for k,n in diagnostics.most_common()]
        scores=[r['rms'] for row in self.history if row['usable'] for r in row['virtual'].get('rows',[]) if 'rms' in r]
        matches=[r['candidate_cP'] for r in self.rows if r['candidate_cP'] is not None]
        comparisons=[fact('Waveform comparisons',len(scores)),fact('Virtual candidates',len(matches))]
        if scores:
            comparisons.append(fact('Median normalized RMS error',round(median(scores),4)))
        covered=sum(bool(sum(row['virtual'].get('coverage',{}).get('counts',{}).values()))
                    for row in self.history if row['usable'])
        comparisons.append(fact('Attempts near bottom-mounted V3 case conditions',covered))
        if matches:
            comparisons.append(fact('Span across synthetic candidates',[round(min(matches),4),round(max(matches),4)],'cP'))
        if exp.get('reference_cp'):
            comparisons.append(fact('Entered reference',exp['reference_cp'],'cP'))
        tips='Review every release in the table. Repeat at the same measured mark and temperature.'
        if diagnostics:
            tips=diagnostics.most_common(1)[0][0]+' '+tips
        if count>=target:
            tips='Repeat target reached. Review the individual traces and check comparability before collecting more.'
        # The local runtime sends at most 19 method rows. All attempts are
        # represented in aggregate even in larger experiments.
        facts.extend([fact('Excluded or incomplete',len(attempts)-count),
                      fact('Warnings or exclusions',sum(diagnostics.values()))])
        self.tools={
          'validate_sensor_data':card('All continuous attempts','Saved separately from qualified calibration points.',facts),
          'estimate_damping':card('Repeatability','Per-trial estimates only. Pooling requires comparable strokes and temperatures.' if not metrics
                                   else 'These describe the measured field. Agreement does not establish accuracy.',metrics),
          'estimate_viscosity':card('Virtual comparison','Closest synthetic shapes cannot establish a fluid identity or measured viscosity.',comparisons),
          'diagnose_measurement_errors':card('Quality checks','All recorded warnings and exclusions.' if errors else 'No recorded warnings.',errors),
          'recommend_next_experiment':card('Next step',tips,[]),
          'calculate_uncertainty':card('Interpretation','Ranges show observed spread only. A single trace cannot show repeatability.',metrics),
          'retrieve_reference':dict(card('Evidence','Local saved attempts only.',[]),sources=[])
        }
    def call(self,name):
        return self.tools[name]

def review_stream(eid,local,compact=False):
    review=MotionReview(eid)
    async def stream():
        def line(item):
            return json.dumps(item,allow_nan=False)+'\n'
        cards={k:v for k,v in review.tools.items() if k not in ('calculate_uncertainty','retrieve_reference')}
        yield line(dict(event='report',id=review.ident,cards=cards,history=review.history))
        if local:
            async for event in select_tools(review,review.ident,'',compact=compact):
                yield line(event)
    return stream()
