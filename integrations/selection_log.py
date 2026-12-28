"""Logging/export helper any Python pipeline can call. Standard library only; copy this one file if you like.

Call record() at the moment a model's inputs are assembled, before it predicts:

    received = datetime.now(timezone.utc)      # at ingestion, right after the response arrives
    ...                                        # keep `received` with the value it belongs to
    log = SelectionLog('selection_log.csv')
    log.record(decision_id='2026-01-02T10:00:00Z|power', asset='DE_POWER',
               decision_time=datetime.now(timezone.utc),
               pipeline_id='day-ahead', run_id='2026-01-02', stage='inference',
               features=[{'feature': 'wind_forecast', 'available_time': received, 'version': 'run-09',
                          'source': 'vendor-x', 'event_time': target_hour}])

available_time must be observed when the data arrived. Do not pass a provider's event
or quote time (that is event_time), and do not estimate it. Pass None when it was not
recorded. For training rows, decision_time is the historical cutoff being simulated.
See docs/INTEGRATION.md.
"""
import csv
from datetime import datetime
from pathlib import Path

COLUMNS = ('decision_id', 'asset', 'feature', 'decision_time', 'available_time',
           'pipeline_id', 'run_id', 'stage', 'source', 'version', 'event_time')
STAGES = ('training', 'validation', 'inference', 'backtest')


def _stamp(value, name):
    if value is None:
        return ''
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f'{name} must be a timezone-aware datetime.')
    return value.isoformat()


class SelectionLog:
    """Append one row per selected feature. Single-writer; add locking for several processes."""

    def __init__(self, path):
        self.path = Path(path)

    def record(self, *, decision_id, asset, decision_time, features, pipeline_id='', run_id='', stage=''):
        """features: (name, available_time or None, version) tuples, or dicts with the keys
        feature, available_time, version, source, event_time (only feature is required)."""
        if decision_time is None:
            raise ValueError('decision_time is required.')
        if stage and stage not in STAGES:
            raise ValueError(f'stage must be one of {", ".join(STAGES)}, or empty if unknown.')
        decided = _stamp(decision_time, 'decision_time')
        rows = []
        for item in features:
            if not isinstance(item, dict):
                name, available, version = item
                item = {'feature': name, 'available_time': available, 'version': version}
            unknown = set(item) - {'feature', 'available_time', 'version', 'source', 'event_time'}
            if unknown:
                raise ValueError('Unknown feature keys: ' + ', '.join(sorted(unknown)))
            rows.append((decision_id, asset, item['feature'], decided,
                         _stamp(item.get('available_time'), 'available_time'), pipeline_id, run_id, stage,
                         item.get('source', ''), item.get('version', ''),
                         _stamp(item.get('event_time'), 'event_time')))
        if self.path.exists() and self.path.stat().st_size:
            with self.path.open(encoding='utf-8', newline='') as handle:
                if tuple(next(csv.reader(handle), ())) != COLUMNS:
                    raise ValueError(f'{self.path.name} has different columns; start a new log file.')
        with self.path.open('a', encoding='utf-8', newline='') as handle:
            writer = csv.writer(handle)
            if handle.tell() == 0:
                writer.writerow(COLUMNS)
            writer.writerows(rows)
