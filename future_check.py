"""Future-data dependency test: do earlier outputs change when later rows are removed?

compute_features(data) is run on the full dataset and again on prefixes that end at several
cutoffs. Outputs up to each cutoff must be the same. A difference is a POTENTIAL future-data
dependency. No difference means none was seen at these cutoffs, not that none exists.

Standard library only. pandas objects are handled if your adapter returns them.
"""
import copy
import csv
import hashlib
import importlib.util
import math
import numbers
import sys
from datetime import date, datetime
from pathlib import Path

import screens

DEFAULT_CUTOFFS = 8
EXAMPLES_PER_GROUP = 3     # findings kept per changed column and cutoff; all are counted
MISSING, ABSENT = 'missing', 'row not produced'


class CheckError(Exception):
    """The test could not be carried out. It is never reported as a pass."""


def load_adapter(path):
    """A fresh module object each time, so state cached in the adapter cannot carry between runs."""
    path = Path(path).resolve()
    if not path.is_file():
        raise CheckError(f'Adapter not found: {path.name}')
    spec = importlib.util.spec_from_file_location('_asof_adapter', path)
    module = importlib.util.module_from_spec(spec)
    if str(path.parent) not in sys.path:
        sys.path.append(str(path.parent))
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise CheckError(f'Adapter failed to import: {type(exc).__name__}: {exc}') from exc
    finally:
        sys.dont_write_bytecode = previous
    if not callable(getattr(module, 'compute_features', None)):
        raise CheckError('The adapter must define compute_features(data).')
    return module


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def parse_time(value):
    if isinstance(value, datetime):          # includes pandas.Timestamp
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if hasattr(value, 'astype') and 'datetime64' in str(getattr(value, 'dtype', '')):
        value = str(value.astype('datetime64[us]'))
    if not isinstance(value, str):
        raise CheckError(f'Timestamps must be datetimes or ISO 8601 text, not {type(value).__name__}. '
                         'Set the timestamp column as the index.')
    try:
        return datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    except ValueError:
        raise CheckError(f'Unreadable timestamp: {value!r}') from None


def stamp(value):
    return parse_time(value).isoformat()


