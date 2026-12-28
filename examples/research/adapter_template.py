"""Copy this file, point the two functions at your own code, then run:

    python3 research.py check --adapter my_adapter.py --data my_prices.csv

Needs pandas (pip install -r requirements-research.txt). Without load_data() the file is read
as a list of dicts and no packages are needed (see clean_adapter.py).
"""
import numpy as np
import pandas as pd

HORIZON = 1                  # how many rows ahead target() looks
TASK = 'regression'          # or 'classification' (target 0 or 1)
TARGET_COLUMNS = ['target']  # label columns: removed from the data and never compared
ATOL, RTOL = 1e-9, 1e-9      # differences within these are equal
CONFIG = {'window': 10}      # fixed settings, recorded in the report
ROW_STAMP = 'close'          # what a row's timestamp means: 'close' (row complete) or 'open' (bar just started).
                             # CHECK THIS: many data vendors stamp bars at their open time.
# KNOWN_AT_STAMP = ['open']  # with 'open': the columns already known at that moment


def load_data(path):
    """One row per timestamp, stamped when the row is COMPLETE (a bar's close time, not its open)."""
    return pd.read_csv(path, parse_dates=['timestamp'], index_col='timestamp')


def compute_features(data):
    """Return a timestamp-indexed DataFrame. Replace the body with a call to your own function."""
    out = pd.DataFrame(index=data.index)
    out['return_1'] = np.log(data['close']).diff()
    out['mean_ratio'] = data['close'] / data['close'].rolling(CONFIG['window']).mean() - 1
    return out


def target(data):
    """Only needed for experiments."""
    log = np.log(data['close'])
    return (log.shift(-HORIZON) - log).rename('target')


# Optional. Transparent built-in ridge regression is used when these are absent.
# def fit(X, y, config):    ...return a model
# def predict(model, X):    ...return one number per row
#
# Optional, only with GENUINE arrival times (never inferred). Rows in quant's CSV contract:
# def availability(data):
#     return [{'decision_id': ..., 'asset': ..., 'feature': ..., 'decision_time': ..., 'available_time': ...}]
