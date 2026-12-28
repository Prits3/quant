"""quant: audit feature availability, not strategy profitability. Python 3.10+."""
import argparse
import csv
import io
import json
import math
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

if sys.version_info < (3, 10):
    raise ImportError(f'quant needs Python 3.10 or newer; this is {sys.version.split()[0]}. '
                      'On macOS the built-in python3 is often older.')

VERSION = '0.10.0'
REQUIRED = ('decision_id', 'asset', 'feature', 'decision_time', 'available_time')
# Optional provenance columns. Absent or empty means unknown; nothing is filled in.
OPTIONAL = ('pipeline_id', 'run_id', 'stage', 'source', 'version', 'event_time', 'max_age_hours')
STAGES = ('training', 'validation', 'inference', 'backtest')
# What availability timestamps alone can never establish, whatever the outcome says.
NOT_ASSESSED = ('Train, validation and test separation',
                'Labels being available before the model was fitted',
                'Preprocessing fitted only on training data',
                'Survivorship bias',
                'Other forms of leakage or look-ahead',
                'Whether the supplied timestamps are true, or inputs missing from the file')
MAX_ROWS = 100000
MAX_CSV_BYTES = 10 * 1024 * 1024
# The command line and the Recorder audit your own files, so they accept much more than a browser upload.
LOCAL_MAX_ROWS = 1_000_000
LOCAL_MAX_BYTES = 200 * 1024 * 1024
TIMESTAMP = re.compile(r'(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2}(?:\.(\d+))?)?)'
                       r'([Zz]|[+-](?:[01]\d|2[0-3])(?::?[0-5]\d)?)', re.ASCII)
# code: (category, label, why it matters, what to verify, what remains unknown). Fixed text, not generated.
CHECKS = {
    'FUTURE_DATA': ('timing_violation', 'Arrived after the decision',
        'A backtest that uses this version gives the model information it did not have when it decided.',
        "This version's publication and ingestion records; which version was actually available at the decision.",
        'Whether an earlier version existed, what it said, and whether using it would change the result.'),
    'SAFETY_MARGIN': ('timing_violation', 'Inside the availability buffer',
        'A version that arrives too close to the decision may not have been usable after processing delays.',
        'Measured processing latency between ingestion and model input.',
        'Whether the pipeline really consumed this version before deciding.'),
    'UNKNOWN_AVAILABILITY': ('unassessable', 'Availability unknown',
        'Without an availability time, a late revision looks the same as a value that was known in time.',
        'Publication and ingestion records for this exact version. Leave it unknown if none exist.',
        'Whether this version was available at the decision at all.'),
    'INVALID_AVAILABLE_TIME': ('unassessable', 'Availability timestamp unreadable',
        'An ambiguous timestamp can be off by hours, enough to hide a late arrival.',
        'The source record; correct the export to ISO 8601 with Z or an offset.',
        'The true instant of availability.'),
    'INVALID_DECISION_TIME': ('unassessable', 'Decision timestamp unreadable',
        'Without a reliable decision cutoff, nothing can be judged early or late.',
        'The decision log; correct the export to ISO 8601 with Z or an offset.',
        'The true decision cutoff.'),
    'INVALID_ROW': ('other_review', 'Malformed CSV row',
        'Shifted or missing fields can attach a timestamp or value to the wrong column.',
        'Quoting and delimiters in the export.',
        'Whether the other fields on this row were read as intended.'),
    'MISSING_IDENTITY': ('other_review', 'Missing identity',
        'A row that cannot be traced to a decision, asset and feature cannot be checked against source records.',
        'The identifier in the source system.',
        'Which decision, asset or feature this row belongs to.'),
    'STALE_DATA': ('other_review', 'Older than freshness threshold',
        'An unexpectedly old input can mean a stalled feed or a join that picked the wrong version.',
        'The expected update schedule of this feed and the version-selection rule.',
        'Whether this age is normal for the feed. Age since availability is not age of the observation.'),
    'DUPLICATE_SELECTION': ('other_review', 'Feature selected more than once',
        'If an evaluation picks a different duplicate than the model used, its inputs do not match history.',
        'Which version the model actually consumed; compare both rows.',
        'Which of the rows is the real input.'),
    'INCONSISTENT_DECISION_TIME': ('other_review', 'Conflicting decision times',
        'A later cutoff for one feature can let information in that the other features could not have had.',
        'The real decision cutoff for this decision and asset.',
        'Which cutoff is correct.'),
}
CATEGORIES = ('timing_violation', 'unassessable', 'other_review')
CSV_COLUMNS = ('dataset', 'source_row', 'decision_id', 'asset', 'feature', 'decision_time',
               'available_time', 'difference_seconds', 'finding_code', 'category',
               'explanation', 'review_action', 'max_age_hours', 'safety_seconds')


