"""Trailing-window features only. SYNTHETIC demonstration, standard library."""
import math

SYNTHETIC = True
NOTE = 'Controlled example: every feature at t uses closes up to t only.'
HORIZON = 1            # the target looks this many rows ahead
TASK = 'regression'
TARGET_COLUMNS = ['target']
ATOL, RTOL = 1e-9, 1e-9


def compute_features(data):
    close = [row['close'] for row in data]
    out = []
    for i, row in enumerate(data):
        r = {'timestamp': row['timestamp'], 'return_1': None, 'momentum_5': None, 'mean_ratio_10': None}
        if i >= 1:
            r['return_1'] = math.log(close[i] / close[i - 1])
        if i >= 5:
            r['momentum_5'] = math.log(close[i] / close[i - 5])
        if i >= 9:
            r['mean_ratio_10'] = close[i] / (sum(close[i - 9:i + 1]) / 10) - 1
        out.append(r)
    return out


def target(data):
    """Log return from t to t+1. It uses the future by definition, so it is never a feature."""
    close = [row['close'] for row in data]
    return [{'timestamp': row['timestamp'],
             'target': math.log(close[i + 1] / close[i]) if i + 1 < len(close) else None}
            for i, row in enumerate(data)]
