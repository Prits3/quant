"""EXAMPLE logging helper for future runs. Not an integration with any particular system.

Call record() at the moment a model's inputs are assembled, before it predicts:

    log = SelectionLog('selection_log.csv')
    received = datetime.now(timezone.utc)      # at ingestion, right after the response arrives
    ...                                        # keep `received` with the value it belongs to
    log.record(decision_id='2026-01-02T10:00:00Z|power', asset='DE_POWER',
               decision_time=datetime.now(timezone.utc),
               features=[('wind_forecast', received, 'run-09')])

available_time must be observed when the data arrived. Do not pass a provider's event
or quote time, and do not estimate it. Pass None when it was not recorded.
"""
import csv
from datetime import datetime
from pathlib import Path

COLUMNS = ('decision_id', 'asset', 'feature', 'decision_time', 'available_time', 'version')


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

    def record(self, *, decision_id, asset, decision_time, features):
        """features: iterable of (name, available_time or None, version)."""
        if decision_time is None:
            raise ValueError('decision_time is required.')
        decided = _stamp(decision_time, 'decision_time')
        rows = [(decision_id, asset, name, decided, _stamp(available, 'available_time'), version)
                for name, available, version in features]
        with self.path.open('a', encoding='utf-8', newline='') as handle:
            writer = csv.writer(handle)
            if handle.tell() == 0:
                writer.writerow(COLUMNS)
            writer.writerows(rows)
