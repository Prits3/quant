"""Evidence memo: one shareable HTML page built from an audit report. No model, no network.

Every statement about the data links to the rows (or the source record) that support it.
All uploaded text is escaped before it reaches the page.
"""
import hashlib
from html import escape

from audit import CHECKS, records

LIST_LIMIT = 6          # bullets per section on the first page
DECISION_LIMIT = 8      # decisions in the summary table
EVIDENCE_LIMIT = 300    # rows in the appendix, most serious first

SECTIONS = (('timing_violation', 'late', 'These inputs arrived too late'),
            ('unassessable', 'unverified', 'These could not be verified'),
            ('other_review', 'check', 'Also check'))
STATUS = {'timing_violation': ('Do not rely yet', 'bad'), 'unassessable': ('Cannot verify', 'unknown'),
          'other_review': ('Check first', 'warn'), None: ('No listed issue', 'ok')}
# What new evidence would overturn or settle each kind of finding.
CHANGE = {
    'FUTURE_DATA': 'A record showing this exact version reached your system by the decision time. Otherwise, '
                   'recompute the historical result using only what had arrived.',
    'SAFETY_MARGIN': 'Measured latency showing the version reached the model before it decided.',
    'UNKNOWN_AVAILABILITY': 'A publication or ingestion record giving when this version arrived. It could '
                            'clear the input or show it was late.',
    'INVALID_AVAILABLE_TIME': 'A corrected availability timestamp with a timezone, taken from the source record.',
    'INVALID_DECISION_TIME': 'A corrected decision timestamp with a timezone, taken from the decision log.',
    'INVALID_ROW': 'A repaired export, audited again.',
    'MISSING_IDENTITY': 'The missing identifier, so the row can be traced to its source.',
    'STALE_DATA': 'The feed schedule showing this age is normal, or the newer version that should have been used.',
    'DUPLICATE_SELECTION': 'A record of which of the duplicate versions the model consumed.',
    'INCONSISTENT_DECISION_TIME': 'The one true cutoff for this decision, followed by a new audit.',
}
STYLE = '''
body{font:13px/1.45 system-ui,sans-serif;color:#17202e;background:#fff;max-width:820px;margin:24px auto;padding:0 20px}
h1{font-size:21px;margin:0}h2{font-size:14px;margin:16px 0 4px;border-bottom:1px solid #c9d2df;padding-bottom:2px}
p{margin:3px 0}ul{margin:3px 0;padding-left:18px}li{margin:2px 0}a{color:#0b5cad}
.sub{color:#56647a;font-size:12px}.verdict{border-left:5px solid #56647a;padding:6px 12px;margin:12px 0;font-size:15px}
.verdict.bad{border-color:#b3261e}.verdict.warn{border-color:#a86500}.verdict.unknown{border-color:#3b5b92}.verdict.ok{border-color:#1d7a63}
.bad-text{color:#b3261e}.warn-text{color:#8a5300}.unknown-text{color:#3b5b92}.ok-text{color:#1d7a63}
table{border-collapse:collapse;width:100%;font-size:12px}th,td{border:1px solid #c9d2df;padding:3px 6px;text-align:left;vertical-align:top;overflow-wrap:break-word}
.pair,.long{display:inline-block;margin-right:12px;max-width:100%}.pair{white-space:nowrap}.long{overflow-wrap:anywhere}.pair i,.long i{color:#56647a}
th{background:#eef2f7}.mono{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:11.5px}
.evidence{margin-top:28px}tr:target{background:#fff3c4}
@media print{body{margin:0;max-width:none;font-size:10.5px;line-height:1.35}h1{font-size:17px}h2{font-size:12px;margin:9px 0 3px}.verdict{font-size:12px;margin:7px 0}table,.sub,.mono{font-size:9.5px}li{margin:1px 0}.evidence{break-before:page;margin-top:0}a{color:inherit}}
'''


def text_of(value):
    return escape(str(value)) if str(value).strip() else '<i>(empty)</i>'


def plural(n, word, many=None):
    return f'{n:,} {word if n == 1 else many or word + "s"}'


