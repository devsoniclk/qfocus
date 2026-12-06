import io, json, os, tempfile, unittest
from qfocus.core import price_job, to_focus, chargeback, check_budgets, unit_economics, load_rates, read_jobs, write_focus_csv, FOCUS_COLUMNS

HERE = os.path.dirname(__file__)
EX = os.path.join(HERE, "..", "examples")


class T(unittest.TestCase):
    def setUp(self):
        self.rates = load_rates(os.path.join(EX, "rates.json"))
        self.jobs = read_jobs(os.path.join(EX, "jobs.csv"))

    def test_price_components(self):
        p = price_job(self.jobs[1], self.rates)
        self.assertAlmostEqual(p["list"], 0.30 + 4000 * 0.001)

    def test_minimum_and_gateshots(self):
        p = price_job(self.jobs[0], self.rates)  # 0.30 + 120*1000*0.0001 = 12.3
        self.assertAlmostEqual(p["list"], 12.3)
        small = dict(self.jobs[0], shots="10", gates="10")
        self.assertAlmostEqual(price_job(small, self.rates)["list"], 1.0)

    def test_discount(self):
        p = price_job(self.jobs[2], self.rates)
        self.assertAlmostEqual(p["effective"], 300 * 1.6 * 0.8)

    def test_focus_reconciles(self):
        rows, err = to_focus(self.jobs, self.rates)
        self.assertFalse(err)
        total = sum(r["EffectiveCost"] for r in rows)
        expect = sum(price_job(j, self.rates)["effective"] for j in self.jobs)
        self.assertAlmostEqual(total, expect, places=4)
        self.assertTrue(all(set(FOCUS_COLUMNS) <= set(r) for r in rows))
        self.assertEqual(rows[0]["BillingPeriodEnd"], "2026-12-01T00:00:00Z")

    def test_minimum_line_reconciles(self):
        j = dict(self.jobs[0], shots="10", gates="10")
        rows, _ = to_focus([j], self.rates)
        self.assertAlmostEqual(sum(r["ListCost"] for r in rows), 1.0)

    def test_unknown_device_reported(self):
        rows, err = to_focus([dict(self.jobs[0], device="nope")], self.rates)
        self.assertEqual(len(err), 1)

    def test_chargeback_and_budget(self):
        rows, _ = to_focus(self.jobs, self.rates)
        cb = chargeback(rows)
        self.assertIn("untagged", cb)
        self.assertGreater(cb["finance"]["effective"], cb["chemistry"]["effective"])
        al = check_budgets(rows, {"finance": 100, "chemistry": 10000})
        self.assertEqual([a["key"] for a in al], ["finance"])

    def test_unit_economics(self):
        rows, _ = to_focus(self.jobs, self.rates)
        u = unit_economics(rows, "project")
        self.assertEqual(u["portfolio"]["useful_results"], 1)
        self.assertIsNone(u["untagged"]["cost_per_useful_result"])

    def test_csv(self):
        rows, _ = to_focus(self.jobs, self.rates)
        b = io.StringIO(); write_focus_csv(rows, b)
        self.assertTrue(b.getvalue().startswith("BillingAccountId,BillingCurrency"))


if __name__ == "__main__":
    unittest.main()
