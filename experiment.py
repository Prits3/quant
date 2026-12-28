"""Bounded chronological experiments: a baseline and at most two candidates.

Folds are walk-forward over the development period. A training row is used only if its label
period ends before the scored period starts (purging). The final holdout is scored by
`finalize` only, once per holdout, after one configuration has been chosen on development data.
"""
import hashlib
import json
import math
from pathlib import Path

HOLDOUT_FRACTION, FIRST_TRAIN_FRACTION, FOLDS = 0.2, 0.5, 3
MAX_CANDIDATES, MIN_SAMPLES, MIN_WINDOW = 2, 120, 50
ALPHA_RANGE = (1e-4, 1e4)
DEFAULT_CANDIDATES = [
    {'name': 'ridge-light', 'alpha': 1.0, 'features': [], 'train_window': 0},
    {'name': 'ridge-strong', 'alpha': 100.0, 'features': [], 'train_window': 0},
]
PRIMARY = {'regression': 'rmse', 'classification': 'brier'}


class ExperimentError(Exception):
    pass


# ---- the built-in model: ridge regression, preprocessing fitted on the training rows only ----
def ridge_fit(X, y, config):
    n, p = len(X), len(X[0])
    means = [sum(r[j] for r in X) / n for j in range(p)]
    scales = [math.sqrt(sum((r[j] - means[j]) ** 2 for r in X) / n) or 1.0 for j in range(p)]
    Z = [[(r[j] - means[j]) / scales[j] for j in range(p)] for r in X]
    mean_y = sum(y) / n
    A = [[sum(z[i] * z[j] for z in Z) + (config['alpha'] if i == j else 0.0) for j in range(p)] for i in range(p)]
    b = [sum(z[i] * (v - mean_y) for z, v in zip(Z, y)) for i in range(p)]
    for i in range(p):                       # Gaussian elimination; ridge keeps A positive definite
        pivot = max(range(i, p), key=lambda r: abs(A[r][i]))
        A[i], A[pivot], b[i], b[pivot] = A[pivot], A[i], b[pivot], b[i]
        for r in range(i + 1, p):
            factor = A[r][i] / A[i][i]
            A[r] = [x - factor * z for x, z in zip(A[r], A[i])]
            b[r] -= factor * b[i]
    w = [0.0] * p
    for i in reversed(range(p)):
        w[i] = (b[i] - sum(A[i][j] * w[j] for j in range(i + 1, p))) / A[i][i]
    return means, scales, w, mean_y


def ridge_predict(model, X):
    means, scales, w, mean_y = model
    return [mean_y + sum(wj * (v - m) / s for wj, v, m, s in zip(w, row, means, scales)) for row in X]


def validate_candidates(proposals, features):
    """The allowlist. Returns (accepted, rejected); anything outside it is rejected, never adjusted."""
    accepted, rejected = [], []
    for item in proposals if isinstance(proposals, list) else []:
        reason = None
        if not isinstance(item, dict) or set(item) - {'name', 'alpha', 'features', 'train_window', 'rationale'}:
            reason = 'unexpected fields'
        else:
            name, alpha = item.get('name'), item.get('alpha')
            chosen, window = item.get('features') or [], item.get('train_window') or 0
            if len(accepted) >= MAX_CANDIDATES:
                reason = f'more than {MAX_CANDIDATES} candidates'
            elif not isinstance(name, str) or not 0 < len(name) <= 40 or name == 'baseline' \
                    or any(c['name'] == name for c in accepted):
                reason = 'missing or repeated name'
            elif type(alpha) not in (int, float) or not ALPHA_RANGE[0] <= alpha <= ALPHA_RANGE[1]:
                reason = f'alpha outside {ALPHA_RANGE[0]}..{ALPHA_RANGE[1]}'
            elif not isinstance(chosen, list) or not all(isinstance(f, str) and f in features for f in chosen):
                reason = 'unknown feature'
            elif type(window) is not int or (window and window < MIN_WINDOW):
                reason = f'train_window must be 0 or at least {MIN_WINDOW}'
        if reason:
            rejected.append({'proposal': item, 'reason': reason})
        else:
            accepted.append({'name': name, 'alpha': float(alpha), 'features': list(dict.fromkeys(chosen)),
                             'train_window': window})
    return accepted, rejected


def build_samples(table, target_table, times, horizon, task):
    """Rows with complete numeric features and an observed target. `position` indexes the data's timeline."""
    features = list(dict.fromkeys(c for row in table.values() for c in row))
    if any(len(k) != 1 for k in table) or len(set(times)) != len(times):
        raise ExperimentError('Experiments need one row per timestamp (one instrument). Run them per instrument.')
    position = {t: i for i, t in enumerate(times)}
    if not set(k[0] for k in table) <= set(position):
        raise ExperimentError('Feature timestamps must be timestamps of the dataset. Experiments do not support '
                              'resampled output; resample in load_data instead.')
    samples, skipped = [], 0
    for key in sorted(table):
        row, label = table[key], target_table.get(key)
        y = next(iter(label.values())) if label else None
        x = [row.get(f) for f in features]
        if not isinstance(y, float) or not all(isinstance(v, (float, bool)) for v in x) \
                or position[key[0]] + horizon >= len(times):
            skipped += 1
            continue
        if task == 'classification' and y not in (0.0, 1.0):
            raise ExperimentError('A classification target must be 0 or 1.')
        samples.append({'position': position[key[0]], 'time': key[0].isoformat(), 'x': [float(v) for v in x], 'y': y})
    if len(samples) < MIN_SAMPLES:
        raise ExperimentError(f'Only {len(samples)} complete labelled rows; at least {MIN_SAMPLES} are needed.')
    return features, samples, skipped