def read_csv_rows(path, time_column):
    """Default loader: a list of dicts in time order. Numeric text becomes float, empty becomes None."""
    with open(path, newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        if time_column not in (reader.fieldnames or []):
            raise CheckError(f'The dataset has no {time_column!r} column. Set TIME_COLUMN in the adapter.')
        rows = []
        for raw in reader:
            row = {}
            for key, text in raw.items():
                if key == time_column or text is None:
                    row[key] = text
                    continue
                try:
                    row[key] = float(text) if text.strip() else None
                except ValueError:
                    row[key] = text
            rows.append(row)
    return rows


def load_data(adapter, path):
    path = Path(path)
    if not path.is_file():
        raise CheckError(f'Dataset not found: {path.name}')
    time_column = getattr(adapter, 'TIME_COLUMN', 'timestamp')
    loader = getattr(adapter, 'load_data', None)
    try:
        data = loader(str(path)) if loader else read_csv_rows(path, time_column)
    except CheckError:
        raise
    except Exception as exc:
        raise CheckError(f'Loading the dataset failed: {type(exc).__name__}: {exc}') from exc
    targets = list(getattr(adapter, 'TARGET_COLUMNS', []))
    # Label columns are removed before the function sees the data: a column computed earlier with
    # future information would look unchanged under truncation.
    if hasattr(data, 'iloc'):
        data = data.drop(columns=[c for c in targets if c in data.columns])
        times = [parse_time(t[0] if isinstance(t, tuple) else t) for t in data.index]
        order = sorted(range(len(times)), key=times.__getitem__)
        return data.iloc[order], [times[i] for i in order]
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise CheckError('load_data must return a pandas DataFrame or a list of dicts.')
    data = [{k: v for k, v in r.items() if k not in targets} for r in data]
    try:
        times = [parse_time(r[time_column]) for r in data]
        order = sorted(range(len(times)), key=times.__getitem__)
    except KeyError:
        raise CheckError(f'A data row has no {time_column!r} value.') from None
    except TypeError:
        raise CheckError('Timestamps mix values with and without a timezone.') from None
    return [data[i] for i in order], [times[i] for i in order]


def prefix(data, count):
    return data.iloc[:count] if hasattr(data, 'iloc') else data[:count]


def cell(value):
    """A comparable, JSON-safe form of one output value."""
    if value is None:
        return MISSING
    if type(value).__name__ in ('NAType', 'NaTType'):
        return MISSING
    if hasattr(value, 'item') and not isinstance(value, (str, bytes)):
        value = value.item()
    if isinstance(value, bool):
        return value
    if isinstance(value, numbers.Real):
        value = float(value)
        if math.isnan(value):
            return MISSING
        return value if math.isfinite(value) else ('inf' if value > 0 else '-inf')
    return str(value)


def as_table(output, time_column='timestamp'):
    """{(timestamp, *other index levels): {column: value}} from the shapes an adapter may return."""
    rows = []
    if hasattr(output, 'iloc'):
        if not hasattr(output, 'columns'):
            output = output.to_frame(name=output.name or 'signal')
        names = [str(c) for c in output.columns]
        if len(set(names)) != len(names):
            raise CheckError('The output has duplicate column names.')
        for index, values in zip(output.index, output.itertuples(index=False, name=None)):
            rows.append((index if isinstance(index, tuple) else (index,), dict(zip(names, values))))
    elif isinstance(output, list):
        for row in output:
            if not isinstance(row, dict) or time_column not in row:
                raise CheckError(f'Each output row must be a dict with a {time_column!r} key.')
            rows.append(((row[time_column],), {str(k): v for k, v in row.items() if k != time_column}))
    elif isinstance(output, dict):
        for index, values in output.items():
            if not isinstance(values, dict):
                raise CheckError('A dict output must map timestamp to {column: value}.')
            rows.append(((index,), {str(k): v for k, v in values.items()}))
    else:
        raise CheckError('compute_features must return a timestamp-indexed DataFrame or Series, '
                         'a list of dicts, or {timestamp: {column: value}}.')
    table = {}
    for index, values in rows:
        key = (parse_time(index[0]), *map(str, index[1:]))
        if key in table:
            raise CheckError('The output repeats a timestamp. Add the instrument as a second index level.')
        table[key] = {column: cell(v) for column, v in values.items()}
    return table


def same(a, b, atol, rtol):
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, abs_tol=atol, rel_tol=rtol)
    return type(a) is type(b) and a == b


def call(adapter_path, function, data):
    """Run one adapter function on a private copy of the data with a freshly imported adapter."""
    adapter = load_adapter(adapter_path)
    target = getattr(adapter, function)
    try:
        output = target(copy.deepcopy(data))
        return as_table(output, getattr(adapter, 'TIME_COLUMN', 'timestamp'))
    except CheckError:
        raise
    except Exception as exc:
        raise CheckError(f'{function} failed on {len(data)} rows: {type(exc).__name__}: {exc}') from exc


def differences(a, b, keys, columns, atol, rtol):
    for key in keys:
        left, right = a.get(key), b.get(key)
        for column in columns:
            x = ABSENT if left is None else left.get(column, ABSENT)
            y = ABSENT if right is None else right.get(column, ABSENT)
            if not same(x, y, atol, rtol):
                yield key, column, x, y


def pick_cutoffs(times, count):
    unique = sorted(set(times))
    if len(unique) < 10:
        raise CheckError('At least 10 distinct timestamps are needed.')
    steps = max(count - 1, 1)
    return sorted({unique[min(len(unique) - 2, int(len(unique) * (0.3 + 0.67 * i / steps)))]
                   for i in range(count)})


