"""
Mô hình Mô phỏng Mạng CAN Đa nút cho Thiết bị IoT & Gateway CAN-Wi-Fi Thông minh
Đề tài PBL3: Thiết kế mạng CAN cho thiết bị IoT - Nhóm 3 (ĐHBK Đà Nẵng)
GVHD: TS. Đào Duy Tuấn

Bao gồm:
1. Tầng Vật lý & Liên kết CAN 2.0A (500 kbps, Phân xử bit không phá hủy theo ID 11-bit).
2. Tầng Biên Gateway CAN-Wi-Fi:
   - Bộ lọc ID (ID Whitelist Filtering)
   - Ba cơ chế lập lịch hàng đợi đối chứng:
     + FIFO: Hàng đợi đơn vào trước ra trước (dung lượng 768 gói)
     + SPQ (Chung & Lee, 2026): Ưu tiên nghiêm ngặt 3 mức (3 x 256 gói)
     + AAPQ (Đề xuất): Lập lịch Ưu tiên Lão hóa Động + Chốt chặn Deadline (Deadline Guard)
     + AAPQ_BATCH (Đề xuất mở rộng): AAPQ kết hợp Gom khung cơ hội (Micro-Batching qua UDP)
3. Đóng gói nhị phân kèm CRC-16-CCITT và truyền thực tế qua UDP Socket.
"""

from __future__ import annotations

import collections
import dataclasses
import struct
import zlib
from typing import Deque, Dict, List, Optional, Tuple
import numpy as np


# Hằng số mạng vật lý & liên mạng
CAN_BITRATE_BPS = 500_000          # 500 kbps (Chuẩn CAN công nghiệp / P-bus)
CAN_FRAME_BITS = 120               # Khung chuẩn CAN 2.0A (8B data + 47 bit ctrl/CRC + bit-stuffing)
CAN_TX_TIME_MS = (CAN_FRAME_BITS / CAN_BITRATE_BPS) * 1000.0  # 0.24 ms / frame

# Kích thước header các tầng khi truyền không dây (bytes)
APP_HEADER_BYTES = 16              # Magic(2) + Ver/Cnt(1) + DevID(1) + Seq(4) + Timestamp(8)
APP_SUBFRAME_BYTES = 14            # CAN_ID(2) + Prio(1) + DLC(1) + Wait(2) + Payload(8)
APP_CRC_BYTES = 2                  # CRC-16-CCITT
NET_OVERHEAD_BYTES = 8 + 20 + 34   # UDP(8B) + IPv4(20B) + IEEE 802.11 MAC/FCS(34B) = 62 bytes


@dataclasses.dataclass
class CANFrame:
    can_id: int               # 11-bit Identifier (0x000 .. 0x7FF)
    node_name: str            # Tên Node IoT phát
    dlc: int                  # Data Length Code (0..8)
    payload: bytes            # Dữ liệu cảm biến (tối đa 8 bytes)
    gen_time_ms: float        # Thời điểm cảm biến kích hoạt bản tin
    bus_done_ms: float = 0.0  # Thời điểm truyền xong trên bus CAN (tới Gateway)
    priority: int = 2         # 0 = High, 1 = Medium, 2 = Low
    dispatch_ms: float = 0.0  # Thời điểm rời hàng đợi Gateway lên Wi-Fi UDP
    e2e_done_ms: float = 0.0  # Thời điểm tới IoT Server


# Quy hoạch các Node IoT trên Bus CAN của hệ thống
IOT_NODES_SPEC = [
    {
        "node_id": 1,
        "name": "Node 1: Báo cháy & Gas (MQ-2)",
        "can_id": 0x020,
        "priority": 0,  # High
        "period_ms": 50.0,
        "dlc": 8,
        "whitelisted": True,
    },
    {
        "node_id": 2,
        "name": "Node 2: Bảo vệ Quá dòng / Rơ-le",
        "can_id": 0x050,
        "priority": 0,  # High
        "period_ms": 50.0,
        "dlc": 8,
        "whitelisted": True,
    },
    {
        "node_id": 3,
        "name": "Node 3: Rung động & RPM Động cơ",
        "can_id": 0x180,
        "priority": 1,  # Medium
        "period_ms": 50.0,
        "dlc": 8,
        "whitelisted": True,
    },
    {
        "node_id": 4,
        "name": "Node 4: Nhiệt độ & Độ ẩm Xưởng",
        "can_id": 0x240,
        "priority": 1,  # Medium
        "period_ms": 100.0,
        "dlc": 8,
        "whitelisted": True,
    },
    {
        "node_id": 5,
        "name": "Node 5: Điện năng & Log Môi trường",
        "can_id": 0x510,
        "priority": 2,  # Low
        "period_ms": 500.0,
        "dlc": 8,
        "whitelisted": True,
    },
    {
        "node_id": 6,
        "name": "Node 6: Chẩn đoán nội bộ Bus (Nhiễu nền)",
        "can_id": 0x6A0,
        "priority": 2,
        "period_ms": 80.0,
        "dlc": 8,
        "whitelisted": False,  # Sẽ bị lọc bỏ tại Gateway
    },
]

