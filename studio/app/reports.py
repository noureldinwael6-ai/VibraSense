"""M6 repeatability groups and portable, evidence-bound experiment reports."""
import csv
import hashlib
from html import escape
import io
import json
import math
import statistics

VERSION = 'M6.1'
METRICS = {
    'period_s': ('Period', 's'),
    'frequency_hz': ('Frequency', 'Hz'),
    'magnetic_decay_index_per_s': ('Magnetic decay D', 's⁻¹'),
    'E5_signal_s': ('Normalized E5', 's'),
    'sample_rate_hz': ('Fresh sample rate', 'Hz'),
}
LIMITATION = ('D and E5 describe the magnetic response. Repeatability describes variation between releases. '
              'Physical viscosity is withheld here. Review an independently validated revision in Calibration hub.')
SOURCE = ('VibraSense Studio acquisition and quality checks (app/acquisition.py), FINAL 4.0 magnetic '
          'diagnostics (engines/v4) and experiment feature processing (app/science.py). '
          'See VibraSense Full Report, pp. 5–12, for the observation and apparatus context.')


def finite(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


def statistics_for(trials):
    stats = {}
    for key, (label, unit) in METRICS.items():
        values = [t['features'].get(key) for t in trials]
        values = [v for v in values if finite(v)]
        if not values:
            continue
        avg = statistics.mean(values)
        sd = statistics.stdev(values) if len(values) > 1 else None
        cv = sd / abs(avg) * 100 if sd is not None and avg else None
        stats[key] = dict(label=label, unit=unit, n=len(values), mean=avg, sd=sd, cv_percent=cv,
                          repeatability_sem=sd/math.sqrt(len(values)) if sd is not None else None)
    return stats


def disposition(t):
    a = t['analysis']
    if not t['features'].get('fatal'):
        if t['source'] == 'physical' and t['accepted'] and a.get('automated_quality_passed', True):
            return 'Physical · accepted'
        if t['source'] == 'demo' and a.get('practice_passed', a.get('automated_quality_passed')):
            return 'Demo · practice'
    return 'Excluded'


def completion(exp, trials):
    """Use only like-for-like records. Unverified historical conditions stay separate."""
    meta = exp['metadata']
    condition = meta.get('condition') or {}
    planned = meta.get('release_mm')
    groups = []
    for t in trials:
        status = disposition(t)
        if status == 'Excluded':
            continue
        analysis = t['analysis']
        stroke = t['features'].get('measured_release_mm')
        temp = t.get('temperature')
        if t['source'] == 'demo':
            temp = analysis.get('temperature_before_c')
        compatible = (condition.get('source') == t['source'] and condition.get('apparatus')
                      and analysis.get('method') == exp['method'] and analysis.get('quality_version')
                      and finite(planned) and finite(stroke) and abs(planned-stroke) <= max(.25, .05*planned)
                      and (finite(temp) or exp['kind'] == 'air'))
        key = (status, analysis.get('quality_version'), finite(temp), None if compatible else t['id'])
        row = next((g for g in groups if g['key'] == key and
                    (not finite(temp) or max(g['temperatures']+[temp])-min(g['temperatures']+[temp]) <= 2)), None)
        if row is None:
            row = dict(key=key, label=status, quality=analysis.get('quality_version'),
                       trials=[], temperatures=[], comparable=bool(compatible))
            groups.append(row)
        row['trials'].append(t)
        if finite(temp):
            row['temperatures'].append(temp)
    for group in groups:
        items = group.pop('trials')
        group.pop('key')
        temps = group.pop('temperatures')
        group['temperature_range_c'] = [min(temps), max(temps)] if temps else None
        group['trial_ids'] = [t['id'] for t in items]
        group['statistics'] = statistics_for(items)
    return dict(version=VERSION, groups=groups, limitation=LIMITATION, scientific_source=SOURCE,
                status='withheld', model_revision=None,
                physical_validation='No physical viscosity determination in this capture report',
                viscosity_cP=None)


def experiment_report(eid):
    """Re-evaluate on read with the active model. Never save a decision or promote a trial."""
    from . import science
    summary = science.summarize_experiment(eid)
    exp, report = summary['experiment'], summary['completion']
    if exp.get("metadata",{}).get("exhibition"):
        from .exhibition.session import history
        summary["exhibition"]=history(eid)
    if exp['apparatus'].startswith('rig-'):
        from . import geometry
        from .m3.repository import setup
        try:
            rig = setup(exp['apparatus'])
            p = rig.get('placement')
            report['geometry'] = geometry.describe(p)
            if p:
                report['placement'] = p
                report['geometry'] += (f" · vessel ID {rig['vessel_mm']:g} mm · fill {rig['fill_mm']:g} mm"
                                       f" · travel −{p['up_limit_mm']:.4g} to +{p['down_limit_mm']:.4g} mm")
        except ValueError:
            report['geometry'] = 'Setup identity could not be verified.'
    if exp['kind'] not in ('unknown', 'blind') or not summary['complete']:
        return summary
    groups = report['groups']
    if (len(groups) != 1 or not groups[0]['comparable'] or
            groups[0]['label'] != 'Physical · accepted'):
        report['limitation'] = 'Repeat with one verified setup, temperature range, stroke and quality version.'
        return summary
    try:
        result = science.infer_empirical(eid)
    except (ValueError, ArithmeticError, KeyError, TypeError):
        report['limitation'] = 'Unable to verify the active model. Review its inputs in Calibration hub.'
        return summary
    revision = result.get('revision') or result.get('model_id') or result.get('model')
    report['model_revision'] = revision
    mu = result.get('dynamic_viscosity_cP')
    if result.get('status') != 'CALIBRATED_ESTIMATE' or not revision or not finite(mu) or mu <= 0:
        report['limitation'] = result.get('message') or result.get('reason') or LIMITATION
        return summary
    report.update(status='empirical estimate', viscosity_cP=mu,
                  kinematic_cSt=result.get('kinematic_viscosity_cSt'),
                  indicative_error_fraction=result.get('indicative_error_fraction'),
                  physical_validation='Active empirical model passed its in-scope software checks.',
                  limitation='Conditional estimate for this setup and calibration domain. Independent bench '
                             'verification is required to establish physical accuracy.',
                  scientific_source=SOURCE + ' Active empirical revision via app/science.py and Calibration hub.')
    return summary


def table(rows):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    for row in rows:
        writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(('=', '+', '-', '@'))
                         else v for v in row])
    return stream.getvalue().encode('utf-8-sig')


