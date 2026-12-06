"""Price quantum jobs from a rate card and emit FinOps FOCUS cost rows.

FOCUS (FinOps Open Cost and Usage Specification, focus.finops.org) is the open
billing schema the big clouds now export. Quantum providers price differently
(per task, per shot, per second of QPU time, per gate shot, reserved hours), so
qfocus normalises each job into FOCUS columns, adding quantum detail as x_
custom columns, which FOCUS reserves for provider or user extensions.
"""
import csv, json
from collections import defaultdict
from datetime import datetime, timezone

FOCUS_COLUMNS = ["BillingAccountId", "BillingCurrency", "BillingPeriodStart", "BillingPeriodEnd",
                 "ChargePeriodStart", "ChargePeriodEnd", "ChargeCategory", "ChargeDescription",
                 "ProviderName", "PublisherName", "InvoiceIssuerName", "ServiceName", "ServiceCategory",
                 "ResourceId", "ResourceName", "RegionId", "SkuId", "PricingQuantity", "PricingUnit",
                 "ConsumedQuantity", "ConsumedUnit", "ListUnitPrice", "ListCost", "BilledCost",
                 "EffectiveCost", "Tags",
                 "x_Shots", "x_Tasks", "x_QpuSeconds", "x_Qubits", "x_TwoQubitGates", "x_JobId",
                 "x_UsefulResult"]

UNITS = {"task": "Tasks", "shot": "Shots", "second": "QPU-Seconds", "minute": "QPU-Minutes",
         "hour": "QPU-Hours", "gateshot": "Gate-Shots", "job": "Jobs"}


def load_rates(path):
    """Rate card JSON: {"currency": "USD", "devices": {"<provider>/<device>": {"components": [
    {"unit": "task", "price": 0.3}, {"unit": "shot", "price": 0.01}], "minimum": 0, "discount": 0.0}}}"""
    with open(path) as f:
        rc = json.load(f)
    for dev, spec in rc.get("devices", {}).items():
        for c in spec.get("components", []):
            if c["unit"] not in UNITS:
                raise ValueError(f"{dev}: unknown unit {c['unit']}; use one of {', '.join(UNITS)}")
    return rc


def _qty(job, unit):
    shots, tasks = float(job.get("shots") or 0), float(job.get("tasks") or 1)
    secs = float(job.get("qpu_seconds") or 0)
    gates = float(job.get("gates") or 0)
    return {"task": tasks, "shot": shots, "second": secs, "minute": secs / 60, "hour": secs / 3600,
            "gateshot": gates * shots, "job": 1}[unit]


def price_job(job, rates):
    key = f"{job['provider']}/{job['device']}"
    spec = rates["devices"].get(key)
    if spec is None:
        raise KeyError(f"no rate for {key}")
    lines, total = [], 0.0
    for c in spec["components"]:
        q = _qty(job, c["unit"])
        cost = q * c["price"]
        lines.append({"unit": c["unit"], "quantity": q, "price": c["price"], "list": cost})
        total += cost
    list_total = max(total, spec.get("minimum", 0))
    effective = list_total * (1 - spec.get("discount", 0))
    return {"key": key, "lines": lines, "list": list_total, "effective": effective}


