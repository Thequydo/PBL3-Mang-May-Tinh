"""
Đánh giá mở rộng RL-AAPQ đối chứng với Rule-based AAPQ + Batch, AAPQ + Batch,
SPQ + Batch và FIFO + Batch trên 3 kịch bản:
  1) NearLimit_500fps: nền ~380 fps + 6 đợt Burst lên ~500 fps (gần ngưỡng 600 fps)
  2) Overload_660fps : kịch bản quá tải bão hòa 660 fps
  3) Dynamic_Variable: tải biến động 6 đoạn x 5 s (150 -> 450 -> 550 -> 660 -> 225 -> 520 fps)

Lưu kết quả CSV (không ghi đè exp1..exp4 / hw_benchmark_3modes):
  sim/results_csv/rl_ablation_extended.csv
Xuất biểu đồ 300 DPI:
  slides/figures/fig_rl_dynamic_eval.png
"""

from __future__ import annotations

import csv
import dataclasses
import json
import os
import struct
from typing import Callable, Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from can_gateway_engine import (
    CANFrame,
    GatewayScheduler,
    NET_OVERHEAD_BYTES,
    generate_overload_660_workload,
    pack_udp_datagram,
    simulate_can_bus_arbitration,
)
from train_rl_aapq import ACTIONS, ACTION_SLOTS, INITIAL_RTT_MS, NUM_ACTIONS, NUM_STATES, apply_action, encode_state


def rule_based_action(sched: GatewayScheduler, now_ms: float, rtt_ms: float) -> int:
    """Chính sách thích ứng bằng luật if-else viết tay trên cùng tập ACTIONS."""
    qh = len(sched.prio_queues[0])
    qm = len(sched.prio_queues[1])
    ql = len(sched.prio_queues[2])
    wh = max(0.0, now_ms - sched.prio_queues[0][0].bus_done_ms) if qh > 0 else 0.0
    wl = max(0.0, now_ms - sched.prio_queues[2][0].bus_done_ms) if ql > 0 else 0.0

    if qh >= 6 or wh >= 8.0:
        return 0  # bảo vệ chặt High (Guard = 3.5 ms, K<=3)
    if ql >= 20 or wl >= 120.0:
        return 5  # giải phóng mạnh Low/Med khi High rảnh
    if qm >= 20:
        return 4  # tăng tốc giải phóng Med/Low
    if (qh + qm + ql) >= 10:
        return 3  # cân bằng cơ sở
    if (qh + qm + ql) >= 4:
        return 2  # ưu tiên High nhẹ
    return 3      # mặc định cơ sở K<=3


def generate_near_limit_500_workload(duration_s: float, rng: np.random.Generator) -> List[CANFrame]:
    """Nền sau lọc ~380 fps (H:100, M:160, L:120) + 6 đợt Burst x 0.85 s (+120 fps H) -> ~500 fps."""
    duration_ms = duration_s * 1000.0
    frames: List[CANFrame] = []

    def add_exp(can_id: int, name: str, prio: int, rate_fps: float, t0: float, t1: float) -> None:
        if rate_fps <= 0.0:
            return
        mean_iat = 1000.0 / rate_fps
        t = t0 + rng.exponential(mean_iat)
        while t < t1:
            payload = struct.pack("!HHHH", int(t) & 0xFFFF, int(rng.integers(200, 900)), prio, can_id)
            frames.append(CANFrame(can_id=can_id, node_name=name, dlc=8, payload=payload, gen_time_ms=t, priority=prio))
            t += rng.exponential(mean_iat)

    add_exp(0x020, "Node 1: Báo cháy & Gas", 0, 60.0, 0.0, duration_ms)
    add_exp(0x050, "Node 2: Quá dòng", 0, 40.0, 0.0, duration_ms)
    add_exp(0x180, "Node 3: Rung & RPM", 1, 90.0, 0.0, duration_ms)
    add_exp(0x240, "Node 4: Nhiệt ẩm", 1, 70.0, 0.0, duration_ms)
    add_exp(0x510, "Node 5: Điện năng & Log", 2, 120.0, 0.0, duration_ms)
    add_exp(0x6A0, "Node 6: Nội bộ (Unregistered)", 2, 15.0, 0.0, duration_ms)

    b_start = 1000.0
    while b_start < duration_ms:
        b_end = min(duration_ms, b_start + 850.0)
        add_exp(0x020, "Node 1: Báo cháy (BURST)", 0, 120.0, b_start, b_end)
        b_start += 5000.0
    return frames