class SettingError(ValueError):
    """Invalid audit setting; field names the control that needs attention."""
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


def timestamp(value):
    value = (value or '').strip()
    match = TIMESTAMP.fullmatch(value)
    if not match:
        raise ValueError('Use ISO 8601 with Z or an explicit offset; naive timestamps are ambiguous.')
    date, clock, fraction, zone = match.groups()
    if fraction:
        if fraction[6:].strip('0'):
            raise ValueError('Precision finer than microseconds is not supported.')
        clock = clock[:8] + '.' + fraction[:6].ljust(6, '0')
    if zone in 'Zz':
        zone = '+00:00'
    else:
        digits = zone[1:].replace(':', '').ljust(4, '0')
        zone = f'{zone[0]}{digits[:2]}:{digits[2:]}'
    try:
        return datetime.fromisoformat(f'{date}T{clock}{zone}').astimezone(timezone.utc)
    except OverflowError as exc:
        raise ValueError('Timestamp is outside the supported date range.') from exc


def duration(seconds):
    """Exact, readable duration, e.g. 7200 -> '2 hours'."""
    micros = round(abs(seconds) * 1_000_000)
    hours, micros = divmod(micros, 3_600_000_000)
    minutes, micros = divmod(micros, 60_000_000)
    value = micros / 1_000_000
    value = int(value) if value.is_integer() else f'{value:.6f}'.rstrip('0')
    parts = [(n, unit) for n, unit in ((hours, 'hour'), (minutes, 'minute'), (value, 'second')) if n]
    return ' '.join(f'{n} {unit}{"" if n == 1 else "s"}' for n, unit in parts or [(0, 'second')])


def number(value, field, name, allow_zero):
    try:
        if isinstance(value, bool):
            raise ValueError
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise SettingError(field, f'{name} must be a number.') from None
    if not math.isfinite(result) or result < 0 or (result == 0 and not allow_zero):
        kind = 'nonnegative' if allow_zero else 'positive'
        raise SettingError(field, f'{name} must be a {kind} finite number.')
    return result


def records(text):
    """Yield (starting line number, values) for every non-blank CSV record.

    Strict parsing: a stray quote must stop the audit, never silently absorb
    the rows that follow it.
    """
    reader = csv.reader(io.StringIO(text, newline=''), strict=True)
    start = 1
    try:
        for values in reader:
            if values:
                yield start, values
            start = reader.line_num + 1
    except csv.Error as exc:
        raise ValueError(f'Cannot parse CSV record starting at line {start}: {exc}. '
                         'Check for unbalanced quotes. No rows were audited.') from exc