WHITELIST_MAP: Dict[int, int] = {
    spec["can_id"]: spec["priority"]
    for spec in IOT_NODES_SPEC
    if spec["whitelisted"]
}


def crc16_ccitt(data: bytes) -> int:
    """Tính mã kiểm tra lỗi CRC-16-CCITT (0x1021) cho gói tin ứng dụng."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def pack_udp_datagram(seq_num: int, timestamp_ms: float, frames: List[CANFrame], dev_id: int = 3) -> bytes:
    """Đóng gói 1 hoặc K khung CAN thành UDP Datagram nhị phân chuẩn kèm CRC-16."""
    ver_cnt = ((1 & 0x0F) << 4) | (len(frames) & 0x0F)
    ts_us = int(timestamp_ms * 1000.0)
    header = struct.pack("!2sBBIQ", b"CN", ver_cnt, dev_id, seq_num, ts_us)
    body_parts = [header]
    for f in frames:
        wait_tenths_ms = min(65535, max(0, int(round((f.dispatch_ms - f.bus_done_ms) * 10.0))))
        payload_padded = (f.payload + b"\x00" * 8)[:8]
        sub = struct.pack("!HBBH8s", f.can_id & 0x7FF, f.priority, f.dlc, wait_tenths_ms, payload_padded)
        body_parts.append(sub)
    raw = b"".join(body_parts)
    crc = crc16_ccitt(raw)
    return raw + struct.pack("!H", crc)


def unpack_udp_datagram(packet: bytes) -> Optional[Dict]:
    """Giải mã và kiểm tra toàn vẹn CRC-16 phía IoT Server."""
    if len(packet) < APP_HEADER_BYTES + APP_CRC_BYTES:
        return None
    raw, recv_crc = packet[:-2], struct.unpack("!H", packet[-2:])[0]
    if crc16_ccitt(raw) != recv_crc:
        return None
    magic, ver_cnt, dev_id, seq_num, ts_us = struct.unpack("!2sBBIQ", raw[:APP_HEADER_BYTES])
    if magic != b"CN":
        return None
    count = ver_cnt & 0x0F
    expected_len = APP_HEADER_BYTES + count * APP_SUBFRAME_BYTES
    if len(raw) != expected_len:
        return None
    records = []
    offset = APP_HEADER_BYTES
    for _ in range(count):
        can_id, prio, dlc, wait_10, payload = struct.unpack(
            "!HBBH8s", raw[offset : offset + APP_SUBFRAME_BYTES]
        )
        records.append({
            "can_id": can_id,
            "priority": prio,
            "dlc": dlc,
            "queue_wait_ms": wait_10 / 10.0,
            "payload": payload[:dlc],
        })
        offset += APP_SUBFRAME_BYTES
    return {
        "dev_id": dev_id,
        "seq_num": seq_num,
        "timestamp_ms": ts_us / 1000.0,
        "records": records,
    }


def simulate_can_bus_arbitration(raw_frames: List[CANFrame]) -> Tuple[List[CANFrame], int]:
    """
    Mô phỏng phân xử bit không phá hủy (Non-destructive Bitwise Arbitration) trên CAN 2.0A.
    Khi nhiều node cùng chờ bus rỗi, khung có CAN_ID nhỏ nhất thắng cuộc mà không bị hỏng bit.
    Trả về danh sách khung theo đúng thứ tự hoàn tất trên bus và tổng số lần phân xử cạnh tranh.
    """
    frames_sorted = sorted(raw_frames, key=lambda f: (f.gen_time_ms, f.can_id))
    n = len(frames_sorted)
    idx = 0
    bus_time_ms = 0.0
    waiting: List[CANFrame] = []
    completed: List[CANFrame] = []
    arbitration_events = 0

    while idx < n or waiting:
        if not waiting and idx < n and frames_sorted[idx].gen_time_ms > bus_time_ms:
            bus_time_ms = frames_sorted[idx].gen_time_ms

        while idx < n and frames_sorted[idx].gen_time_ms <= bus_time_ms + 1e-9:
            waiting.append(frames_sorted[idx])
            idx += 1

        if len(waiting) > 1:
            arbitration_events += 1
            # Phân xử theo CAN ID 11-bit: giá trị nhỏ nhất (nhiều bit trội 0 hơn) thắng cuộc
            waiting.sort(key=lambda f: (f.can_id, f.gen_time_ms))

        winner = waiting.pop(0)
        start_tx = max(bus_time_ms, winner.gen_time_ms)
        winner.bus_done_ms = start_tx + CAN_TX_TIME_MS
        bus_time_ms = winner.bus_done_ms
        completed.append(winner)

    return completed, arbitration_events


class GatewayScheduler:
    """
    Bộ điều phối hàng đợi tại Edge Gateway CAN-Wi-Fi hỗ trợ 4 chính sách:
    - FIFO: Hàng đợi đơn dung lượng 768
    - SPQ: Strict Priority Queuing (3 hàng x 256) - Chung & Lee (2026)
    - AAPQ: Aging-Aware Priority Queuing (3 hàng x 256 + Lão hóa động + Deadline Guard)
    - AAPQ_BATCH: AAPQ + Gom khung cơ hội (tối đa K_max = 3 khung / UDP datagram)
    """

    def __init__(
        self,
        policy: str = "AAPQ",
        per_class_cap: int = 256,
        guard_deadline_ms: float = 7.5,
        max_batch_size: int = 3,
    ) -> None:
        self.policy = policy.upper()
        self.per_class_cap = per_class_cap
        self.guard_deadline_ms = guard_deadline_ms
        self.max_batch_size = max_batch_size if self.policy.endswith("_BATCH") else 1

        # Trọng số nền và hệ số lão hóa alpha (điểm / ms) của thuật toán AAPQ
        self.base_scores = {0: 120.0, 1: 55.0, 2: 15.0}
        self.aging_alphas = {0: 5.0, 1: 1.50, 2: 2.00}

        self.fifo_queue: Deque[CANFrame] = collections.deque()
        self.prio_queues: Dict[int, Deque[CANFrame]] = {
            0: collections.deque(),
            1: collections.deque(),
            2: collections.deque(),
        }

        self.filtered_out_count = 0
        self.dropped_count = {0: 0, 1: 0, 2: 0}
        self.aging_promotions = 0

    def has_packets(self) -> bool:
        if self.policy in ("FIFO", "FIFO_BATCH"):
            return len(self.fifo_queue) > 0
        return any(len(q) > 0 for q in self.prio_queues.values())

    def queue_lengths(self) -> Dict[str, int]:
        if self.policy in ("FIFO", "FIFO_BATCH"):
            return {"FIFO": len(self.fifo_queue), "High": 0, "Med": 0, "Low": 0}
        return {
            "FIFO": 0,
            "High": len(self.prio_queues[0]),
            "Med": len(self.prio_queues[1]),
            "Low": len(self.prio_queues[2]),
        }

    def enqueue(self, frame: CANFrame) -> bool:
        """Bước 1: Lọc ID theo Whitelist -> Bước 2: Đưa vào hàng đợi tương ứng."""
        if frame.can_id not in WHITELIST_MAP:
            self.filtered_out_count += 1
            return False

        frame.priority = WHITELIST_MAP[frame.can_id]

        if self.policy in ("FIFO", "FIFO_BATCH"):
            total_cap = self.per_class_cap * 3
            if len(self.fifo_queue) >= total_cap:
                old = self.fifo_queue.popleft()
                self.dropped_count[old.priority] += 1
            self.fifo_queue.append(frame)
            return True

        q = self.prio_queues[frame.priority]
        if len(q) >= self.per_class_cap:
            # Drop-oldest để ưu tiên dữ liệu cảm biến mới nhất
            q.popleft()
            self.dropped_count[frame.priority] += 1
        q.append(frame)
        return True

    def _pop_one_aapq(self, now_ms: float) -> Optional[CANFrame]:
        q_h, q_m, q_l = self.prio_queues[0], self.prio_queues[1], self.prio_queues[2]
        if not (q_h or q_m or q_l):
            return None

        # Chốt chặn an toàn thời gian thực (Deadline Guard) bảo vệ lớp High < 25 ms
        if q_h:
            wait_h = max(0.0, now_ms - q_h[0].bus_done_ms)
            if wait_h >= self.guard_deadline_ms:
                return q_h.popleft()

        # Tính điểm ưu tiên động S_k(t) = P_base + alpha_k * w_k(t)
        best_cls = None
        best_score = -1.0
        for cls in (0, 1, 2):
            q = self.prio_queues[cls]
            if q:
                wait_ms = max(0.0, now_ms - q[0].bus_done_ms)
                alpha = self.aging_alphas[cls]
                qlen = len(q)
                if qlen > 32:
                    alpha *= (1.0 + (qlen - 32) / 32.0)
                score = self.base_scores[cls] + alpha * wait_ms
                if score > best_score:
                    best_score = score
                    best_cls = cls

        assert best_cls is not None
        if best_cls in (1, 2) and len(q_h) > 0:
            self.aging_promotions += 1
        return self.prio_queues[best_cls].popleft()

    def dequeue_batch(self, now_ms: float) -> List[CANFrame]:
        """Lấy ra 1 khung (hoặc tối đa K_max khung nếu bật chế độ *_BATCH) tại khe truyền."""
        if not self.has_packets():
            return []

        selected: List[CANFrame] = []
        if self.policy in ("FIFO", "FIFO_BATCH"):
            for _ in range(self.max_batch_size):
                if not self.fifo_queue:
                    break
                f = self.fifo_queue.popleft()
                f.dispatch_ms = now_ms
                selected.append(f)
            return selected

        if self.policy in ("SPQ", "SPQ_BATCH"):
            for _ in range(self.max_batch_size):
                pkt = None
                for cls in (0, 1, 2):
                    if self.prio_queues[cls]:
                        pkt = self.prio_queues[cls].popleft()
                        break
                if pkt is None:
                    break
                pkt.dispatch_ms = now_ms
                selected.append(pkt)
            return selected

        # AAPQ hoặc AAPQ_BATCH
        for _ in range(self.max_batch_size):
            pkt = self._pop_one_aapq(now_ms)
            if pkt is None:
                break
            pkt.dispatch_ms = now_ms
            selected.append(pkt)
        return selected


def generate_burst_workload(duration_s: float, rng: np.random.Generator) -> List[CANFrame]:
    """
    Sinh tải Kịch bản 2 (Traffic Burst + Nhiễu nền CAN):
    - Lưu lượng nền giám sát (sau lọc Whitelist = 95 khung/giây):
      + High nền: 35 fps (Node 1: 20 fps + Node 2: 15 fps)
      + Medium nền: 45 fps (Node 3: 25 fps + Node 4: 20 fps)
      + Low nền: 15 fps (Node 5: 15 fps)
      + Nhiễu chẩn đoán nội bộ 0x6A0: 15 fps (để kiểm chứng bộ lọc ID Whitelist)
    - Đợt bùng nổ cảnh báo khẩn cấp (Emergency Burst):
      + Lặp lại mỗi 5.0 s, kéo dài 0.85 s (tại [1.0..1.85], [6.0..6.85], ...)
      + Bơm thêm 130 fps gói khẩn cấp 0x020 -> Riêng High đạt 165 fps (< 200 pkt/s),
        nhưng TỔNG lưu lượng sau lọc vọt lên 225 fps (> 200 pkt/s khả năng phục vụ đơn lẻ),
        tạo nghẽn cổ chai thực tế tại Gateway CAN-Wi-Fi!
    """
    duration_ms = duration_s * 1000.0
    frames: List[CANFrame] = []

    def add_periodic_stream(can_id: int, name: str, prio: int, rate_fps: float) -> None:
        period_ms = 1000.0 / rate_fps
        t = rng.uniform(0.0, period_ms)
        while t < duration_ms:
            jitter = rng.normal(0.0, 0.35)
            gt = max(0.0, min(duration_ms - 0.01, t + jitter))
            payload = struct.pack("!HHHH", int(gt) & 0xFFFF, rng.integers(200, 900), prio, can_id)
            frames.append(CANFrame(can_id=can_id, node_name=name, dlc=8, payload=payload, gen_time_ms=gt, priority=prio))
            t += period_ms

    add_periodic_stream(0x020, "Node 1: Báo cháy & Gas", 0, 20.0)
    add_periodic_stream(0x050, "Node 2: Bảo vệ Quá dòng", 0, 15.0)
    add_periodic_stream(0x180, "Node 3: Rung & RPM", 1, 25.0)
    add_periodic_stream(0x240, "Node 4: Nhiệt ẩm Xưởng", 1, 20.0)
    add_periodic_stream(0x510, "Node 5: Điện năng & Log", 2, 15.0)
    add_periodic_stream(0x6A0, "Node 6: Nội bộ (Unregistered)", 2, 15.0)

    # Bão cảnh báo khẩn cấp (Burst +130 fps trong 0.85 s mỗi chu kỳ 5 s -> Tổng tải = 225 fps)
    burst_start = 1000.0
    burst_period = 1000.0 / 130.0
    while burst_start < duration_ms:
        burst_end = min(duration_ms, burst_start + 850.0)
        t = burst_start
        while t < burst_end:
            gt = max(0.0, t + rng.normal(0.0, 0.2))
            payload = struct.pack("!HHHH", 0xDEAD, int(gt) & 0xFFFF, 999, 0x020)
            frames.append(
                CANFrame(
                    can_id=0x020,
                    node_name="Node 1: BÃO CẢNH BÁO KHẨN",
                    dlc=8,
                    payload=payload,
                    gen_time_ms=gt,
                    priority=0,
                )
            )
            t += burst_period
        burst_start += 5000.0

    return frames


def generate_steady_load_workload(duration_s: float, target_fps: float, rng: np.random.Generator) -> List[CANFrame]:
    """Sinh tải Kịch bản 1 (Tải ổn định ở các mức 20, 50, 100, 150 khung/giây)."""
    duration_ms = duration_s * 1000.0
    frames: List[CANFrame] = []
    # Tỷ lệ phân bố điển hình: 30% High, 50% Medium, 20% Low
    mix = [
        (0x020, "Node 1: Báo cháy & Gas", 0, 0.30),
        (0x180, "Node 3: Rung & RPM", 1, 0.30),
        (0x240, "Node 4: Nhiệt ẩm Xưởng", 1, 0.20),
        (0x510, "Node 5: Điện năng & Log", 2, 0.20),
    ]
    for can_id, name, prio, ratio in mix:
        rate = target_fps * ratio
        if rate <= 0:
            continue
        period_ms = 1000.0 / rate
        t = rng.uniform(0.0, period_ms)
        while t < duration_ms:
            gt = max(0.0, t + rng.normal(0.0, 0.3))
            payload = struct.pack("!HHHH", int(gt) & 0xFFFF, rng.integers(100, 500), prio, can_id)
            frames.append(CANFrame(can_id=can_id, node_name=name, dlc=8, payload=payload, gen_time_ms=gt, priority=prio))
            t += period_ms
    return frames


def generate_overload_660_workload(duration_s: float, rng: np.random.Generator) -> List[CANFrame]:
    """
    Kịch bản tách ảnh hưởng ở vùng quá tải bão hòa 660 fps (> công suất 600 fps của Micro-Batching K=3):
    - Nền sau lọc: 140 fps (High: 40, Med: 60, Low: 40) + 15 fps nhiễu 0x6A0
    - 6 đợt Burst x 0.85 s mỗi 5 s: bơm thêm +520 fps lớp High (0x020) -> Tổng sau lọc = 660 fps.
    """
    duration_ms = duration_s * 1000.0
    frames: List[CANFrame] = []

    def add_exp_stream(can_id: int, name: str, prio: int, rate_fps: float, t_start: float, t_end: float) -> None:
        mean_iat_ms = 1000.0 / rate_fps
        t = t_start + rng.exponential(mean_iat_ms)
        while t < t_end:
            payload = struct.pack("!HHHH", int(t) & 0xFFFF, rng.integers(200, 900), prio, can_id)
            frames.append(CANFrame(can_id=can_id, node_name=name, dlc=8, payload=payload, gen_time_ms=t, priority=prio))
            t += rng.exponential(mean_iat_ms)

    add_exp_stream(0x020, "Node 1: Báo cháy & Gas", 0, 20.0, 0.0, duration_ms)
    add_exp_stream(0x050, "Node 2: Bảo vệ Quá dòng", 0, 20.0, 0.0, duration_ms)
    add_exp_stream(0x180, "Node 3: Rung & RPM", 1, 30.0, 0.0, duration_ms)
    add_exp_stream(0x240, "Node 4: Nhiệt ẩm Xưởng", 1, 30.0, 0.0, duration_ms)
    add_exp_stream(0x510, "Node 5: Điện năng & Log", 2, 40.0, 0.0, duration_ms)
    add_exp_stream(0x6A0, "Node 6: Nội bộ (Unregistered)", 2, 15.0, 0.0, duration_ms)

    burst_start = 1000.0
    while burst_start < duration_ms:
        burst_end = min(duration_ms, burst_start + 850.0)
        add_exp_stream(0x020, "Node 1: Báo cháy & Gas (BURST)", 0, 520.0, burst_start, burst_end)
        burst_start += 5000.0
    return frames


def run_gateway_simulation(
    bus_frames: List[CANFrame],
    policy: str,
    duration_s: float,
    tx_interval_ms: float = 5.0,
    wifi_delay_mean_ms: float = 2.1,
    rng: Optional[np.random.Generator] = None,
) -> Dict:
    """
    Thực thi bộ điều phối Gateway theo thời gian rời rạc (chu kỳ khe truyền tx_interval_ms = 5 ms -> 200 tx/s).
    Ghi nhận đầy đủ thời gian chờ hàng đợi, độ trễ đầu-cuối, thông lượng, số gói UDP và lịch sử theo thời gian.
    """
    if rng is None:
        rng = np.random.default_rng(42)

    cloned = [dataclasses.replace(f) for f in bus_frames]
    scheduler = GatewayScheduler(policy=policy)

    duration_ms = duration_s * 1000.0
    n = len(cloned)
    idx = 0
    seq_num = 0

    dispatched_frames: List[CANFrame] = []
    udp_packets_sent = 0
    total_app_bytes = 0
    total_wire_bytes = 0
    batch_k_counts: Dict[int, int] = {1: 0, 2: 0, 3: 0}
    timeline_trace: List[Tuple[float, float, int, int, int]] = []

    t_ms = tx_interval_ms
    while t_ms <= duration_ms + 250.0:
        while idx < n and cloned[idx].bus_done_ms <= t_ms:
            scheduler.enqueue(cloned[idx])
            idx += 1

        if t_ms > duration_ms and not scheduler.has_packets() and idx >= n:
            break

        batch = scheduler.dequeue_batch(t_ms)
        if batch:
            seq_num += 1
            datagram = pack_udp_datagram(seq_num, t_ms, batch)
            # Kiểm chứng giải mã CRC-16 trực tiếp
            parsed = unpack_udp_datagram(datagram)
            assert parsed is not None, "CRC-16 verification failed!"

            udp_packets_sent += 1
            batch_k_counts[len(batch)] = batch_k_counts.get(len(batch), 0) + 1
            total_app_bytes += len(datagram)
            total_wire_bytes += len(datagram) + NET_OVERHEAD_BYTES

            # Mô hình độ trễ truyền Wi-Fi 802.11 + UDP cục bộ (DIFS + data + SIFS + ACK)
            wifi_hop_ms = max(0.8, rng.normal(wifi_delay_mean_ms, 0.35) + 0.12 * (len(batch) - 1))
            for f in batch:
                f.e2e_done_ms = f.dispatch_ms + wifi_hop_ms
                dispatched_frames.append(f)

        ql = scheduler.queue_lengths()
        if int(round(t_ms)) % 25 == 0 and t_ms <= duration_ms:
            # Lưu vết mỗi 25 ms để vẽ đồ thị biến thiên thời gian thực
            recent_h = [
                f.dispatch_ms - f.bus_done_ms
                for f in dispatched_frames[-15:]
                if f.priority == 0
            ]
            h_wait_now = float(np.mean(recent_h)) if recent_h else 0.0
            timeline_trace.append((t_ms / 1000.0, h_wait_now, ql["High"], ql["Med"], ql["Low"]))

        t_ms += tx_interval_ms

    return {
        "policy": policy,
        "dispatched": dispatched_frames,
        "filtered_out": scheduler.filtered_out_count,
        "dropped": scheduler.dropped_count,
        "aging_promotions": scheduler.aging_promotions,
        "udp_packets": udp_packets_sent,
        "batch_k_counts": batch_k_counts,
        "app_bytes": total_app_bytes,
        "wire_bytes": total_wire_bytes,
        "timeline": timeline_trace,
    }