def generate_dynamic_variable_workload(duration_s: float, rng: np.random.Generator) -> List[CANFrame]:
    """
    Tải biến động chưa có trong tập train: 6 đoạn 5 s lần lượt qua
    150 -> 450 -> 550 -> 660 -> 225 -> 520 fps với tỷ lệ H/M/L đổi theo đoạn.
    """
    segments: List[Tuple[float, float, float, float]] = [
        (150.0, 0.25, 0.45, 0.30),
        (450.0, 0.30, 0.40, 0.30),
        (550.0, 0.35, 0.35, 0.30),
        (660.0, 0.55, 0.25, 0.20),
        (225.0, 0.40, 0.35, 0.25),
        (520.0, 0.25, 0.35, 0.40),
    ]
    duration_ms = duration_s * 1000.0
    seg_ms = duration_ms / len(segments)
    frames: List[CANFrame] = []

    def add_exp(can_id: int, name: str, prio: int, rate_fps: float, t0: float, t1: float) -> None:
        if rate_fps <= 0.0:
            return
        mean_iat = 1000.0 / rate_fps
        t = t0 + rng.exponential(mean_iat)
        while t < t1:
            payload = struct.pack("!HHHH", int(t) & 0xFFFF, int(rng.integers(200, 900)), prio, can_id)
            frames.append(CANFrame(can_id=can_id, node_name=name, dlc=8, payload=payload, gen_time_ms=t, priority=prio))
            t += rng.exponential(mean_iat)

    for s_idx, (total_fps, r_h, r_m, r_l) in enumerate(segments):
        t0 = s_idx * seg_ms
        t1 = min(duration_ms, (s_idx + 1) * seg_ms)
        add_exp(0x020, "Node 1: Báo cháy", 0, total_fps * r_h * 0.65, t0, t1)
        add_exp(0x050, "Node 2: Quá dòng", 0, total_fps * r_h * 0.35, t0, t1)
        add_exp(0x180, "Node 3: Rung & RPM", 1, total_fps * r_m * 0.55, t0, t1)
        add_exp(0x240, "Node 4: Nhiệt ẩm", 1, total_fps * r_m * 0.45, t0, t1)
        add_exp(0x510, "Node 5: Log môi trường", 2, total_fps * r_l, t0, t1)
        add_exp(0x6A0, "Node 6: Nội bộ (Unregistered)", 2, 15.0, t0, t1)
    return frames


def run_policy_episode(
    bus_frames: List[CANFrame],
    duration_s: float,
    method: str,
    q_table: np.ndarray,
    rng: np.random.Generator,
    tx_interval_ms: float = 5.0,
    *,
    rl_actions=ACTIONS,
) -> Tuple[List[CANFrame], int, int, int]:
    """Chạy 1 lần mô phỏng đồng nhất cho cả 5 phương án; trả về (dispatched, dropped, accepted_in, high_in)."""
    cloned = [dataclasses.replace(f) for f in bus_frames]
    sched_name = "AAPQ_BATCH" if method in ("RULE_AAPQ_BATCH", "RL_AAPQ") else method
    sched = GatewayScheduler(policy=sched_name)

    duration_ms = duration_s * 1000.0
    n = len(cloned)
    idx = 0
    seq_num = 0
    accepted_in = 0
    high_in = 0
    dispatched: List[CANFrame] = []
    t_ms = tx_interval_ms
    rtt_est = INITIAL_RTT_MS
    epoch_slots = 0

    while t_ms <= duration_ms + 250.0:
        while idx < n and cloned[idx].bus_done_ms <= t_ms:
            if sched.enqueue(cloned[idx]):
                accepted_in += 1
                high_in += int(cloned[idx].priority == 0)
            idx += 1

        if t_ms > duration_ms and not sched.has_packets() and idx >= n:
            break

        if method in ("RULE_AAPQ_BATCH", "RL_AAPQ") and epoch_slots == 0:
            if method == "RULE_AAPQ_BATCH":
                act = rule_based_action(sched, t_ms, rtt_est)
            else:
                st = encode_state(sched, t_ms, rtt_est)
                act = int(np.argmax(q_table[st]))
            apply_action(sched, act, rl_actions if method == "RL_AAPQ" else ACTIONS)

        batch = sched.dequeue_batch(t_ms)
        if batch:
            seq_num += 1
            _ = pack_udp_datagram(seq_num, t_ms, batch)
            wifi_hop = max(0.8, rng.normal(2.1, 0.35) + 0.12 * (len(batch) - 1))
            rtt_est = 0.8 * rtt_est + 0.2 * (2.0 * wifi_hop)
            for f in batch:
                f.e2e_done_ms = f.dispatch_ms + wifi_hop
                dispatched.append(f)

        epoch_slots = (epoch_slots + 1) % ACTION_SLOTS
        t_ms += tx_interval_ms

    dropped = sum(sched.dropped_count.values())
    return dispatched, dropped, accepted_in, high_in