def build_memo(report, source, prepared=''):
    """Return a self-contained HTML memo for one audit of `source` (the CSV text that was audited)."""
    parsed = records(source.removeprefix('\ufeff'))
    _, headers = next(parsed)
    rows = {number: dict(zip(headers, values)) for number, values in parsed}
    findings = {f['row']: f for f in report['findings']}

    def categories(number):
        return {i['category'] for i in findings.get(number, {}).get('issues', [])}

    def worst(numbers):
        found = set().union(*(categories(n) for n in numbers))
        return next((c for c, _, _ in SECTIONS if c in found), None)

    # Appendix rows, most serious first; only these can be linked to.
    rank = {c: i for i, (c, _, _) in enumerate(SECTIONS)}
    ordered = sorted(rows, key=lambda n: (min((rank[c] for c in categories(n)), default=3), n))
    shown = ordered[:EVIDENCE_LIMIT]
    linkable = set(shown)

    def refs(numbers, limit=8):
        numbers = sorted(numbers)
        links = [f'<a href="#row-{n}">row {n}</a>' for n in numbers if n in linkable][:limit]
        rest = len(numbers) - len(links)
        more = f' and {rest:,} more (<a href="#source">see the source file</a>)' if rest else ''
        return f'[{", ".join(links)}{more}]' if links else f'[<a href="#source">source file</a>]'

    by_category = {c: [n for n, f in findings.items() if c in categories(n)] for c, _, _ in SECTIONS}
    late, unverified, other = (by_category[c] for c, _, _ in SECTIONS)
    clean = [n for n in rows if n not in findings]

    overall = worst(rows)
    headline = {'timing_violation': 'Do not rely on this historical result yet.',
                'unassessable': 'This historical result cannot be verified yet.',
                'other_review': 'Check these points before relying on this historical result.',
                None: 'No listed issue was found. That does not show the decision was right.'}[overall]
    counts = []
    if late:
        counts.append(f'{plural(len(late), "input row")} arrived too late {refs(late)}')
    if unverified:
        counts.append(f'{plural(len(unverified), "input row")} could not be verified {refs(unverified)}')
    if other:
        counts.append(f'{plural(len(other), "input row")} {"needs" if len(other) == 1 else "need"} another look {refs(other)}')
    counts.append(f'{len(clean):,} of {plural(len(rows), "input row")} had no listed issue {refs(clean)}')

    decisions = {}
    for n, row in rows.items():
        scope = ' / '.join(v for v in (row.get(k, '').strip() for k in ('pipeline_id', 'run_id', 'stage')) if v)
        decisions.setdefault((row.get('decision_id', ''), row.get('asset', ''), scope), []).append(n)
    listed = sorted(decisions.items(), key=lambda kv: (rank.get(worst(kv[1]), 3), min(kv[1])))

    out = ['<!doctype html>', '<html lang="en"><head><meta charset="utf-8">',
           '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           f'<title>Evidence memo: {escape(report["dataset"] or "audit")}</title><style>{STYLE}</style></head><body>',
           '<h1>Why should you trust this decision?</h1>',
           f'<p class="sub">Evidence memo · <a href="#source">{text_of(report["dataset"] or "unnamed file")}</a> · '
           f'quant {escape(report["version"])}{f" · prepared {escape(prepared)}" if prepared else ""} · '
           'written by fixed rules, not AI</p>',
           f'<div class="verdict {STATUS[overall][1]}"><b>{headline}</b><ul>'
           + ''.join(f'<li>{c}</li>' for c in counts) + '</ul></div>',
           '<h2>The decisions</h2><table><tr><th>Decision</th><th>Asset</th><th>Decided at</th>'
           '<th>Inputs</th><th>Status</th></tr>']
    for (decision, asset, scope), numbers in listed[:DECISION_LIMIT]:
        times = sorted({rows[n].get('decision_time', '') for n in numbers})
        label, cls = STATUS[worst(numbers)]
        named = text_of(decision) + (f'<br><span class="sub">{escape(scope)}</span>' if scope else '')
        out.append(f'<tr><td>{named}</td><td>{text_of(asset)}</td>'
                   f'<td class="mono">{"<br>".join(text_of(t) for t in times[:3])}</td>'
                   f'<td>{len(numbers):,} {refs(numbers, 6)}</td><td class="{cls}-text"><b>{label}</b></td></tr>')
    out.append('</table>')
    if len(listed) > DECISION_LIMIT:
        out.append(f'<p class="sub">The {DECISION_LIMIT} most serious of {len(listed):,} decisions are shown.</p>')

    for category, anchor, title in SECTIONS:
        numbers = sorted(by_category[category])
        if not numbers:
            continue
        out.append(f'<h2 id="{anchor}">{title}</h2><ul>')
        for n in numbers[:LIST_LIMIT]:
            f = findings[n]
            detail = ' '.join(escape(i['detail']) for i in f['issues'] if i['category'] == category)
            out.append(f'<li><b>{text_of(f["feature"])}</b> for {text_of(f["asset"])}, decision '
                       f'{text_of(f["decision_id"])}: {detail} {refs([n])}</li>')
        out.append('</ul>')
        if len(numbers) > LIST_LIMIT:
            out.append(f'<p class="sub">And {len(numbers) - LIST_LIMIT:,} more: {refs(numbers[LIST_LIMIT:])}</p>')

    by_code = {code: sorted(n for n, f in findings.items() if any(i['code'] == code for i in f['issues']))
               for code in CHECKS}
    present = [code for code in CHECKS if by_code[code]]
    out.append('<h2>What to check, and what would change the conclusion</h2><ul>')
    out += [f'<li><b>{escape(CHECKS[c][1])}</b> {refs(by_code[c], 4)} Check: {escape(CHECKS[c][3])} '
            f'<i>Would change it:</i> {escape(CHANGE[c])}</li>' for c in present]
    if not present:
        out.append('<li>A source record that disagrees with a supplied timestamp, or an input the model used '
                   f'that is missing from the file, would change it. {refs(clean, 4)}</li>')
    out.append('</ul>')

    settings = report['settings']
    buffer = settings['safety_seconds']
    out += ['<h2>Assumptions this rests on</h2><ul>',
            '<li>Each <span class="mono">available_time</span> is when that exact version first reached your '
            'system. The audit cannot confirm this. <a href="#source">[source]</a></li>',
            '<li>The file lists every input the model used. A missing row cannot be detected. '
            '<a href="#source">[source]</a></li>',
            f'<li>An input more than {settings["max_age_hours"]:g} hours old is worth checking'
            + (' (unless its row sets another limit)' if 'max_age_hours' in headers else '') + ', and '
            + (f'inputs must arrive at least {buffer:g} seconds before the decision.' if buffer else
               'arriving at the decision instant counts as in time.') + ' <a href="#source">[settings]</a></li>',
            '</ul><h2>Missing information</h2><ul>']
    if unverified:
        out.append(f'<li>Usable timestamps for {plural(len(unverified), "input row")}. {refs(unverified)}</li>')
    out += ['<li>What was decided and why. The file records identifiers and times, not the reasoning, valuation '
            'or position. <a href="#source">[source]</a></li>',
            '<li>Whether the timestamps are authentic, and whether the result has other weaknesses such as '
            'training leakage or survivorship bias. <a href="#source">[source]</a></li>',
            '<li>Not checked: train/validation/test separation, whether labels were available before fitting, '
            'and whether preprocessing was fitted only on training data. <a href="#source">[source]</a></li></ul>']

    digest = hashlib.sha256(source.encode('utf-8', 'replace')).hexdigest()
    out += ['<h2 id="source">Source</h2>',
            f'<p>File {text_of(report["dataset"] or "unnamed")}, {plural(len(rows), "data row")}. '
            f'SHA-256 of the audited text: <span class="mono">{digest}</span></p>',
            f'<p>Columns: <span class="mono">{escape(", ".join(headers))}</span></p>',
            f'<p>Freshness threshold {settings["max_age_hours"]:g} h; availability buffer {buffer:g} s. '
            'Row numbers are the line where each record starts; the header is line 1.</p>',
            '<div class="evidence"><h2>Evidence: the rows as supplied</h2>']
    if len(rows) > len(shown):
        out.append(f'<p class="sub">{len(shown):,} of {len(rows):,} rows are reproduced, most serious first. '
                   'The source file has the rest.</p>')
    out.append('<table><tr><th>Row</th><th>Finding, then the row as supplied</th></tr>')
    for n in sorted(shown):
        issues = findings.get(n, {}).get('issues', [])
        notes = ' '.join(escape(i['detail']) for i in issues) or 'No listed issue.'
        cells = ' '.join(f'<span class="{"pair" if len(rows[n].get(h, "")) <= 40 else "long"}"><i>{escape(h)}</i> '
                         f'<span class="mono">{text_of(rows[n].get(h, ""))}</span></span>' for h in headers)
        out.append(f'<tr id="row-{n}"><th>{n}</th><td><b>{notes}</b><br>{cells}</td></tr>')
    out.append('</table></div></body></html>')
    return '\n'.join(out) + '\n'