def display(number):
    return f'{number:.6g}' if finite(number) else '—'


def write_reports(archive, summary):
    """Bind the report to the bytes already staged in this ZIP, including incomplete archives."""
    exp = summary['experiment']
    report = summary['completion']
    files = set(archive.namelist())
    feature_rows = [['sample_id', 'trial_id', 'source', 'decision', 'method', 'quality_version',
                     'temperature_c', 'stroke_mm', *METRICS, 'raw_path', 'raw_sha256', 'processed_path',
                     'processed_sha256', 'reason']]
    repeat_rows = [['sample_id', 'group', 'source', 'quality_version', 'trial_ids', 'metric', 'unit',
                    'n', 'mean', 'sample_sd', 'cv_percent']]
    html = ['<!doctype html><html lang="en"><meta charset="utf-8"><title>VibraSense release report</title>',
            '<style>body{font:16px system-ui;color:#153944;max-width:1050px;margin:3em auto;padding:1em;'
            'overflow-wrap:anywhere}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #abc;'
            'padding:7px;text-align:left}tr{break-inside:avoid}h2{color:#106861}</style>',
            f'<h1>{escape(exp["label"])} · release report</h1>',
            f'<p>VibraSense {VERSION} · {escape(exp["kind"])} · {escape(exp["method"])} · '
            f'{display(exp["density"])} kg/m³ · {escape(exp["created"])}</p>',
            f'<p>Sample {escape(exp["id"])} · apparatus {escape(exp["apparatus"])}</p>',
            f'<p>{escape(report.get("geometry","Sensor placement unverified"))}</p>',
            f'<p>{summary["attempts"]} attempts · {summary["accepted"]} accepted physical · '
            f'{summary["practice_completed"]} practice · target {summary["target"]}</p>',
            f'<p>Viscosity · {escape(report["status"])} · {display(report["viscosity_cP"])} cP · '
            f'{display(report.get("kinematic_cSt"))} cSt</p>',
            f'<p>Revision {escape(report["model_revision"] or "unavailable")} · '
            f'{escape(report["physical_validation"])}</p><p>{escape(report["limitation"])}</p>']
    if exp.get('reference_cp') is not None:
        html.append(f'<p>Entered standard {display(exp["reference_cp"])} cP · {escape(exp.get("reference_source") or "")}</p>')
    for i, group in enumerate(report['groups'], 1):
        html.append(f'<h2>{group["label"]} · group {i}</h2>')
        if not group['comparable']:
            html.append('<p>Condition evidence incomplete. This release is shown separately.</p>')
        html.append('<table><tr><th>Feature</th><th>n</th><th>Mean</th><th>Sample SD</th><th>CV (%)</th></tr>')
        for key, stat in group['statistics'].items():
            repeat_rows.append([exp['id'], i, group['label'], group['quality'], ' '.join(group['trial_ids']),
                                key, stat['unit'], stat['n'], stat['mean'], stat['sd'], stat['cv_percent']])
            html.append(f'<tr><td>{stat["label"]} ({stat["unit"]})</td><td>{stat["n"]}</td>'
                        f'<td>{display(stat["mean"])}</td><td>{display(stat["sd"])}</td>'
                        f'<td>{display(stat["cv_percent"])}</td></tr>')
        html.append('</table>')
    html.append('<h2>Attempt record</h2><p>Trial features are derived. Original signed axis counts and '
                'validity flags are in raw.csv. See trial_features.csv for the exported file hashes.</p>')
    for number, t in enumerate(summary['trials'], 1):
        evidence = {}
        values = []
        for name in ('raw.csv', 'analysis.json'):
            path = t['id'] + '/' + name
            digest = hashlib.sha256(archive.read(path)).hexdigest() if path in files else None
            evidence[name] = dict(path=path, sha256=digest)
            values.extend([path, digest])
        t['exported_evidence'] = evidence
        a, f = t['analysis'], t['features']
        feature_rows.append([exp['id'], t['id'], t['source'], disposition(t), a.get('method'),
                             a.get('quality_version'), t.get('temperature'), f.get('measured_release_mm'),
                             *(f.get(k) for k in METRICS), *values, t['reason']])
        html.append(f'<h3>Trial {number} · {escape(t["source"])} · {disposition(t)}</h3>'
                    f'<p>{escape(t["id"])} · {escape(a.get("quality_version") or "Version unavailable")} · '
                    f'{display(t["temperature"])} °C · {display(f.get("measured_release_mm"))} mm</p>'
                    f'<p>{escape(t["reason"] or "")}</p>')
        ruler=f.get('ruler')
        if ruler and f.get('distance_mode_status')=='POSITION_TRACKING':
            low,high=ruler['applicable_mm']
            group=ruler['training_session']
            html.append(f'<p>Calibrated displacement from equilibrium, positive down. '
                        f'Ruler at capture {escape(ruler["revision"])} · {escape(group["date"])} '
                        f'{escape(group["name"])} · checked {display(low)} to {display(high)} mm · '
                        f'uncertainty screen {display(ruler["uncertainty_mm"])} mm. No extrapolation.</p>'
                        f'<p>Peak-to-peak {display(f.get("calibrated_z_peak_to_peak_mm"))} mm · '
                        f'filtered speed estimate (99th percentile) {display(f.get("peak_velocity_m_s"))} m/s.</p>')
        else:
            html.append('<p>Magnetic motion only. Signed displacement and velocity withheld.</p>')
        for name, entry in evidence.items():
            if not entry['sha256']:
                html.append(f'<p>Missing evidence file · {name}</p>')
    for failed in summary['incomplete_transfers']:
        html.append(f'<p>Incomplete transfer · {escape(failed["reason"])}</p>')
    html.append(f'<h2>Scientific source</h2><p>{escape(report["scientific_source"])}</p></html>')
    result_rows = [['sample_id', 'report_version', 'status', 'model_revision', 'dynamic_cP', 'kinematic_cSt',
                    'indicative_error_fraction', 'physical_validation', 'limitations', 'scientific_source'],
                   [exp['id'], VERSION, report['status'], report['model_revision'], report['viscosity_cP'],
                    report.get('kinematic_cSt'), report.get('indicative_error_fraction'),
                    report['physical_validation'], report['limitation'], report['scientific_source']]]
    checks=[['trial_id','source','accepted_physical','temperature_C','D_magnetic_proxy_per_s',
             'FINAL4_observed_decay_per_s','absolute_difference_per_s','exclusion_reason']]
    for t in summary['trials']:
        f=t['features']
        d=f.get('magnetic_decay_index_per_s')
        alt=(f.get('final4') or {}).get('observed_decay_index_per_s')
        diff=abs(d-alt) if finite(d) and finite(alt) else None
        checks.append([t['id'],t['source'],int(bool(t['accepted'] and t['source']=='physical')),
                       t.get('temperature'),d,alt,diff,t.get('reason') if not t['accepted'] else ''])
    archive.writestr('decay_comparison.csv',table(checks))
    archive.writestr('result.csv', table(result_rows))
    from .bench.service import include
    include(archive,summary)
    if "exhibition" in summary:
        events=summary["exhibition"]
        p=next((v["record"] for v in events if v["action"]=="lock"),{})
        ref=next((v["record"] for v in events if v["action"]=="reference"),{})
        archive.writestr("exhibition.json",json.dumps(events,allow_nan=False,indent=2))
        if exp["metadata"].get("studio"):
            from .exhibition.direct import damping, reassess, ranked_models
            notes={ev["token"]:ev["record"] for ev in events if ev["action"]=="review"}
            info=[["trial","name","temperature_C","damping","beta_per_s","ratio","frequency_Hz",
                   "release_s","equilibrium_counts","stretch_counts","review"]]
            for i,t in enumerate(summary["trials"],1):
                r=notes.get(t["id"],{})
                d=damping(t["analysis"])
                name=r.get("confirmation",{}).get("trial_name") or f'{exp["label"]} · {i:02}'
                info.append([t["id"],name,t.get("temperature"),d.get("label"),d.get("beta_per_s"),
                    d.get("ratio"),d.get("damped_hz"),r.get("release_s"),r.get("rest"),r.get("hold"),
                    (" | ".join(r["reasons"]) or "Eligible") if r else "Pending"])
            archive.writestr("direct_releases.csv",table(info))
            original=p
            updated=reassess(exp,p,list(notes.values()),summary["trials"])
            if updated:
                archive.writestr("direct_reanalysis.json",json.dumps(updated,allow_nan=False,indent=2))
                p=updated
            local=(p.get("direct") or {}).get("axial")
            if local:
                fields=[["trial_id","offset_s","beta_per_s","midpoint_Hz","R2","window_cP","release_cP","release_cSt"]]
                for tid,release in zip(p["trials"],local["releases"],strict=True):
                    for win in release["windows"]:
                        fields.append([tid,win["offset_s"],win["beta"],win["hz"],win["r2"],win["cp"],release["cp"],release["cst"]])
                archive.writestr("axial_windows.csv",table(fields))
                html.insert(1,"<p>"+escape(" ".join(local["warnings"]))+"</p>")
            if updated:
                html.insert(1,"<p>Updated comparison from the original releases. The original decision is preserved in exhibition.json.</p>")
            models=[["method","role","dynamic_cP","kinematic_cSt","density_kg_m3","temperature_C","rank","absolute_difference_pct"]]
            nearest=(p.get("direct") or {}).get("nearest")
            if nearest:
                models.append([nearest["name"],"Nearest real calibration",nearest["cp"],nearest["cst"],
                               nearest["density_kg_m3"],nearest["temperature_c"],None,None])
            for item in ranked_models(p):
                models.append([item["name"],item["kind"],item["cp"],item["cst"],exp["density"],
                               p.get("temperature_c"),item.get("rank"),item.get("difference_pct")])
            archive.writestr("direct_models.csv",table(models))
            html.insert(1,"<section><h2>Real calibration and model comparison</h2><p>The calibration retains its original temperature and density. Model cSt uses sample density. Ranking is by absolute percentage difference in cP from the calibration. Agreement cannot establish accuracy or sample identity.</p><table>"+
                "".join("<tr>"+"".join("<td>"+escape(v if isinstance(v,str) else display(v))+"</td>" for v in row)+"</tr>" for row in models)+
                "</table><p>"+escape((p.get("direct") or {}).get("reason","Awaiting the full group."))+"</p></section>")
            p=original
        keys=["version","research_cP","research_cSt","low_cP","high_cP","measured_cP","measured_cSt",
              "temperature_c","density_kg_m3","speed_m_s","reason","lock_hash"]
        archive.writestr("exhibition.csv",table([keys+["independent_reference_cP"],[p.get(k) for k in keys]+[ref.get("cp")]]))
        html.insert(2 if exp["metadata"].get("studio") else 1,"<section><h2>Exhibition · research only</h2><p>Dynamic "+display(p.get("research_cP"))+
                    " cP · Kinematic "+display(p.get("research_cSt"))+" cSt · Simulation band "+
                    display(p.get("low_cP"))+" to "+display(p.get("high_cP"))+" cP. Verified viscosity and speed unavailable.</p>"+
                    "<p>Separate reference "+display(ref.get("cp"))+" cP.</p></section>")
    archive.writestr('experiment_summary.json', json.dumps(summary, indent=2, allow_nan=False))
    archive.writestr('trial_features.csv', table(feature_rows))
    archive.writestr('repeatability.csv', table(repeat_rows))
    archive.writestr('report.html', '\n'.join(html))
