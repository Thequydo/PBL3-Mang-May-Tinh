"""
Huấn luyện tác tử Học tăng cường Tabular Q-Learning (RL-AAPQ) cho Gateway CAN-IoT ESP32-C3.
- Mô hình hóa MDP: 54 trạng thái rời rạc (b_H x b_M x b_L x b_R = 3x3x3x2) x 6 hành động (K_max x mức lão hóa).
- Huấn luyện trên đa kịch bản tải (225 fps Burst, 660 fps quá tải) trong 360 episodes.
- Xuất:
  1) Đường cong hội tụ Reward: slides/figures/fig_rl_convergence.png & report/figures/fig_rl_convergence.png
  2) Bảng policy 54 byte (JSON & mảng C++ uint8_t) để nhúng trực tiếp vào firmware ESP32-C3 (< 1 us/khe)
  3) Đánh giá 10 lần chạy RL-AAPQ: sim/results_csv/rl_aapq_eval.csv
"""

from __future__ import annotations

import csv
import dataclasses
import json
import os
from typing import Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from can_gateway_engine import (
    CANFrame,
    GatewayScheduler,
    NET_OVERHEAD_BYTES,
    generate_burst_workload,
    generate_overload_660_workload,
    generate_steady_load_workload,
    pack_udp_datagram,
    simulate_can_bus_arbitration,
)

# 6 hành động cố định Micro-Batching K_max=3; RL chỉ điều chỉnh (beta_alpha, tau_guard_ms)
ACTIONS: List[Tuple[int, float, float]] = [
    (3, 0.15, 3.5),   # a=0: bảo vệ High nghiêm ngặt
    (3, 0.40, 5.0),   # a=1: bảo vệ High mạnh
    (3, 0.75, 6.5),   # a=2: ưu tiên High nhẹ
    (3, 1.00, 7.5),   # a=3: cấu hình AAPQ+Batch cơ sở
    (3, 1.60, 9.0),   # a=4: tăng tốc giải phóng Low/Med
    (3, 2.80, 11.5),  # a=5: giải phóng Low/Med mạnh khi High rảnh
]
NUM_STATES = 54
NUM_ACTIONS = len(ACTIONS)
ACTION_SLOTS = 2  # Chu kỳ giữ hành động 2 slot (10 ms)
INITIAL_RTT_MS = 4.2

def apply_action(sched: GatewayScheduler, action: int, actions=ACTIONS) -> None:
    k, scale, guard = actions[action]
    sched.max_batch_size = k
    sched.guard_deadline_ms = guard
    sched.aging_alphas[1] = 1.50 * scale
    sched.aging_alphas[2] = 2.00 * scale


def encode_state(sched: GatewayScheduler, now_ms: float, rtt_ms: float = 4.2) -> int:
    qh = len(sched.prio_queues[0])
    qm = len(sched.prio_queues[1])
    ql = len(sched.prio_queues[2])
    wh = max(0.0, now_ms - sched.prio_queues[0][0].bus_done_ms) if qh > 0 else 0.0
    wl = max(0.0, now_ms - sched.prio_queues[2][0].bus_done_ms) if ql > 0 else 0.0

    b_h = 0 if qh == 0 else (2 if (qh >= 6 or wh >= 8.0) else 1)
    b_m = 0 if qm < 4 else (2 if qm >= 20 else 1)
    b_l = 0 if ql < 4 else (2 if (ql >= 20 or wl >= 120.0) else 1)
    b_p = 1 if ((qh + qm + ql) >= 32 or wh >= 14.0 or rtt_ms >= 8.0) else 0
    return ((b_h * 3 + b_m) * 3 + b_l) * 2 + b_p


