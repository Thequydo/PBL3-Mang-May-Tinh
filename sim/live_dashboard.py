"""
Hệ thống Giám sát Mạng CAN - IoT Thời gian thực qua UDP Socket & Web Dashboard
Đề tài PBL3: Thiết kế mạng CAN cho thiết bị IoT - Nhóm 3 (GVHD: TS. Đào Duy Tuấn)

Cách chạy trực tiếp khi Demo cho Giảng viên:
    python live_dashboard.py
Sau đó mở trình duyệt tại: http://127.0.0.1:8050
"""

from __future__ import annotations

import collections
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse
import numpy as np

from can_gateway_engine import (
    CANFrame,
    GatewayScheduler,
    NET_OVERHEAD_BYTES,
    crc16_ccitt,
    pack_udp_datagram,
    unpack_udp_datagram,
)

HARDWARE_MODE = "--hardware" in sys.argv
UDP_BIND_HOST = "0.0.0.0" if HARDWARE_MODE else "127.0.0.1"
UDP_HOST = "127.0.0.1"
UDP_PORT = 19555
HTTP_PORT = 8050

POLICY_TO_CODE = {"FIFO": 0, "SPQ": 1, "AAPQ": 3, "AAPQ_BATCH": 3, "RL_AAPQ": 4}
CODE_TO_POLICY = {v: k for k, v in POLICY_TO_CODE.items()}

NODE_LABELS = {
    0x020: "Node 1: Báo cháy & Khẩn cấp",
    0x050: "Node 2: Bảo vệ Quá dòng / Rơ-le",
    0x180: "Node 3: Rung động & RPM Động cơ",
    0x240: "Node 4: Nhiệt ẩm DHT11",
    0x510: "Node 5: Ánh sáng A0 & Đèn",
}

PRIO_NAMES = {0: "HIGH", 1: "MEDIUM", 2: "LOW"}


class SharedMonitorState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.policy = "AAPQ"
        self.burst_until = 0.0
        self.burst_token = 0
        self.bench_start = 0.0
        self.bench_until = 0.0
        self.bench_last_cycle = -1
        self.seq_rx = 0
        self.last_hw_seq = -1
        self.seen_hw_seqs = collections.deque(maxlen=64)
        self.frames_rx = 0
        self.crc_ok = 0
        self.crc_bad = 0
        self.filtered_dropped = 0
        self.aging_promotions = 0
        self.hw_dropped = 0
        self.hw_retx = 0
        self.hw_oneway_ms = 2.1
        self.esp_addr = None
        self.esp_last_seen = 0.0
        self.hw_temp = "--"
        self.hw_hum = "--"
        self.hw_bright = "--"
        self.hw_raw = 0
        self.hw_led = False
        self.hw_alarm_until = 0.0
        self.udp_pkts_window = collections.deque(maxlen=4)
        self.bytes_window = collections.deque(maxlen=4)
        self.recent_frames = collections.deque(maxlen=80)
        self.history = collections.deque(maxlen=45)
        self.queue_depths = {"High": 0, "Med": 0, "Low": 0, "FIFO": 0}
        self.class_waits = {0: collections.deque(maxlen=400), 1: collections.deque(maxlen=400), 2: collections.deque(maxlen=400)}
        self.high_samples_10s = collections.deque(maxlen=2500)
        self.last_class_rx = {0: 0.0, 1: 0.0, 2: 0.0}

    def ack_token_byte(self, now_m: float) -> int:
        tok = self.burst_token & 0x7F
        if now_m < self.bench_until:
            tok |= 0x80
        return tok


STATE = SharedMonitorState()
STOP_EVENT = threading.Event()
RX_SOCK_REF = None
LOCAL_WIFI_IPS: list[str] = []
TX_SOCKS: dict[str, socket.socket] = {}


def discover_local_wifi_ips() -> list[str]:
    ips: list[str] = []
    try:
        ps = (
            "Get-NetAdapter | Where-Object { $_.Status -eq 'Up' -and "
            "$_.InterfaceDescription -notmatch 'Loopback|KM-TEST|Virtual|VMware|VirtualBox|Hyper-V|vEthernet' } | "
            "Sort-Object { if ($_.Name -match 'Wi-Fi|WLAN') { 0 } else { 1 } } | "
            "Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | "
            "Select-Object -ExpandProperty IPAddress"
        )
        out = subprocess.check_output(["powershell", "-NoProfile", "-Command", ps], text=True, timeout=2.5)
        for line in out.splitlines():
            ip = line.strip()
            if ip and not ip.startswith(("127.", "169.254.")) and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("1.1.1.1", 80))
        ip = probe.getsockname()[0]
        probe.close()
        if ip and not ip.startswith("127.") and ip not in ips:
            ips.append(ip)
    except OSError:
        pass
    return ips


def send_ack_to_esp(addr: tuple[str, int], pkt: bytes) -> None:
    if not HARDWARE_MODE:
        return
    peer_ip = addr[0]
    prefix = ".".join(peer_ip.split(".")[:3]) + "."
    bind_ip = next((ip for ip in LOCAL_WIFI_IPS if ip.startswith(prefix)), None)
    if bind_ip is None and LOCAL_WIFI_IPS and not peer_ip.startswith("127."):
        bind_ip = LOCAL_WIFI_IPS[0]

    if bind_ip is not None:
        sock = TX_SOCKS.get(bind_ip)
        if sock is None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind((bind_ip, 0))
            TX_SOCKS[bind_ip] = sock
        try:
            sock.sendto(pkt, addr)
            return
        except OSError:
            pass
    if RX_SOCK_REF is not None:
        try:
            RX_SOCK_REF.sendto(pkt, addr)
        except OSError:
            pass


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


def send_hw_control_now() -> None:
    if not HARDWARE_MODE:
        return
    now_m = time.monotonic()
    with STATE.lock:
        addr = STATE.esp_addr
        seq = STATE.seq_rx
        pol = POLICY_TO_CODE.get(STATE.policy, 2)
        btok = STATE.ack_token_byte(now_m)
    if addr is not None:
        send_ack_to_esp(addr, pack_ack_packet(seq, 0, pol, btok))


def decode_hw_payload(can_id: int, payload: bytes) -> str:
    p = (payload + b"\x00" * 8)[:8]
    now = time.monotonic()
    if can_id == 0x020:
        src_map = {1: "Nút Boot", 2: "Quá nhiệt!", 3: "Web Burst"}
        src_txt = src_map.get(p[0], "Khẩn cấp")
        STATE.hw_alarm_until = now + 0.55
        if STATE.hw_temp == "--":
            STATE.hw_temp = f"{p[1]}"
        if STATE.hw_hum == "--":
            STATE.hw_hum = f"{p[2]}"
        return f"KHẨN ({src_txt}) T={p[1]}°C"
    if can_id == 0x050:
        ma = (p[0] << 8) | p[1]
        return f"I={ma} mA ({'OK' if p[2] else 'QUÁ DÒNG!'})"
    if can_id == 0x180:
        rpm = (p[0] << 8) | p[1]
        return f"{rpm} RPM | Rung={p[2]/10.0:.1f}"
    if can_id == 0x240:
        t_str = f"{p[0]}.{p[1]}"
        STATE.hw_temp = t_str
        STATE.hw_hum = f"{p[2]}"
        return f"Nhiệt={t_str}°C | Ẩm={p[2]}%"
    if can_id == 0x510:
        raw = (p[2] << 8) | p[3]
        STATE.hw_bright = f"{p[0]}"
        STATE.hw_raw = raw
        STATE.hw_led = (p[1] == 1)
        return f"Sáng={p[0]}% (raw={raw}) LED={'BẬT' if p[1] else 'TẮT'}"
    val_a, val_b = struct.unpack("!HH", p[:4])
    return f"S1={val_a}, S2={val_b}"


