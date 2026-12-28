"""Two checks for what truncation cannot see.

unfinished_row: if rows are stamped when their bar OPENS, a decision at that stamp cannot know the
rest of the row. The values not known yet are altered; outputs for that row must not move.

suspicious_columns: heuristics for dataset columns that were computed earlier from later rows.
A warning is a reason to look, not proof, and no warning proves nothing.
"""
import math
import numbers

MAX_COLUMNS, MAX_ROWS, MAX_AHEAD = 40, 2000, 5
COPY_SHARE, FORWARD_CORRELATION, TARGET_CORRELATION = 0.98, 0.9, 0.5


def altered(data, times, stamp, keep):
    """A copy of `data` in which values unknown at `stamp` (for rows stamped `stamp`) are changed."""
    def change(value):
        if isinstance(value, bool) or not isinstance(value, numbers.Real):
            return value
        return value * 1.37 + 1

    positions = [i for i, t in enumerate(times[:len(data)]) if t == stamp]
    if hasattr(data, 'iloc'):
        copy = data.copy()
        for column in copy.columns:
            if str(column) in keep or copy[column].dtype.kind not in 'iuf':
                continue
            copy[column] = copy[column].astype(float)
            at = copy.columns.get_loc(column)
            for i in positions:
                copy.iloc[i, at] = change(float(copy.iloc[i, at]))
        return copy
    rows = list(data)
    for i in positions:
        rows[i] = {k: v if k in keep else change(v) for k, v in rows[i].items()}
    return rows


def _number(value):
    if isinstance(value, numbers.Real) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def numeric_columns(data, time_column):
    if hasattr(data, 'iloc'):
        return {str(c): [_number(float(v)) for v in data[c].iloc[-MAX_ROWS:]]
                for c in list(data.columns)[:MAX_COLUMNS] if data[c].dtype.kind in 'iuf'}
    names = [k for k in (data[0] if data else {}) if k != time_column][:MAX_COLUMNS]
    found = {name: [_number(row.get(name)) for row in data[-MAX_ROWS:]] for name in names}
    return {name: values for name, values in found.items() if any(v is not None for v in values)}


def correlation(pairs):
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    if len(pairs) < 50:
        return 0.0
    n = len(pairs)
    ma, mb = sum(a for a, _ in pairs) / n, sum(b for _, b in pairs) / n
    top = sum((a - ma) * (b - mb) for a, b in pairs)
    bottom = (sum((a - ma) ** 2 for a, _ in pairs) * sum((b - mb) ** 2 for _, b in pairs)) ** 0.5
    return top / bottom if bottom else 0.0


def _equal_share(a, b):
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(pairs) < 50:
        return 0.0
    return sum(math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-12) for x, y in pairs) / len(pairs)


def suspicious_columns(columns, target=None, outputs=None, horizon=1):
    """`columns` and `outputs`: {name: values in time order}; `target`: values in the same order."""
    warnings, flagged = [], set()
    ahead = range(1, max(MAX_AHEAD, horizon or 1) + 1)
    for name, x in columns.items():
        for other, y in columns.items():
            for k in ahead:
                if name in flagged or (other == name) or {name.lower(), other.lower()} == {'open', 'close'} and k == 1:
                    continue
                # A column that merely lags another has gaps at its start; then the other one is not ahead.
                if y[0] is None and x[-1] is not None:
                    continue
                if _equal_share(x, y[k:]) >= COPY_SHARE and _equal_share(x, y) < 0.5:
                    flagged.add(name)
                    warnings.append({'column': name, 'where': 'dataset', 'message':
                                     f'Equals {other} {k} row(s) later. Either {name} is ahead or {other} is behind.'})
                elif abs(correlation(zip(x, (None if a is None or b is None else b - a
                                             for a, b in zip(y, y[k:]))))) >= FORWARD_CORRELATION:
                    flagged.add(name)
                    warnings.append({'column': name, 'where': 'dataset', 'message':
                                     f'Moves with the change in {other} over the next {k} row(s).'})
    if target:
        for where, group in (('dataset', columns), ('output', outputs or {})):
            for name, x in group.items():
                value = correlation(zip(x, target))
                if abs(value) >= TARGET_CORRELATION and name not in flagged:
                    flagged.add(name)
                    warnings.append({'column': name, 'where': where, 'message':
                                     f'Correlation with the target is {value:.2f}, unusually high for a real signal.'})
    return warnings
