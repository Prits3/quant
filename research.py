#!/usr/bin/env python3
"""Check trading features for future-data dependency, then run bounded chronological experiments.

    python3 research.py demo                                       bundled synthetic examples
    python3 research.py register --adapter A.py --data D.csv       make it selectable in the app
    python3 research.py check --adapter A.py --data D.csv          future-data and availability checks
    python3 research.py experiment --run asof_runs/NAME            development folds only
    python3 research.py review --run asof_runs/NAME                model agents (costs money)
    python3 research.py finalize --run asof_runs/NAME              score the holdout once
    python3 research.py run --adapter A.py --data D.csv [--live]   all of the above

Your adapter is executed locally as ordinary Python with your permissions. Run only code you trust.
Exit status: 0 done with no change detected, 1 potential future-data dependency, 2 could not be assessed.
"""
import argparse
import csv
import io
import json
import os
import shlex
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import experiment as ex
import future_check as fc
from audit import VERSION, audit

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / 'examples' / 'research'
LIVE_BUDGET = 0.75
LIMITS = [
    'No change detected means none at the tested cutoffs, not that the code is free of look-ahead.',
    "Open-time bars are tested only if the adapter declares ROW_STAMP = 'open'. A wrong or missing declaration "
    'cannot be detected from the data.',
    'Columns already computed with future information look unchanged under truncation. The column warnings are '
    'heuristics: they miss weak or transformed leaks and can flag honest columns.',
    'A resampled or calendar-period value labelled at the start of its period changes when a cutoff falls inside the '
    'period. That is reported; check whether your decisions really use it before the period ends.',
    'Only removing later rows is tested: not revised values, survivorship, universe selection, or label leakage '
    'inside fit().',
    'No trading returns, costs or execution are simulated.',
]


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def shown(path):
    """A path relative to here, so reports can be shared without home-directory names."""
    return os.path.relpath(path)


def program():
    """How to call this program again from here, with the interpreter that has your packages."""
    python = shown(sys.executable) if sys.prefix != sys.base_prefix else 'python3'
    return [python, shown(__file__)]


def save(folder, run):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    run['next'] = next_action(run, shown(folder))
    run['report_markdown'] = markdown(run)
    temporary = folder / 'run.json.tmp'                      # the app may be reading run.json
    temporary.write_text(json.dumps(run, indent=1) + '\n', encoding='utf-8')
    temporary.replace(folder / 'run.json')
    (folder / 'report.md').write_text(run['report_markdown'], encoding='utf-8')