def run_check(adapter_path, data_path, *, atol=None, rtol=None, cutoffs=None, count=DEFAULT_CUTOFFS,
              exclude=(), columns=None):
    adapter = load_adapter(adapter_path)
    atol = getattr(adapter, 'ATOL', None) if atol is None else atol
    rtol = getattr(adapter, 'RTOL', None) if rtol is None else rtol
    if atol is None or rtol is None or not (0 <= atol < math.inf) or not (0 <= rtol < 1):
        raise CheckError('State the numeric tolerances: set ATOL and RTOL in the adapter or pass --atol and --rtol.')
    excluded = sorted(set(getattr(adapter, 'TARGET_COLUMNS', [])) | set(exclude))
    data, times = load_data(adapter, data_path)
    if not times:
        raise CheckError('The dataset is empty.')
    try:
        chosen = [parse_time(c) for c in cutoffs] if cutoffs else pick_cutoffs(times, count)
        if any(c < times[0] or c >= times[-1] for c in chosen):
            raise CheckError('Each cutoff must be on or after the first row and before the last one.')
        full = call(adapter_path, 'compute_features', data)
        again = call(adapter_path, 'compute_features', data)
    except TypeError:
        raise CheckError('Cutoffs, data and output must all use timezones, or none of them.') from None
    present = list(dict.fromkeys(c for row in full.values() for c in row))
    selected = [c for c in present if c not in excluded]
    if columns:
        unknown = sorted(set(columns) - set(selected))
        if unknown:
            raise CheckError(f'No such output column: {", ".join(unknown)}')
        selected = [c for c in selected if c in columns]
    if not selected:
        raise CheckError('No output columns to compare after excluding target columns.')

    result = {'status': 'no_change_detected', 'reason': '', 'atol': atol, 'rtol': rtol,
              'cutoffs': [c.isoformat() for c in chosen], 'columns': selected, 'excluded_columns': excluded,
              'compared_cells': 0, 'findings_total': 0, 'by_column': {}, 'findings': []}
    keys = sorted(set(full) | set(again))
    unstable = sorted({column for _, column, _, _ in differences(full, again, keys, selected, atol, rtol)})
    if unstable:
        result.update(status='inconclusive', reason='Two runs on the same data disagree, so truncation cannot be '
                      f'tested. Fix the seed or ordering for: {", ".join(unstable)}.')
        return result

    for cutoff in chosen:
        rows = sum(1 for t in times if t <= cutoff)
        part = call(adapter_path, 'compute_features', prefix(data, rows))
        if len({k[0] for k in part if k[0] > cutoff}) > 1:
            result.update(status='inconclusive', reason='A run on truncated data returned several timestamps after the '
                          'cutoff. The function appears to read data other than its argument.')
            return result
        keys = sorted(k for k in set(full) | set(part) if k[0] <= cutoff)
        result['compared_cells'] += len(keys) * len(selected)
        groups = {}
        for key, column, x, y in differences(full, part, keys, selected, atol, rtol):
            groups.setdefault(column, []).append((key, x, y))
        for column, changed in groups.items():
            summary = result['by_column'].setdefault(column, {'changed': 0, 'cutoffs': 0})
            summary['changed'] += len(changed)
            summary['cutoffs'] += 1
            result['findings_total'] += len(changed)
            # Keep the change nearest the cutoff first (the clearest case), then the earliest ones.
            shown = [changed[-1]] + changed[:EXAMPLES_PER_GROUP - 1]
            for key, x, y in list({k: (k, x, y) for k, x, y in shown}.values()):
                result['findings'].append({'cutoff': cutoff.isoformat(), 'column': column,
                                           'timestamp': key[0].isoformat(), 'key': list(key[1:]),
                                           'full': x, 'truncated': y})

    result['row_stamp'] = row_stamp_check(adapter_path, adapter, data, times, chosen, selected, atol, rtol)
    result['warnings'] = column_screen(adapter_path, adapter, data, times, full, selected)

    final = call(adapter_path, 'compute_features', data)
    if any(differences(full, final, sorted(set(full) | set(final)), selected, atol, rtol)):
        result.update(status='inconclusive', reason='The full-data result changed after the truncated runs: the function '
                      'keeps state between calls.')
    elif result['findings_total']:
        result['status'] = 'potential_dependency'
    elif result['row_stamp']['status'] == 'potential_dependency':
        result.update(status='potential_dependency', reason='Rows are stamped at their open time, and outputs use '
                      'values of a row that is not complete yet: ' +
                      ', '.join(sorted({f['column'] for f in result['row_stamp']['findings']})) + '.')
    elif not result['compared_cells']:
        result.update(status='inconclusive', reason='No output rows fall on or before the cutoffs.')
    return result