def gateway_emulator_loop() -> None:
    """Luồng mô phỏng các Node CAN phát tin + Gateway lọc ID, lập lịch & bắn gói UDP thật."""
    from train_rl_aapq import ACTION_SLOTS, INITIAL_RTT_MS, apply_action, encode_state

    with open(os.path.join(os.path.dirname(__file__), "rl_policy_lut.json"), encoding="utf-8") as f:
        rl_policy = json.load(f)["policy_lut"]
    rl_slot = 0
    tx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rng = np.random.default_rng(2026)
    sched = GatewayScheduler(policy="AAPQ_BATCH" if STATE.policy == "RL_AAPQ" else STATE.policy)
    current_pol = STATE.policy
    seq_num = 0
    t_sim_ms = 0.0
    step_ms = 20.0  # Chu kỳ cập nhật thực tế 20 ms (50 Hz tick, phát nhiều slot 5 ms bên trong)
    was_burst = False

    while not STOP_EVENT.is_set():
        now_mono = time.monotonic()
        with STATE.lock:
            desired_pol = STATE.policy
            in_bench = now_mono < STATE.bench_until
            if in_bench:
                cyc = (now_mono - STATE.bench_start) % 12.0
                in_burst = (5.0 <= cyc < 6.5)
                if in_burst:
                    STATE.burst_until = max(STATE.burst_until, now_mono + 0.1)
            else:
                in_burst = now_mono < STATE.burst_until

        if in_burst and not was_burst:
            rng = np.random.default_rng(2026)
        was_burst = in_burst

        if desired_pol != current_pol:
            sched = GatewayScheduler(policy="AAPQ_BATCH" if desired_pol == "RL_AAPQ" else desired_pol)
            rl_slot = 0
            current_pol = desired_pol

        # Sinh các khung CAN trong khoảng 20 ms (4 khe truyền x 5 ms -> C = 200 pps)
        for sub in range(4):
            t_sim_ms += 5.0
            # Tải nền: 75 fps (30 High + 25 Med + 20 Low = 37.5% C)
            # Tải bão: 245 fps (140 High + 45 Med + 70 Low) -> vượt C=200 pps chuẩn bài báo
            rates = [
                (0x020, 0, 125.0 if in_burst else 15.0),
                (0x050, 0, 15.0),
                (0x180, 1, 35.0 if in_burst else 15.0),
                (0x240, 1, 10.0 if in_burst else 10.0),
                (0x510, 2, 70.0 if in_burst else 20.0),
                (0x6A0, 2, 15.0),  # Khung chẩn đoán nội bộ -> bị lọc bởi Whitelist
            ]
            for cid, prio, fps in rates:
                prob = (fps * 5.0) / 1000.0
                cnt = rng.poisson(prob)
                for _ in range(cnt):
                    val1 = int(rng.integers(280, 790)) if cid != 0x020 or not in_burst else int(rng.integers(850, 999))
                    val2 = int(rng.integers(40, 95))
                    payload = struct.pack("!HHHH", val1, val2, int(t_sim_ms) & 0xFFFF, cid)
                    frame = CANFrame(
                        can_id=cid,
                        node_name=NODE_LABELS.get(cid, "Unregistered"),
                        dlc=8,
                        payload=payload,
                        gen_time_ms=t_sim_ms,
                        bus_done_ms=t_sim_ms + 0.24,
                        priority=prio,
                    )
                    sched.enqueue(frame)

            if current_pol == "RL_AAPQ":
                if rl_slot == 0:
                    state = encode_state(sched, t_sim_ms + 0.5, INITIAL_RTT_MS)
                    apply_action(sched, rl_policy[state])
                rl_slot = (rl_slot + 1) % ACTION_SLOTS
            batch = sched.dequeue_batch(t_sim_ms + 0.5)
            if batch:
                seq_num += 1
                pkt = pack_udp_datagram(seq_num, t_sim_ms + 0.5, batch)
                try:
                    tx_sock.sendto(pkt, (UDP_HOST, UDP_PORT))
                except OSError:
                    pass

        with STATE.lock:
            STATE.filtered_dropped = sched.filtered_out_count
            STATE.aging_promotions = sched.aging_promotions
            STATE.queue_depths = sched.queue_lengths()

        # Bão lưu lượng chỉ kích hoạt khi người dùng nhấn nút "Bão cảnh báo" (hoàn toàn kiểm soát thủ công)
        pass

        time.sleep(step_ms / 1000.0)

    tx_sock.close()