def purged(samples, boundary_position, horizon):
    """Training rows whose label period ends before the boundary."""
    return [s for s in samples if s['position'] + horizon < boundary_position]


def splits(samples, horizon):
    start = int(len(samples) * (1 - HOLDOUT_FRACTION))
    holdout = samples[start:]
    development = purged(samples, holdout[0]['position'], horizon)
    first = int(len(development) * FIRST_TRAIN_FRACTION)
    size = (len(development) - first) // FOLDS
    folds = []
    for i in range(FOLDS):
        lo = first + i * size
        score = development[lo:] if i == FOLDS - 1 else development[lo:lo + size]
        folds.append((purged(development, score[0]['position'], horizon), score))
    return development, holdout, folds


def span(rows):
    return {'start': rows[0]['time'], 'end': rows[-1]['time'], 'n': len(rows)}


def metrics(task, y, predicted):
    n = len(y)
    if task == 'regression':
        return {'rmse': math.sqrt(sum((a - b) ** 2 for a, b in zip(y, predicted)) / n),
                'mae': sum(abs(a - b) for a, b in zip(y, predicted)) / n}
    p = [min(1.0, max(0.0, v)) for v in predicted]
    hits = [(v >= 0.5) == (a == 1) for a, v in zip(y, p)]
    recall = [sum(h for h, a in zip(hits, y) if a == label) / y.count(label) for label in (0.0, 1.0) if label in y]
    return {'brier': sum((a - b) ** 2 for a, b in zip(y, p)) / n, 'accuracy': sum(hits) / n,
            'balanced_accuracy': sum(recall) / len(recall)}


def predict(adapter, config, features, train, score):
    """config None means the baseline: the training mean (for classification, the positive rate)."""
    y = [s['y'] for s in train]
    if config is None:
        return [sum(y) / len(y)] * len(score)
    if config['train_window']:
        train, y = train[-config['train_window']:], y[-config['train_window']:]
    if len(train) < MIN_WINDOW:
        raise ExperimentError(f'Fewer than {MIN_WINDOW} training rows remain after purging.')
    columns = [features.index(f) for f in config['features']] or list(range(len(features)))
    X, Xs = [[s['x'][j] for j in columns] for s in train], [[s['x'][j] for j in columns] for s in score]
    fit, apply = getattr(adapter, 'fit', None), getattr(adapter, 'predict', None)
    if bool(fit) != bool(apply):
        raise ExperimentError('Define both fit() and predict() in the adapter, or neither.')
    if not fit:
        return ridge_predict(ridge_fit(X, y, config), Xs)
    out = [float(v) for v in apply(fit(X, list(y), dict(config)), Xs)]
    if len(out) != len(Xs) or not all(map(math.isfinite, out)):
        raise ExperimentError('predict() must return one finite number per row.')
    return out


def evaluate(adapter, config, features, folds, task):
    results = [metrics(task, [s['y'] for s in score], predict(adapter, config, features, train, score))
               for train, score in folds]
    names = results[0]
    mean = {k: sum(r[k] for r in results) / len(results) for k in names}
    std = {k: math.sqrt(sum((r[k] - mean[k]) ** 2 for r in results) / len(results)) for k in names}
    return {'folds': results, 'mean': mean, 'std': std}


def frozen_hash(config, adapter_sha, data_sha):
    text = json.dumps({'config': config, 'adapter': adapter_sha, 'data': data_sha}, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def holdout_key(task, horizon, holdout):
    """Identifies the scored outcomes themselves, so changing features or models does not renew the holdout."""
    text = json.dumps([task, horizon, [(s['time'], s['y']) for s in holdout]])
    return hashlib.sha256(text.encode()).hexdigest()


def use_holdout(ledger_path, key, frozen, compute):
    """One frozen configuration per holdout. The same one may be repeated for reproduction."""
    ledger_path = Path(ledger_path)
    ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {}
    if key in ledger:
        if ledger[key]['frozen'] != frozen:
            raise ExperimentError(
                'This holdout has already scored a different configuration, adapter or dataset. Reusing it to choose '
                f'would invalidate it. Collect newer data, or see {ledger_path.name} for the recorded result.')
        return ledger[key]['result'], True
    result = compute()
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger[key] = {'frozen': frozen, 'result': result}
    ledger_path.write_text(json.dumps(ledger, indent=1) + '\n')
    return result, False
