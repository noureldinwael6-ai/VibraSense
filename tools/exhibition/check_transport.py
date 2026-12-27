"""Recreate Study 38's 624 slow transports against the native Windows solver."""
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"studio"))
from app.exhibition.families import challenge
from app.exhibition.wave import compete


def verify(table):
    with table.open(encoding="utf-8-sig") as f:
        rows=[q for q in csv.DictReader(f) if q["kind"]=="transport slow"]
    panels=defaultdict(set)
    for row in rows:
        panel,index=divmod(int(row["index"]),30)
        panels[panel].add(index)
    results={}
    for panel,indices in panels.items():
        for info,traces in challenge(panel,indices):
            passed=compete([v[1] for v in traces],[1250,2550,3800])
            results[panel*30+info["trial"]]=passed
    print("Slow controls",len(results),Counter(bool(v[-1]) for v in results.values()),flush=True)
    assert len(results)==len(rows)==624
    for row in rows:
        verdict=results[int(row["index"])]
        assert tuple(map(bool,verdict))==tuple(row[k]=="True" for k in ("fit","rest","old","new")),row


if __name__=="__main__":
    verify(Path(sys.argv[1])/"research/VibraSense_Inverse/study38/controls.csv")
