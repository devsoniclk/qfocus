# qfocus

FinOps for quantum computing. qfocus turns quantum job logs from any provider into rows in the FOCUS billing format (FinOps Open Cost and Usage Specification, focus.finops.org), the open standard the major clouds now use for cost exports. Then it does what finance teams need: chargeback by team or project, budget alerts, and cost per useful result.

Quantum providers price in incompatible units: per task, per shot, per gate shot, per second of QPU time, minimum charges, committed-use discounts. Cloud cost tools understand FOCUS but not quantum. qfocus prices each job from your rate card and writes standard FOCUS columns, with quantum detail (shots, tasks, QPU seconds, qubits, gates, job id) as `x_` custom columns, which the specification reserves for extensions. The output drops into any FOCUS-aware FinOps tool.

```
qfocus export examples/jobs.csv --rates examples/rates.json -o quantum-focus.csv
qfocus chargeback examples/jobs.csv --rates examples/rates.json --by team
qfocus budget examples/jobs.csv --rates examples/rates.json --budgets budgets.json   # exits 1 if over
qfocus unit examples/jobs.csv --rates examples/rates.json --by project               # cost per useful result
```

Job logs are CSV or JSONL with `provider, device, start, end, shots, tasks, qpu_seconds, gates, qubits, useful` and any `tag_*` columns. Rates are a JSON rate card per `provider/device` with components in `task`, `shot`, `gateshot`, `second`, `minute`, `hour` or `job` units, plus optional `minimum` and `discount`. Totals always reconcile: minimum charges appear as their own line.

**The example rate card is a placeholder.** Use your contracted or published prices.

## Install

```bash
pip install "git+https://github.com/devsoniclk/qfocus.git"
```

## Why it matters

Enterprise quantum programmes get judged on cost per useful result, not on shots. That number needs clean, comparable billing data across vendors first.

## Related work

FOCUS covers cloud, SaaS and data centre billing; we found no open source tool that maps quantum computing charges into it.

MIT licensed. No dependencies.