def to_focus(jobs, rates, account="default"):
    rows, errors = [], []
    cur = rates.get("currency", "USD")
    for j in jobs:
        try:
            p = price_job(j, rates)
        except (KeyError, ValueError) as e:
            errors.append({"job": j.get("job_id"), "error": str(e)}); continue
        start = j.get("start") or j.get("end")
        end = j.get("end") or start
        month = (start or "1970-01-01")[:7]
        tags = {k[4:]: v for k, v in j.items() if k.startswith("tag_") and v}
        scale = p["effective"] / p["list"] if p["list"] else 0
        for ln in p["lines"]:
            rows.append({
                "BillingAccountId": account, "BillingCurrency": cur,
                "BillingPeriodStart": f"{month}-01T00:00:00Z", "BillingPeriodEnd": "",
                "ChargePeriodStart": start, "ChargePeriodEnd": end,
                "ChargeCategory": "Usage", "ChargeDescription": f"{j['device']} {ln['unit']}s",
                "ProviderName": j["provider"], "PublisherName": j["provider"], "InvoiceIssuerName": j.get("reseller", j["provider"]),
                "ServiceName": j.get("service", "Quantum Computing"), "ServiceCategory": "Compute",
                "ResourceId": p["key"], "ResourceName": j["device"], "RegionId": j.get("region", ""),
                "SkuId": f"{p['key']}:{ln['unit']}", "PricingQuantity": ln["quantity"], "PricingUnit": UNITS[ln["unit"]],
                "ConsumedQuantity": ln["quantity"], "ConsumedUnit": UNITS[ln["unit"]],
                "ListUnitPrice": ln["price"], "ListCost": round(ln["list"], 6),
                "BilledCost": round(ln["list"] * scale, 6), "EffectiveCost": round(ln["list"] * scale, 6),
                "Tags": json.dumps(tags, sort_keys=True),
                "x_Shots": j.get("shots", ""), "x_Tasks": j.get("tasks", 1), "x_QpuSeconds": j.get("qpu_seconds", ""),
                "x_Qubits": j.get("qubits", ""), "x_TwoQubitGates": j.get("gates", ""), "x_JobId": j.get("job_id", ""),
                "x_UsefulResult": j.get("useful", ""),
            })
        # minimum charge top-up as its own line so totals reconcile
        line_sum = sum(l["list"] for l in p["lines"])
        if p["list"] > line_sum + 1e-12:
            extra = p["list"] - line_sum
            rows.append({**rows[-1], "ChargeDescription": f"{j['device']} minimum charge", "SkuId": f"{p['key']}:minimum",
                         "PricingQuantity": 1, "PricingUnit": "Jobs", "ConsumedQuantity": 1, "ConsumedUnit": "Jobs",
                         "ListUnitPrice": round(extra, 6), "ListCost": round(extra, 6),
                         "BilledCost": round(extra * scale, 6), "EffectiveCost": round(extra * scale, 6)})
    for r in rows:
        r["BillingPeriodEnd"] = _next_month(r["BillingPeriodStart"])
    return rows, errors


def _next_month(s):
    y, m = int(s[:4]), int(s[5:7])
    y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return f"{y:04d}-{m:02d}-01T00:00:00Z"


def chargeback(rows, by="team"):
    out = defaultdict(lambda: {"effective": 0.0, "list": 0.0, "jobs": set(), "shots": 0.0})
    for r in rows:
        k = json.loads(r["Tags"] or "{}").get(by, "untagged")
        o = out[k]
        o["effective"] += float(r["EffectiveCost"]); o["list"] += float(r["ListCost"]); o["jobs"].add(r["x_JobId"])
        if r["PricingUnit"] == "Shots":
            o["shots"] += float(r["PricingQuantity"])
    return {k: {"effective": round(v["effective"], 2), "list": round(v["list"], 2), "jobs": len(v["jobs"]),
                "shots": int(v["shots"])} for k, v in sorted(out.items(), key=lambda kv: -kv[1]["effective"])}


def check_budgets(rows, budgets, by="team", warn_at=0.8):
    cb = chargeback(rows, by)
    alerts = []
    for k, limit in budgets.items():
        spent = cb.get(k, {}).get("effective", 0.0)
        ratio = spent / limit if limit else float("inf")
        if ratio >= 1:
            alerts.append({"key": k, "level": "over", "spent": spent, "budget": limit, "ratio": round(ratio, 3)})
        elif ratio >= warn_at:
            alerts.append({"key": k, "level": "warn", "spent": spent, "budget": limit, "ratio": round(ratio, 3)})
    return alerts


def unit_economics(rows, by="ResourceName"):
    """Cost per job and cost per useful result: the number a quantum programme should be judged on."""
    agg = defaultdict(lambda: {"cost": 0.0, "jobs": set(), "useful": set()})
    for r in rows:
        k = r[by] if by in r else json.loads(r["Tags"] or "{}").get(by, "untagged")
        a = agg[k]; a["cost"] += float(r["EffectiveCost"]); a["jobs"].add(r["x_JobId"])
        if str(r.get("x_UsefulResult", "")).lower() in ("1", "true", "yes"):
            a["useful"].add(r["x_JobId"])
    return {k: {"cost": round(v["cost"], 2), "jobs": len(v["jobs"]),
                "cost_per_job": round(v["cost"] / len(v["jobs"]), 4) if v["jobs"] else None,
                "useful_results": len(v["useful"]),
                "cost_per_useful_result": round(v["cost"] / len(v["useful"]), 2) if v["useful"] else None}
            for k, v in agg.items()}


def read_jobs(path):
    with open(path) as f:
        if path.endswith(".csv"):
            return list(csv.DictReader(f))
        return [json.loads(l) for l in f if l.strip()]


def write_focus_csv(rows, fh):
    w = csv.DictWriter(fh, fieldnames=FOCUS_COLUMNS, extrasaction="ignore")
    w.writeheader(); w.writerows(rows)