def run_rl_episode(
    bus_frames: List[CANFrame],
    duration_s: float,
    q_table: np.ndarray,
    epsilon: float,
    lr: float,
    gamma: float,
    rng: np.random.Generator,
    train: bool = True,
    tx_interval_ms: float = 5.0,
    *,
    actions=ACTIONS,
) -> Dict[str, object]:
    cloned = [dataclasses.replace(f) for f in bus_frames]
    sched = GatewayScheduler(policy="AAPQ_BATCH")

    duration_ms = duration_s * 1000.0
    n = len(cloned)
    idx = 0
    seq_num = 0
    dispatched: List[CANFrame] = []
    udp_pkts = 0
    wire_bytes = 0
    total_reward = 0.0
    action_counts = [0] * len(actions)

    t_ms = tx_interval_ms
    rtt_est = INITIAL_RTT_MS
    cur_state = 0
    cur_action = 4
    epoch_slots = 0
    ep_h_waits: List[float] = []
    ep_m_waits: List[float] = []
    ep_l_waits: List[float] = []
    ep_h_viol = 0
    ep_udp = 0
    ep_drops = [0, 0, 0]

    def finish_epoch(next_state: int | None) -> None:
        nonlocal total_reward, ep_h_viol, ep_udp
        r_h = float(np.mean(ep_h_waits)) if ep_h_waits else 0.0
        r_m = float(np.mean(ep_m_waits)) if ep_m_waits else 0.0
        r_l = float(np.mean(ep_l_waits)) if ep_l_waits else 0.0
        drop_pen = 40.0 * ep_drops[0] + 10.0 * ep_drops[1] + 5.0 * ep_drops[2]
        reward = -(2.8 * r_h + 45.0 * ep_h_viol + 0.04 * r_m + 0.14 * r_l + drop_pen)
        total_reward += reward
        if train:
            future = 0.0 if next_state is None else gamma * float(np.max(q_table[next_state]))
            q_table[cur_state, cur_action] += lr * (reward + future - q_table[cur_state, cur_action])
        ep_h_waits.clear()
        ep_m_waits.clear()
        ep_l_waits.clear()
        ep_h_viol = 0
        ep_udp = 0
        ep_drops[:] = [0, 0, 0]

    while t_ms <= duration_ms + 250.0:
        drops_before = tuple(sched.dropped_count.values())
        while idx < n and cloned[idx].bus_done_ms <= t_ms:
            sched.enqueue(cloned[idx])
            idx += 1

        if t_ms > duration_ms and not sched.has_packets() and idx >= n:
            break

        for cls, before in enumerate(drops_before):
            ep_drops[cls] += sched.dropped_count[cls] - before

        # Cập nhật hành động mỗi 5 khe (25 ms) hoặc ngay khi đầu phiên
        if epoch_slots in (0, ACTION_SLOTS):
            next_state = encode_state(sched, t_ms, rtt_est)
            if epoch_slots:
                finish_epoch(next_state)
                epoch_slots = 0
            if train and rng.random() < epsilon:
                cur_action = int(rng.integers(0, len(actions)))
            else:
                cur_action = int(np.argmax(q_table[next_state]))
            cur_state = next_state
            apply_action(sched, cur_action, actions)
            action_counts[cur_action] += 1

        batch = sched.dequeue_batch(t_ms)
        if batch:
            seq_num += 1
            dgram = pack_udp_datagram(seq_num, t_ms, batch)
            udp_pkts += 1
            ep_udp += 1
            wire_bytes += len(dgram) + NET_OVERHEAD_BYTES
            wifi_hop = max(0.8, rng.normal(2.1, 0.35) + 0.12 * (len(batch) - 1))
            rtt_est = 0.8 * rtt_est + 0.2 * (2.0 * wifi_hop)
            for f in batch:
                f.e2e_done_ms = f.dispatch_ms + wifi_hop
                w_q = f.dispatch_ms - f.bus_done_ms
                if f.priority == 0:
                    ep_h_waits.append(w_q)
                    if w_q > 25.0:
                        ep_h_viol += 1
                elif f.priority == 1:
                    ep_m_waits.append(w_q)
                else:
                    ep_l_waits.append(w_q)
                dispatched.append(f)

        epoch_slots += 1
        t_ms += tx_interval_ms

    if epoch_slots:
        for cls, queue in sched.prio_queues.items():
            ep_drops[cls] += len(queue)
        finish_epoch(None)

    return {
        "dispatched": dispatched,
        "udp_packets": udp_pkts,
        "wire_bytes": wire_bytes,
        "total_reward": total_reward,
        "action_counts": action_counts,
    }