def load(folder):
    try:
        run = json.loads((Path(folder) / 'run.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise fc.CheckError(f'No readable run.json in {folder}. Run `check` first.') from None
    for key in ('adapter', 'data'):
        path = run['connect'][key]
        if not Path(path).is_file() or fc.sha256_file(path) != run['connect'][key + '_sha256']:
            raise fc.CheckError(f'The {key} file has moved or changed since the check. Run `check` again.')
    return run


def next_action(run, folder):
    status, me = run['check']['status'], ' '.join(map(shlex.quote, program()))
    if status != 'no_change_detected':
        return {'task': 'Fix the flagged computation, then check again' if status == 'potential_dependency'
                else 'Make the check assessable', 'command': run['check']['reproduce']}
    experiment = run.get('experiment')
    if not experiment or experiment['status'] != 'completed':
        return {'task': 'Run the development-period experiment', 'command': f'{me} experiment --run {folder}'}
    if not experiment.get('holdout'):
        return {'task': 'Freeze the chosen configuration and score the holdout once',
                'command': f'{me} finalize --run {folder}'}
    return {'task': 'Export the report', 'command': f'open {folder}/report.md'}


# ---- check -------------------------------------------------------------------------------------
def availability(adapter, data):
    if not callable(getattr(adapter, 'availability', None)):
        return {'status': 'not_assessed', 'reason': 'The adapter declares no availability metadata. The future-data '
                                                    'test does not need it.'}
    try:
        rows = list(adapter.availability(data))
        text = io.StringIO()
        writer = csv.DictWriter(text, list(dict.fromkeys(k for r in rows for k in r)))
        writer.writeheader()
        writer.writerows(rows)
        report = audit(text.getvalue(), dataset='adapter availability metadata')
    except Exception as exc:
        return {'status': 'not_assessed', 'reason': f'The availability metadata could not be audited: {exc}'}
    return {'status': report['outcome'], 'reason': '', 'rows': report['rows'], 'checks': report['checks'],
            'findings': [{'row': f['row'], 'codes': [i['code'] for i in f['issues']]} for f in report['findings'][:50]]}


def reproduce(adapter, data, args, extra=''):
    parts = program() + ['check', '--adapter', shown(adapter), '--data', shown(data),
             '--atol', repr(args['atol']), '--rtol', repr(args['rtol'])]
    for name in args.get('exclude') or ():
        parts += ['--exclude', name]
    return ' '.join(map(shlex.quote, parts)) + extra


def check(adapter_path, data_path, out, name=None, **options):
    started = time.perf_counter()
    result = fc.run_check(adapter_path, data_path, **options)
    adapter = fc.load_adapter(adapter_path)
    data, times = fc.load_data(adapter, data_path)
    args = {'atol': result['atol'], 'rtol': result['rtol'], 'exclude': options.get('exclude')}
    result['reproduce'] = reproduce(adapter_path, data_path, args,
                                    ''.join(f' --cutoff {c}' for c in options.get('cutoffs') or []))
    for finding in result['findings']:
        finding['reproduce'] = reproduce(adapter_path, data_path, args,
                                         f" --cutoff {finding['cutoff']} --column {shlex.quote(finding['column'])}")
    result['seconds'] = round(time.perf_counter() - started, 3)
    synthetic = bool(getattr(adapter, 'SYNTHETIC', False)) or 'synthetic' in Path(data_path).name.lower()
    run = {
        'format': 'asof-research/1', 'asof_version': VERSION, 'created': now(),
        'name': name or Path(adapter_path).stem,
        'connect': {'adapter': shown(adapter_path), 'adapter_sha256': fc.sha256_file(adapter_path),
                    'function': 'compute_features', 'data': shown(data_path), 'data_sha256': fc.sha256_file(data_path),
                    'rows': len(times), 'first': times[0].isoformat(), 'last': times[-1].isoformat(),
                    'task': getattr(adapter, 'TASK', 'regression'), 'horizon': getattr(adapter, 'HORIZON', None),
                    'config': getattr(adapter, 'CONFIG', {}), 'synthetic': synthetic,
                    'note': str(getattr(adapter, 'NOTE', ''))},
        'check': result, 'availability': availability(adapter, data), 'experiment': None, 'review': None,
        'limitations': LIMITS,
    }
    save(out, run)
    return run


# ---- experiment --------------------------------------------------------------------------------
def prepare(run):
    """Features, samples and splits, computed from the same files the check saw."""
    connect, result = run['connect'], run['check']
    if result['status'] != 'no_change_detected':
        raise ex.ExperimentError('Experiments are blocked until the future-data check reports no change. Models '
                                 'trained on flagged features give results that cannot be trusted.')
    horizon, task = connect['horizon'], connect['task']
    if type(horizon) is not int or horizon < 1 or task not in ex.PRIMARY:
        raise ex.ExperimentError("Set HORIZON (rows ahead, 1 or more) and TASK ('regression' or 'classification').")
    adapter = fc.load_adapter(connect['adapter'])
    if not callable(getattr(adapter, 'target', None)):
        raise ex.ExperimentError('Define target(data) in the adapter to run experiments.')
    data, times = fc.load_data(adapter, connect['data'])
    table = fc.call(connect['adapter'], 'compute_features', data)
    table = {k: {c: v for c, v in row.items() if c in result['columns']} for k, row in table.items()}
    target = fc.target_horizon_check(connect['adapter'], data, times, horizon, result['atol'], result['rtol'])
    features, samples, skipped = ex.build_samples(table, target, times, horizon, task)
    development, holdout, folds = ex.splits(samples, horizon)
    return adapter, features, development, holdout, folds, skipped


def run_experiment(folder, candidates=None, origin='built-in defaults', rejected=()):
    started = time.perf_counter()
    run = load(folder)
    adapter, features, development, holdout, folds, skipped = prepare(run)
    if candidates is None:
        candidates = ex.DEFAULT_CANDIDATES
    candidates, refused = ex.validate_candidates(candidates, features)
    if not candidates:
        raise ex.ExperimentError('No candidate passed the allowlist: ' + '; '.join(r['reason'] for r in refused))
    task = run['connect']['task']
    primary = ex.PRIMARY[task]
    results = [{'name': 'baseline', 'config': None, **ex.evaluate(adapter, None, features, folds, task)}]
    results += [{'name': c['name'], 'config': c, **ex.evaluate(adapter, c, features, folds, task)} for c in candidates]
    selected = min(results[1:], key=lambda r: r['mean'][primary])
    gain = results[0]['mean'][primary] - selected['mean'][primary]
    wins = sum(s[primary] < b[primary] for s, b in zip(selected['folds'], results[0]['folds']))
    run['experiment'] = {
        'status': 'completed', 'task': task, 'horizon_rows': run['connect']['horizon'], 'primary_metric': primary,
        'model': 'adapter fit()/predict()' if getattr(adapter, 'fit', None) else 'built-in ridge regression',
        'seed': 'none needed: ridge is deterministic' if not getattr(adapter, 'fit', None) else 'set by your adapter',
        'features': features, 'rows_without_features_or_target': skipped,
        'splits': {'development': ex.span(development), 'holdout': ex.span(holdout),
                   'folds': [{'train': ex.span(t), 'scored': ex.span(s)} for t, s in folds]},
        'candidate_origin': origin, 'rejected_proposals': list(rejected) + refused, 'results': results,
        'selected': selected['name'],
        'verdict': (f"{selected['name']} has the lowest mean {primary}; it beat the baseline in {wins} of "
                    f"{len(folds)} folds" + ('' if gain > 0 else ' and did not beat it on average')),
        'selected_minus_baseline': -gain, 'holdout': None, 'seconds': round(time.perf_counter() - started, 3),
    }
    save(folder, run)
    return run


def finalize(folder, ledger=None):
    run = load(folder)
    experiment = run.get('experiment')
    if not experiment or experiment['status'] != 'completed':
        raise ex.ExperimentError('Run the experiment before scoring the holdout.')
    adapter, features, development, holdout, _, _ = prepare(run)
    config = next(r['config'] for r in experiment['results'] if r['name'] == experiment['selected'])
    frozen = ex.frozen_hash(config, run['connect']['adapter_sha256'], run['connect']['data_sha256'])
    task = run['connect']['task']

    def compute():
        y = [s['y'] for s in holdout]
        return {'period': ex.span(holdout), 'scored_at': now(), 'config': config,
                'selected': ex.metrics(task, y, ex.predict(adapter, config, features, development, holdout)),
                'baseline': ex.metrics(task, y, ex.predict(adapter, None, features, development, holdout))}

    key = ex.holdout_key(task, run['connect']['horizon'], holdout)
    result, repeated = ex.use_holdout(ledger or Path(folder).parent / 'holdout_ledger.json', key, frozen, compute)
    experiment['holdout'] = {**result, 'frozen_sha256': frozen, 'repeat_of_recorded_result': repeated}
    save(folder, run)
    return run


# ---- agents ------------------------------------------------------------------------------------
def evidence_for(run):
    """Numbers an agent may cite, by id. Development period only."""
    experiment, ids = run.get('experiment'), {}
    ids['check.changed_values'] = run['check']['findings_total']
    ids['check.cutoffs'] = len(run['check']['cutoffs'])
    if experiment:
        ids['samples.development'] = experiment['splits']['development']['n']
        for r in experiment['results']:
            for k, v in r['mean'].items():
                ids[f"{r['name']}.mean.{k}"] = v
            primary = experiment['primary_metric']
            ids[f"{r['name']}.std.{primary}"] = r['std'][primary]
            for i, fold in enumerate(r['folds'], 1):
                ids[f"{r['name']}.fold{i}.{primary}"] = fold[primary]
    return ids


def review(folder, agents, notify=None):
    from research_agents import PROPOSAL_SCHEMA, REVIEW_SCHEMA, verify_claims
    from swarm import AgentError
    run = load(folder)
    steps = []

    def step(name, kind, action, depends_on=()):
        entry = {'name': name, 'kind': kind, 'depends_on': list(depends_on), 'status': 'skipped', 'seconds': None,
                 'usage': None, 'output': None, 'error': ''}
        steps.append(entry)
        if action is None:
            return None
        started = time.perf_counter()
        if notify:
            notify(f'{name} ({kind}) running')
        try:
            entry['output'], entry['usage'] = action()
            entry['status'] = 'completed'
        except (AgentError, ex.ExperimentError, fc.CheckError) as exc:
            entry['status'], entry['error'] = 'failed', str(exc)
        except Exception as exc:  # a malformed model reply must not lose the run
            entry['status'], entry['error'] = 'failed', f'Unexpected {type(exc).__name__}.'
        entry['seconds'] = round(time.perf_counter() - started, 2)
        (notify or (lambda text: print('  ' + text, flush=True)))(f"{name} ({kind}): {entry['status']} {entry['error']}".rstrip())
        return entry['output']

    clean = run['check']['status'] == 'no_change_detected'
    brief = {'check': {k: run['check'][k] for k in ('status', 'columns', 'cutoffs', 'findings_total', 'by_column')},
             'availability': run['availability']['status'], 'rows': run['connect']['rows'],
             'task': run['connect']['task'], 'horizon_rows': run['connect']['horizon']}
    if clean:
        adapter, features, development, holdout, folds, _ = prepare(run)
        train = folds[0][0]
        brief.update(features=features, development_rows=len(development), holdout_rows=len(holdout),
                     correlation_with_target_on_first_training_window={
                         f: round(correlation([s['x'][i] for s in train], [s['y'] for s in train]), 4)
                         for i, f in enumerate(features)})
    proposal = step('Research proposer', 'LLM agent',
                    (lambda: agents.ask('proposer', brief, PROPOSAL_SCHEMA)) if clean else None)

    def execute():
        candidates = (proposal or {}).get('candidates')
        updated = run_experiment(folder, candidates, 'proposed by the research agent') if candidates \
            else run_experiment(folder)
        run.update(experiment=updated['experiment'])
        return {'selected': updated['experiment']['selected'], 'verdict': updated['experiment']['verdict']}, None

    step('Experiment executor', 'code', execute if clean else None, ['Research proposer'])
    evidence = evidence_for(run)
    payload = {**brief, 'evidence': evidence, 'not_assessed': LIMITS,
               'holdout': 'not scored yet and not shown to you'}

    def independent():
        output, usage = agents.ask('reviewer', payload, REVIEW_SCHEMA)
        output['claims'] = verify_claims(output.get('claims'), evidence)
        return output, usage

    step('Independent reviewer', 'LLM agent', independent, ['Experiment executor'])
    step('Coordinator', 'code', lambda: ({'summary': 'Assembled the report. Check findings are unchanged by agents.'}, None),
         ['Independent reviewer'])
    run['review'] = {
        'provider': agents.name, 'model': agents.model, 'live': agents.live, 'recorded': now(),
        'budget_usd': agents.budget.limit, 'spent_usd': round(agents.budget.spent, 4), 'steps': steps,
        'status': 'failed' if any(s['status'] == 'failed' for s in steps) else 'completed',
    }
    if not clean:
        run['review']['note'] = 'No experiment was run: the future-data check did not come back clean.'
    save(folder, run)
    return run


def correlation(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    top = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    bottom = (sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b)) ** 0.5
    return top / bottom if bottom else 0.0


# ---- report ------------------------------------------------------------------------------------
def number(value):
    return f'{value:.6g}' if isinstance(value, float) else str(value)


def table(headers, rows):
    def clean(value):
        return str(value).replace('|', '\\|').replace('\n', ' ').replace('<', '&lt;')
    lines = ['| ' + ' | '.join(headers) + ' |', '|' + '---|' * len(headers)]
    return lines + ['| ' + ' | '.join(map(clean, r)) + ' |' for r in rows]


STATUS_TEXT = {'potential_dependency': 'Potential future-data dependency',
               'no_change_detected': 'No change detected at the tested cutoffs',
               'inconclusive': 'Inconclusive'}


def markdown(run):
    c, k = run['connect'], run['check']
    lines = [f"# quant research run: {run['name']}", '']
    if c['synthetic']:
        lines += ['**Synthetic data.** Any defect here was put in on purpose.', '']
    lines += [c['note'], ''] if c['note'] else []
    lines += [f"- Function: `{c['function']}` in `{c['adapter']}` (sha256 {c['adapter_sha256'][:12]})",
              f"- Dataset: `{c['data']}`, {c['rows']} rows, {c['first']} to {c['last']} (sha256 {c['data_sha256'][:12]})",
              f"- Tolerance: absolute {k['atol']}, relative {k['rtol']}; excluded columns: "
              f"{', '.join(k['excluded_columns']) or 'none'}", '',
              '## Future-data dependency', '', f"**{STATUS_TEXT[k['status']]}.** {k['reason']}".strip(),
              f"{k['compared_cells']} values compared at {len(k['cutoffs'])} cutoffs in {k['seconds']} s; "
              f"{k['findings_total']} changed.", '']
    if k['findings']:
        lines += table(['cutoff', 'column', 'timestamp', 'full data', 'truncated data'],
                       [[f['cutoff'], f['column'], f['timestamp'], number(f['full']), number(f['truncated'])]
                        for f in k['findings'][:20]])
        lines += ['', f"Examples only ({min(20, len(k['findings']))} of {k['findings_total']} changed values). "
                      f"Reproduce one:", '', '```bash', k['findings'][0]['reproduce'], '```', '']
    stamp = k.get('row_stamp')
    if stamp:
        lines += ['## Row timestamps', '', f"{stamp['status'].replace('_', ' ')}. {stamp['note']}", '']
        if stamp['findings']:
            lines += table(['timestamp', 'column', 'with the real row', 'with the row altered'],
                           [[f['timestamp'], f['column'], number(f['real_row']), number(f['altered_row'])]
                            for f in stamp['findings'][:20]]) + ['']
    if k.get('warnings'):
        lines += ['## Columns to inspect (heuristic warnings, not findings)', '']
        lines += table(['column', 'in', 'why'], [[w['column'], w['where'], w['message']] for w in k['warnings']]) + ['']
    lines += ['## Availability audit', '',
              f"{run['availability']['status']}. {run['availability'].get('reason', '')}".strip(), '']
    e = run.get('experiment')
    lines += ['## Experiment', '']
    if not e:
        lines += ['Not run.', '']
    else:
        m = e['primary_metric']
        names = list(e['results'][0]['mean'])
        lines += [f"{e['task']}, target {e['horizon_rows']} row(s) ahead, {e['model']}; candidates {e['candidate_origin']}. "
                  f"{e['seconds']} s.",
                  f"Development {e['splits']['development']['start']} to {e['splits']['development']['end']} "
                  f"({e['splits']['development']['n']} rows); holdout {e['splits']['holdout']['start']} to "
                  f"{e['splits']['holdout']['end']} ({e['splits']['holdout']['n']} rows).", '']
        lines += table(['name', 'configuration'] + [f'mean {n}' for n in names] + [f'{m} across folds'],
                       [[r['name'], 'training mean' if not r['config'] else
                         f"alpha={r['config']['alpha']:g}, features={','.join(r['config']['features']) or 'all'}, "
                         f"window={r['config']['train_window'] or 'all'}"]
                        + [number(r['mean'][n]) for n in names]
                        + [', '.join(number(f[m]) for f in r['folds'])] for r in e['results']])
        lines += ['', e['verdict'] + '.', '']
        h = e['holdout']
        if h:
            lines += [f"**Holdout** ({'recorded result repeated' if h['repeat_of_recorded_result'] else 'scored once'}, "
                      f"frozen {h['frozen_sha256'][:12]}):", '']
            lines += table(['name'] + names, [[n] + [number(h[key][x]) for x in names]
                                              for n, key in ((e['selected'], 'selected'), ('baseline', 'baseline'))])
            lines += ['']
        else:
            lines += ['Holdout not scored.', '']
    r = run.get('review')
    lines += ['## Agent review', '']
    if not r:
        lines += ['Not run. No model was called.', '']
    else:
        lines += [f"{'Live calls' if r['live'] else 'SCRIPTED stand-ins, no AI'}: {r['provider']} {r['model'] or ''}, "
                  f"recorded {r['recorded']}, ${r['spent_usd']} of ${r['budget_usd']}. {r.get('note', '')}".strip(),
                  'The agents saw development-period results only. Any holdout score was computed afterwards.', '']
        lines += table(['step', 'kind', 'status', 'seconds', 'tokens in/out', 'error'],
                       [[s['name'], s['kind'], s['status'], s['seconds'] if s['seconds'] is not None else '',
                         f"{s['usage']['input_tokens']}/{s['usage']['output_tokens']}" if s['usage'] else '', s['error']]
                        for s in r['steps']])
        for s in r['steps']:
            output = s['output'] or {}
            if s['name'] == 'Research proposer' and output:
                lines += ['', f"Proposer: {output.get('observations', '')}"]
            if s['name'] == 'Independent reviewer' and output:
                lines += ['', f"Reviewer conclusion: {output.get('conclusion', '')}", '']
                lines += [f"- {x['claim']} _({x['verdict']}; {x['citations']} citation(s), "
                          f"{'values match the record' if x['verified'] else 'NOT verified'})_" for x in output['claims']]
        lines += ['']
    lines += ['## Not assessed', ''] + [f'- {x}' for x in run['limitations']] + ['', '## Reproduce', '', '```bash',
              k['reproduce'], '```', '']
    return '\n'.join(lines)


# ---- command line ------------------------------------------------------------------------------
def summary(run):
    k = run['check']
    print(f"{run['name']}: {STATUS_TEXT[k['status']]}. {k['reason']}".rstrip())
    for column, s in k['by_column'].items():
        example = next(f for f in k['findings'] if f['column'] == column)
        print(f"  {column}: {s['changed']} values changed at {s['cutoffs']} of {len(k['cutoffs'])} cutoffs. "
              f"e.g. {example['timestamp']}: full {number(example['full'])}, truncated at {example['cutoff']} "
              f"{number(example['truncated'])}\n    reproduce: {example['reproduce']}")
    for warning in k.get('warnings', []):
        print(f"  warning, {warning['where']} column {warning['column']}: {warning['message']}")
    if k.get('row_stamp', {}).get('status') == 'not_assessed':
        print(f"  row timestamps: {k['row_stamp']['note']}")
    e = run.get('experiment')
    if e:
        print(f"  experiment: {e['verdict']}")
        if e['holdout']:
            m = e['primary_metric']
            print(f"  holdout {m}: {e['selected']} {number(e['holdout']['selected'][m])}, "
                  f"baseline {number(e['holdout']['baseline'][m])}")


def exit_code(run):
    return {'no_change_detected': 0, 'potential_dependency': 1}.get(run['check']['status'], 2)


def live_agents(budget):
    from research_agents import ClaudeAgents
    if not 0 < budget <= 20:
        raise fc.CheckError('--budget must be above 0 and at most 20.')
    try:
        return ClaudeAgents(budget)
    except Exception as exc:
        raise fc.CheckError(f'Model agents are unavailable ({type(exc).__name__}). Install requirements-agents.txt and '
                            'sign in with `ant auth login` or set ANTHROPIC_API_KEY.') from None


def pipeline(adapter, data, folder, name=None, agents=None, **options):
    run = check(adapter, data, folder, name, **options)
    if run['check']['status'] != 'no_change_detected':
        return review(folder, agents) if agents else run
    run = review(folder, agents) if agents else run_experiment(folder)
    return finalize(folder) if run.get('experiment') else run


def demo(out):
    data, out = EXAMPLES / 'data', Path(out)
    cases = [('flawed', 'flawed_adapter.py', 'synthetic_stock.csv'), ('clean', 'clean_adapter.py', 'synthetic_stock.csv'),
             ('crypto-flawed', 'flawed_adapter.py', 'synthetic_crypto.csv'),
             ('crypto-clean', 'clean_adapter.py', 'synthetic_crypto.csv'),
             ('fx-flawed', 'flawed_adapter.py', 'synthetic_fx.csv'), ('fx-clean', 'clean_adapter.py', 'synthetic_fx.csv')]
    print('All demo data is SYNTHETIC. The flawed adapter has three defects put in on purpose.\n')
    unexpected = 0
    for name, adapter, dataset in cases:
        run = pipeline(EXAMPLES / adapter, data / dataset, out / name, name)
        summary(run)
        print(f"  report: {shown(out / name / 'report.md')}\n")
        unexpected += exit_code(run) != (1 if 'flawed' in name else 0)
    print(f'Open the app (python3 app.py), choose Research, and load {shown(out / "flawed" / "run.json")}')
    return 2 if unexpected else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    d = sub.add_parser('demo', help='run the bundled synthetic examples')
    d.add_argument('--out', default='asof_runs/demo')
    for command in ('check', 'run'):
        p = sub.add_parser(command)
        p.add_argument('--adapter', required=True)
        p.add_argument('--data', required=True)
        p.add_argument('--out', help='run folder (default: asof_runs/<adapter name>)')
        p.add_argument('--atol', type=float)
        p.add_argument('--rtol', type=float)
        p.add_argument('--cutoff', action='append', help='test this cutoff (repeatable)')
        p.add_argument('--cutoffs', type=int, default=fc.DEFAULT_CUTOFFS, help='number of automatic cutoffs')
        p.add_argument('--column', action='append', help='compare only this output column')
        p.add_argument('--exclude', action='append', default=[], help='target or label column to leave out')
        if command == 'run':
            p.add_argument('--live', action='store_true', help='use model agents (sends evidence, costs money)')
            p.add_argument('--budget', type=float, default=LIVE_BUDGET)
    for command in ('experiment', 'review', 'finalize'):
        p = sub.add_parser(command)
        p.add_argument('--run', required=True, help='run folder written by check')
        if command == 'experiment':
            p.add_argument('--candidates', help='JSON list of up to two {name, alpha, features, train_window}')
        if command == 'review':
            p.add_argument('--budget', type=float, default=LIVE_BUDGET, help='USD cap for this review')
    r = sub.add_parser('register', help='make an adapter and dataset selectable in the local app')
    r.add_argument('--adapter', required=True)
    r.add_argument('--data', required=True)
    r.add_argument('--name')
    u = sub.add_parser('unregister')
    u.add_argument('id')
    args = parser.parse_args(argv)
    try:
        if args.command in ('register', 'unregister'):
            import research_jobs
            try:
                if args.command == 'register':
                    ident = research_jobs.register(args.adapter, args.data, args.name)
                    print(f'Registered "{ident}". Open the app, choose Research and select it. It will run with '
                          f'this folder and this Python ({sys.executable}).')
                else:
                    research_jobs.unregister(args.id)
                    print(f'Removed "{args.id}".')
                return 0
            except research_jobs.Refused as exc:
                print(exc, file=sys.stderr)
                return 2
        if args.command == 'demo':
            return demo(args.out)
        if args.command in ('check', 'run'):
            folder = args.out or Path('asof_runs') / Path(args.adapter).stem
            options = dict(atol=args.atol, rtol=args.rtol, cutoffs=args.cutoff, count=args.cutoffs,
                           exclude=args.exclude, columns=args.column)
            if args.command == 'check':
                result = check(args.adapter, args.data, folder, **options)
            else:
                agents = live_agents(args.budget) if args.live else None
                result = pipeline(args.adapter, args.data, folder, agents=agents, **options)
        elif args.command == 'experiment':
            folder = args.run
            chosen = json.loads(Path(args.candidates).read_text()) if args.candidates else None
            result = run_experiment(folder, chosen, 'supplied by you' if chosen else 'built-in defaults')
        elif args.command == 'review':
            folder = args.run
            result = review(folder, live_agents(args.budget))
        else:
            folder = args.run
            result = finalize(folder)
        summary(result)
        print(f"Report: {shown(Path(folder) / 'report.md')}  Run file: {shown(Path(folder) / 'run.json')}")
        print(f"Next: {result['next']['task']}: {result['next']['command']}")
        return exit_code(result)
    except (fc.CheckError, ex.ExperimentError) as exc:
        print(f'Could not assess: {exc}', file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f'Error: {type(exc).__name__}: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
