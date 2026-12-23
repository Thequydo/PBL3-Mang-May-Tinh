"""
Kịch bản Thực nghiệm Tự động & Xuất Biểu đồ Khoa học cho Báo cáo Tiến độ PBL3
Đề tài: Thiết kế mạng CAN cho thiết bị IoT - Nhóm 3 (GVHD: TS. Đào Duy Tuấn)
"""

from __future__ import annotations

import csv
import json
import os
import socket
import threading
import time
from typing import Dict, List
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from can_gateway_engine import (
    CANFrame,
    NET_OVERHEAD_BYTES,
    generate_burst_workload,
    generate_overload_660_workload,
    generate_steady_load_workload,
    pack_udp_datagram,
    run_gateway_simulation,
    simulate_can_bus_arbitration,
    unpack_udp_datagram,
)

# Bảng màu học thuật tối giản: Đen, Xanh Navy và Xám ghi (chuẩn báo cáo kỹ thuật)
DUT_NAVY = "#102C57"   # Xanh Navy đậm
DUT_SLATE = "#5A6B82"  # Xám xanh / Slate
DUT_DARK = "#1E293B"   # Đen than
DUT_BLACK = "#000000"  # Đen thuần
DUT_GRAY = "#64748B"   # Xám nhạt

# Tương thích biến cũ
DUT_BLUE = DUT_NAVY
DUT_TEAL = DUT_SLATE
DUT_RED = DUT_BLACK
DUT_GREEN = DUT_NAVY
DUT_AMBER = DUT_SLATE

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.titlesize": 10.5,
    "axes.titleweight": "bold",
    "axes.labelsize": 9.5,
    "axes.edgecolor": "#888888",
    "axes.linewidth": 0.8,
    "grid.alpha": 0.25,
    "grid.linestyle": "--",
})


def run_real_udp_socket_check(num_frames: int = 300) -> Dict:
    """Kiểm thử truyền nhận thật qua UDP Socket (127.0.0.1) để xác thực giao thức đóng gói & CRC-16."""
    recv_records: List[Dict] = []
    rtts_ms: List[float] = []
    srv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    srv_sock.bind(("127.0.0.1", 0))
    srv_sock.settimeout(1.5)
    port = srv_sock.getsockname()[1]

    stop_flag = False

    def server_worker() -> None:
        while not stop_flag:
            try:
                data, addr = srv_sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            parsed = unpack_udp_datagram(data)
            if parsed is not None:
                recv_records.extend(parsed["records"])
                ack = f"ACK:{parsed['seq_num']}".encode("ascii")
                srv_sock.sendto(ack, addr)

    th = threading.Thread(target=server_worker, daemon=True)
    th.start()

    cli_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    cli_sock.settimeout(1.0)
    rng = np.random.default_rng(2026)
    raw_frames = generate_steady_load_workload(duration_s=6.0, target_fps=50.0, rng=rng)[:num_frames]
    bus_frames, _ = simulate_can_bus_arbitration(raw_frames)

    sent_datagrams = 0
    for idx in range(0, len(bus_frames), 2):
        batch = bus_frames[idx : idx + 2]
        now_ms = batch[-1].bus_done_ms + 0.5
        for f in batch:
            f.dispatch_ms = now_ms
        sent_datagrams += 1
        pkt = pack_udp_datagram(sent_datagrams, now_ms, batch)
        t0 = time.perf_counter()
        cli_sock.sendto(pkt, ("127.0.0.1", port))
        ack, _ = cli_sock.recvfrom(128)
        t1 = time.perf_counter()
        if ack.startswith(b"ACK:"):
            rtts_ms.append((t1 - t0) * 1000.0)

    time.sleep(0.05)
    stop_flag = True
    cli_sock.close()
    srv_sock.close()
    th.join(timeout=1.0)

    return {
        "frames_sent": len(bus_frames),
        "frames_verified_crc": len(recv_records),
        "pdr_percent": round(100.0 * len(recv_records) / max(1, len(bus_frames)), 2),
        "datagrams_sent": sent_datagrams,
        "loopback_rtt_mean_ms": round(float(np.mean(rtts_ms)), 3),
    }


def is_in_burst_window(gen_time_ms: float) -> bool:
    """Kiểm tra gói tin có nằm trong cửa sổ bùng nổ cảnh báo [1.0..1.90], [6.0..6.90], ... hay không."""
    mod_t = gen_time_ms % 5000.0
    return 1000.0 <= mod_t <= 1900.0