def audit(text, max_age_hours=24, safety_seconds=0, dataset='', max_rows=MAX_ROWS, max_bytes=MAX_CSV_BYTES):
    """Audit selected feature rows, one row per decision/asset/feature.

    `text` is CSV with the REQUIRED columns and, optionally, the OPTIONAL ones.
    When pipeline_id, run_id or stage are present, rows are only compared with
    rows of the same pipeline, run and stage. For training or backtest rows,
    decision_time is the historical cutoff being simulated, not when the job ran.
    Returns a report dict; raises ValueError for input that cannot be audited.

    available_time must mean earliest actual availability in YOUR system for
    THIS version. Forecast target/event times may be in the future: allowed.
    Missing provenance is unknown, never a pass. No automatic data repair.
    """
    max_age_hours = number(max_age_hours, 'age', 'Freshness threshold (maximum age)', False)
    safety_seconds = number(safety_seconds, 'buffer', 'Availability buffer (safety margin)', True)
    if len(text) > max_bytes or len(text.encode('utf-8', 'replace')) > max_bytes:
        raise ValueError(f'CSV is larger than {max_bytes // (1024 * 1024)} MB.')
    rows = records(text.removeprefix('\ufeff'))
    _, headers = next(rows, (0, []))
    if len(set(headers)) != len(headers):
        raise ValueError('Duplicate column names are ambiguous.')
    missing = set(REQUIRED) - set(headers)
    if missing:
        raise ValueError('Missing columns: ' + ', '.join(sorted(missing)))
    findings, counts, category_rows = [], Counter(), Counter()
    seen, decision_times = {}, {}
    total = 0
    present = [k for k in OPTIONAL if k in headers]
    filled, distinct, odd_stage_rows = Counter(), {k: set() for k in ('pipeline_id', 'run_id', 'stage')}, 0
    for rowno, values in rows:
        total += 1
        if total > max_rows:
            raise ValueError(f'Limit is {max_rows:,} rows per audit.')
        row = dict(zip(headers, values))
        issues = []

        def flag(code, detail):
            counts[code] += 1
            issues.append({'code': code, 'category': CHECKS[code][0], 'detail': detail})

        if len(values) != len(headers):
            flag('INVALID_ROW', f'Row has {len(values)} fields; the header has {len(headers)}.')
        identity = tuple(row.get(k, '').strip() for k in ('decision_id', 'asset', 'feature'))
        scope = tuple(row.get(k, '').strip() for k in ('pipeline_id', 'run_id', 'stage'))
        for key in present:
            value = row.get(key, '').strip()
            if value:
                filled[key] += 1
                if key in distinct:
                    distinct[key].add(value)
        if row.get('stage', '').strip() and row['stage'].strip().lower() not in STAGES:
            odd_stage_rows += 1
        for key, value in zip(('decision_id', 'asset', 'feature'), identity):
            if not value:
                flag('MISSING_IDENTITY', f'{key} is empty.')
        limit, own = max_age_hours, row.get('max_age_hours', '').strip()
        if own.lower() == 'none':
            limit = None  # this feature has no freshness rule
        elif own:
            try:
                limit = number(own, 'age', 'max_age_hours', False)
            except SettingError:
                flag('INVALID_ROW', 'max_age_hours must be a positive number or "none"; the global threshold was used.')
        decision = available = None
        try:
            decision = timestamp(row.get('decision_time'))
        except ValueError as exc:
            flag('INVALID_DECISION_TIME', f'Decision time cannot be assessed. {exc}')
        if not row.get('available_time', '').strip():
            flag('UNKNOWN_AVAILABILITY', 'Cannot verify when this feature version became available.')
        else:
            try:
                available = timestamp(row['available_time'])
            except ValueError as exc:
                flag('INVALID_AVAILABLE_TIME', f'Availability cannot be assessed. {exc}')
        difference = None
        if decision is not None and available is not None:
            difference = (available - decision).total_seconds()
            if difference > 0:
                flag('FUTURE_DATA', f'Available {duration(difference)} after decision.')
            elif -difference < safety_seconds:
                when = f'{duration(difference)} before' if difference else 'at the same instant as the'
                flag('SAFETY_MARGIN', f'Available {when} decision; the buffer requires '
                                      f'at least {duration(safety_seconds)} before.')
            if limit is not None and -difference > limit * 3600:
                flag('STALE_DATA', f'Available {duration(difference)} before decision; '
                                   f'the freshness threshold is {limit:g} hours.')
        if all(identity):
            key = scope + identity
            if key in seen:
                flag('DUPLICATE_SELECTION', f'Same decision/asset/feature as CSV row {seen[key]}.')
            else:
                seen[key] = rowno
        dk = identity[:2]
        if all(dk) and decision is not None:
            first_time, first_row = decision_times.setdefault(scope + dk, (decision, rowno))
            if first_time != decision:
                flag('INCONSISTENT_DECISION_TIME',
                     f'Decision time differs from CSV row {first_row} for the same decision and asset.')
        if issues:
            category_rows.update({i['category'] for i in issues})
            findings.append({'row': rowno, **{k: row.get(k, '') for k in REQUIRED},
                             'decision_time_utc': decision and decision.isoformat(),
                             'available_time_utc': available and available.isoformat(),
                             'difference_seconds': difference, 'issues': issues,
                             **({'provenance': {k: row.get(k, '') for k in present}} if present else {})})
    if not total:
        raise ValueError('CSV has no data rows.')
    if category_rows['timing_violation'] or category_rows['other_review']:
        outcome = 'issues_detected'
    elif category_rows['unassessable']:
        outcome = 'insufficient_metadata'
    else:
        outcome = 'no_listed_issue'
    return {'version': VERSION, 'dataset': dataset, 'outcome': outcome, 'rows': total,
            'flagged_rows': len(findings),
            'rows_without_detected_issues': total - len(findings),
            'category_rows': {c: category_rows[c] for c in CATEGORIES},
            'checks': dict(sorted(counts.items())),
            'settings': {'max_age_hours': max_age_hours, 'safety_seconds': safety_seconds},
            'provenance': {
                'fields': {k: {'column': k in present, 'rows_with_value': filled[k],
                               'rows_unknown': total - filled[k]} for k in OPTIONAL},
                **{name: sorted(distinct[k])[:20] for name, k in
                   (('pipelines', 'pipeline_id'), ('runs', 'run_id'), ('stages', 'stage'))},
                'unrecognized_stage_rows': odd_stage_rows},
            'not_assessed': list(NOT_ASSESSED),
            'checks_run': [{'code': code, 'label': check[1], 'findings': counts[code],
                            'active': code != 'SAFETY_MARGIN' or safety_seconds > 0}
                           for code, check in CHECKS.items()],
            # Explanatory text is stored once per report, not repeated on every finding.
            'reference': {code: dict(zip(('label', 'why', 'verify', 'unknown'), CHECKS[code][1:]))
                          for code in sorted(counts)},
            'limitations': ['Checks supplied timestamps only; does not establish their authenticity.',
                            'Does not detect training leakage, survivorship bias or all forms of look-ahead.',
                            'Freshness is based on availability age, not observation age or forecast horizon.',
                            'No findings means no listed issue detected, not a certified backtest.'],
            'findings': findings}


