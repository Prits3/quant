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

Upgrading from 0.7.0: a log in the old six-column layout keeps working while you use only the old
fields. Using a new field, or pointing at a file with other columns, writes to NAME.v2.csv (then v3 ...)
next to it, with a warning. The existing file is never rewritten. record() returns the path it wrote.
"""
import csv
import warnings
from datetime import datetime
from pathlib import Path

COLUMNS = ('decision_id', 'asset', 'feature', 'decision_time', 'available_time',
           'pipeline_id', 'run_id', 'stage', 'source', 'version', 'event_time', 'max_age_hours')
STAGES = ('training', 'validation', 'inference', 'backtest')
LEGACY_COLUMNS = ('decision_id', 'asset', 'feature', 'decision_time', 'available_time', 'version')  # 0.7.0
OLDER_LAYOUTS = (COLUMNS[:-1], LEGACY_COLUMNS)  # 0.8.0 and 0.7.0 logs stay usable for the fields they have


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
        feature, available_time, version, source, event_time, max_age_hours (only feature is required)."""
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
            unknown = set(item) - {'feature', 'available_time', 'version', 'source', 'event_time', 'max_age_hours'}
            if unknown:
                raise ValueError('Unknown feature keys: ' + ', '.join(sorted(unknown)))
            rows.append((decision_id, asset, item['feature'], decided,
                         _stamp(item.get('available_time'), 'available_time'), pipeline_id, run_id, stage,
                         item.get('source', ''), item.get('version', ''),
                         _stamp(item.get('event_time'), 'event_time'),
                         '' if item.get('max_age_hours') is None else item['max_age_hours']))
        path, columns = self._target(rows)
        with path.open('a', encoding='utf-8', newline='') as handle:
            writer = csv.writer(handle)
            if handle.tell() == 0:
                writer.writerow(columns)
            writer.writerows([row[COLUMNS.index(c)] for c in columns] for row in rows)
        return path

    def _target(self, rows):
        """The file to append to and its column order. Never changes an existing file's layout."""
        used = {name for row in rows for name, value in zip(COLUMNS, row) if value != ''}
        path, number = self.path, 1
        while True:
            header = None
            if path.exists() and path.stat().st_size:
                with path.open(encoding='utf-8-sig', newline='') as handle:
                    header = tuple(next(csv.reader(handle), ()))
            if header is None or header == COLUMNS:
                columns = COLUMNS
                break
            if header in OLDER_LAYOUTS and used <= set(header):
                columns = header
                break
            number += 1
            path = self.path.with_name(f'{self.path.stem}.v{number}{self.path.suffix}')
        if path != self.path:
            warnings.warn(f'{self.path.name} has a different column layout, so these rows go to {path.name}. '
                          f'{self.path.name} is unchanged. Point your audit at {path.name} for new records.',
                          stacklevel=3)
        return path, columns
