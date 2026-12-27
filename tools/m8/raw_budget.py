"""Compute a pessimistic wire envelope and historical cadence, never a bench claim."""
import csv
import json
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parents[2]
history={}
for name in ('water_batch1_last','water_batch1_fault','water_batch2_last'):
    with (ROOT/'studio/reference_data'/f'{name}.csv').open(newline='') as f:
        t=[int(row['t_ms']) for row in csv.DictReader(f)]
    dt=[b-a for a,b in zip(t,t[1:])]
    history[name]=dict(rows=len(t),span_ms=t[-1]-t[0],avg_hz=round(1000/statistics.mean(dt),3),
                       median_ms=statistics.median(dt),max_ms=max(dt),nonpositive=sum(d<=0 for d in dt))
m='4294967295'
req=len(f'VS5|{m}|RAW1|PULL|{m}|{m}|{m}|00000000\n')
header=len(f'VS5|{m}|RAW1|{m}|{m}|STOPPED|LIMIT|{m}|{m}||00000000\n')
rate=115200/10
budget={}
for n in (12,16,24):
    total=req+header+24*n
    margin=n/100-total/rate
    assert margin>.04
    budget[n]=dict(total_bytes=total,utilization_pct=round(100*total*100/n/rate,2),
                   available_ms_per_batch=round(1000*margin,2))
print(json.dumps(dict(source='local historical water exports, not current hardware',
                      historical=history,wire='115200 8N1, combined request and reply',
                      bytes_per_second=rate,pull_bytes=req,reply_overhead=header,
                      nominal_hz=100,retained_samples=3200,full_after_s_without_ack=32,
                      batch_budget=budget),indent=2))