def udp_server_receiver_loop() -> None:
    """Luồng IoT Server lắng nghe trên cổng UDP 19555, kiểm tra CRC-16 và cập nhật Dashboard."""
    global RX_SOCK_REF, LOCAL_WIFI_IPS
    if HARDWARE_MODE:
        LOCAL_WIFI_IPS = discover_local_wifi_ips()
    rx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    rx_sock.bind((UDP_BIND_HOST, UDP_PORT))
    rx_sock.settimeout(0.20)
    RX_SOCK_REF = rx_sock

    last_hist_tick = time.monotonic()
    last_ping_time = 0.0
    pkts_this_tick = 0
    bytes_this_tick = 0

    while not STOP_EVENT.is_set():
        # Chu dong ban Broadcast danh thuc ESP32 ngay khi khoi dong Dashboard
        now_mono = time.monotonic()
        if HARDWARE_MODE and STATE.esp_addr is None and (now_mono - last_ping_time >= 1.2):
            last_ping_time = now_mono
            try:
                b_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                b_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                b_sock.sendto(pack_ack_packet(0, 0, 3, 0), ("255.255.255.255", UDP_PORT))
                b_sock.close()
            except Exception:
                pass

        try:
            data, addr = rx_sock.recvfrom(2048)

            # Bỏ qua gói Broadcast "AK" (18B) do chính Server tự phát dội ngược lại (loopback)
            if HARDWARE_MODE and len(data) == 18 and data[:2] == b"AK":
                continue

            # 1) Gói Discovery "HI" (14B) từ ESP32 Gateway
            if HARDWARE_MODE and len(data) == 14 and data[:2] == b"HI":
                raw, recv_crc = data[:-2], struct.unpack("!H", data[-2:])[0]
                if crc16_ccitt(raw) == recv_crc:
                    _, _dev_id, _pol, ts_us = struct.unpack("!2sBBQ", raw)
                    now_rx = time.monotonic()
                    with STATE.lock:
                        STATE.esp_addr = addr
                        STATE.esp_last_seen = now_rx
                        STATE.last_hw_seq = -1
                        STATE.seen_hw_seqs.clear()
                        pol = POLICY_TO_CODE.get(STATE.policy, 2)
                        btok = STATE.ack_token_byte(now_rx)
                        seq = STATE.seq_rx
                    send_ack_to_esp(addr, pack_ack_packet(seq, ts_us, pol, btok))
                continue

            # 2) Gói Thống kê Gateway "ST" (30B) từ ESP32-C3
            if HARDWARE_MODE and len(data) == 30 and data[:2] == b"ST":
                raw, recv_crc = data[:-2], struct.unpack("!H", data[-2:])[0]
                if crc16_ccitt(raw) == recv_crc:
                    (_, pol_c, in_burst_b, flt, promo, drp,
                     qh, qm, ql, qf, rtt_t, retx) = struct.unpack("!2sBBIIIHHHHHH", raw)
                    now_rx = time.monotonic()
                    with STATE.lock:
                        first_seen = (STATE.esp_addr is None)
                        STATE.esp_addr = addr
                        STATE.esp_last_seen = now_rx
                        STATE.filtered_dropped = flt
                        STATE.aging_promotions = promo
                        STATE.hw_dropped = drp
                        STATE.hw_retx = retx
                        STATE.hw_oneway_ms = max(0.3, rtt_t / 10.0)
                        STATE.queue_depths = {"High": qh, "Med": qm, "Low": ql, "FIFO": qf}
                        if in_burst_b:
                            STATE.burst_until = max(STATE.burst_until, now_rx + 1.6)
                        pol = POLICY_TO_CODE.get(STATE.policy, 2)
                        btok = STATE.ack_token_byte(now_rx)
                        seq = STATE.seq_rx
                    # Luôn gửi ACK để duy trì nhịp tim kết nối (ESP32 không bao giờ bị timeout 3.5s)
                    send_ack_to_esp(addr, pack_ack_packet(seq, 0, pol, btok))
                continue

            # 3) Gói dữ liệu CAN-to-UDP chuẩn "CN" (+ CRC-16-CCITT)
            parsed = unpack_udp_datagram(data)
            if parsed is not None:
                now_rx = time.monotonic()
                if HARDWARE_MODE:
                    # Gửi ACK NGAY LẬP TỨC trước khi xử lý payload/UI để không cộng trễ server vào RTT!
                    echo_us = int(round(parsed["timestamp_ms"] * 1000.0))
                    pol_fast = POLICY_TO_CODE.get(STATE.policy, 2)
                    btok_fast = STATE.ack_token_byte(now_rx)
                    send_ack_to_esp(addr, pack_ack_packet(parsed["seq_num"], echo_us, pol_fast, btok_fast))

                pkts_this_tick += len(parsed["records"])
                bytes_this_tick += len(data) + NET_OVERHEAD_BYTES
                ts_str = time.strftime("%H:%M:%S")
                is_dup = False
                with STATE.lock:
                    if HARDWARE_MODE:
                        STATE.esp_addr = addr
                        STATE.esp_last_seen = now_rx
                        seq_val = parsed["seq_num"]
                        if STATE.last_hw_seq > 10 and seq_val + 20 < STATE.last_hw_seq:
                            STATE.seen_hw_seqs.clear()
                            STATE.last_hw_seq = seq_val
                            STATE.seen_hw_seqs.append(seq_val)
                        elif seq_val in STATE.seen_hw_seqs:
                            is_dup = True
                        else:
                            STATE.seen_hw_seqs.append(seq_val)
                            if seq_val > STATE.last_hw_seq:
                                STATE.last_hw_seq = seq_val

                    STATE.seq_rx = parsed["seq_num"] if not HARDWARE_MODE else max(STATE.seq_rx, parsed["seq_num"])
                    if not is_dup:
                        STATE.crc_ok += 1
                        hop_ms = STATE.hw_oneway_ms if HARDWARE_MODE else 2.1
                        for rec in parsed["records"]:
                            if HARDWARE_MODE and rec["can_id"] in (0x050, 0x180, 0x6A0):
                                continue
                            STATE.frames_rx += 1
                            p = rec["priority"]
                            w = rec["queue_wait_ms"] + hop_ms
                            STATE.class_waits[p].append((now_rx, w))
                            while STATE.class_waits[p] and now_rx - STATE.class_waits[p][0][0] > 2.0:
                                STATE.class_waits[p].popleft()
                            STATE.last_class_rx[p] = now_rx
                            if p == 0:
                                STATE.high_samples_10s.append((now_rx, w))
                                while STATE.high_samples_10s and now_rx - STATE.high_samples_10s[0][0] > 10.0:
                                    STATE.high_samples_10s.popleft()
                            if HARDWARE_MODE:
                                dec_str = decode_hw_payload(rec["can_id"], rec["payload"])
                            else:
                                val_a, val_b = struct.unpack("!HH", rec["payload"][:4])
                                dec_str = f"S1={val_a}, S2={val_b}"
                            hex_str = " ".join(f"{b:02X}" for b in rec["payload"])
                            STATE.recent_frames.appendleft({
                                "time": ts_str,
                                "seq": parsed["seq_num"],
                                "can_id": f"0x{rec['can_id']:03X}",
                                "node": NODE_LABELS.get(rec["can_id"], "Unknown"),
                                "prio": PRIO_NAMES.get(p, "LOW"),
                                "hex": hex_str,
                                "decoded": dec_str,
                                "delay_ms": round(w, 2),
                            })
            elif HARDWARE_MODE and len(data) >= 18:
                with STATE.lock:
                    STATE.crc_bad += 1
        except socket.timeout:
            pass
        except OSError:
            break

        now = time.monotonic()
        if now - last_hist_tick >= 0.25:
            dt = max(0.05, now - last_hist_tick)
            trigger_hw_bench_burst = False
            with STATE.lock:
                if HARDWARE_MODE and now < STATE.bench_until:
                    elapsed = now - STATE.bench_start
                    cyc_idx = int(elapsed // 12.0)
                    cyc_pos = elapsed % 12.0
                    if 5.0 <= cyc_pos < 6.5 and cyc_idx != STATE.bench_last_cycle:
                        STATE.bench_last_cycle = cyc_idx
                        STATE.burst_until = now + 1.5
                        STATE.burst_token = (STATE.burst_token % 120) + 1
                        trigger_hw_bench_burst = True
                for cls_idx in (0, 1, 2):
                    while STATE.class_waits[cls_idx] and now - STATE.class_waits[cls_idx][0][0] > 2.0:
                        STATE.class_waits[cls_idx].popleft()
                while STATE.high_samples_10s and now - STATE.high_samples_10s[0][0] > 10.0:
                    STATE.high_samples_10s.popleft()
                hop = STATE.hw_oneway_ms if HARDWARE_MODE else 2.3
                h_avg = float(np.mean([v for _, v in STATE.class_waits[0]])) if STATE.class_waits[0] else (hop if HARDWARE_MODE else 2.3)
                m_avg = float(np.mean([v for _, v in STATE.class_waits[1]])) if STATE.class_waits[1] else (hop + 0.5 if HARDWARE_MODE else 3.1)
                l_avg = float(np.mean([v for _, v in STATE.class_waits[2]])) if STATE.class_waits[2] else (hop + 0.8 if HARDWARE_MODE else 3.8)
                kbps = round((bytes_this_tick * 8.0) / dt / 1000.0, 1)
                pps = round(pkts_this_tick / dt, 1)
                STATE.udp_pkts_window.append(pps)
                STATE.bytes_window.append(kbps)
                STATE.history.append({
                    "t": time.strftime("%H:%M:%S"),
                    "high": round(h_avg, 2),
                    "med": round(m_avg, 2),
                    "low": round(l_avg, 2),
                    "kbps": kbps,
                })
            if trigger_hw_bench_burst:
                send_hw_control_now()
            pkts_this_tick = 0
            bytes_this_tick = 0
            last_hist_tick = now

    RX_SOCK_REF = None
    rx_sock.close()
    for s in TX_SOCKS.values():
        try:
            s.close()
        except OSError:
            pass
    TX_SOCKS.clear()


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Giám sát mạng CAN – IoT qua Edge Gateway</title>
<style>
  :root {
    --bg: #F7F8FA;
    --surface: #FFFFFF;
    --border: #E5E7EB;
    --border-subtle: #F0F1F3;
    --text-primary: #111827;
    --text-secondary: #4B5563;
    --text-muted: #6B7280;
    --accent: #0F766E;
    --danger: #B91C1C;
    --bar-bg: #EEF0F2;
    --font-sans: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    --font-mono: "Cascadia Mono", Consolas, "Courier New", monospace;
  }

  * { box-sizing: border-box; margin: 0; padding: 0; font-family: var(--font-sans); }
  html, body {
    height: 100vh;
    background: var(--bg);
    color: var(--text-primary);
    overflow: hidden;
    font-size: 14px;
    line-height: 1.4;
    -webkit-font-smoothing: antialiased;
  }

  .app-shell {
    height: 100vh;
    display: flex;
    flex-direction: column;
    padding: 12px 20px;
    gap: 10px;
    max-width: 1560px;
    margin: 0 auto;
  }

  /* 1.A. Thanh điều khiển 1 dòng (~56px) */
  .topbar {
    min-height: 52px;
    height: 52px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 0 16px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 16px;
    flex-shrink: 0;
  }
  .topbar-left {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .topbar-title {
    font-size: 16px;
    font-weight: 700;
    color: var(--text-primary);
    letter-spacing: -0.01em;
  }
  .mode-tag {
    font-size: 12px;
    font-weight: 500;
    color: var(--text-secondary);
    background: #F3F4F6;
    border: 1px solid var(--border);
    padding: 2px 8px;
    border-radius: 4px;
  }
  .mode-tag.hw {
    background: #F0FDFA;
    border-color: #CCFBF1;
    color: var(--accent);
  }
  .topbar-right {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .segmented-control {
    display: inline-flex;
    background: #F3F4F6;
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 2px;
    gap: 2px;
  }
  .seg-btn {
    border: none;
    background: transparent;
    color: var(--text-secondary);
    padding: 5px 12px;
    border-radius: 4px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .seg-btn:hover {
    color: var(--text-primary);
  }
  .seg-btn.active {
    background: var(--surface);
    color: var(--text-primary);
    border: 1px solid #D1D5DB;
    font-weight: 600;
  }
  .btn-burst {
    border: 1px solid #D1D5DB;
    background: var(--surface);
    color: var(--text-primary);
    padding: 6px 14px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 8px;
    transition: all 0.15s ease;
  }
  .btn-burst:hover {
    background: #F9FAFB;
    border-color: #9CA3AF;
  }
  .burst-dot {
    display: none;
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--accent);
  }
  .btn-burst.firing {
    border-color: var(--accent);
    color: var(--accent);
  }
  .btn-burst.firing .burst-dot {
    display: inline-block;
    animation: burst-pulse 1.2s infinite ease-in-out;
  }
  @keyframes burst-pulse {
    0%, 100% { opacity: 0.3; transform: scale(0.9); }
    50% { opacity: 1; transform: scale(1.15); }
  }

  /* 1.B. Thẻ chỉ số duy nhất chia 4 ô */
  .kpi-strip {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    flex-shrink: 0;
  }
  .kpi-cell {
    padding: 10px 18px;
    display: flex;
    flex-direction: column;
    justify-content: center;
  }
  .kpi-cell:not(:last-child) {
    border-right: 1px solid var(--border);
  }
  .kpi-label {
    font-size: 12px;
    color: var(--text-secondary);
    font-weight: 500;
    margin-bottom: 2px;
  }
  .kpi-val-32 {
    font-size: 32px;
    font-weight: 700;
    color: var(--text-primary);
    line-height: 1.15;
    font-variant-numeric: tabular-nums;
    margin-bottom: 2px;
  }
  .kpi-val-20 {
    font-size: 20px;
    font-weight: 700;
    color: var(--text-primary);
    line-height: 1.25;
    font-variant-numeric: tabular-nums;
    margin-bottom: 2px;
    margin-top: 6px;
  }
  .kpi-sub {
    font-size: 12px;
    color: var(--text-secondary);
    font-variant-numeric: tabular-nums;
  }
  .kpi-cell.alert .kpi-val-32,
  .kpi-cell.alert .kpi-val-20,
  .kpi-cell.alert .kpi-sub {
    color: var(--danger);
  }

  /* 1.C. Hàng 2 cột (2fr : 1fr, gap 16px) */
  .mid-row {
    display: grid;
    grid-template-columns: 2fr 1fr;
    gap: 12px;
    flex-shrink: 0;
  }
  .panel {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px 14px;
    display: flex;
    flex-direction: column;
  }
  .panel-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    margin-bottom: 6px;
    flex-wrap: wrap;
  }
  .panel-title {
    font-size: 14px;
    font-weight: 600;
    color: var(--text-primary);
  }
  .chart-legend {
    display: flex;
    align-items: center;
    gap: 12px;
    font-size: 12px;
    color: var(--text-secondary);
    font-variant-numeric: tabular-nums;
  }
  .leg-item {
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .leg-line {
    width: 14px;
    height: 0;
    display: inline-block;
  }
  .line-solid { border-top: 2.4px solid #DC2626; }
  .line-dashed { border-top: 2px dashed #F59E0B; }
  .line-dotted { border-top: 2px dotted #0F766E; }
  .line-thresh { border-top: 1.5px dashed var(--text-muted); }
  #leg-h { color: #DC2626; }
  #leg-m { color: #D97706; }
  #leg-l { color: #0F766E; }

  .chart-container {
    height: 190px;
    width: 100%;
    position: relative;
  }
  canvas {
    width: 100%;
    height: 100%;
    display: block;
  }

  /* Hàng đợi (3 dòng) */
  .queue-list {
    display: flex;
    flex-direction: column;
    justify-content: space-around;
    flex: 1;
    gap: 12px;
    padding-top: 4px;
  }
  .queue-item {
    display: flex;
    flex-direction: column;
    gap: 5px;
  }
  .queue-meta {
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    color: var(--text-primary);
  }
  .queue-name { font-weight: 500; }
  .queue-count {
    color: var(--text-secondary);
    font-variant-numeric: tabular-nums;
  }
  .queue-track {
    height: 4px;
    background: var(--bar-bg);
    border-radius: 2px;
    overflow: hidden;
  }
  .queue-bar {
    height: 100%;
    width: 0%;
    background: var(--accent);
    border-radius: 2px;
    transition: width 0.2s ease, background 0.2s ease;
  }
  #qb-h { background: #DC2626; }
  #qb-m { background: #F59E0B; }
  #qb-l { background: #0F766E; }
  .queue-bar.alert {
    background: var(--danger);
  }

  /* 1.D. Bảng Luồng khung CAN chiếm toàn bộ chiều cao còn lại */
  .table-panel {
    flex: 1;
    min-height: 0;
    padding: 10px 14px;
    overflow: hidden;
  }
  .table-toolbar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    margin-bottom: 8px;
    flex-shrink: 0;
  }
  .table-tools-right {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .filter-group {
    display: inline-flex;
    background: #F3F4F6;
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 2px;
    gap: 2px;
  }
  .filter-btn {
    border: none;
    background: transparent;
    color: var(--text-secondary);
    padding: 4px 10px;
    border-radius: 4px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .filter-btn:hover { color: var(--text-primary); }
  .filter-btn.active {
    background: var(--surface);
    color: var(--text-primary);
    border: 1px solid #D1D5DB;
    font-weight: 600;
  }
  .btn-pause {
    border: 1px solid #D1D5DB;
    background: var(--surface);
    color: var(--text-primary);
    padding: 4px 12px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .btn-pause:hover {
    background: #F9FAFB;
    border-color: #9CA3AF;
  }
  .btn-pause.paused {
    border-color: #D1D5DB;
    background: #F3F4F6;
    color: var(--text-secondary);
    font-weight: 600;
  }

  .table-container {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    overflow-x: auto;
    border: 1px solid var(--border-subtle);
    border-radius: 6px;
  }
  table.can-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
    text-align: left;
  }
  table.can-table thead th {
    position: sticky;
    top: 0;
    z-index: 5;
    background: #FAFAFA;
    color: var(--text-secondary);
    font-size: 12px;
    font-weight: 600;
    padding: 6px 12px;
    border-bottom: 1px solid var(--border);
    white-space: nowrap;
  }
  table.can-table tbody tr {
    height: 35px;
    border-bottom: 1px solid var(--border-subtle);
    background: var(--surface);
    cursor: default;
    transition: background 0.1s ease;
  }
  table.can-table tbody tr:hover {
    background: #F9FAFB;
  }
  table.can-table tbody td {
    padding: 0 12px;
    height: 35px;
    vertical-align: middle;
    color: var(--text-primary);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }

  /* Hàng HIGH: chỉ có vạch trái 2px, nền trắng */
  table.can-table tbody tr.row-high td:first-child {
    border-left: 2px solid #DC2626;
    box-shadow: inset 2px 0 0 0 #DC2626;
  }

  /* Ưu tiên: chấm 8px + chữ (High đỏ, Med vàng, Low xanh) */
  .prio-item {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .prio-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--accent);
    flex-shrink: 0;
  }
  .prio-HIGH {
    font-weight: 700;
    color: #DC2626;
  }
  .prio-HIGH .prio-dot { background: #DC2626; opacity: 1.0; }
  .prio-MEDIUM {
    font-weight: 600;
    color: #D97706;
  }
  .prio-MEDIUM .prio-dot { background: #F59E0B; opacity: 1.0; }
  .prio-LOW {
    font-weight: 400;
    color: #0F766E;
  }
  .prio-LOW .prio-dot { background: #0F766E; opacity: 0.7; }

  .mono {
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--text-secondary);
  }
  .delay-cell {
    text-align: right;
    font-weight: 600;
    color: var(--text-primary);
  }

  /* 1.E. Chân trang 1 dòng chữ xám 12px */
  .app-footer {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 16px;
    padding-top: 4px;
    font-size: 12px;
    color: var(--text-muted);
    flex-shrink: 0;
    flex-wrap: wrap;
  }
  .footer-left {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .footer-right {
    display: flex;
    align-items: center;
    gap: 10px;
    font-variant-numeric: tabular-nums;
  }

  /* Responsive Constraints */
  @media (max-width: 1100px) {
    html, body { overflow-y: auto; height: auto; }
    .app-shell { height: auto; min-height: 100vh; overflow: visible; }
    .kpi-strip { grid-template-columns: repeat(2, 1fr); }
    .kpi-cell:nth-child(2) { border-right: none; }
    .kpi-cell:nth-child(1), .kpi-cell:nth-child(2) { border-bottom: 1px solid var(--border); }
    .mid-row { grid-template-columns: 1fr; }
    .table-panel { min-height: 480px; }
  }
  @media (max-width: 680px) {
    .topbar { height: auto; min-height: auto; padding: 12px; flex-direction: column; align-items: flex-start; gap: 10px; }
    .topbar-right { width: 100%; justify-content: space-between; flex-wrap: wrap; }
    .kpi-strip { grid-template-columns: 1fr; }
    .kpi-cell:not(:last-child) { border-right: none; border-bottom: 1px solid var(--border); }
  }
</style>
</head>
<body>
<div class="app-shell">
  <!-- A. Thanh điều khiển 1 dòng -->
  <header class="topbar">
    <div class="topbar-left">
      <h1 class="topbar-title">Giám sát mạng CAN – IoT</h1>
      <span class="mode-tag" id="mode-tag">Mô phỏng</span>
    </div>
    <div class="topbar-right">
      <div class="segmented-control" role="group" aria-label="Thuật toán lập lịch">
        <button class="seg-btn" id="pol-FIFO" onclick="setPol('FIFO')">FIFO</button>
        <button class="seg-btn" id="pol-SPQ" onclick="setPol('SPQ')">SPQ (Chung 2026)</button>
        <button class="seg-btn active" id="pol-AAPQ" onclick="setPol('AAPQ')">AAPQ</button>
        <button class="seg-btn" id="pol-RL_AAPQ" onclick="setPol('RL_AAPQ')">RL-AAPQ (AI)</button>
      </div>
      <button class="btn-burst" id="btn-burst" onclick="triggerBurst()">
        <span class="burst-dot"></span>
        <span id="burst-text">Bão cảnh báo</span>
      </button>
    </div>
  </header>

  <!-- B. Một thẻ chỉ số duy nhất chia 4 ô -->
  <section class="kpi-strip">
    <div class="kpi-cell" id="kpi-cell-delay">
      <div class="kpi-label">Độ trễ High (10s P95)</div>
      <div class="kpi-val-32" id="kpi-delay">2.40 ms</div>
      <div class="kpi-sub" id="kpi-sla">TB: 0.0 ms · P99: 0.0 ms · Vượt 25ms: 0</div>
    </div>
    <div class="kpi-cell" id="kpi-cell-crc">
      <div class="kpi-label">Lỗi CRC-16</div>
      <div class="kpi-val-20" id="kpi-crc">0 lỗi</div>
      <div class="kpi-sub" id="kpi-crc-sub">Hợp lệ: 0 / 0 gói UDP</div>
    </div>
    <div class="kpi-cell">
      <div class="kpi-label">Thông lượng</div>
      <div class="kpi-val-20" id="kpi-tput">0.0 kbps</div>
      <div class="kpi-sub" id="kpi-pps">Tốc độ: 0.0 gói/s</div>
    </div>
    <div class="kpi-cell">
      <div class="kpi-label">Gói bị chặn</div>
      <div class="kpi-val-20" id="kpi-filter">0 gói</div>
      <div class="kpi-sub" id="kpi-filter-sub">Lưu lượng nền ổn định</div>
    </div>
  </section>

  <!-- C. Hàng 2 cột (2fr : 1fr) -->
  <section class="mid-row">
    <!-- Cột trái (2fr): Biểu đồ độ trễ cao 200px -->
    <div class="panel">
      <div class="panel-header">
        <h2 class="panel-title">Độ trễ đầu – cuối thời gian thực (ms)</h2>
        <div class="chart-legend">
          <span class="leg-item"><span class="leg-line line-solid"></span>High: <strong id="leg-h">--</strong></span>
          <span class="leg-item"><span class="leg-line line-dashed"></span>Med: <strong id="leg-m">--</strong></span>
          <span class="leg-item"><span class="leg-line line-dotted"></span>Low: <strong id="leg-l">--</strong></span>
          <span class="leg-item"><span class="leg-line line-thresh"></span>Ngưỡng 25 ms</span>
        </div>
      </div>
      <div class="chart-container">
        <canvas id="chart"></canvas>
      </div>
    </div>

    <!-- Cột phải (1fr): Hàng đợi 3 dòng -->
    <div class="panel">
      <div class="panel-header">
        <h2 class="panel-title">Hàng đợi Gateway</h2>
      </div>
      <div class="queue-list">
        <div id="qrow-h" class="queue-item">
          <div class="queue-meta">
            <span class="queue-name">Khẩn cấp (High)</span>
            <span class="queue-count" id="qt-h">0 / 256</span>
          </div>
          <div class="queue-track"><div class="queue-bar" id="qb-h"></div></div>
        </div>
        <div id="qrow-m" class="queue-item">
          <div class="queue-meta">
            <span class="queue-name">Định kỳ (Med)</span>
            <span class="queue-count" id="qt-m">0 / 256</span>
          </div>
          <div class="queue-track"><div class="queue-bar" id="qb-m"></div></div>
        </div>
        <div id="qrow-l" class="queue-item">
          <div class="queue-meta">
            <span class="queue-name">Giám sát (Low)</span>
            <span class="queue-count" id="qt-l">0 / 256</span>
          </div>
          <div class="queue-track"><div class="queue-bar" id="qb-l"></div></div>
        </div>
        <div id="qrow-f" class="queue-item" style="display:none;">
          <div class="queue-meta">
            <span class="queue-name">FIFO chung</span>
            <span class="queue-count" id="qt-f">0 / 768</span>
          </div>
          <div class="queue-track"><div class="queue-bar" id="qb-f"></div></div>
        </div>
      </div>
    </div>
  </section>

  <!-- D. Bảng Luồng khung CAN chiếm chiều cao còn lại -->
  <section class="panel table-panel">
    <div class="table-toolbar">
      <h2 class="panel-title">Luồng khung CAN</h2>
      <div class="table-tools-right">
        <div class="filter-group" role="group" aria-label="Bộ lọc nhanh mức ưu tiên">
          <button class="filter-btn active" data-filter="ALL" onclick="setFilter('ALL')">Tất cả</button>
          <button class="filter-btn" data-filter="HIGH" onclick="setFilter('HIGH')">High</button>
          <button class="filter-btn" data-filter="MEDIUM" onclick="setFilter('MEDIUM')">Medium</button>
          <button class="filter-btn" data-filter="LOW" onclick="setFilter('LOW')">Low</button>
        </div>
        <button class="btn-pause" id="btn-pause" onclick="togglePause()">Tạm dừng</button>
      </div>
    </div>
    <div class="table-container">
      <table class="can-table">
        <thead>
          <tr>
            <th style="width: 95px;">Thời gian</th>
            <th>CAN ID · Node</th>
            <th style="width: 105px;">Ưu tiên</th>
            <th style="width: 215px;">Payload (8B)</th>
            <th>Giá trị giải mã</th>
            <th style="width: 105px; text-align: right;">Độ trễ</th>
          </tr>
        </thead>
        <tbody id="frame-tbody"></tbody>
      </table>
    </div>
  </section>

  <!-- E. Chân trang 1 dòng chữ xám 12px -->
  <footer class="app-footer">
    <div class="footer-left">
      <span>Nhóm 3 (Quang Thế, Anh Khoa, Tịnh Phong)</span>
      <span>·</span>
      <span>GVHD: TS. Đào Duy Tuấn</span>
      <span>·</span>
      <span>UDP :19555</span>
      <span>·</span>
      <span>CAN 2.0A 500 kbps</span>
      <span>·</span>
      <span>Thuật toán: <strong id="ft-pol" style="font-weight:600; color:var(--text-primary);">AAPQ (Đề xuất)</strong></span>
      <span>·</span>
      <span>Deadline Guard τ = 7.5 ms</span>
      <span id="ft-promo" style="display:none;"></span>
    </div>
    <div class="footer-right" id="ft-hw" style="display:none;">
      <span id="ft-hw-conn">ESP32: Đang chờ</span>
      <span>·</span>
      <span>Nhiệt độ: <strong id="ft-hw-temp">--</strong></span>
      <span>·</span>
      <span>Độ ẩm: <strong id="ft-hw-hum">--</strong></span>
      <span>·</span>
      <span>Ánh sáng: <strong id="ft-hw-light">--</strong></span>
      <span>·</span>
      <span>RTT/2: <strong id="ft-hw-rtt">--</strong></span>
      <span id="ft-cmd-status" style="margin-left:8px;color:#0f766e;font-weight:600;"></span>
    </div>
  </footer>
</div>

<script>
let tablePaused = false;
let filterPrio = 'ALL';
let lastHist = [];
let cachedRecent = [];

function showCmdStatus(msg, isErr) {
  const el = document.getElementById('ft-cmd-status');
  if (!el) return;
  el.style.color = isErr ? '#b91c1c' : '#0f766e';
  el.textContent = msg;
}

function setPol(p) {
  const t0 = performance.now();
  showCmdStatus('Đang gửi lệnh ' + p + '...', false);
  fetch('/api/control?policy=' + p)
    .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return refresh(); })
    .then(() => showCmdStatus('Đã chuyển ' + p + ' (' + Math.round(performance.now() - t0) + ' ms)', false))
    .catch(() => showCmdStatus('Lỗi gửi lệnh ' + p, true));
}

function triggerBurst() {
  const t0 = performance.now();
  showCmdStatus('Đang kích hoạt bão cảnh báo...', false);
  fetch('/api/control?burst=1')
    .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return refresh(); })
    .then(() => showCmdStatus('Đã kích hoạt Burst (' + Math.round(performance.now() - t0) + ' ms)', false))
    .catch(() => showCmdStatus('Lỗi kích hoạt Burst', true));
}

function triggerAutoBench() {
  fetch('/api/control?auto_bench=1').then(() => refresh());
}

function togglePause() {
  tablePaused = !tablePaused;
  const btn = document.getElementById('btn-pause');
  btn.classList.toggle('paused', tablePaused);
  btn.textContent = tablePaused ? 'Tiếp tục' : 'Tạm dừng';
}

function setFilter(prio) {
  filterPrio = prio;
  document.querySelectorAll('.filter-btn').forEach(b => {
    b.classList.toggle('active', b.getAttribute('data-filter') === prio);
  });
  renderTable(cachedRecent);
}

function renderTable(list) {
  if (!list) return;
  const tb = document.getElementById('frame-tbody');
  const filtered = (filterPrio === 'ALL') ? list : list.filter(r => r.prio === filterPrio);
  if (filtered.length === 0) {
    tb.innerHTML = '<tr><td colspan="6" style="text-align:center;color:var(--text-muted);padding:24px 0;">Không có khung tin phù hợp bộ lọc</td></tr>';
    return;
  }
  tb.innerHTML = filtered.slice(0, 35).map(r => `
    <tr class="${r.prio === 'HIGH' ? 'row-high' : ''}" title="Khung #${r.seq} · Thời gian: ${r.time} · CAN ID: ${r.can_id} · Trễ E2E: ${r.delay_ms.toFixed(2)} ms">
      <td>${r.time}</td>
      <td><strong>${r.can_id}</strong> <span style="color:var(--text-muted)">·</span> ${r.node}</td>
      <td>
        <span class="prio-item prio-${r.prio}">
          <span class="prio-dot"></span>
          <span>${r.prio}</span>
        </span>
      </td>
      <td class="mono">${r.hex}</td>
      <td>${r.decoded}</td>
      <td class="delay-cell">${r.delay_ms.toFixed(2)} ms</td>
    </tr>
  `).join('');
}

function drawChart(hist) {
  lastHist = hist || [];
  const cv = document.getElementById('chart');
  if (!cv) return;
  const rect = cv.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const W = Math.round(rect.width);
  const H = Math.round(rect.height);
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) {
    cv.width = Math.round(W * dpr);
    cv.height = Math.round(H * dpr);
  }
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);

  const padL = 36, padR = 48, padT = 12, padB = 22;
  const pw = W - padL - padR, ph = H - padT - padB;
  const maxY = Math.max(30, ...lastHist.map(d => Math.max(d.high || 0, d.med || 0, d.low || 0, 28)));

  // Lưới ngang mờ
  ctx.strokeStyle = '#F3F4F6';
  ctx.lineWidth = 1;
  ctx.font = '11px ' + getComputedStyle(document.body).fontFamily;
  for (let i = 0; i <= 4; i++) {
    const y = Math.round(padT + (ph * i) / 4) + 0.5;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(W - padR, y);
    ctx.stroke();
    ctx.fillStyle = '#9CA3AF';
    ctx.textAlign = 'right';
    ctx.fillText(((maxY * (4 - i)) / 4).toFixed(0), padL - 8, y + 4);
  }

  // Đường ngưỡng 25 ms (xám đứt)
  const y25 = Math.round(padT + ph * (1 - 25 / maxY)) + 0.5;
  ctx.save();
  ctx.strokeStyle = '#9CA3AF';
  ctx.lineWidth = 1.2;
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.moveTo(padL, y25);
  ctx.lineTo(W - padR, y25);
  ctx.stroke();
  ctx.restore();

  ctx.fillStyle = '#6B7280';
  ctx.textAlign = 'left';
  ctx.fillText('25 ms', W - padR + 6, y25 + 3.5);

  // Trục X (mốc thời gian đầu - cuối)
  ctx.fillStyle = '#9CA3AF';
  ctx.textAlign = 'left';
  if (lastHist.length > 0) ctx.fillText(lastHist[0].t, padL, H - 4);
  ctx.textAlign = 'right';
  if (lastHist.length > 1) ctx.fillText(lastHist[lastHist.length - 1].t, W - padR, H - 4);

  if (lastHist.length < 2) return;

  // 3 đường: High = Đỏ (#DC2626), Med = Vàng (#F59E0B), Low = Giữ nguyên (#0F766E)
  const series = [
    { key: 'low',  dash: [2, 3], lw: 1.6, color: '#0F766E' },
    { key: 'med',  dash: [5, 4], lw: 1.8, color: '#F59E0B' },
    { key: 'high', dash: [],     lw: 2.4, color: '#DC2626' }
  ];

  series.forEach(s => {
    ctx.save();
    ctx.strokeStyle = s.color;
    ctx.lineWidth = s.lw;
    ctx.setLineDash(s.dash);
    ctx.lineJoin = 'round';
    ctx.beginPath();
    lastHist.forEach((pt, i) => {
      const x = padL + (pw * i) / (lastHist.length - 1);
      const val = (pt[s.key] != null) ? pt[s.key] : 0;
      const y = padT + ph * (1 - Math.min(maxY, val) / maxY);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.restore();
  });
}

window.addEventListener('resize', () => drawChart(lastHist));

function refresh() {
  fetch('/api/state').then(r => r.json()).then(d => {
    // 1. Controls
    ['FIFO', 'SPQ', 'AAPQ', 'RL_AAPQ'].forEach(p => {
      const el = document.getElementById('pol-' + p);
      if (el) el.classList.toggle('active', (p === 'AAPQ') ? (d.policy === 'AAPQ_BATCH' || d.policy === 'AAPQ') : (d.policy === p));
    });
    const burstBtn = document.getElementById('btn-burst');
    burstBtn.classList.toggle('firing', !!d.in_burst);
    document.getElementById('burst-text').textContent = d.in_burst ? 'Đang bão cảnh báo' : 'Bão cảnh báo';

    const modeTag = document.getElementById('mode-tag');
    modeTag.textContent = d.hw_mode ? (d.esp_connected ? 'Phần cứng ESP32 · Online' : 'Phần cứng ESP32 · Offline') : 'Mô phỏng';
    modeTag.classList.toggle('hw', !!d.hw_mode);

    // 2. Chỉ số KPI (10s P95/P99 & UDP vs CAN integrity)
    const delayCell = document.getElementById('kpi-cell-delay');
    const p95 = (d.high_p95 != null) ? d.high_p95 : d.high_delay;
    const p99 = (d.high_p99 != null) ? d.high_p99 : d.high_delay;
    const exc25 = d.exceed_25ms || 0;
    const isDelayAlert = p95 > 25.0;
    delayCell.classList.toggle('alert', isDelayAlert);
    document.getElementById('kpi-delay').textContent = p95.toFixed(2) + ' ms';
    document.getElementById('kpi-sla').textContent = 'TB: ' + d.high_delay.toFixed(1) + ' ms · P99: ' + p99.toFixed(1) + ' ms · >25ms: ' + exc25;

    const crcCell = document.getElementById('kpi-cell-crc');
    const isCrcAlert = (d.crc_bad || 0) > 0;
    crcCell.classList.toggle('alert', isCrcAlert);
    document.getElementById('kpi-crc').textContent = (d.crc_bad || 0) + ' lỗi';
    const udpTotal = (d.crc_ok || 0) + (d.crc_bad || 0);
    document.getElementById('kpi-crc-sub').textContent = 'Hợp lệ: ' + (d.crc_ok || 0).toLocaleString() + '/' + udpTotal.toLocaleString() + ' UDP (' + (d.frames_rx || 0).toLocaleString() + ' CAN)';

    document.getElementById('kpi-tput').textContent = d.kbps.toFixed(1) + ' kbps';
    document.getElementById('kpi-pps').textContent = 'Tốc độ: ' + d.pps.toFixed(1) + ' khung CAN/s';

    document.getElementById('kpi-filter').textContent = (d.filtered || 0).toLocaleString() + ' gói';
    document.getElementById('kpi-filter-sub').textContent = d.in_burst ? ('Bão tải (~' + Math.round(d.pps) + ' fps, C=200 pps)') : ('Nền ổn định (~' + Math.round(d.pps) + ' fps)');

    // 3. Legend realtime values
    if (d.history && d.history.length > 0) {
      const last = d.history[d.history.length - 1];
      document.getElementById('leg-h').textContent = last.high.toFixed(1) + ' ms';
      document.getElementById('leg-m').textContent = last.med.toFixed(1) + ' ms';
      document.getElementById('leg-l').textContent = last.low.toFixed(1) + ' ms';
    }

    // 4. Queues
    const isFifo = (d.policy === 'FIFO');
    document.getElementById('qrow-h').style.display = isFifo ? 'none' : 'flex';
    document.getElementById('qrow-m').style.display = isFifo ? 'none' : 'flex';
    document.getElementById('qrow-l').style.display = isFifo ? 'none' : 'flex';
    document.getElementById('qrow-f').style.display = isFifo ? 'flex' : 'none';

    const qH = d.queues.High || 0;
    const qM = d.queues.Med || 0;
    const qL = d.queues.Low || 0;
    const qF = d.queues.FIFO || 0;

    document.getElementById('qt-h').textContent = qH + ' / 256';
    document.getElementById('qt-m').textContent = qM + ' / 256';
    document.getElementById('qt-l').textContent = qL + ' / 256';
    document.getElementById('qt-f').textContent = qF + ' / 768';

    const pctH = Math.min(100, Math.max(1, (qH / 256) * 100));
    const pctM = Math.min(100, Math.max(1, (qM / 256) * 100));
    const pctL = Math.min(100, Math.max(1, (qL / 256) * 100));
    const pctF = Math.min(100, Math.max(1, (qF / 768) * 100));

    const bH = document.getElementById('qb-h');
    const bM = document.getElementById('qb-m');
    const bL = document.getElementById('qb-l');
    const bF = document.getElementById('qb-f');

    bH.style.width = pctH + '%';
    bM.style.width = pctM + '%';
    bL.style.width = pctL + '%';
    bF.style.width = pctF + '%';

    bH.classList.toggle('alert', pctH > 80);
    bM.classList.toggle('alert', pctM > 80);
    bL.classList.toggle('alert', pctL > 80);
    bF.classList.toggle('alert', pctF > 80);

    // 5. Bảng
    cachedRecent = d.recent || [];
    if (!tablePaused) {
      renderTable(cachedRecent);
    }

    // 6. Biểu đồ
    drawChart(d.history);

    // 7. Chân trang
    document.getElementById('ft-pol').textContent = (d.policy === 'AAPQ_BATCH' || d.policy === 'AAPQ') ? 'AAPQ (Đề xuất)' : d.policy;
    const ftPromo = document.getElementById('ft-promo');
    const promoCnt = d.promotions || 0;
    const retxCnt = d.hw_retx || 0;
    if (promoCnt > 0 || retxCnt > 0) {
      ftPromo.style.display = 'inline';
      ftPromo.textContent = ' · Lão hóa: ' + promoCnt + ' lượt' + (retxCnt > 0 ? (' (Retx: ' + retxCnt + ')') : '');
    } else {
      ftPromo.style.display = 'none';
    }

    // Hardware mode footer
    if (d.hw_mode) {
      const ftHw = document.getElementById('ft-hw');
      ftHw.style.display = 'flex';
      document.getElementById('ft-hw-conn').textContent = d.esp_connected ? ('ESP32 (' + d.esp_ip + ')') : 'ESP32 (Chờ kết nối)';
      document.getElementById('ft-hw-temp').textContent = d.hw_temp + ' °C';
      document.getElementById('ft-hw-hum').textContent = d.hw_hum + ' %';
      document.getElementById('ft-hw-light').textContent = d.hw_bright + '%';
      document.getElementById('ft-hw-rtt').textContent = d.hw_oneway_ms.toFixed(1) + ' ms';
    }
  });
}

setInterval(refresh, 350);
refresh();
</script>
</body>
</html>
"""


class DashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return  # Tắt log console để màn hình gọn sạch

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/control":
            qs = parse_qs(parsed.query)
            now_m = time.monotonic()
            with STATE.lock:
                if "policy" in qs and qs["policy"][0] in POLICY_TO_CODE:
                    STATE.policy = qs["policy"][0]
                    STATE.class_waits[0].clear()
                    STATE.class_waits[1].clear()
                    STATE.class_waits[2].clear()
                    STATE.high_samples_10s.clear()
                if "burst" in qs:
                    STATE.burst_until = now_m + 1.5
                    STATE.burst_token = (STATE.burst_token % 120) + 1
                if "auto_bench" in qs:
                    if now_m < STATE.bench_until:
                        STATE.bench_until = 0.0
                        STATE.burst_until = 0.0
                    else:
                        STATE.bench_start = now_m
                        STATE.bench_until = now_m + 36.0
                        STATE.bench_last_cycle = -1
            send_hw_control_now()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
            return

        if parsed.path == "/api/state":
            now_m = time.monotonic()
            with STATE.lock:
                for cls_idx in (0, 1, 2):
                    while STATE.class_waits[cls_idx] and now_m - STATE.class_waits[cls_idx][0][0] > 2.0:
                        STATE.class_waits[cls_idx].popleft()
                while STATE.high_samples_10s and now_m - STATE.high_samples_10s[0][0] > 10.0:
                    STATE.high_samples_10s.popleft()
                h_vals = [v for _, v in STATE.high_samples_10s]
                h_avg = float(np.mean(h_vals)) if h_vals else (STATE.hw_oneway_ms if HARDWARE_MODE else 2.4)
                h_p95 = float(np.percentile(h_vals, 95)) if h_vals else h_avg
                h_p99 = float(np.percentile(h_vals, 99)) if h_vals else h_avg
                exc_25 = int(sum(1 for v in h_vals if v > 25.0))
                pps = float(np.mean(STATE.udp_pkts_window)) if STATE.udp_pkts_window else 0.0
                kbps = float(np.mean(STATE.bytes_window)) if STATE.bytes_window else 0.0
                esp_ok = HARDWARE_MODE and (STATE.esp_addr is not None) and ((now_m - STATE.esp_last_seen) < 4.0)
                in_bench = now_m < STATE.bench_until
                payload = {
                    "hw_mode": HARDWARE_MODE,
                    "policy": STATE.policy,
                    "frames_rx": STATE.frames_rx,
                    "crc_ok": STATE.crc_ok,
                    "crc_bad": STATE.crc_bad,
                    "filtered": STATE.filtered_dropped,
                    "promotions": STATE.aging_promotions,
                    "hw_dropped": STATE.hw_dropped,
                    "hw_retx": STATE.hw_retx,
                    "high_delay": round(h_avg, 2),
                    "high_p95": round(h_p95, 2),
                    "high_p99": round(h_p99, 2),
                    "exceed_25ms": exc_25,
                    "pps": round(pps, 1),
                    "kbps": round(kbps, 1),
                    "in_burst": now_m < STATE.burst_until,
                    "in_bench": in_bench,
                    "bench_rem_s": round(max(0.0, STATE.bench_until - now_m), 1) if in_bench else 0.0,
                    "queues": dict(STATE.queue_depths),
                    "recent": list(STATE.recent_frames),
                    "history": list(STATE.history),
                    "esp_connected": esp_ok,
                    "esp_ip": STATE.esp_addr[0] if STATE.esp_addr else "",
                    "hw_temp": STATE.hw_temp,
                    "hw_hum": STATE.hw_hum,
                    "hw_bright": STATE.hw_bright,
                    "hw_raw": STATE.hw_raw,
                    "hw_led": STATE.hw_led,
                    "hw_alarm": now_m < STATE.hw_alarm_until,
                    "hw_oneway_ms": round(STATE.hw_oneway_ms, 2),
                }
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
            return

        body = DASHBOARD_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)


def kill_stale_dashboard_instances() -> None:
    """Đóng các tiến trình live_dashboard.py cũ đang chạy ngầm để không bị xung đột cổng."""
    import os
    my_pid = os.getpid()
    try:
        cmd = f"Get-CimInstance Win32_Process | Where-Object {{ $_.CommandLine -like '*live_dashboard.py*' -and $_.ProcessId -ne {my_pid} }} | Stop-Process -Force -ErrorAction SilentlyContinue"
        subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, timeout=2)
    except Exception:
        pass


def main() -> None:
    kill_stale_dashboard_instances()
    global LOCAL_WIFI_IPS
    if HARDWARE_MODE:
        LOCAL_WIFI_IPS = discover_local_wifi_ips()
    t1 = threading.Thread(target=udp_server_receiver_loop, daemon=True)
    t1.start()
    if not HARDWARE_MODE:
        t2 = threading.Thread(target=gateway_emulator_loop, daemon=True)
        t2.start()

    HTTPServer.allow_reuse_address = True
    httpd = HTTPServer((UDP_HOST, HTTP_PORT), DashboardHandler)
    if "--capture-seconds" in sys.argv:
        idx = sys.argv.index("--capture-seconds")
        sec = float(sys.argv[idx + 1])
        srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        srv_thread.start()
        time.sleep(sec)
        STOP_EVENT.set()
        httpd.shutdown()
        return

    print(f"============================================================")
    if HARDWARE_MODE:
        print(f" CAN-IoT Live Dashboard [CHE DO PHAN CUNG THAT ESP32-C3]")
        print(f" Web UI  : http://{UDP_HOST}:{HTTP_PORT}")
        print(f" UDP Bind: {UDP_BIND_HOST}:{UDP_PORT} | Wi-Fi IP: {', '.join(LOCAL_WIFI_IPS) or 'Auto'}")
    else:
        print(f" CAN-IoT Live Dashboard đang chạy tại: http://{UDP_HOST}:{HTTP_PORT}")
    print(f" Trình duyệt web sẽ tự động mở trong giây lát...")
    print(f" Nhấn Ctrl + C để dừng server.")
    print(f"============================================================")

    # Tự động mở trình duyệt nếu không truyền cờ --no-browser
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(f"http://{UDP_HOST}:{HTTP_PORT}")).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        STOP_EVENT.set()
        httpd.shutdown()


if __name__ == "__main__":
    main()
