"""
Công cụ đo tự động 3 chế độ (FIFO / SPQ / AAPQ) và đo thời gian phục hồi sự cố
(TWAI Bus-Off & Wi-Fi Reconnect) trên phần cứng thật 2 node ESP32-C3.

Cách dùng:
  1) Đo đối chứng công bằng 3 chế độ cùng tải & thời lượng (mặc định 20s/chế độ):
       python sim/hw_benchmark.py --duration 20 --burst
  2) Đo thời gian phục hồi khi rút/cắm dây CAN (Bus-Off) hoặc tắt/bật Wi-Fi:
       python sim/hw_benchmark.py --test-recovery --duration 60
"""

from __future__ import annotations

import argparse
import csv
import os
import socket
import struct
import time
from typing import Dict, List, Optional, Tuple

import numpy as np

from can_gateway_engine import crc16_ccitt, unpack_udp_datagram

UDP_PORT = 19555
POLICY_CODES = [("FIFO", 0), ("SPQ", 1), ("AAPQ_BATCH", 3), ("RL_AAPQ", 4)]


def pack_ack_packet(ack_seq: int, echo_ts_us: int, policy_code: int, burst_token: int) -> bytes:
    raw = struct.pack(
        "!2sIQBB",
        b"AK",
        ack_seq & 0xFFFFFFFF,
        echo_ts_us & 0xFFFFFFFFFFFFFFFF,
        policy_code & 0xFF,
        burst_token & 0xFF,
    )
    return raw + struct.pack("!H", crc16_ccitt(raw))


def wait_for_gateway(sock: socket.socket, timeout_s: float = 15.0) -> Tuple[str, int]:
    print(f"[HW] Đang chờ Gateway ESP32-C3 kết nối trên cổng UDP {UDP_PORT}...")
    t_end = time.monotonic() + timeout_s
    last_bcast = 0.0
    while time.monotonic() < t_end:
        now = time.monotonic()
        if now - last_bcast >= 1.0:
            last_bcast = now
            try:
                bs = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                bs.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                bs.sendto(pack_ack_packet(0, 0, 3, 0), ("255.255.255.255", UDP_PORT))
                bs.close()
            except OSError:
                pass
        try:
            data, addr = sock.recvfrom(2048)
        except socket.timeout:
            continue
        if len(data) >= 2 and data[:2] in (b"HI", b"ST", b"CN"):
            sock.sendto(pack_ack_packet(0, 0, 3, 0), addr)
            print(f"[HW] Đã kết nối Gateway ESP32-C3 tại {addr[0]}:{addr[1]}")
            return addr
    raise TimeoutError("Không nhận được tín hiệu từ ESP32-C3 Gateway (kiểm tra Wi-Fi/cổng 19555).")