def is_in_burst(t_ms: float) -> bool:
    rem = t_ms % 5000.0
    return 1000.0 <= rem <= 1850.0


def train_q_table(actions=ACTIONS):
    rng = np.random.default_rng(777)
    q_table = np.full((NUM_STATES, len(actions)), -80.0, dtype=np.float64)
    n_episodes = 600
    gamma = 0.94

    ep_rewards: List[float] = []
    # Chuẩn bị pool workload (10s/episode) gồm Burst 225 và Quá tải 660 khung/s
    train_pool = []
    for k in range(12):
        r_k = np.random.default_rng(9000 + k * 31)
        b2, _ = simulate_can_bus_arbitration(generate_burst_workload(10.0, r_k))
        b3, _ = simulate_can_bus_arbitration(generate_overload_660_workload(10.0, r_k))
        train_pool.extend([b2, b3])

    for ep in range(n_episodes):
        eps = max(0.05, 0.90 * (0.992 ** ep))
        lr = max(0.04, 0.25 * (0.995 ** ep))
        bus_f = train_pool[ep % len(train_pool)]
        out = run_rl_episode(bus_f, 10.0, q_table, eps, lr, gamma, rng, train=True, actions=actions)
        ep_rewards.append(float(out["total_reward"]))

    return q_table, ep_rewards, gamma


