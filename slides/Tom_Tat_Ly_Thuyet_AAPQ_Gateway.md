# TÀI LIỆU ÔN TẬP & TÓM TẮT LÝ THUYẾT BẢO VỆ TIẾN ĐỘ PBL3
**Học viên trình bày:** Ngô Quang Thế (MSSV: 106230028 - Nhóm trưởng)  
**Phạm vi phụ trách:** Slide 01 đến Slide 11  
**Chuyên môn kỹ thuật:** Giải thuật lập lịch thích nghi AAPQ, Chốt chặn Deadline Guard, Lập trình firmware Gateway ESP32-C3 (Driver TWAI, Hàng đợi QoS, Đóng gói UDP, Micro-Batching).

---

## MỤC LỤC
1. [Trụ cột 1: Chuẩn Bus CAN 2.0B & Bộ điều khiển TWAI trên ESP32-C3](#trụ-cột-1-chuẩn-bus-can-20b--bộ-điều-khiển-twai-trên-esp32-c3)
2. [Trụ cột 2: Quản lý Bộ nhớ Nhúng SRAM & Hàng đợi QoS 3 Mức](#trụ-cột-2-quản-lý-bộ-nhớ-nhúng-sram--hàng-đợi-qos-3-mức)
3. [Trụ cột 3: Giải thuật Lập lịch Động AAPQ & Deadline Guard](#trụ-cột-3-giải-thuật-lập-lịch-động-aapq--deadline-guard)
4. [Trụ cột 4: Cơ chế Gom khung Cơ hội (Micro-Batching) & Đóng gói CAN-to-UDP](#trụ-cột-4-cơ-chế-gom-khung-cơ-hội-micro-batching--đóng-gói-can-to-udp)
5. [Bộ câu hỏi vấn đáp phản biện nhanh với Giảng viên hướng dẫn](#bộ-câu-hỏi-vấn-đáp-phản-biện-nhanh-với-giảng-viên-hướng-dẫn)

---

## TRỤ CỘT 1: CHUẨN BUS CAN 2.0B & BỘ ĐIỀU KHIỂN TWAI TRÊN ESP32-C3

### 1.1. Nguyên lý lớp vật lý (Physical Layer - ISO 11898-2)
- **Đường truyền vi sai 2 dây:** Tín hiệu được truyền qua hai dây xoắn đôi `CANH` (CAN High) và `CANL` (CAN Low) nhằm triệt tiêu nhiễu đồng pha (Common Mode Noise Rejection).
- **Hai mức logic trên Bus CAN:**
  - **Mức Trội (Dominant - Bit 0):** $V_{\text{CANH}} \approx 3.5\text{ V}$, $V_{\text{CANL}} \approx 1.5\text{ V} \implies V_{\text{diff}} = V_{\text{CANH}} - V_{\text{CANL}} \approx 2.0\text{ V}$.
  - **Mức Lặn (Recessive - Bit 1):** Cả hai dây đều ở mức treo khoảng $2.5\text{ V} \implies V_{\text{diff}} \approx 0\text{ V}$.
- **Điện trở đầu cuối $120\,\Omega$:** Lắp đặt ở hai đầu vật lý xa nhất của đường bus để phối hợp trở kháng đặc tính ($Z_0 \approx 120\,\Omega$), triệt tiêu hiện tượng sóng phản xạ (Signal Reflections) làm biến dạng mép xung tín hiệu ở tốc độ cao ($500\text{ kbps}$).

### 1.2. Phân xử Bit không phá hủy (CSMA/CR)
- Hoạt động theo nguyên lý **"Wired-AND"**: Khi nhiều node cùng truyền đồng thời tại một thời điểm, bit 0 (Dominant) luôn đè bẹp bit 1 (Recessive).
- Nếu một node đang phát bit 1 (Recessive) nhưng bộ thu đọc về thấy bus ở mức 0 (Dominant), node đó hiểu rằng có node khác mang mức ưu tiên cao hơn đang truyền $\to$ nó tự động rút lui chuyển sang chế độ nhận mà không làm hỏng khung tin đang truyền.
- **Quy tắc:** CAN ID có giá trị số học càng nhỏ thì độ ưu tiên trên đường truyền vật lý càng cao.

### 1.3. TWAI Driver trên ESP32-C3
- **TWAI (Two-Wire Automotive Interface):** Là khối ngoại vi phần cứng CAN Controller tích hợp trực tiếp bên trong chip ESP32-C3 (tương thích hoàn toàn chuẩn ISO 11898-1 / CAN 2.0B).
- **Giao tiếp phần cứng:** Sử dụng chân `GPIO_NUM_3` (TX) và `GPIO_NUM_1` (RX) nối với IC thu phát vi sai **SN65HVD230** (nguồn cấp $3.3\text{ V}$, tương thích logic trực tiếp với ESP32 mà không cần mạch đệm/chuyển mức).
- **Bộ lọc chấp nhận Whitelist ID (Hardware/Driver Filter):** Lọc bỏ ngay các ID không hợp lệ hoặc ID rác từ mức ngắt ngoại vi, giải phóng thời gian xử lý cho CPU.

---

## TRỤ CỘT 2: QUẢN LÝ BỘ NHỚ NHÚNG SRAM & HÀNG ĐỢI QoS 3 MỨC

### 2.1. Thách thức tài nguyên trên ESP32-C3
- Dung lượng SRAM khả dụng trên ESP32-C3 khoảng $\sim 400\text{ KB}$, dùng chung cho FreeRTOS, Wi-Fi Stack, UDP Sockets, I2C Display và logic Gateway.
- Nếu sử dụng cấp phát bộ nhớ động (`malloc`/`free` hoặc `new`/`delete`) liên tục theo từng khung tin CAN, hiện tượng **phân mảnh heap (Heap Fragmentation)** sẽ tích lũy theo thời gian, dẫn đến sập hệ thống (Crash/Panic).

### 2.2. Giải pháp: Hàng đợi vòng tĩnh (Static Circular Ring Buffer)
- Toàn bộ hàng đợi được cấp phát tĩnh ngay tại vùng nhớ toàn cục (BSS segment) với cấu trúc `FrameRing<CAP>`:
  - **Queue 0 (High Priority - 256 phần tử):** Chứa khung tin khẩn cấp ($0x020, 0x050$).
  - **Queue 1 (Medium Priority - 256 phần tử):** Chứa dữ liệu cảm biến chu kỳ nhanh ($0x180, 0x240$).
  - **Queue 2 (Low Priority - 256 phần tử):** Chứa dữ liệu giám sát định kỳ nền ($0x510$).
  - **FIFO Queue (768 phần tử):** Cấu trúc đối chứng khi chuyển đổi thuật toán.
- **Tổng dung lượng bộ nhớ cho hàng đợi:** $768 \times 24\text{ bytes} \approx 18.4\text{ KB}$ SRAM (chỉ chiếm $< 5\%$ SRAM tổng, cực kỳ an toàn và ổn định tuyệt đối).

### 2.3. Chính sách Tràn Bộ Đệm (Buffer Overflow Policy - Drop Oldest)
- Khi hàng đợi đạt ngưỡng tối đa (256 khung) mà có khung mới tới:
  ```cpp
  head = (head + 1) % CAP; // Vứt bỏ phần tử cũ nhất ở đầu hàng đợi
  buf[tail] = f;           // Nạp phần tử mới nhất vào đuôi hàng đợi
  ```
- **Ý nghĩa kỹ thuật:** Trong giám sát công nghiệp thời gian thực, dữ liệu cảm biến mới nhất luôn có giá trị điều khiển cao hơn dữ liệu đã trễ cũ.

---

## TRỤ CỘT 3: GIẢI THUẬT LẬP LỊCH ĐỘNG AAPQ & DEADLINE GUARD

### 3.1. Điểm ưu tiên động (Dynamic Priority Score)
Mỗi khung tin $i$ nằm chờ trong hàng đợi tại thời điểm $t$ được chấm điểm ưu tiên theo công thức:
$$W_i(t) = P_{\text{base}, i} + \alpha_i \cdot \Delta t_i$$
Trong đó:
- $P_{\text{base}, i}$: Điểm cơ sở tĩnh theo phân lớp:
  $$P_{\text{base}} = [P_{\text{High}} = 120.0,\; P_{\text{Med}} = 50.0,\; P_{\text{Low}} = 15.0]$$
- $\Delta t_i = \frac{t_{\text{now}} - t_{\text{arrival}}}{1000}$ (Thời gian gói tin đã nằm chờ trong RAM Gateway, đơn vị ms).
- $\alpha_i$: Tốc độ lão hóa (Aging Rate):
  $$\alpha = [\alpha_{\text{High}} = 5.0,\; \alpha_{\text{Med}} = 0.90,\; \alpha_{\text{Low}} = 1.45]$$

### 3.2. Bản chất kỹ thuật của việc đặt $\alpha_{\text{Low}} = 1.45 > \alpha_{\text{Med}} = 0.90$
- **Khuyết tật của SPQ (Strict Priority Queueing):** Dữ liệu Low luôn có điểm ưu tiên thấp hơn Medium, nên khi bus hoặc Wi-Fi bị nghẽn tải, gói Low bị bỏ đói vĩnh viễn (**Starvation**), tỷ lệ đúng hạn rớt về $0\%$.
- **Cơ chế chống đói tài nguyên của AAPQ:** Vì $\alpha_{\text{Low}} > \alpha_{\text{Med}}$, đường dốc biểu diễn điểm ưu tiên của Low sẽ dốc hơn Medium. Khi gói Low bị chờ quá lâu ($\approx 70\text{ ms}$):
  $$W_{\text{Low}}(t) \ge W_{\text{Med}}(t)$$
  Gói Low sẽ tự động được nâng quyền (Aging Promotion) để phát trước gói Medium mới đến, giải phóng bộ đệm và triệt tiêu hoàn toàn hiện tượng Starvation.

### 3.3. Tự thích nghi theo chiều dài hàng đợi (Adaptive Scaling)
- Khi lưu lượng tăng đột biến khiến hàng đợi dồn vượt quá 64 gói:
  $$\alpha_i \leftarrow \alpha_i \cdot \left(1 + \frac{Q_{\text{len}} - 64}{64}\right)$$
- Giúp hệ thống tăng tốc giải tỏa hàng đợi khi xuất hiện nghẽn mạng.

### 3.4. Chốt chặn An toàn Thời gian thực (Deadline Guard - $\tau_{\text{guard}} = 7.5\text{ ms}$)
- **Vấn đề đặt ra:** "Nếu gói Low được tăng điểm để chen hàng, liệu có nguy cơ làm chậm gói khẩn cấp High không?"
- **Cơ chế chốt chặn:** Tại đầu mỗi khe phát ($T_{\text{slot}} = 5.0\text{ ms}$), Gateway kiểm tra hàng đợi High trước tiên:
  $$\text{Nếu } \Delta t_{\text{High}} \ge \tau_{\text{guard}} = 7.5\text{ ms} \implies \text{Cưỡng chế phát gói High ngay lập tức!}$$
  Gateway bỏ qua toàn bộ phép so sánh điểm $W_i(t)$ của các hàng đợi khác.
- **Kết quả:** Giữ trễ gói High luôn dưới $10\text{ ms}$, an toàn tuyệt đối so với ngưỡng giới hạn thời gian thực $25\text{ ms}$.

---

## TRỤ CỘT 4: CƠ CHẾ GOM KHUNG CƠ HỘI (MICRO-BATCHING) & ĐÓNG GÓI CAN-TO-UDP

### 4.1. Điểm nghẽn Overhead của giải pháp truyền thống (1 CAN / 1 UDP)
- Một khung CAN chứa tối đa 8 byte dữ liệu hữu ích.
- Trong khi đó, phần header mạng gồm IP (20B) + UDP (8B) $= 28\text{ bytes}$.
- Hiệu suất tải tin hữu ích cực thấp:
  $$\eta_{\text{1-1}} = \frac{8}{28 + 8} = 22.2\%$$
- Gây lãng phí gần $78\%$ băng thông và làm cho chip phát Wi-Fi liên tục phải tranh chấp kênh truyền (CSMA/CA Backoff), gây nghẽn sóng và tăng jitter.

### 4.2. Cơ chế Opportunistic Micro-Batching ($K \le 3$ khung / khe $5.0\text{ ms}$)
- Gateway gom tối đa $K = 3$ khung CAN có sẵn trong các hàng đợi QoS vào một gói tin UDP duy nhất.
- **Hiệu quả:**
  - Nâng hiệu suất truyền dữ liệu có ích lên từ **$50\%$ đến $78.4\%$**.
  - Giảm tới **$65 - 73\%$ số lần truy cập sóng Wi-Fi**, giảm xung đột sóng RF và hạ nhiệt cho chip ESP32-C3.

### 4.3. Cấu trúc Gói tin CAN-to-UDP (Khung 'CN')
Gói tin UDP gửi từ Gateway lên Server có cấu trúc chuẩn hóa:
```
+-------------------------------------------------------------------------------+
| Header Chung (16 Bytes)                                                       |
|  [0..1]: Magic 'C' 'N' (0x43 0x4E)                                            |
|  [2]:    (version << 4) | (batch_count & 0x0F)                                |
|  [3]:    dev_id = 3 (Edge Gateway)                                            |
|  [4..7]: sequence_number (uint32_t Big-Endian)                                |
|  [8..15]: timestamp_gateway_us (uint64_t Big-Endian)                          |
+-------------------------------------------------------------------------------+
| Khối Dữ Liệu Mỗi Khung CAN (14 Bytes x K)                                     |
|  [+0..1]: can_id (uint16_t Big-Endian)                                        |
|  [+2]:    priority_level (0: High, 1: Med, 2: Low)                            |
|  [+3]:    dlc (0..8)                                                          |
|  [+4..5]: wait_time_tenths_ms (uint16_t: độ trễ chờ trong RAM Gateway)        |
|  [+6..13]: can_data (8 Bytes payload)                                         |
+-------------------------------------------------------------------------------+
| Đuôi Gói Tin (2 Bytes)                                                        |
|  [Tail-2..Tail-1]: CRC-16-CCITT (Đa thức 0x1021, Init 0xFFFF)                |
+-------------------------------------------------------------------------------+
```

### 4.4. Cơ chế Selective Retry (Truyền lại có chọn lọc) cho lớp High
- Để đảm bảo tin cậy tuyệt đối cho gói khẩn cấp mà không dùng TCP (gây nghẽn đầu hàng Head-of-Line Blocking):
  - Gateway lưu bản sao gói tin chứa dữ liệu High vào `retryBuf`.
  - Khi Server nhận được, Server phản hồi gói `'AK'` chứa `ackSeq`.
  - Nếu sau 1 khoảng thời gian RTT chưa nhận được Ack, Gateway phát lại tối đa 1 lần duy nhất (`retriesLeft = 1`).

---

## BỘ CÂU HỎI VẤN ĐÁP PHẢN BIỆN NHANH VỚI GIẢNG VIÊN HƯỚNG DẪN

### Q1: Tại sao nhóm không dùng TCP mà lại dùng UDP cho Gateway?
> **Trả lời:** "Dạ thưa thầy, TCP có cơ chế bắt tay 3 bước, cửa sổ trượt và cơ chế truyền lại tích lũy khi mất gói. Trong môi trường Wi-Fi công nghiệp có độ nhiễu cao, việc truyền lại của TCP gây ra hiện tượng nghẽn đầu hàng (Head-of-Line Blocking), làm trễ gói tin khẩn cấp vọt lên hàng trăm ms. Nhóm chọn UDP không kết nối (Connectionless) để đảm bảo thời gian phát cực nhanh dưới $3\text{ ms}$, kết hợp mã kiểm tra CRC-16 và cơ chế Selective Retry lớp ứng dụng cho riêng gói High để vừa giữ tính thời gian thực, vừa đảm bảo độ tin cậy."

### Q2: Tại sao đặt hệ số lão hóa của gói Low ($\alpha_{\text{Low}} = 1.45$) lớn hơn gói Med ($\alpha_{\text{Med}} = 0.90$)?
> **Trả lời:** "Dạ thưa thầy, điểm ban đầu của gói Low ($15$) rất thấp so với Med ($50$). Nếu để hệ số lão hóa bằng hoặc nhỏ hơn Med, gói Low sẽ không bao giờ bắt kịp điểm của gói Med khi lưu lượng cảm biến vào liên tục, dẫn đến hiện tượng Starvation. Việc gán $\alpha_{\text{Low}} = 1.45 > \alpha_{\text{Med}} = 0.90$ tạo ra tốc độ tăng điểm dốc hơn. Sau khoảng $70\text{ ms}$ chờ đợi, gói Low sẽ vượt điểm gói Med và được phát đi, xóa bỏ triệt để hiện tượng Starvation mà vẫn giữ được tính tiền định của hệ thống."

### Q3: Nếu gói Low được ưu tiên chen hàng, làm sao nhóm đảm bảo gói High không bị trễ quá hạn?
> **Trả lời:** "Dạ thưa thầy, nhóm thiết kế cơ chế chốt chặn **Deadline Guard với ngưỡng $\tau_{\text{guard}} = 7.5\text{ ms}$**. Ở mỗi chu kỳ phát $5.0\text{ ms}$, Gateway luôn kiểm tra hàng đợi High trước. Nếu gói High đã chờ chạm ngưỡng $7.5\text{ ms}$, thuật toán cưỡng chế phát gói High ngay lập tức mà không cần so sánh điểm số với các gói khác. Vì vậy, độ trễ tối đa của gói High trên thực tế luôn được khóa chặt dưới $10\text{ ms}$, an toàn tuyệt đối so với hạn chót $25\text{ ms}$ của đề tài."

### Q4: Cơ chế Micro-Batching có làm tăng độ trễ của hệ thống không?
> **Trả lời:** "Dạ thưa thầy, Micro-Batching của nhóm là **Opportunistic (cơ hội)** chứ không phải chờ đợi cưỡng bức. Gateway chỉ gom các gói đã có sẵn trong hàng đợi tại thời điểm khe phát $5.0\text{ ms}$ (tối đa $K=3$). Nếu trong hàng đợi chỉ có 1 gói, Gateway vẫn phát ngay chứ không chờ gom đủ 3 gói. Nhờ giảm được $73\%$ số lần tranh chấp kênh truyền Wi-Fi (CSMA/CA Backoff), hàng đợi được giải phóng nhanh hơn, thực tế giúp giảm độ trễ tổng thể và giảm jitter khi mạng chịu tải cao."
