"""Three deliberate defects next to one clean feature. SYNTHETIC demonstration."""
import math
import statistics

SYNTHETIC = True
NOTE = ('Controlled injected defects: a negative shift, a centred rolling mean and normalisation over the whole '
        'dataset. trailing_ratio_10 is correct and should not be reported.')
HORIZON = 1
TASK = 'regression'
TARGET_COLUMNS = ['target']
ATOL, RTOL = 1e-9, 1e-9


def compute_features(data):
    close = [row['close'] for row in data]
    mean, deviation = statistics.fmean(close), statistics.pstdev(close)   # DEFECT 3: uses every row
    out = []
    for i, row in enumerate(data):
        out.append({
            'timestamp': row['timestamp'],
            'trailing_ratio_10': close[i] / (sum(close[i - 9:i + 1]) / 10) - 1 if i >= 9 else None,
            # DEFECT 1: the value of shift(-1), tomorrow's return.
            'shifted_return': math.log(close[i + 1] / close[i]) if i + 1 < len(close) else None,
            # DEFECT 2: a centred window includes two later rows.
            'centred_mean_5': sum(close[i - 2:i + 3]) / 5 if 2 <= i < len(close) - 2 else None,
            'full_zscore': (close[i] - mean) / deviation,
        })
    return out


def target(data):
    close = [row['close'] for row in data]
    return [{'timestamp': row['timestamp'],
             'target': math.log(close[i + 1] / close[i]) if i + 1 < len(close) else None}
            for i, row in enumerate(data)]
