import csv
import io
import math
import unittest
from audit import audit


def make_csv(*rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=['decision_id', 'asset', 'feature', 'decision_time', 'available_time', 'event_time'])
    writer.writeheader()
    for update in rows:
        row = dict(decision_id='d1', asset='POWER', feature='wind',
                   decision_time='2026-01-02T10:00:00Z',
                   available_time='2026-01-02T09:00:00Z',
                   event_time='2026-01-02T16:00:00Z')
        row.update(update)
        writer.writerow(row)
    return out.getvalue()


class AuditTest(unittest.TestCase):
    def test_future_forecast_target_is_valid(self):
        self.assertEqual(audit(make_csv({}))['flagged_rows'], 0)

    def test_late_revision_of_old_observation(self):
        r = audit(make_csv(dict(event_time='2026-01-01T10:00:00Z', available_time='2026-01-02T11:00:00Z')))
        self.assertEqual(r['checks'], {'FUTURE_DATA': 1})

    def test_timezone_offsets_compare_as_instants(self):
        self.assertEqual(audit(make_csv(dict(available_time='2026-01-02T10:30:00+02:00')))['flagged_rows'], 0)

    def test_ambiguous_naive_timestamp_rejected(self):
        r = audit(make_csv(dict(available_time='2026-10-25T02:30:00')))
        self.assertIn('INVALID_AVAILABLE_TIME', r['checks'])

    def test_dst_repeated_hour_distinguished(self):
        r = audit(make_csv(dict(decision_time='2026-10-25T02:30:00+02:00', available_time='2026-10-25T02:15:00+01:00')))
        self.assertIn('FUTURE_DATA', r['checks'])

    def test_missing_availability_never_passes(self):
        self.assertEqual(audit(make_csv(dict(available_time='')))['checks'], {'UNKNOWN_AVAILABILITY': 1})

    def test_empty_identity_flagged(self):
        self.assertIn('MISSING_IDENTITY', audit(make_csv(dict(asset='')))['checks'])

    def test_safety_buffer_and_boundary(self):
        c = make_csv(dict(available_time='2026-01-02T09:59:55Z'))
        self.assertIn('SAFETY_MARGIN', audit(c, safety_seconds=6)['checks'])
        self.assertEqual(audit(c, safety_seconds=5)['flagged_rows'], 0)

    def test_staleness_boundary(self):
        c = make_csv(dict(available_time='2026-01-01T10:00:00Z'))
        self.assertEqual(audit(c)['flagged_rows'], 0)
        self.assertIn('STALE_DATA', audit(c, max_age_hours=23.99)['checks'])

    def test_duplicate_selected_feature_requires_review(self):
        self.assertIn('DUPLICATE_SELECTION', audit(make_csv({}, {}))['checks'])

    def test_decisions_not_accidentally_combined(self):
        r = audit(make_csv({}, dict(decision_id='d2')))
        self.assertEqual(r['flagged_rows'], 0)

    def test_inconsistent_decision_time(self):
        r = audit(make_csv({}, dict(feature='load', decision_time='2026-01-02T11:00:00Z')))
        self.assertIn('INCONSISTENT_DECISION_TIME', r['checks'])

    def test_schema_errors(self):
        for text in ['', 'asset,asset\nPOWER,POWER\n', make_csv()]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                audit(text)

    def test_nonfinite_and_negative_settings(self):
        for age, buffer in [(math.inf, 0), (0, 0), (24, math.nan), (24, -1)]:
            with self.subTest(age=age, buffer=buffer), self.assertRaises(ValueError):
                audit(make_csv({}), age, buffer)

    def test_csv_bom_supported(self):
        self.assertEqual(audit('\ufeff' + make_csv({}))['rows'], 1)

    def test_malformed_row(self):
        self.assertIn('INVALID_ROW', audit(make_csv({}) + 'bad,row\n')['checks'])

    def test_synthetic_fixture_expected_findings(self):
        from pathlib import Path
        text = (Path(__file__).resolve().parents[1] / 'examples/energy_features.csv').read_text()
        r = audit(text)
        self.assertEqual(r['rows'], 8)
        self.assertEqual(r['flagged_rows'], 4)
        self.assertEqual(r['checks'], {'DUPLICATE_SELECTION': 1, 'FUTURE_DATA': 1, 'STALE_DATA': 1, 'UNKNOWN_AVAILABILITY': 1})


if __name__ == '__main__':
    unittest.main()
