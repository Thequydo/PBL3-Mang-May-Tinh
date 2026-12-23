"""Train and evaluate a separate RL-AAPQ policy with a fixed batch limit of 3."""

import csv
import json
from pathlib import Path

import numpy as np

from can_gateway_engine import generate_burst_workload, generate_overload_660_workload, simulate_can_bus_arbitration
from run_rl_extended_eval import (
    generate_dynamic_variable_workload,
    generate_near_limit_500_workload,
    load_trained_q_table,
    run_policy_episode,
)
from train_rl_aapq import ACTIONS, train_q_table


def main() -> None:
    sim = Path(__file__).resolve().parent
    # Reuse every distinct aging/guard pair, including the fixed AAPQ baseline.
    actions = list(dict.fromkeys((3, scale, guard) for _, scale, guard in ACTIONS))
    print("Training fixed-K policy (360 episodes)", flush=True)
    q, rewards, _ = train_q_table(actions)
    fallback_high = actions.index((3, *ACTIONS[2][1:]))
    fallback_other = actions.index((3, *ACTIONS[4][1:]))
    lut = [
        (fallback_high if state // 18 == 2 else fallback_other)
        if np.allclose(row, -120.0) else int(np.argmax(row))
        for state, row in enumerate(q)
    ]
    fixed_q = np.eye(len(actions))[lut]
    original_q = load_trained_q_table(str(sim / "rl_policy_lut.json"))
    results = sim / "results_csv"
    scenarios = {
        "Burst_225fps": generate_burst_workload,
        "NearLimit_500fps": generate_near_limit_500_workload,
        "Overload_660fps": generate_overload_660_workload,
        "Dynamic_Variable": generate_dynamic_variable_workload,
    }
    methods = [
        ("AAPQ_BATCH", "AAPQ_BATCH", original_q, ACTIONS),
        ("RL_AAPQ", "RL_AAPQ", original_q, ACTIONS),
        ("RL_AAPQ_K3", "RL_AAPQ", fixed_q, actions),
    ]
    rows = []
    summaries = []
    for scenario, generate in scenarios.items():
        by_method = {name: [] for name, *_ in methods}
        for i in range(10):
            seed = 3000 + 19 * i
            bus, _ = simulate_can_bus_arbitration(generate(30.0, np.random.default_rng(seed)))
            for name, method, table, action_set in methods:
                sent, dropped, accepted, high_in = run_policy_episode(
                    bus, 30.0, method, table, np.random.default_rng(7000 + 13 * i), rl_actions=action_set
                )
                waits = [[f.dispatch_ms - f.bus_done_ms for f in sent if f.priority == cls] for cls in range(3)]
                metrics = {}
                for label, samples in zip(("high", "med", "low"), waits):
                    metrics[f"{label}_p95_ms"], metrics[f"{label}_p99_ms"] = np.percentile(samples, [95, 99])
                on_time = sum(wait <= 25.0 for wait in waits[0])
                metrics.update(
                    high_deadline_failure_pct=100.0 * (high_in - on_time) / high_in,
                    drop_pct=100.0 * dropped / accepted,
                    pending_pct=100.0 * (accepted - len(sent) - dropped) / accepted,
                )
                by_method[name].append(metrics)
                rows.append({"scenario": scenario, "method": name, "seed": seed, **metrics})
        for name, runs in by_method.items():
            baseline = by_method["AAPQ_BATCH"]
            delta = [a["high_p95_ms"] - b["high_p95_ms"] for a, b in zip(runs, baseline)]
            half_width = 2.262 * np.std(delta, ddof=1) / np.sqrt(len(delta))
            summary = {
                "scenario": scenario,
                "method": name,
                **{key: np.mean([run[key] for run in runs]) for key in runs[0]},
                "high_p95_delta_vs_aapq_ms": np.mean(delta),
                "high_p95_delta_ci95_half_width_ms": half_width,
            }
            print(scenario, name, *(f"{summary[k]:.3f}" for k in ("high_p95_ms", "med_p95_ms", "low_p95_ms", "high_deadline_failure_pct")), flush=True)
            summaries.append(summary)
    for filename, records in (("rl_k3_eval_raw.csv", rows), ("rl_k3_eval_summary.csv", summaries)):
        with (results / filename).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(records[0]))
            writer.writeheader()
            writer.writerows({k: round(v, 6) if isinstance(v, float) else v for k, v in row.items()} for row in records)
    (sim / "rl_policy_k3_lut.json").write_text(
        json.dumps({"num_states": len(lut), "training_episodes": len(rewards), "actions": actions, "policy_lut": lut}, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
