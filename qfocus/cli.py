"""qfocus: FinOps for quantum computing, in the FOCUS billing format."""
import argparse, csv, json, sys
from .core import load_rates, read_jobs, to_focus, chargeback, check_budgets, unit_economics, write_focus_csv


def main(argv=None):
    ap = argparse.ArgumentParser(prog="qfocus", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("export", "chargeback", "budget", "unit"):
        s = sub.add_parser(name)
        s.add_argument("jobs", help="job log CSV or JSONL (provider, device, shots, tasks, qpu_seconds, gates, tag_*)")
        s.add_argument("--rates", required=True, help="rate card JSON")
        s.add_argument("--account", default="default")
        if name == "export":
            s.add_argument("-o", "--out", default="-")
        if name in ("chargeback", "budget"):
            s.add_argument("--by", default="team")
        if name == "budget":
            s.add_argument("--budgets", required=True, help='JSON like {"chemistry": 5000}')
            s.add_argument("--warn-at", type=float, default=0.8)
        if name == "unit":
            s.add_argument("--by", default="ResourceName")
    a = ap.parse_args(argv)
    try:
        rows, errors = to_focus(read_jobs(a.jobs), load_rates(a.rates), a.account)
    except (OSError, ValueError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr); return 2
    for e in errors:
        print(f"warning: job {e['job']}: {e['error']}", file=sys.stderr)
    if a.cmd == "export":
        if a.out == "-":
            write_focus_csv(rows, sys.stdout)
        else:
            with open(a.out, "w", newline="") as fh:
                write_focus_csv(rows, fh)
            print(f"wrote {len(rows)} FOCUS rows to {a.out}", file=sys.stderr)
        return 1 if errors else 0
    if a.cmd == "chargeback":
        for k, v in chargeback(rows, a.by).items():
            print(f"{k:<20} {v['effective']:>12,.2f}  ({v['jobs']} jobs, {v['shots']:,} shots)")
        return 0
    if a.cmd == "budget":
        al = check_budgets(rows, json.loads(open(a.budgets).read()), a.by, a.warn_at)
        for x in al:
            print(f"{x['level'].upper():5} {x['key']}: {x['spent']:,.2f} of {x['budget']:,.2f} ({x['ratio']:.0%})")
        if not al:
            print("all budgets within limits")
        return 1 if any(x["level"] == "over" for x in al) else 0
    for k, v in unit_economics(rows, a.by).items():
        cpu = "n/a" if v["cost_per_useful_result"] is None else f"{v['cost_per_useful_result']:,.2f}"
        print(f"{k:<20} cost {v['cost']:>10,.2f}  jobs {v['jobs']:>5}  per job {v['cost_per_job']:>8}  per useful result {cpu}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