def spreadsheet_safe(value):
    """Stop spreadsheet software evaluating uploaded text as a formula."""
    text = str(value)
    if text.startswith(('\t', '\r', '\n')) or text.lstrip().startswith(tuple('=+-@＝＋－＠')):
        return "'" + text
    return text


def findings_csv(report):
    """All findings, one line per issue. Numbers we computed stay numeric."""
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    extra = [k for k in OPTIONAL if k != 'max_age_hours' and report['provenance']['fields'][k]['column']]
    writer.writerow(CSV_COLUMNS + tuple(extra))
    settings = report['settings']
    for f in report['findings']:
        difference = '' if f['difference_seconds'] is None else f['difference_seconds']
        for issue in f['issues']:
            writer.writerow([spreadsheet_safe(report['dataset']), f['row'],
                             *(spreadsheet_safe(f[k]) for k in REQUIRED), difference,
                             issue['code'], issue['category'], spreadsheet_safe(issue['detail']),
                             report['reference'][issue['code']]['verify'],
                             spreadsheet_safe(f.get('provenance', {}).get('max_age_hours') or settings['max_age_hours']),
                             settings['safety_seconds'],
                             *(spreadsheet_safe(f['provenance'][k]) for k in extra)])
    return out.getvalue()


def summarize(report, limit=10):
    """Readable, actionable text: what is wrong per feature, one example to open, and what to check."""
    outcome = {'no_listed_issue': 'No listed issue', 'insufficient_metadata': 'Cannot be assessed',
               'issues_detected': 'Issues detected'}[report['outcome']]
    lines = [f"{outcome}: {report['flagged_rows']:,} of {report['rows']:,} rows need review "
             f"({report['dataset'] or 'input'})."]
    groups = {}
    for finding in report['findings']:
        for issue in finding['issues']:
            groups.setdefault((issue['category'], issue['code'], finding['feature']), []).append(finding)
    ordered = sorted(groups.items(), key=lambda g: (CATEGORIES.index(g[0][0]), -len(g[1]), g[0]))
    for (_, code, feature), found in ordered[:limit]:
        late = [f['difference_seconds'] for f in found if (f['difference_seconds'] or 0) > 0]
        worst = f', worst {duration(max(late))} late' if code == 'FUTURE_DATA' else ''
        first = found[0]
        about = report['reference'][code]
        lines += ['', f"{code}  {feature or '(no feature)'}: {len(found):,} row{'' if len(found) == 1 else 's'}{worst}",
                  f"  e.g. CSV row {first['row']}, {first['asset']}, decision {first['decision_id']}",
                  f"  decided {first['decision_time'] or '(empty)'} / available {first['available_time'] or '(not recorded)'}",
                  f"  check: {about['verify']}"]
    if len(ordered) > limit:
        lines.append(f'\n... and {len(ordered) - limit} more groups in the full report.')
    lines += ['', 'This checks arrival times only, not training, profitability or other leakage.']
    return '\n'.join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                epilog='Exit status: 0 no listed issue, 1 findings, 2 invalid input or I/O error.')
    p.add_argument('csv', type=Path)
    p.add_argument('--max-age-hours', default=24, help='flag availability older than this (default: 24)')
    p.add_argument('--safety-seconds', default=0, help='required lead before decision (default: 0)')
    p.add_argument('--output', type=Path, help='write the JSON report here instead of stdout')
    p.add_argument('--csv-output', type=Path, help='also write the findings as CSV')
    p.add_argument('--summary', action='store_true', help='print readable findings instead of JSON')
    p.add_argument('--memo-output', type=Path, help='also write a shareable evidence memo (HTML)')
    args = p.parse_args(argv)
    try:
        for target in (args.output, args.csv_output, args.memo_output):
            if target and target.exists() and target.samefile(args.csv):
                raise ValueError('An output path points at the input file; refusing to overwrite it.')
        with args.csv.open('rb') as handle:
            raw = handle.read(LOCAL_MAX_BYTES + 4)
        if len(raw) > LOCAL_MAX_BYTES + 3:
            raise ValueError(f'CSV is larger than {LOCAL_MAX_BYTES // (1024 * 1024)} MB.')
        source = raw.decode('utf-8-sig')
        report = audit(source, args.max_age_hours, args.safety_seconds, args.csv.name,
                       LOCAL_MAX_ROWS, LOCAL_MAX_BYTES)
        result = json.dumps(report, indent=2)
        if args.csv_output:
            args.csv_output.write_text(findings_csv(report), encoding='utf-8', newline='')
        if args.memo_output:
            from memo import build_memo
            args.memo_output.write_text(build_memo(report, source), encoding='utf-8', newline='')
        if args.output:
            args.output.write_text(result + '\n', encoding='utf-8')
        if args.summary:
            print(summarize(report))
        elif not args.output:
            sys.stdout.write(result + '\n')
    except (ValueError, OSError) as exc:
        p.error(str(exc))
    return 1 if report['flagged_rows'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
