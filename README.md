# Đồ án PBL3: Thiết kế Mạng CAN cho Thiết bị IoT (Nhóm 3)

- **Trường / Khoa:** Trường Đại học Bách Khoa – ĐHĐN | Khoa Điện tử và Trí tuệ Nhân tạo
- **Học phần:** PBL3: Mạng máy tính
- **Giảng viên hướng dẫn:** TS. Đào Duy Tuấn
- **Thành viên Nhóm 3:**
  1. Ngô Quang Thế (106230028)
  2. Lê Anh Khoa (106230016)
  3. Huỳnh Ngọc Tịnh Phong (106230022)

---

## 1. Cấu trúc Thư mục Dự án

```text
PBL3/
├── README.md                              # Hướng dẫn chạy Demo & Gợi ý trả lời phản biện
├── sim/
│   ├── can_gateway_engine.py              # Lõi mô phỏng CAN 2.0A (500 kbps) + Gateway (FIFO / SPQ / AAPQ / AAPQ_BATCH) + CRC-16
│   ├── run_experiments.py                 # Chạy thực nghiệm tự động (10 lần x 30s) & xuất biểu đồ khoa học
│   ├── live_dashboard.py                  # Server UDP (127.0.0.1:19555) & Web Dashboard trực tuyến (http://127.0.0.1:8050)
│   └── experiment_results.json            # Số liệu thực nghiệm định lượng lưu vết minh bạch
└── slides/
    ├── BaoCao_TienDo_PBL3_Nhom3.tex       # Mã nguồn LaTeX Beamer 18 Slide chuẩn 7 mục của GVHD
    ├── BaoCao_TienDo_PBL3_Nhom3.pdf       # File Slide PDF hoàn chỉnh để trình chiếu
    └── figures/                           # Biểu đồ vector PDF/PNG, ảnh chụp Dashboard & Logo trường/khoa
```

---

## 2. Cách chạy Demo Trực tiếp khi Báo cáo Tiến độ với Thầy

Khi thuyết trình tới **Slide 13 (Mô hình mô phỏng)**, mở Terminal chạy 1 lệnh duy nhất:

```powershell
python "C:\Users\Lenovo\Desktop\PBL3\sim\live_dashboard.py"
```

Sau đó mở trình duyệt tại địa chỉ: **`http://127.0.0.1:8050`**
- Bấm chuyển đổi trực tiếp giữa **`FIFO`**, **`SPQ (Chung 2026)`**, **`AAPQ`** và **`AAPQ + Batch (Đề xuất)`**.
- Bấm nút đỏ **`⚡ Bão Cảnh Báo (Burst)`** để thầy thấy trực quan:
  - Ở `FIFO`: Độ trễ gói khẩn cấp vọt vượt vạch đỏ `25 ms`.
  - Ở `AAPQ + Batch`: Độ trễ cả 3 lớp đều giữ mượt dưới `5 ms`, `CRC-16` hợp lệ `100%`, khung nhiễu `0x6A0` tự động bị chặn.

---

## 3. Tái tạo Thực nghiệm hoặc Biên dịch lại Slide (Nếu muốn chỉnh sửa)

- **Chạy lại bộ thí nghiệm 10 runs x 30s & xuất lại biểu đồ:**
  ```powershell
  python "C:\Users\Lenovo\Desktop\PBL3\sim\run_experiments.py"
  ```
- **Biên dịch lại file LaTeX sang PDF:**
  ```powershell
  cd "C:\Users\Lenovo\Desktop\PBL3\slides"
  pdflatex BaoCao_TienDo_PBL3_Nhom3.tex
  pdflatex BaoCao_TienDo_PBL3_Nhom3.tex
  ```

---

## 4. Gợi ý Trả lời Nhanh các Câu hỏi Phản biện của TS. Đào Duy Tuấn

1. **“Điểm mới của nhóm so với bài báo Chung & Lee (2026) là gì?”**
   - Bài báo gốc dùng *Strict Priority (SPQ)* nên khi xảy ra bão cảnh báo (`Burst`), hàng đợi `Low` bị khóa cứng suốt đợt nghẽn (trễ P95 vọt lên `896.8 ms` — đói tài nguyên) và gửi rời rạc từng khung 8-byte gây tốn `91.5%` header overhead trên Wi-Fi.
   - Nhóm đề xuất kết hợp **Lập lịch Lão hóa Động có Chốt chặn Deadline (`AAPQ`)** và **Gom khung Cơ hội (`Opportunistic Micro-Batching`)**: vừa giữ `0%` gói khẩn cấp vượt ngưỡng `25 ms` (trễ trung bình `2.43 ms`), vừa xóa bỏ hoàn toàn hiện tượng đói tài nguyên ở lớp `Low` (`4.67 ms`) và giảm `43.2%` tần suất gói UDP tranh chấp CSMA/CA ở tải cao.

2. **“Nếu cho phép gói `Low` tăng điểm Aging vượt lên, liệu gói khẩn cấp `High` có bị trễ quá ngưỡng an toàn 25 ms không?”**
   - Không bao giờ vượt ngưỡng, nhờ chốt chặn **`Deadline Guard` ($\tau_{\text{guard}} = 7.5\text{ ms}$)**: Trước khi xét điểm $S_k(t)$, nếu gói đầu hàng đợi $Q_H$ đã chờ chạm `7.5 ms`, bộ điều phối cưỡng bức phát gói $Q_H$ ngay ở khe truyền kế tiếp (`5 ms`), đảm bảo cận trên độ trễ chờ luôn thấp hơn xa mốc `25 ms` ($R_{25} = 0.0\%$ qua cả 10 lần chạy).

3. **“Gom khung (Batching) có làm tăng độ trễ khi mạng vắng gói tin không?”**
   - Không, vì nhóm dùng **Opportunistic Batching (Gom cơ hội)** chứ không giữ gói đợi hết timer: khi hàng đợi chỉ có 1 khung CAN (tải nhẹ `20 fps`), Gateway đóng gói gửi đi ngay lập tức ($K=1$, độ trễ cộng thêm $= 0\text{ ms}$); chỉ khi hàng đợi đang tồn đọng nhiều khung lúc tải cao/Burst thì mới gom tối đa $K_{\max}=3$ khung vào chung 1 UDP Datagram.