def main() -> None:
    print("[RL 1/3] Huấn luyện Tabular Q-Learning (600 episodes, K_max=3 cố định, 2 slot/quyết định)...")
    q_table, ep_rewards, gamma = train_q_table()
    n_episodes = len(ep_rewards)

    # Xuất bảng policy 54 byte (nếu trạng thái chưa thăm, chọn action bảo toàn K=3)
    policy_lut = []
    for s in range(NUM_STATES):
        if np.allclose(q_table[s], -80.0):
            b_h = s // 18
            policy_lut.append(0 if b_h == 2 else 3)
        else:
            policy_lut.append(int(np.argmax(q_table[s])))
        q_table[s, :] = -1e9
        q_table[s, policy_lut[s]] = 1.0

    print("[RL 2/3] Đánh giá 10 lần chạy RL-AAPQ ở Burst 225 fps & Quá tải 660 fps...")
    eval_rows = []
    for scen_name, gen_fn in [("Burst_225fps", generate_burst_workload), ("Overload_660fps", generate_overload_660_workload)]:
        h_m, h_p95, m_m, m_p95, l_m, l_p95 = [], [], [], [], [], []
        for i in range(10):
            r_i = np.random.default_rng(2026 + i * 17)
            bus_f, _ = simulate_can_bus_arbitration(gen_fn(30.0, r_i))
            res = run_rl_episode(bus_f, 30.0, q_table, 0.0, 0.0, gamma, np.random.default_rng(500 + i), train=False)
            disp = res["dispatched"]
            hw = [f.dispatch_ms - f.bus_done_ms for f in disp if f.priority == 0 and is_in_burst(f.gen_time_ms)]
            mw = [f.dispatch_ms - f.bus_done_ms for f in disp if f.priority == 1 and is_in_burst(f.gen_time_ms)]
            lw = [f.dispatch_ms - f.bus_done_ms for f in disp if f.priority == 2 and is_in_burst(f.gen_time_ms)]
            h_m.append(float(np.mean(hw))); h_p95.append(float(np.percentile(hw, 95)))
            m_m.append(float(np.mean(mw))); m_p95.append(float(np.percentile(mw, 95)))
            l_m.append(float(np.mean(lw))); l_p95.append(float(np.percentile(lw, 95)))
        k_ci = 2.262 / np.sqrt(10)
        row = {
            "scenario": scen_name,
            "high_mean": round(float(np.mean(h_m)), 2),
            "high_ci": round(float(np.std(h_m, ddof=1) * k_ci), 2),
            "high_p95": round(float(np.mean(h_p95)), 2),
            "med_mean": round(float(np.mean(m_m)), 2),
            "med_ci": round(float(np.std(m_m, ddof=1) * k_ci), 2),
            "med_p95": round(float(np.mean(m_p95)), 2),
            "low_mean": round(float(np.mean(l_m)), 2),
            "low_ci": round(float(np.std(l_m, ddof=1) * k_ci), 2),
            "low_p95": round(float(np.mean(l_p95)), 2),
        }
        eval_rows.append(row)
        print(f"  {scen_name:16s} | High {row['high_mean']}±{row['high_ci']}/{row['high_p95']} | Med {row['med_mean']}±{row['med_ci']}/{row['med_p95']} | Low {row['low_mean']}±{row['low_ci']}/{row['low_p95']}")

    # Lưu LUT & CSV
    sim_dir = os.path.dirname(os.path.abspath(__file__))
    csv_dir = os.path.join(sim_dir, "results_csv")
    os.makedirs(csv_dir, exist_ok=True)
    with open(os.path.join(csv_dir, "rl_aapq_eval.csv"), "w", newline="", encoding="utf-8") as cf:
        w = csv.DictWriter(cf, fieldnames=list(eval_rows[0].keys()))
        w.writeheader()
        w.writerows(eval_rows)
    with open(os.path.join(sim_dir, "rl_policy_lut.json"), "w", encoding="utf-8") as jf:
        json.dump({"num_states": NUM_STATES, "actions": ACTIONS, "policy_lut": policy_lut, "eval": eval_rows}, jf, indent=2)

    # Vẽ đường cong hội tụ Reward (Moving Average 15 episodes)
    print("[RL 3/3] Xuất biểu đồ hội tụ Reward (fig_rl_convergence.png/pdf)...")
    # Normalize theo 3 kịch bản (lấy trung bình trượt 15 episodes để thấy rõ xu hướng hội tụ)
    ma_win = 15
    ma_rewards = [float(np.mean(ep_rewards[max(0, i - ma_win + 1): i + 1])) for i in range(len(ep_rewards))]

    fig, ax = plt.subplots(figsize=(7.6, 3.3), dpi=300)
    eps_x = np.arange(1, n_episodes + 1)
    ax.plot(eps_x, ep_rewards, color="#94A3B8", alpha=0.40, linewidth=0.9, label="Reward từng tập huấn luyện")
    ax.plot(eps_x, ma_rewards, color="#00004C", linewidth=2.1, label="Trung bình trượt (15 tập)")
    ax.set_xlabel("Tập huấn luyện (Episode)")
    ax.set_ylabel("Tổng phần thưởng tích lũy (Reward)")
    ax.set_title("Đường cong hội tụ của tác tử Tabular Q-Learning (RL-AAPQ)")
    ax.grid(True, linestyle="--", alpha=0.45)
    ax.legend(frameon=True, fontsize=8.5, loc="lower right")
    fig.tight_layout(pad=0.9)

    pbl3_root = os.path.dirname(sim_dir)
    for sub in (os.path.join(pbl3_root, "slides", "figures"), os.path.join(pbl3_root, "report", "figures")):
        os.makedirs(sub, exist_ok=True)
        fig.savefig(os.path.join(sub, "fig_rl_convergence.png"), dpi=300)
        fig.savefig(os.path.join(sub, "fig_rl_convergence.pdf"))
    plt.close(fig)

    print("C++ LUT (54 bytes):")
    print("static const uint8_t RL_POLICY_LUT[54] = {")
    for r in range(0, 54, 18):
        print("  " + ", ".join(str(x) for x in policy_lut[r:r + 18]) + ",")
    print("};")


if __name__ == "__main__":
    main()