def run_mode_benchmark(
    sock: socket.socket,
    esp_addr: Tuple[str, int],
    mode_name: str,
    pol_code: int,
    duration_s: float,
    enable_burst: bool,
    burst_token: int,
) -> Dict[str, object]:
    # Chuyển chế độ & chờ 1.5s xả hàng đợi cũ
    for _ in range(4):
        sock.sendto(pack_ack_packet(0, 0, pol_code, 0), esp_addr)
        time.sleep(0.05)
    drain_end = time.monotonic() + 1.5
    while time.monotonic() < drain_end:
        try:
            data, addr = sock.recvfrom(2048)
            if len(data) >= 2 and data[:2] == b"CN":
                parsed = unpack_udp_datagram(data)
                if parsed:
                    sock.sendto(pack_ack_packet(parsed["seq_num"], int(round(parsed["timestamp_ms"] * 1000.0)), pol_code, 0), addr)
        except socket.timeout:
            pass

    print(f"[RUN] Chế độ {mode_name:10s} | Thời lượng {duration_s:.0f}s | Burst={'ON' if enable_burst else 'OFF'}...")
    t_start = time.monotonic()
    t_end = t_start + duration_s
    last_burst_kick = 0.0
    tok = burst_token

    udp_rx_ok = 0
    udp_crc_bad = 0
    frames_rx = 0
    first_seq: Optional[int] = None
    last_seq: Optional[int] = None
    seen_seqs = set()
    k_counts = {1: 0, 2: 0, 3: 0}
    waits: Dict[int, List[float]] = {0: [], 1: [], 2: []}
    oneway_ms = 2.3
    hw_dropped_start: Optional[int] = None
    hw_dropped_end: int = 0

    while time.monotonic() < t_end:
        now = time.monotonic()
        if enable_burst and (now - last_burst_kick >= 1.2):
            last_burst_kick = now
            tok = (tok % 120) + 1
            sock.sendto(pack_ack_packet(last_seq or 0, 0, pol_code, tok), esp_addr)

        try:
            data, addr = sock.recvfrom(2048)
        except socket.timeout:
            continue

        if len(data) == 30 and data[:2] == b"ST":
            # Parse rtt & dropped từ gói thống kê ST (30B)
            if crc16_ccitt(data[:28]) != int.from_bytes(data[28:], "big"):
                continue
            _, policy, _, _, _, drp, _, _, _, _, rtt_t, _ = struct.unpack("!2sBBIII6H", data[:28])
            if policy == pol_code:
                oneway_ms = max(0.3, rtt_t / 10.0)
                if hw_dropped_start is None:
                    hw_dropped_start = drp
                hw_dropped_end = drp
            sock.sendto(pack_ack_packet(last_seq or 0, 0, pol_code, tok if enable_burst else 0), addr)
            continue

        if len(data) >= 18 and data[:2] == b"CN":
            parsed = unpack_udp_datagram(data)
            if parsed is None:
                udp_crc_bad += 1
                continue
            seq = parsed["seq_num"]
            echo_us = int(round(parsed["timestamp_ms"] * 1000.0))
            sock.sendto(pack_ack_packet(seq, echo_us, pol_code, tok if enable_burst else 0), addr)

            if seq in seen_seqs:
                continue
            seen_seqs.add(seq)
            udp_rx_ok += 1
            first_seq = seq if first_seq is None else min(first_seq, seq)
            last_seq = seq if last_seq is None else max(last_seq, seq)

            k_len = len(parsed["records"])
            if k_len in k_counts:
                k_counts[k_len] += 1
            for rec in parsed["records"]:
                frames_rx += 1
                p = rec["priority"]
                if p in waits:
                    waits[p].append(rec["queue_wait_ms"] + oneway_ms)

    expected_udp = (last_seq - first_seq + 1) if (first_seq is not None and last_seq is not None and last_seq >= first_seq) else udp_rx_ok
    udp_lost = max(0, expected_udp - udp_rx_ok)
    udp_pdr = 100.0 * udp_rx_ok / max(1, expected_udp)
    can_dropped = None if hw_dropped_start is None else max(0, hw_dropped_end - hw_dropped_start)
    delivery_est = None if can_dropped is None else 100.0 * frames_rx / max(1, frames_rx + can_dropped)

    def stat_p95(vals: List[float]) -> Tuple[float, float]:
        if not vals:
            return 0.0, 0.0
        return round(float(np.mean(vals)), 2), round(float(np.percentile(vals, 95)), 2)

    h_m, h_p95 = stat_p95(waits[0])
    m_m, m_p95 = stat_p95(waits[1])
    l_m, l_p95 = stat_p95(waits[2])
    exc25 = sum(1 for v in waits[0] if v > 25.0)

    return {
        "mode": mode_name,
        "duration_s": duration_s,
        "udp_expected": expected_udp,
        "udp_rx_ok": udp_rx_ok,
        "udp_lost": udp_lost,
        "udp_crc_bad": udp_crc_bad,
        "udp_pdr_pct": round(udp_pdr, 2),
        "can_frames_rx": frames_rx,
        "can_dropped_gw": can_dropped,
        "rx_vs_rx_plus_gw_drops_pct": None if delivery_est is None else round(delivery_est, 2),
        "rx_fps": round(frames_rx / duration_s, 1),
        "k1_pkts": k_counts[1],
        "k2_pkts": k_counts[2],
        "k3_pkts": k_counts[3],
        "high_mean_ms": h_m,
        "high_p95_ms": h_p95,
        "high_exceed_25ms": exc25,
        "med_p95_ms": m_p95,
        "low_p95_ms": l_p95,
    }