def load_trained_q_table(lut_path: str) -> np.ndarray:
    with open(lut_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    policy_lut = data["policy_lut"]
    assert len(policy_lut) == NUM_STATES, f"Expected {NUM_STATES} states, got {len(policy_lut)}"
    q_table = np.full((NUM_STATES, NUM_ACTIONS), -1e9, dtype=np.float64)
    for s, a in enumerate(policy_lut):
        q_table[s, int(a)] = 1.0
    return q_table


def make_plot(rows: List[Dict[str, object]], out_path: str) -> None:
    plt.rcParams["font.family"] = "DejaVu Serif"
    order = ["SPQ_BATCH", "AAPQ_BATCH", "RULE_AAPQ_BATCH", "RL_AAPQ"]
    labels = ["SPQ+Batch", "AAPQ+Batch", "Rule-based", "RL-AAPQ"]

    def get_row(scen: str, method: str) -> Dict[str, object]:
        for r in rows:
            if r["scenario"] == scen and r["method"] == method:
                return r
        raise KeyError((scen, method))

    fig, axes = plt.subplots(1, 2, figsize=(10.2, 3.8), dpi=300)
    x = np.arange(len(order))
    w = 0.20

    for ax, scen, title in [
        (axes[0], "Dynamic_Variable", "(a) Tải biến động 150→660→225→520 khung/s"),
        (axes[1], "Overload_660fps", "(b) Quá tải 660 khung/s"),
    ]:
        h_p95 = [float(get_row(scen, m)["high_p95"]) for m in order]
        h_p99 = [float(get_row(scen, m)["high_p99"]) for m in order]
        l_p95 = [float(get_row(scen, m)["low_p95"]) for m in order]
        l_p99 = [float(get_row(scen, m)["low_p99"]) for m in order]

        b1 = ax.bar(x - 1.5 * w, h_p95, width=w, color="#1F2937", label="High P95")
        b2 = ax.bar(x - 0.5 * w, h_p99, width=w, color="#4B5563", hatch="//", label="High P99")
        b3 = ax.bar(x + 0.5 * w, l_p95, width=w, color="#9CA3AF", label="Low P95")
        b4 = ax.bar(x + 1.5 * w, l_p99, width=w, color="#D1D5DB", edgecolor="black", lw=0.6, hatch="..", label="Low P99")

        for bars in (b1, b2, b3, b4):
            for bar in bars:
                hv = bar.get_height()
                ax.text(
                    bar.get_x() + bar.get_width() / 2,
                    hv + max(8.0, 0.018 * ax.get_ylim()[1]),
                    f"{hv:.0f}",
                    ha="center",
                    va="bottom",
                    fontsize=7.6,
                    fontweight="bold",
                    rotation=90,
                )

        ax.axhline(25.0, color="#B91C1C", ls="--", lw=1.1, label="Ngưỡng 25 ms")
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=9.2, fontweight="bold")
        ax.set_ylabel("Độ trễ hàng đợi (ms)", fontsize=9.8)
        ax.set_title(title, fontsize=10.2, fontweight="bold", pad=8)
        ax.tick_params(axis="y", labelsize=9.0)
        ymax = max(max(l_p99), max(h_p99)) * 1.28
        ax.set_ylim(0, max(ymax, 40.0))
        ax.grid(axis="y", alpha=0.3, lw=0.6)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    handles, leg_labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, leg_labels, loc="upper center", ncol=5, fontsize=9.0, frameon=True, bbox_to_anchor=(0.5, 1.03))
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    sim_dir = os.path.dirname(os.path.abspath(__file__))
    lut_path = os.path.join(sim_dir, "rl_policy_lut.json")
    q_table = load_trained_q_table(lut_path)

    scenarios: List[Tuple[str, Callable[[float, np.random.Generator], List[CANFrame]]]] = [
        ("NearLimit_500fps", generate_near_limit_500_workload),
        ("Overload_660fps", generate_overload_660_workload),
        ("Dynamic_Variable", generate_dynamic_variable_workload),
    ]
    methods = ["FIFO_BATCH", "SPQ_BATCH", "AAPQ_BATCH", "RULE_AAPQ_BATCH", "RL_AAPQ"]

    duration_s = 30.0
    n_runs = 10
    k_ci = 2.262 / np.sqrt(n_runs)
    results: List[Dict[str, object]] = []

    for scen_name, gen_fn in scenarios:
        print(f"\n=== Scenario: {scen_name} ({n_runs} independent seeds) ===")
        for method in methods:
            hm, hp95, hp99 = [], [], []
            mm, mp95, mp99 = [], [], []
            lm, lp95, lp99 = [], [], []
            h_viol_rates, loss_rates, pending_rates, high_failure_rates = [], [], [], []

            for i in range(n_runs):
                seed = 3000 + 19 * i
                r_gen = np.random.default_rng(seed)
                bus_f, _ = simulate_can_bus_arbitration(gen_fn(duration_s, r_gen))

                r_sim = np.random.default_rng(7000 + 13 * i)
                disp, dropped, accepted_in, high_in = run_policy_episode(bus_f, duration_s, method, q_table, r_sim)

                hw = [f.dispatch_ms - f.bus_done_ms for f in disp if f.priority == 0]
                mw = [f.dispatch_ms - f.bus_done_ms for f in disp if f.priority == 1]
                lw = [f.dispatch_ms - f.bus_done_ms for f in disp if f.priority == 2]

                hm.append(float(np.mean(hw))); hp95.append(float(np.percentile(hw, 95))); hp99.append(float(np.percentile(hw, 99)))
                mm.append(float(np.mean(mw))); mp95.append(float(np.percentile(mw, 95))); mp99.append(float(np.percentile(mw, 99)))
                lm.append(float(np.mean(lw))); lp95.append(float(np.percentile(lw, 95))); lp99.append(float(np.percentile(lw, 99)))

                h_viol = sum(1 for w in hw if w > 25.0)
                h_viol_rates.append(100.0 * h_viol / max(1, len(hw)))
                pending_rates.append(100.0 * (accepted_in - len(disp) - dropped) / max(1, accepted_in))
                high_failure_rates.append(100.0 * (high_in - len(hw) + h_viol) / max(1, high_in))
                loss_rates.append(100.0 * dropped / max(1, accepted_in))

            row = {
                "scenario": scen_name,
                "method": method,
                "high_mean": round(float(np.mean(hm)), 2),
                "high_ci95": round(float(np.std(hm, ddof=1) * k_ci), 2),
                "high_p95": round(float(np.mean(hp95)), 2),
                "high_p99": round(float(np.mean(hp99)), 2),
                "med_mean": round(float(np.mean(mm)), 2),
                "med_ci95": round(float(np.std(mm, ddof=1) * k_ci), 2),
                "med_p95": round(float(np.mean(mp95)), 2),
                "med_p99": round(float(np.mean(mp99)), 2),
                "low_mean": round(float(np.mean(lm)), 2),
                "low_ci95": round(float(np.std(lm, ddof=1) * k_ci), 2),
                "low_p95": round(float(np.mean(lp95)), 2),
                "low_p99": round(float(np.mean(lp99)), 2),
                "high_viol_pct": round(float(np.mean(h_viol_rates)), 2),
                "pending_pct": round(float(np.mean(pending_rates)), 2),
                "high_deadline_failure_pct": round(float(np.mean(high_failure_rates)), 2),
                "loss_pct": round(float(np.mean(loss_rates)), 2),
            }
            results.append(row)
            print(
                f"  {method:15s} | H: {row['high_mean']:5.2f}±{row['high_ci95']:4.2f} "
                f"(P95 {row['high_p95']:6.2f} / P99 {row['high_p99']:6.2f}, V25 {row['high_viol_pct']:5.2f}%) "
                f"| M P95/P99: {row['med_p95']:6.2f}/{row['med_p99']:6.2f} "
                f"| L P95/P99: {row['low_p95']:6.2f}/{row['low_p99']:6.2f} "
                f"| loss {row['loss_pct']:4.2f}%"
            )

    csv_path = os.path.join(sim_dir, "results_csv", "rl_ablation_extended.csv")
    os.makedirs(os.path.dirname(csv_path), exist_ok=True)
    with open(csv_path, "w", newline="", encoding="utf-8") as cf:
        writer = csv.DictWriter(cf, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)
    print(f"\nSaved CSV: {csv_path}")

    fig_path = os.path.abspath(os.path.join(sim_dir, "..", "slides", "figures", "fig_rl_dynamic_eval.png"))
    make_plot(results, fig_path)
    print(f"Saved FIG: {fig_path}")


if __name__ == "__main__":
    main()