def main() -> None:
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    fig_dirs = [
        os.path.join(base_dir, "slides", "figures"),
        os.path.join(base_dir, "report", "figures"),
    ]
    for fd in fig_dirs:
        os.makedirs(fd, exist_ok=True)

    print("[1/4] Chạy kiểm thử truyền nhận UDP Socket thực tế + CRC-16...")
    udp_verify = run_real_udp_socket_check(num_frames=300)
    print("      ->", udp_verify)

    # =========================================================================
    # THÍ NGHIỆM 1: TẢI ỔN ĐỊNH (20, 50, 100, 150 FPS) - THÔNG LƯỢNG & OVERHEAD
    # =========================================================================
    print("[2/4] Chạy Kịch bản 1: Đánh giá tải ổn định (20, 50, 100, 150 fps)...")
    load_levels = [20, 50, 100, 150]
    exp1_summary = []

    for fps in load_levels:
        rng = np.random.default_rng(100 + fps)
        raw = generate_steady_load_workload(duration_s=20.0, target_fps=float(fps), rng=rng)
        bus_frames, arb_cnt = simulate_can_bus_arbitration(raw)

        res_single = run_gateway_simulation(bus_frames, policy="AAPQ", duration_s=20.0, tx_interval_ms=5.0, rng=np.random.default_rng(1))
        res_batch = run_gateway_simulation(bus_frames, policy="AAPQ_BATCH", duration_s=20.0, tx_interval_ms=5.0, rng=np.random.default_rng(1))

        # Tại tải cao, gom khung giúp giảm mạnh số datagram UDP/s và phần trăm overhead mạng
        can_payload_bytes = len(res_single["dispatched"]) * 8
        oh_single_pct = 100.0 * (1.0 - can_payload_bytes / max(1, res_single["wire_bytes"]))
        oh_batch_pct = 100.0 * (1.0 - can_payload_bytes / max(1, res_batch["wire_bytes"]))

        e2e_single = [f.e2e_done_ms - f.gen_time_ms for f in res_single["dispatched"]]
        e2e_batch = [f.e2e_done_ms - f.gen_time_ms for f in res_batch["dispatched"]]
        exp1_summary.append({
            "target_fps": fps,
            "actual_rx_fps": round(len(res_single["dispatched"]) / 20.0, 2),
            "pdr_pct": round(100.0 * len(res_single["dispatched"]) / len(bus_frames), 2),
            "app_throughput_kbps": round((res_single["app_bytes"] * 8.0) / 20.0 / 1000.0, 2),
            "wire_kbps_single": round((res_single["wire_bytes"] * 8.0) / 20.0 / 1000.0, 2),
            "wire_kbps_batch": round((res_batch["wire_bytes"] * 8.0) / 20.0 / 1000.0, 2),
            "udp_rate_single": round(res_single["udp_packets"] / 20.0, 1),
            "udp_rate_batch": round(res_batch["udp_packets"] / 20.0, 1),
            "overhead_single_pct": round(oh_single_pct, 1),
            "overhead_batch_pct": round(oh_batch_pct, 1),
            "mean_e2e_ms": round(float(np.mean(e2e_single)), 2),
            "mean_e2e_batch_ms": round(float(np.mean(e2e_batch)), 2),
            "batch_k1": res_batch["batch_k_counts"].get(1, 0),
            "batch_k2": res_batch["batch_k_counts"].get(2, 0),
            "batch_k3": res_batch["batch_k_counts"].get(3, 0),
            "can_arbitrations": arb_cnt,
        })

    # =========================================================================
    # THÍ NGHIỆM 2: KỊCH BẢN BÙNG NỔ LƯU LƯỢNG (10 RUNS x 30s) - MA TRẬN 2x3
    # =========================================================================
    print("[3/4] Chạy Kịch bản 2: Bùng nổ cảnh báo (10 lần chạy x 30s, đủ 6 chế độ 2x3)...")
    policies = ["FIFO", "SPQ", "AAPQ", "FIFO_BATCH", "SPQ_BATCH", "AAPQ_BATCH"]
    n_runs = 10
    duration_s = 30.0

    agg: Dict[str, Dict[str, List[float]]] = {
        pol: {
            "high_burst_mean": [],
            "high_burst_p95": [],
            "high_burst_max": [],
            "high_r25_pct": [],
            "med_wait_mean": [],
            "med_wait_p95": [],
            "med_wait_max": [],
            "low_wait_mean": [],
            "low_wait_p95": [],
            "low_wait_max": [],
            "filtered_out": [],
        }
        for pol in policies
    }

    sample_traces = {}

    for run_idx in range(n_runs):
        rng = np.random.default_rng(2026 + run_idx * 17)
        raw = generate_burst_workload(duration_s=duration_s, rng=rng)
        bus_frames, _ = simulate_can_bus_arbitration(raw)

        for pol in policies:
            res = run_gateway_simulation(
                bus_frames,
                policy=pol,
                duration_s=duration_s,
                tx_interval_ms=5.0,
                rng=np.random.default_rng(500 + run_idx),
            )
            if run_idx == 0:
                sample_traces[pol] = res["timeline"]

            disp = res["dispatched"]
            high_burst_waits = [
                f.dispatch_ms - f.bus_done_ms
                for f in disp
                if f.priority == 0 and is_in_burst_window(f.gen_time_ms)
            ]
            # Xét các gói Medium & Low bị ảnh hưởng quanh/trong đợt nghẽn (hoặc toàn cục)
            med_burst_waits = [
                f.dispatch_ms - f.bus_done_ms
                for f in disp
                if f.priority == 1 and is_in_burst_window(f.gen_time_ms)
            ]
            low_burst_waits = [
                f.dispatch_ms - f.bus_done_ms
                for f in disp
                if f.priority == 2 and is_in_burst_window(f.gen_time_ms)
            ]

            agg[pol]["high_burst_mean"].append(float(np.mean(high_burst_waits)))
            agg[pol]["high_burst_p95"].append(float(np.percentile(high_burst_waits, 95)))
            agg[pol]["high_burst_max"].append(float(np.max(high_burst_waits)))
            r25 = 100.0 * sum(1 for w in high_burst_waits if w > 25.0) / max(1, len(high_burst_waits))
            agg[pol]["high_r25_pct"].append(r25)

            agg[pol]["med_wait_mean"].append(float(np.mean(med_burst_waits)))
            agg[pol]["med_wait_p95"].append(float(np.percentile(med_burst_waits, 95)))
            agg[pol]["med_wait_max"].append(float(np.max(med_burst_waits)))

            agg[pol]["low_wait_mean"].append(float(np.mean(low_burst_waits)))
            agg[pol]["low_wait_p95"].append(float(np.percentile(low_burst_waits, 95)))
            agg[pol]["low_wait_max"].append(float(np.max(low_burst_waits)))
            agg[pol]["filtered_out"].append(float(res["filtered_out"]))

    exp2_summary = {}
    for pol in policies:
        exp2_summary[pol] = {
            k: {
                "mean": round(float(np.mean(vals)), 2),
                "std": round(float(np.std(vals)), 2),
            }
            for k, vals in agg[pol].items()
        }

    # =========================================================================
    # THÍ NGHIỆM 3: QUÁ TẢI BÃO HÒA 660 FPS (> 600 FPS CÔNG SUẤT GOM KHUNG)
    # =========================================================================
    print("[3b/4] Chạy Kịch bản 3: Quá tải bão hòa 660 fps (10 lần chạy, tách đóng góp AAPQ khi bật Batch)...")
    pols_660 = ["FIFO_BATCH", "SPQ_BATCH", "AAPQ_BATCH"]
    agg_660: Dict[str, Dict[str, List[float]]] = {
        pol: {
            "high_burst_mean": [], "high_burst_p95": [],
            "med_wait_mean": [], "med_wait_p95": [],
            "low_wait_mean": [], "low_wait_p95": [],
        }
        for pol in pols_660
    }
    for run_idx in range(n_runs):
        rng = np.random.default_rng(2026 + run_idx * 17)
        raw660 = generate_overload_660_workload(duration_s=duration_s, rng=rng)
        bus660, _ = simulate_can_bus_arbitration(raw660)
        for pol in pols_660:
            res = run_gateway_simulation(
                bus660, policy=pol, duration_s=duration_s, tx_interval_ms=5.0,
                rng=np.random.default_rng(500 + run_idx),
            )
            disp = res["dispatched"]
            hw = [f.dispatch_ms - f.bus_done_ms for f in disp if f.priority == 0 and is_in_burst_window(f.gen_time_ms)]
            mw = [f.dispatch_ms - f.bus_done_ms for f in disp if f.priority == 1 and is_in_burst_window(f.gen_time_ms)]
            lw = [f.dispatch_ms - f.bus_done_ms for f in disp if f.priority == 2 and is_in_burst_window(f.gen_time_ms)]
            agg_660[pol]["high_burst_mean"].append(float(np.mean(hw)))
            agg_660[pol]["high_burst_p95"].append(float(np.percentile(hw, 95)))
            agg_660[pol]["med_wait_mean"].append(float(np.mean(mw)))
            agg_660[pol]["med_wait_p95"].append(float(np.percentile(mw, 95)))
            agg_660[pol]["low_wait_mean"].append(float(np.mean(lw)))
            agg_660[pol]["low_wait_p95"].append(float(np.percentile(lw, 95)))

    exp3_660_summary = {
        pol: {
            k: {"mean": round(float(np.mean(v)), 2), "std": round(float(np.std(v)), 2)}
            for k, v in agg_660[pol].items()
        }
        for pol in pols_660
    }

    # =========================================================================
    # THÍ NGHIỆM 4: QUÉT TẢI & TỶ LỆ MẤT KHUNG (150 .. 900 FPS)
    # =========================================================================
    print("[3c/4] Chạy Kịch bản 4: Quét tải 150..900 fps đánh giá tràn đệm & tỷ lệ mất khung...")
    loss_loads = [150, 250, 400, 600, 750, 900]
    exp4_loss_summary = []
    for fps in loss_loads:
        rng_l = np.random.default_rng(700 + fps)
        raw_l = generate_steady_load_workload(duration_s=10.0, target_fps=float(fps), rng=rng_l)
        bus_l, _ = simulate_can_bus_arbitration(raw_l)
        row_l = {"load_fps": fps, "total_frames": len(bus_l)}
        for pol in ["FIFO", "SPQ", "AAPQ", "AAPQ_BATCH"]:
            res_l = run_gateway_simulation(bus_l, policy=pol, duration_s=10.0, tx_interval_ms=5.0, rng=np.random.default_rng(7))
            drp = sum(res_l["dropped"].values())
            row_l[f"{pol}_loss_pct"] = round(100.0 * drp / max(1, len(bus_l)), 2)
            row_l[f"{pol}_pdr_pct"] = round(100.0 * (len(bus_l) - drp) / max(1, len(bus_l)), 2)
        exp4_loss_summary.append(row_l)

    # Lưu toàn bộ dữ liệu tái lập ra thư mục CSV (sim/results_csv/)
    csv_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results_csv")
    os.makedirs(csv_dir, exist_ok=True)
    with open(os.path.join(csv_dir, "exp1_steady_load.csv"), "w", newline="", encoding="utf-8") as cf:
        w_csv = csv.DictWriter(cf, fieldnames=list(exp1_summary[0].keys()))
        w_csv.writeheader()
        w_csv.writerows(exp1_summary)
    with open(os.path.join(csv_dir, "exp2_burst_10runs_raw.csv"), "w", newline="", encoding="utf-8") as cf:
        w_csv = csv.writer(cf)
        w_csv.writerow(["policy", "run_idx", "seed", "high_mean_ms", "high_p95_ms", "med_mean_ms", "med_p95_ms", "low_mean_ms", "low_p95_ms"])
        for pol in policies:
            for r_i in range(n_runs):
                w_csv.writerow([
                    pol, r_i, 2026 + r_i * 17,
                    round(agg[pol]["high_burst_mean"][r_i], 3), round(agg[pol]["high_burst_p95"][r_i], 3),
                    round(agg[pol]["med_wait_mean"][r_i], 3), round(agg[pol]["med_wait_p95"][r_i], 3),
                    round(agg[pol]["low_wait_mean"][r_i], 3), round(agg[pol]["low_wait_p95"][r_i], 3),
                ])
    with open(os.path.join(csv_dir, "exp3_overload_660_raw.csv"), "w", newline="", encoding="utf-8") as cf:
        w_csv = csv.writer(cf)
        w_csv.writerow(["policy", "run_idx", "seed", "high_mean_ms", "high_p95_ms", "med_mean_ms", "med_p95_ms", "low_mean_ms", "low_p95_ms"])
        for pol in pols_660:
            for r_i in range(n_runs):
                w_csv.writerow([
                    pol, r_i, 2026 + r_i * 17,
                    round(agg_660[pol]["high_burst_mean"][r_i], 3), round(agg_660[pol]["high_burst_p95"][r_i], 3),
                    round(agg_660[pol]["med_wait_mean"][r_i], 3), round(agg_660[pol]["med_wait_p95"][r_i], 3),
                    round(agg_660[pol]["low_wait_mean"][r_i], 3), round(agg_660[pol]["low_wait_p95"][r_i], 3),
                ])
    with open(os.path.join(csv_dir, "exp4_loss_vs_load.csv"), "w", newline="", encoding="utf-8") as cf:
        w_csv = csv.DictWriter(cf, fieldnames=list(exp4_loss_summary[0].keys()))
        w_csv.writeheader()
        w_csv.writerows(exp4_loss_summary)

    # Lưu toàn bộ số liệu định lượng ra JSON để đối chiếu minh bạch 100%
    out_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), "experiment_results.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(
            {
                "udp_socket_verification": udp_verify,
                "exp1_steady_load": exp1_summary,
                "exp2_burst_10runs": exp2_summary,
                "exp3_overload_660": exp3_660_summary,
                "exp4_loss_vs_load": exp4_loss_summary,
            },
            f,
            indent=2,
            ensure_ascii=False,
        )

    # =========================================================================
    # VẼ 3 BIỂU ĐỒ KHOA HỌC TỐI GIẢN (CHỈ DÙNG ĐEN, XANH NAVY VÀ XÁM SLATE)
    # =========================================================================
    print("[4/4] Xuất các biểu đồ chuẩn học thuật (Đen & Xanh Navy)...")

    # --- HÌNH 1: Kịch bản 1 - Thông lượng & Giảm tần suất gói UDP nhờ Micro-Batching ---
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.6, 3.9), dpi=300)
    x = np.arange(len(load_levels))
    w = 0.34

    kbps_single = [d["wire_kbps_single"] for d in exp1_summary]
    kbps_batch = [d["wire_kbps_batch"] for d in exp1_summary]
    b1 = ax1.bar(x - w / 2, kbps_single, w, label="Đơn khung (1 CAN/UDP)", color=DUT_NAVY, alpha=0.90)
    b2 = ax1.bar(x + w / 2, kbps_batch, w, label="Gom khung (AAPQ + Batch)", color=DUT_SLATE, alpha=0.90)
    ax1.set_xticks(x)
    ax1.set_xticklabels([f"{fps} khung/s" for fps in load_levels])
    ax1.set_ylabel("Lưu lượng Wi-Fi ước tính (kbps)")
    ax1.set_title("(a) Lưu lượng Wi-Fi ước tính (PDR = 100%)")
    ax1.grid(axis="y")
    ax1.legend(frameon=True, fontsize=8.5, loc="upper left")
    ax1.set_ylim(0, max(kbps_single) * 1.24)
    for bar in b1:
        ax1.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2.5, f"{bar.get_height():.1f}".replace(".", ","), ha="center", va="bottom", fontsize=8)
    for bar in b2:
        ax1.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2.5, f"{bar.get_height():.1f}".replace(".", ","), ha="center", va="bottom", fontsize=8, color=DUT_NAVY, fontweight="bold")

    udp_s = [d["udp_rate_single"] for d in exp1_summary]
    udp_b = [d["udp_rate_batch"] for d in exp1_summary]
    b3 = ax2.bar(x - w / 2, udp_s, w, label="Đơn khung (1 CAN/UDP)", color=DUT_SLATE, alpha=0.90)
    b4 = ax2.bar(x + w / 2, udp_b, w, label="Micro-Batching (K <= 3)", color=DUT_NAVY, alpha=0.90)
    ax2.set_xticks(x)
    ax2.set_xticklabels([f"{fps} khung/s" for fps in load_levels])
    ax2.set_ylabel("Tần suất gói UDP (pkt/s)")
    ax2.set_title("(b) Tần suất gói UDP trên kênh 802.11")
    ax2.grid(axis="y")
    ax2.legend(frameon=True, fontsize=8.5, loc="upper left")
    ax2.set_ylim(0, max(udp_s) * 1.24)
    for bar in b3:
        ax2.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2.5, f"{bar.get_height():.0f}", ha="center", va="bottom", fontsize=8)
    for bar in b4:
        ax2.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2.5, f"{bar.get_height():.0f}", ha="center", va="bottom", fontsize=8, color=DUT_NAVY, fontweight="bold")

    fig.tight_layout(pad=1.2)
    for fd in fig_dirs:
        fig.savefig(os.path.join(fd, "fig_exp1_overhead_throughput.pdf"))
        fig.savefig(os.path.join(fd, "fig_exp1_overhead_throughput.png"), dpi=300)
    plt.close(fig)

    # --- HÌNH 2: Kịch bản 2 - Độ trễ hàng đợi gói Khẩn cấp (High) khi Bùng nổ ---
    # So sánh 3 giải thuật chính: FIFO, SPQ (Chung 2026), AAPQ (Đề xuất)
    plot_3_pols = ["FIFO", "SPQ", "AAPQ_BATCH"]
    pol_labels = ["FIFO\n(Cơ bản)", "SPQ\n(Chung 2026)", "AAPQ\n(Đề xuất)"]
    means = [exp2_summary[p]["high_burst_mean"]["mean"] for p in plot_3_pols]
    p95s = [exp2_summary[p]["high_burst_p95"]["mean"] for p in plot_3_pols]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.05), dpi=300, gridspec_kw={"width_ratios": [1.05, 1.25]})

    xp = np.arange(len(plot_3_pols))
    wb = 0.32
    r_m = ax1.bar(xp - wb / 2, means, wb, label="Trễ chờ Trung bình (Mean)", color=DUT_NAVY)
    r_p = ax1.bar(xp + wb / 2, p95s, wb, label="Trễ đuôi phân phối (P95)", color=DUT_SLATE)
    ax1.axhline(25.0, color=DUT_BLACK, linestyle="--", linewidth=1.4, label="Ngưỡng an toàn (25 ms)")
    ax1.set_xticks(xp)
    ax1.set_xticklabels(pol_labels, fontsize=10.0, fontweight="bold")
    ax1.set_ylabel("Thời gian chờ tại Gateway (ms)", fontsize=10.5)
    ax1.set_title("(a) Thời gian chờ lớp High trong đợt Burst", fontsize=11.0, fontweight="bold", pad=8)
    ax1.tick_params(axis="both", labelsize=9.5)
    ax1.grid(axis="y")
    ax1.set_ylim(0, max(p95s) * 1.25)
    ax1.legend(frameon=True, fontsize=9.2, loc="upper right")

    for bar in r_m:
        ax1.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1.2, f"{bar.get_height():.1f}".replace(".", ","), ha="center", va="bottom", fontsize=10.0, fontweight="bold")
    for bar in r_p:
        ax1.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1.2, f"{bar.get_height():.1f}".replace(".", ","), ha="center", va="bottom", fontsize=10.0, color=DUT_NAVY, fontweight="bold")

    # Đường biến thiên theo thời gian (0 .. 14 s chứa 3 đợt Burst)
    for pol, lbl, col, lw, ls in [
        ("FIFO", "FIFO (Trễ > 100 ms)", DUT_BLACK, 1.6, "-"),
        ("SPQ", "SPQ - Chung 2026", DUT_SLATE, 1.4, "--"),
        ("AAPQ_BATCH", "AAPQ+Batch (< 5 ms)", DUT_NAVY, 2.4, "-"),
    ]:
        tr = [(t, w_h) for (t, w_h, _, _, _) in sample_traces[pol] if t <= 14.0]
        ax2.plot([x[0] for x in tr], [x[1] for x in tr], label=lbl, color=col, linewidth=lw, linestyle=ls)

    ax2.axhline(25.0, color=DUT_BLACK, linestyle=":", linewidth=1.3)
    for bs in (1.0, 6.0, 11.0):
        ax2.axvspan(bs, bs + 0.85, color="#E2E8F0", alpha=0.5)
    burst_box = dict(boxstyle="round,pad=0.22", facecolor="#F8FAFC", edgecolor=DUT_NAVY, linewidth=0.75, alpha=0.95)
    ax2.text(1.425, 122.0, "Burst #1", fontsize=9.5, color=DUT_NAVY, ha="center", va="center", fontweight="bold", bbox=burst_box)
    ax2.text(6.425, 122.0, "Burst #2", fontsize=9.5, color=DUT_NAVY, ha="center", va="center", fontweight="bold", bbox=burst_box)
    ax2.text(11.425, 122.0, "Burst #3", fontsize=9.5, color=DUT_NAVY, ha="center", va="center", fontweight="bold", bbox=burst_box)
    ax2.set_xlabel("Thời gian mô phỏng (s)", fontsize=10.5)
    ax2.set_ylabel("Độ trễ tức thời lớp High (ms)", fontsize=10.5)
    ax2.set_title("(b) Đáp ứng thời gian thực qua 3 đợt Burst", fontsize=11.0, fontweight="bold", pad=8)
    ax2.tick_params(axis="both", labelsize=9.5)
    ax2.set_xlim(0, 14.0)
    ax2.set_ylim(0, 138.0)
    ax2.grid(True)
    ax2.legend(frameon=True, fontsize=8.8, loc="upper left", bbox_to_anchor=(0.17, 0.98))

    fig.tight_layout(pad=1.2)
    for fd in fig_dirs:
        fig.savefig(os.path.join(fd, "fig_exp2_high_burst_delay.pdf"))
        fig.savefig(os.path.join(fd, "fig_exp2_high_burst_delay.png"), dpi=300)
    plt.close(fig)

    # --- HÌNH 2a: Biểu đồ cột đủ 6 phương án (Ma trận 2x3 khớp Bảng X) ---
    plot_6_pols = ["FIFO", "SPQ", "AAPQ", "FIFO_BATCH", "SPQ_BATCH", "AAPQ_BATCH"]
    pol6_labels = ["FIFO\n(K=1)", "SPQ\n(K=1)", "AAPQ\n(K=1)", "FIFO+Batch\n(K<=3)", "SPQ+Batch\n(K<=3)", "AAPQ+Batch\n(K<=3)"]
    means6 = [exp2_summary[p]["high_burst_mean"]["mean"] for p in plot_6_pols]
    p95s6 = [exp2_summary[p]["high_burst_p95"]["mean"] for p in plot_6_pols]
    xp6 = np.arange(len(plot_6_pols))
    wb6 = 0.36
    fig_a, ax_a = plt.subplots(figsize=(6.8, 4.1), dpi=300)
    r_ma = ax_a.bar(xp6 - wb6 / 2, means6, wb6, label="Trung bình (Mean)", color=DUT_NAVY)
    r_pa = ax_a.bar(xp6 + wb6 / 2, p95s6, wb6, label="Phân vị P95", color=DUT_SLATE)
    ax_a.axhline(25.0, color=DUT_BLACK, linestyle="--", linewidth=1.3, label="Ngưỡng 25 ms")
    ax_a.set_xticks(xp6)
    ax_a.set_xticklabels(pol6_labels, fontsize=8.6, fontweight="bold")
    ax_a.set_ylabel("Thời gian chờ lớp High (ms)", fontsize=10.0)
    ax_a.set_title("Thời gian chờ lớp High trong pha Burst 225 khung/s (Ma trận 2x3)", fontsize=10.2, fontweight="bold", pad=8)
    ax_a.tick_params(axis="both", labelsize=9.0)
    ax_a.grid(axis="y")
    ax_a.set_ylim(0, max(p95s6) * 1.24)
    ax_a.legend(frameon=True, fontsize=8.8, loc="upper right")
    for bar in r_ma:
        ax_a.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1.4, f"{bar.get_height():.1f}".replace(".", ","), ha="center", va="bottom", fontsize=8.0, fontweight="bold")
    for bar in r_pa:
        ax_a.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1.4, f"{bar.get_height():.1f}".replace(".", ","), ha="center", va="bottom", fontsize=8.0, color=DUT_NAVY, fontweight="bold")
    fig_a.tight_layout(pad=1.0)
    for fd in fig_dirs:
        fig_a.savefig(os.path.join(fd, "fig_exp2_high_burst_bar.pdf"))
        fig_a.savefig(os.path.join(fd, "fig_exp2_high_burst_bar.png"), dpi=300)
    plt.close(fig_a)

    # --- HÌNH 2b: Biểu đồ đường thời gian thực độc lập cho Slide 13b ---
    fig_b, ax_b = plt.subplots(figsize=(11.2, 3.8), dpi=300)
    for pol, lbl, col, lw, ls in [
        ("FIFO", "FIFO (K=1)", DUT_BLACK, 1.8, "-"),
        ("SPQ", "SPQ (K=1)", DUT_SLATE, 1.5, "--"),
        ("AAPQ_BATCH", "AAPQ+Batch (K<=3)", DUT_NAVY, 2.5, "-"),
    ]:
        tr = [(t, w_h) for (t, w_h, _, _, _) in sample_traces[pol] if t <= 14.0]
        ax_b.plot([x[0] for x in tr], [x[1] for x in tr], label=lbl, color=col, linewidth=lw, linestyle=ls)
    ax_b.axhline(25.0, color=DUT_BLACK, linestyle=":", linewidth=1.4, label="Ngưỡng 25 ms")
    for bs in (1.0, 6.0, 11.0):
        ax_b.axvspan(bs, bs + 0.85, color="#E2E8F0", alpha=0.5)
    burst_box_b = dict(boxstyle="round,pad=0.25", facecolor="#F8FAFC", edgecolor=DUT_NAVY, linewidth=0.8, alpha=0.95)
    ax_b.text(1.425, 122.0, "Burst #1", fontsize=10.5, color=DUT_NAVY, ha="center", va="center", fontweight="bold", bbox=burst_box_b)
    ax_b.text(6.425, 122.0, "Burst #2", fontsize=10.5, color=DUT_NAVY, ha="center", va="center", fontweight="bold", bbox=burst_box_b)
    ax_b.text(11.425, 122.0, "Burst #3", fontsize=10.5, color=DUT_NAVY, ha="center", va="center", fontweight="bold", bbox=burst_box_b)
    ax_b.set_xlabel("Thời gian mô phỏng (s)", fontsize=10.5)
    ax_b.set_ylabel("Độ trễ tức thời lớp High (ms)", fontsize=10.5)
    ax_b.set_title("Đáp ứng thời gian thực qua 3 đợt Burst", fontsize=11.5, fontweight="bold", pad=8)
    ax_b.tick_params(axis="both", labelsize=9.5)
    ax_b.set_xlim(0, 14.0)
    ax_b.set_ylim(0, 138.0)
    ax_b.grid(True)
    ax_b.legend(frameon=True, fontsize=9.2, loc="upper left", bbox_to_anchor=(0.17, 0.98))
    fig_b.tight_layout(pad=1.0)
    for fd in fig_dirs:
        fig_b.savefig(os.path.join(fd, "fig_exp2_high_burst_timeline.pdf"))
        fig_b.savefig(os.path.join(fd, "fig_exp2_high_burst_timeline.png"), dpi=300)
    plt.close(fig_b)

    # --- HÌNH 3: Kịch bản 2 - Đánh giá Chống đói tài nguyên (Medium & Low P95 / Max) ---
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.6, 3.85), dpi=300)
    comp_pols = ["SPQ", "AAPQ", "AAPQ_BATCH"]
    comp_names = ["SPQ (K=1)", "AAPQ (K=1)", "AAPQ+Batch (K<=3)"]
    xc = np.arange(len(comp_pols))
    wc = 0.34

    med_p95 = [exp2_summary[p]["med_wait_p95"]["mean"] for p in comp_pols]
    med_max = [exp2_summary[p]["med_wait_max"]["mean"] for p in comp_pols]
    m1 = ax1.bar(xc - wc / 2, med_p95, wc, label="P95 lớp Medium", color=DUT_NAVY)
    m2 = ax1.bar(xc + wc / 2, med_max, wc, label="Max lớp Medium", color=DUT_SLATE)
    ax1.set_xticks(xc)
    ax1.set_xticklabels(comp_names, fontsize=8.6)
    ax1.set_ylabel("Thời gian chờ hàng đợi (ms)")
    ax1.set_title("(a) Thời gian chờ của lớp Medium")
    ax1.grid(axis="y")
    ax1.set_ylim(0, max(med_max) * 1.24)
    ax1.legend(frameon=True, fontsize=8.3)
    for bar in m1:
        ax1.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2.0, f"{bar.get_height():.1f}".replace(".", ","), ha="center", va="bottom", fontsize=8, fontweight="bold")
    for bar in m2:
        ax1.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2.0, f"{bar.get_height():.1f}".replace(".", ","), ha="center", va="bottom", fontsize=8, color=DUT_NAVY, fontweight="bold")

    low_p95 = [exp2_summary[p]["low_wait_p95"]["mean"] for p in comp_pols]
    low_max = [exp2_summary[p]["low_wait_max"]["mean"] for p in comp_pols]
    l1 = ax2.bar(xc - wc / 2, low_p95, wc, label="P95 lớp Low", color=DUT_NAVY)
    l2 = ax2.bar(xc + wc / 2, low_max, wc, label="Max lớp Low", color=DUT_SLATE)
    ax2.set_xticks(xc)
    ax2.set_xticklabels(comp_names, fontsize=8.6)
    ax2.set_ylabel("Thời gian chờ hàng đợi (ms)")
    ax2.set_title("(b) Thời gian chờ của lớp Low")
    ax2.grid(axis="y")
    ax2.set_ylim(0, max(low_max) * 1.24)
    ax2.legend(frameon=True, fontsize=8.3)
    for bar in l1:
        ax2.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2.5, f"{bar.get_height():.1f}".replace(".", ","), ha="center", va="bottom", fontsize=8, fontweight="bold")
    for bar in l2:
        ax2.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2.5, f"{bar.get_height():.1f}".replace(".", ","), ha="center", va="bottom", fontsize=8, color=DUT_NAVY, fontweight="bold")

    fig.tight_layout(pad=1.2)
    for fd in fig_dirs:
        fig.savefig(os.path.join(fd, "fig_exp3_starvation_classes.pdf"))
        fig.savefig(os.path.join(fd, "fig_exp3_starvation_classes.png"), dpi=300)
    plt.close(fig)

    # --- HÌNH 4: Độ sâu hàng đợi theo thời gian (Burst 225 fps) & Tỷ lệ mất khung theo tải ---
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.8, 3.85), dpi=300)
    for pol, lbl, col, ls, lw in [
        ("SPQ", "SPQ - Hàng đợi Low (đơn khung)", DUT_BLACK, "-", 1.7),
        ("AAPQ", "AAPQ - Hàng đợi Low (đơn khung)", DUT_SLATE, "--", 1.7),
        ("AAPQ_BATCH", "AAPQ + Batch - Tổng 3 hàng đợi", DUT_NAVY, "-", 2.2),
    ]:
        tr_q = [(t, (qh + qm + ql) if pol == "AAPQ_BATCH" else ql) for (t, _, qh, qm, ql) in sample_traces[pol] if t <= 14.0]
        ax1.plot([p[0] for p in tr_q], [p[1] for p in tr_q], label=lbl, color=col, linestyle=ls, linewidth=lw)
    for bs in (1.0, 6.0, 11.0):
        ax1.axvspan(bs, bs + 0.85, color="#E2E8F0", alpha=0.45)
    ax1.set_xlabel("Thời gian mô phỏng (s)", fontsize=10.5)
    ax1.set_ylabel("Độ sâu hàng đợi (khung CAN)", fontsize=10.5)
    ax1.set_title("(a) Độ sâu hàng đợi theo thời gian (Burst 225 khung/s)", fontsize=10.8, fontweight="bold")
    ax1.tick_params(axis="both", labelsize=9.5)
    ax1.grid(True)
    ax1.legend(frameon=True, fontsize=9.0, loc="upper right")

    lx = [r["load_fps"] for r in exp4_loss_summary]
    ax2.plot(lx, [r["FIFO_loss_pct"] for r in exp4_loss_summary], marker="o", color=DUT_BLACK, linestyle="--", linewidth=1.8, label="FIFO / SPQ / AAPQ (K=1, 200 khung/s)")
    ax2.plot(lx, [r["AAPQ_BATCH_loss_pct"] for r in exp4_loss_summary], marker="s", color=DUT_NAVY, linestyle="-", linewidth=2.3, label="AAPQ+Batch (K<=3, 600 khung/s)")
    ax2.axvline(200, color=DUT_SLATE, linestyle=":", linewidth=1.2)
    ax2.axvline(600, color=DUT_NAVY, linestyle=":", linewidth=1.2)
    ax2.set_xlabel("Tải đầu vào CAN (khung/s)", fontsize=10.5)
    ax2.set_ylabel("Tỷ lệ mất khung do tràn buffer (%)", fontsize=10.5)
    ax2.set_title("(b) Tỷ lệ mất khung theo tải đầu vào (150–900 khung/s)", fontsize=10.8, fontweight="bold")
    ax2.tick_params(axis="both", labelsize=9.5)
    ax2.set_ylim(-2, 85)
    ax2.grid(True)
    ax2.legend(frameon=True, fontsize=9.0, loc="upper left")

    fig.tight_layout(pad=1.2)
    for fd in fig_dirs:
        fig.savefig(os.path.join(fd, "fig_exp4_queue_and_loss.pdf"))
        fig.savefig(os.path.join(fd, "fig_exp4_queue_and_loss.png"), dpi=300)
    plt.close(fig)

    print("\n=== TỔNG HỢP KẾT QUẢ CHÍNH (TRUNG BÌNH 10 LẦN CHẠY) ===")
    for pol in policies:
        s = exp2_summary[pol]
        print(
            f"{pol:10s} | High Mean={s['high_burst_mean']['mean']:5.2f}ms, P95={s['high_burst_p95']['mean']:5.2f}ms, "
            f"R25={s['high_r25_pct']['mean']:5.1f}% | Med P95={s['med_wait_p95']['mean']:6.2f}ms (Max={s['med_wait_max']['mean']:6.2f}ms) | "
            f"Low P95={s['low_wait_p95']['mean']:6.2f}ms (Max={s['low_wait_max']['mean']:6.2f}ms)"
        )


if __name__ == "__main__":
    main()