def run_recovery_monitor(sock: socket.socket, esp_addr: Tuple[str, int], duration_s: float) -> None:
    print(f"[RECOVERY] Theo dõi trong {duration_s:.0f}s — hãy thử rút/cắm dây CAN hoặc tắt/bật Wi-Fi để đo thời gian phục hồi (ms)...")
    t_end = time.monotonic() + duration_s
    last_rx = time.monotonic()
    outage_start: Optional[float] = None
    while time.monotonic() < t_end:
        try:
            data, addr = sock.recvfrom(2048)
            now = time.monotonic()
            if len(data) >= 2 and data[:2] in (b"CN", b"ST", b"HI"):
                if outage_start is not None:
                    rec_ms = (now - outage_start) * 1000.0
                    print(f"  -> PHỤC HỒI kết nối sau {rec_ms:.1f} ms (gói {data[:2].decode(errors='ignore')})")
                    outage_start = None
                last_rx = now
                sock.sendto(pack_ack_packet(0, 0, 3, 0), addr)
        except socket.timeout:
            now = time.monotonic()
            if outage_start is None and (now - last_rx) >= 0.5:
                outage_start = last_rx
                print(f"  [!] Phát hiện gián đoạn luồng gói (>500 ms)...")


def main() -> None:
    ap = argparse.ArgumentParser(description="Đo đối chứng tự động 3 chế độ & phục hồi sự cố trên ESP32-C3.")
    ap.add_argument("--duration", type=float, default=20.0, help="Thời lượng đo mỗi chế độ (giây).")
    ap.add_argument("--burst", action="store_true", help="Kích hoạt bão tải đồng bộ trong suốt phiên đo.")
    ap.add_argument("--test-recovery", action="store_true", help="Chế độ đo thời gian phục hồi Bus-Off / Wi-Fi.")
    args = ap.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", UDP_PORT))
    sock.settimeout(0.20)

    try:
        esp_addr = wait_for_gateway(sock)
        if args.test_recovery:
            run_recovery_monitor(sock, esp_addr, args.duration)
            return

        rows = []
        tok = 1
        for name, code in POLICY_CODES:
            row = run_mode_benchmark(sock, esp_addr, name, code, args.duration, args.burst, tok)
            tok = (tok + 25) % 120 + 1
            rows.append(row)

        out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results_csv")
        os.makedirs(out_dir, exist_ok=True)
        out_csv = os.path.join(out_dir, "hw_benchmark_4modes.csv")
        with open(out_csv, "w", newline="", encoding="utf-8") as cf:
            w = csv.DictWriter(cf, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

        print("\n=== BẢNG TỔNG HỢP ĐO PHẦN CỨNG 3 CHẾ ĐỘ (CÙNG TẢI & THỜI LƯỢNG) ===")
        for r in rows:
            print(
                f"{r['mode']:10s} | {r['rx_fps']:5.1f} fps | UDP PDR={r['udp_pdr_pct']:5.1f}% (lost={r['udp_lost']}, CRC={r['udp_crc_bad']}) | "
                f"GW drops={r['can_dropped_gw']} | K1/2/3={r['k1_pkts']}/{r['k2_pkts']}/{r['k3_pkts']} | "
                f"P95 H/M/L={r['high_p95_ms']}/{r['med_p95_ms']}/{r['low_p95_ms']} ms (>25ms: {r['high_exceed_25ms']})"
            )
        print(f"Đã lưu CSV tại: {out_csv}")
    finally:
        sock.close()


if __name__ == "__main__":
    main()
