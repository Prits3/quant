"""Record what a pipeline actually used, then audit it. Standard library only; any asset, any model.

    rec = Recorder('asof_log', pipeline_id='signal')
    price = rec.receive('mid_price', fetch_price(), source='my-exchange')   # 1. when the data arrives
    x = rec.decide('BTC-USD', [price])                                      # 2. immediately before predicting
    model.predict(x['mid_price'])
    print(summarize(rec.audit()))

receive() stamps the current time, so call it where the data really arrives. For data you did not receive just now
(training, backtests, caches) use historical() and pass the arrival time that was recorded back then, or None.
Nothing here estimates a timestamp. See docs/INTEGRATION.md.

It sees only what you pass through it: an input your model reads some other way is not recorded.
"""
import gzip
import hashlib
import importlib.util
import json
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _load(name, relative):
    """Import one quant file under a private name, so a project's own audit.py or memo.py cannot collide with it."""
    spec = importlib.util.spec_from_file_location(f'_asof_{name}', ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_audit = _load('audit', 'audit.py')
_theirs = sys.modules.get('audit')
sys.modules['audit'] = _audit          # memo.py imports "audit"; give it ours just while it loads
try:
    _memo = _load('memo', 'memo.py')
finally:
    if _theirs is None:
        del sys.modules['audit']
    else:
        sys.modules['audit'] = _theirs
_log = _load('selection_log', 'integrations/selection_log.py')

LOCAL_MAX_BYTES, LOCAL_MAX_ROWS = _audit.LOCAL_MAX_BYTES, _audit.LOCAL_MAX_ROWS
audit, findings_csv, summarize = _audit.audit, _audit.findings_csv, _audit.summarize
build_memo, STAGES, SelectionLog = _memo.build_memo, _log.STAGES, _log.SelectionLog

__all__ = ['Recorder', 'Input', 'summarize']


def _serialise(value):
    """Stable bytes for a value, so the same content always gets the same version."""
    if isinstance(value, bytes):
        return value
    if hasattr(value, 'to_json'):                              # pandas
        return value.to_json(date_format='iso').encode()
    if hasattr(value, 'tobytes') and hasattr(value, 'dtype'):  # numpy
        return f'{value.dtype}{getattr(value, "shape", "")}'.encode() + value.tobytes()

    def other(item):
        if isinstance(item, datetime):
            return item.isoformat()
        raise TypeError(f'Cannot version a {type(item).__name__} by its content; pass version="...".')
    return json.dumps(value, sort_keys=True, default=other).encode()


class Input:
    """One version of one feature, with the arrival time observed (or supplied) for it."""

    def __init__(self, feature, value, available_time, live, source, event_time, version, max_age_hours):
        self.feature, self.value, self.available_time, self.live = feature, value, available_time, live
        self.source, self.event_time, self.version = source, event_time, version
        self.max_age_hours = max_age_hours


class Recorder:
    """One writer per folder. `clock` exists for reproducible synthetic examples; leave it unset in real use."""

    def __init__(self, folder, *, pipeline_id, stage='inference', run_id=None, keep_sources=True, clock=None):
        if stage not in STAGES:
            raise ValueError(f'stage must be one of {", ".join(STAGES)}.')
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.pipeline_id, self.stage, self.keep_sources = pipeline_id, stage, keep_sources
        self.run_id = run_id or self.clock().strftime('%Y%m%dT%H%M%S.%fZ')
        self.log = SelectionLog(self.folder / 'selection_log.csv')
        self.path = self.log.path

    def receive(self, feature, value, *, source='', event_time=None, version=None, max_age_hours=None):
        """Call where the data arrives: the arrival time is now."""
        return self._input(feature, value, self.clock(), True, source, event_time, version, max_age_hours)

    def historical(self, feature, value, *, available_time, source='', event_time=None, version=None,
                   max_age_hours=None):
        """For stored data. available_time is what was recorded when it first arrived, or None if nothing was."""
        return self._input(feature, value, available_time, False, source, event_time, version, max_age_hours)

    def _input(self, feature, value, available, live, source, event_time, version, max_age_hours):
        if available is not None and available.utcoffset() is None:
            raise ValueError('available_time must be timezone-aware.')
        if version is None:
            raw = _serialise(value)
            version = hashlib.sha256(raw).hexdigest()[:16]
            if self.keep_sources:
                target = self.folder / 'sources' / f'{version}.gz'
                try:
                    target.parent.mkdir(exist_ok=True)
                    if not target.exists():
                        target.write_bytes(gzip.compress(raw, mtime=0))
                except OSError as exc:
                    warnings.warn(f'quant could not keep a source copy: {exc}', stacklevel=3)
        return Input(feature, value, available, live, source, event_time, version, max_age_hours)

    def decide(self, asset, inputs, *, cutoff=None, decision_id=None):
        """Record the versions used for one decision and return {feature: value}.

        cutoff defaults to now. Pass it when the decision is defined at a fixed instant (a bar close, an auction),
        and always for training, validation and backtest rows: it is the historical cutoff being simulated.
        """
        if cutoff is None:
            if self.stage != 'inference':
                raise ValueError(f'{self.stage} rows need cutoff=: the historical instant being simulated.')
            cutoff = self.clock()
        if self.stage != 'inference' and any(i.live for i in inputs):
            raise ValueError(f'In {self.stage}, use historical(): the time you load stored data is not its arrival time.')
        try:
            self.log.record(
                decision_id=decision_id or f'{asset}|{cutoff.isoformat()}', asset=asset, decision_time=cutoff,
                pipeline_id=self.pipeline_id, run_id=self.run_id, stage=self.stage,
                features=[{'feature': i.feature, 'available_time': i.available_time, 'source': i.source,
                           'version': i.version, 'event_time': i.event_time,
                           'max_age_hours': i.max_age_hours} for i in inputs])
        except OSError as exc:  # a full disk must not stop a prediction
            warnings.warn(f'quant did not record this decision: {exc}', stacklevel=2)
        return {i.feature: i.value for i in inputs}

    def audit(self, max_age_hours=24, safety_seconds=0):
        """Audit the log and write report.json, findings.csv and memo.html next to it."""
        if not self.path.exists():
            raise ValueError('Nothing has been recorded yet.')
        text = self.path.read_text(encoding='utf-8')
        report = audit(text, max_age_hours, safety_seconds, self.path.name, LOCAL_MAX_ROWS, LOCAL_MAX_BYTES)
        for name, body in (('report.json', json.dumps(report, indent=2) + '\n'),
                           ('findings.csv', findings_csv(report)), ('memo.html', build_memo(report, text))):
            (self.folder / name).write_text(body, encoding='utf-8', newline='')
        return report
