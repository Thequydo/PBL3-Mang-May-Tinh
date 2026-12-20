# CHECKLIST 7 KỊCH BẢN DEMO BẢO VỆ PBL3 (NHÓM 3 - 23KTMT1)

> **Ưu tiên hàng đầu khi đứng trước hội đồng:** Demo rõ **so sánh 3 thuật toán (`FIFO → SPQ → AAPQ`) và xử lý tải Burst** vì đây là đóng góp chính của đề tài.

| STT | Kịch bản Demo | Thao tác thực hiện trên mạch / Dashboard | Kết quả cần chỉ cho thầy thấy |
| :-: | :--- | :--- | :--- |
| 1 | **Tải CAN bình thường** | Cấp nguồn 2 node ESP32-C3, mở `2_CHAY_DEMO_PHAN_CUNG_THAT.bat` (`http://127.0.0.1:8050`). | Tag `Phần cứng ESP32 · Online`, tốc độ nền ~81 khung CAN/s, `0 lỗi CRC`, `10s P95 High < 10 ms`. |
| 2 | **Tải CAN dạng Burst** | Chọn chế độ **AAPQ**, bấm nút **Bão cảnh báo** trên Dashboard. | Tốc độ tăng lên ~350 khung CAN/s (gom `K ≤ 3` trong giới hạn `200 datagram/s`), hàng đợi `0–1/256`, `10s P95 High ~ 10 ms` (`0 > 25 ms`). |
| 3 | **Chuyển `FIFO → SPQ → AAPQ`** *(Trọng tâm)* | Trong lúc đang **Bão cảnh báo**, lần lượt bấm `FIFO` → chờ 5–10s → bấm `SPQ` → chờ 5–10s → bấm `AAPQ`. | **FIFO:** High vọt > 100 ms; **SPQ:** High thấp nhưng Low tăng vọt hàng trăm ms; **AAPQ:** cả 3 lớp ổn định < 15 ms. |
| 4 | **Nhấn nút khẩn cấp vật lý** | Nhấn giữ nút **BOOT (`GPIO9`)** trên Node 1 (phát ID `0x020`). | LED đỏ & còi Buzzer trên Gateway kêu tức thì, OLED hiện `KHAN CAP`, Dashboard hiện dòng `0x020 HIGH`. |
| 5 | **Ngắt & kết nối lại CAN** | Rút tạm 1 dây `CANH`/`CANL` 2–3 giây rồi cắm lại (hoặc chạy `python sim/hw_benchmark.py --test-recovery`). | Serial log in `[CAN] Phat hien Bus-Off -> Tu dong khoi phuc TWAI...`, luồng khung tự hồi phục không cần nhấn Reset. |
| 6 | **Ngắt & kết nối lại Wi-Fi** | Tắt/bật điểm phát Wi-Fi 5–10 giây trong khi Node 1 vẫn phát CAN. | OLED/còi/LED vẫn phản hồi cục bộ không bị treo, sau khi bật lại Wi-Fi Dashboard tự chuyển lại `Online`. |
| 7 | **Điều khiển 2 chiều từ Dashboard** | Bấm đổi thuật toán / kích hoạt Burst trên web và chỉ xuống thanh trạng thái dưới cùng. | Thanh trạng thái hiện `Đã chuyển ... (X ms)` kèm `RTT/2`, xác nhận gói lệnh ACK hai chiều thành công. |

## Lệnh đo tự động 3 chế độ (cùng tải & thời lượng) lấy bảng CSV trước ngày bảo vệ
```powershell
cd C:\DAIHOC\PBL3
python sim/hw_benchmark.py --duration 20 --burst
```
- Kết quả tự lưu tại `sim/results_csv/hw_benchmark_3modes.csv` gồm đủ: `udp_expected`, `udp_rx_ok`, `udp_lost`, `udp_crc_bad`, `udp_pdr_pct`, `can_frames_rx`, `can_dropped_gw`, `can_pdr_pct`, `k1/k2/k3_pkts`, `high/med/low_p95_ms`.

## Lệnh đo thời gian phục hồi Bus-Off / Wi-Fi (ms)
```powershell
python sim/hw_benchmark.py --test-recovery --duration 60
```