def row_stamp_check(adapter_path, adapter, data, times, cutoffs, selected, atol, rtol):
    """Only the user knows whether a row's timestamp is when it opened or when it was complete."""
    declared = getattr(adapter, 'ROW_STAMP', None)
    out = {'declared': declared, 'status': 'not_assessed', 'findings': [], 'note': ''}
    if declared is None:
        out['note'] = ("Not declared. If your bars are stamped at their OPEN time, set ROW_STAMP = 'open' so this "
                       "can be tested; if at their close, set ROW_STAMP = 'close'.")
        return out
    if declared not in ('open', 'close'):
        raise CheckError("ROW_STAMP must be 'open' or 'close'.")
    if declared == 'close':
        out.update(status='no_change_detected', note='Declared as stamped when complete. Not verified from the data.')
        return out
    keep = set(getattr(adapter, 'KNOWN_AT_STAMP', ['open'])) | {getattr(adapter, 'TIME_COLUMN', 'timestamp')}
    for cutoff in cutoffs:
        rows = prefix(data, sum(1 for t in times if t <= cutoff))
        stamp = max(t for t in times if t <= cutoff)
        real = call(adapter_path, 'compute_features', rows)
        changed = call(adapter_path, 'compute_features', screens.altered(rows, times, stamp, keep))
        keys = sorted(k for k in set(real) | set(changed) if k[0] == stamp)
        for key, column, x, y in differences(real, changed, keys, selected, atol, rtol):
            out['findings'].append({'timestamp': key[0].isoformat(), 'column': column, 'real_row': x, 'altered_row': y})
    out.update(status='potential_dependency' if out['findings'] else 'no_change_detected',
               note=f"Values other than {', '.join(sorted(keep))} were altered in the row being decided on.")
    return out


def column_screen(adapter_path, adapter, data, times, full, selected):
    """Heuristic warnings. They never change the status."""
    if len(set(times)) != len(times):
        return []
    time_column = getattr(adapter, 'TIME_COLUMN', 'timestamp')
    columns = screens.numeric_columns(data, time_column)
    recent = times[-screens.MAX_ROWS:]
    outputs = {c: [screens._number(full.get((t,), {}).get(c)) for t in recent] for c in selected}
    target = None
    if callable(getattr(adapter, 'target', None)):
        try:
            table = call(adapter_path, 'target', data)
            target = [screens._number(next(iter(table.get((t,), {}).values()), None)) for t in recent]
        except CheckError:
            target = None  # the experiment reports a broken target itself
    return screens.suspicious_columns(columns, target, outputs, getattr(adapter, 'HORIZON', 1))


def target_horizon_check(adapter_path, data, times, horizon, atol, rtol, count=5):
    """The target may use rows up to `horizon` ahead and no further, or boundary purging is too small."""
    full = call(adapter_path, 'target', data)
    ordered = sorted(set(times))
    for cutoff in pick_cutoffs(times, count):
        position = ordered.index(cutoff)
        if position < horizon:
            continue
        part = call(adapter_path, 'target', prefix(data, sum(1 for t in times if t <= cutoff)))
        keys = sorted(k for k in full if k[0] <= ordered[position - horizon])
        columns = list(dict.fromkeys(c for k in keys for c in full[k]))
        for key, column, _, _ in differences(full, part, keys, columns, atol, rtol):
            raise CheckError(f'The target at {key[0].isoformat()} changes when rows after {cutoff.isoformat()} are '
                             f'removed: it uses more than HORIZON={horizon} rows ahead. Correct HORIZON or target().')
    return full
