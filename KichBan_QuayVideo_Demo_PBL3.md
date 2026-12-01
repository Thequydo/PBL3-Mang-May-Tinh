# HƯỚNG DẪN DỰNG CAPCUT & LỒNG TIẾNG KHỚP 100% VIDEO ĐÃ QUAY

**File gốc:** `Giám sát mạng CAN – IoT qua Edge Gateway and 7 more pages - Personal - Microsoft Edge 2026-11-26 18-39-47.mp4`  
**Tổng thời lượng gốc:** `03:09` (sau khi cắt đoạn chờ sẽ còn khoảng **`01:50 – 02:05`** cực kỳ gọn và mượt).

---

## PHẦN 1: BƯỚC CẮT GHÉP TRONG CAPCUT (LÀM TRƯỚC KHI THU ÂM)

Khi kéo file `.mp4` vào Timeline của CapCut, bạn **Tách (Split / `Ctrl+B`)** đúng theo các mốc thời gian của **video gốc** dưới đây:

| Mốc video gốc | Nội dung đang hiển thị trong video | Hành động trong CapCut |
| :---: | :--- | :--- |
| **`00:00 – 00:24`** | Dashboard chạy chế độ **`Phần cứng ESP32`**, **`0 lỗi CRC`**, nền ~58 kbps, `Sáng=46% LED=BẬT`, `Nhiệt=27.1°C, Ẩm=69%` | **GIỮ** (Mở đầu + Giới thiệu hệ thống) |
| **`00:24 – 00:37`** | Test cảm biến ánh sáng **LDR**: `Sáng` nhảy lên `56%` $\rightarrow$ **`LED=TẮT`**, sau đó về `43%` $\rightarrow$ **`LED=BẬT`** | **GIỮ** (Demo LDR thật) |
| **`00:37 – 01:06`** | Test **DHT11**: hà hơi ẩm nhảy **`69% -> 100%`**, nhiệt tăng **`27.1°C -> 33.1°C`**, tự kích hoạt **`KHẨN (Quá nhiệt!)`**, thông lượng vọt `140 kbps`, AAPQ giữ High chỉ ~`7.5 ms` rồi tự hồi phục | **GIỮ** (Demo DHT11 thật + cảnh báo quá nhiệt cực xịn!) |
| **`01:06 – 01:27`** | Đoạn rê chuột bấm nhầm/chờ chọn lại nút `FIFO` | **✂️ CẮT BỎ** |
| **`01:27 – 01:58`** | Bộ 3 thí nghiệm chuẩn thứ tự:<br>• `01:31` **FIFO** + Bão $\rightarrow$ High vọt **`208.40 ms`** (KPI báo đỏ)<br>• `01:39` **SPQ** + Bão $\rightarrow$ High `10.2 ms`, Low vọt **`395 ms`**<br>• `01:46` & `01:55` **AAPQ** + Bão $\rightarrow$ Cả 3 đường êm ru **`~3–7 ms`** | **GIỮ** *(Nếu dùng đoạn này thì cắt bỏ từ `01:58 – 03:06`)* |
| **`01:58 – 02:39`** | Đoạn chờ 40 giây chỉ có nền đi ngang | **✂️ CẮT BỎ** |
| **`02:39 – 03:06`** | *(Tùy chọn thay thế)* Bộ 3 sạch đẹp nhất: **AAPQ** (`5.70 ms`) $\rightarrow$ **SPQ** (Low vọt **`539.7 ms`**) $\rightarrow$ **FIFO** (High vọt **`191.66 ms`**) | **Gợi ý:** Có thể dùng đoạn `01:27–01:58` để đi theo đúng thứ tự truyền thống $\rightarrow$ đề xuất (`FIFO -> SPQ -> AAPQ`)! |
| **`03:06 – 03:09`** | Chuyển sang tab **Slide 19: Thực nghiệm Đo trễ Truyền Wi-Fi** | **GIỮ** (Nếu muốn dùng làm khung hình chào kết, chỉnh chậm/đóng băng khung hình 3s cuối) |

> **Mẹo thêm:** Nếu bạn có quay thêm clip điện thoại ngoài bo mạch, đặt clip điện thoại vào **Lớp phủ (Overlay)** ở góc dưới phải (cỡ ~30%) tại đoạn `00:00 – 01:06` lúc che LDR & hà hơi DHT11 để thầy thấy tay thao tác thật trên mạch!

---

## PHẦN 2: LỜI THOẠI LỒNG TIẾNG (ĐỌC KHỚP ĐÚNG SỐ LIỆU TRONG VIDEO)

Sau khi đã cắt các đoạn thừa (`01:06–01:27` và `01:58–03:06`), tổng video còn khoảng **`01:45`**. Bạn bấm **Âm thanh $\rightarrow$ Lồng tiếng** trên CapCut và đọc chậm rãi theo từng cảnh sau:

### Cảnh 1 (`00:00 – 00:24` gốc) | Giới thiệu Dashboard & Kết nối Phần cứng thật
> *"Em xin chào thầy ạ. Sau đây em xin trình bày phần demo thực tế hệ thống mạng CAN cho thiết bị IoT thông qua Smart Edge Gateway trên bo mạch ESP32-C3.*
> *Trên màn hình là giao diện Web Dashboard đang kết nối trực tiếp với phần cứng ESP32 qua giao thức Wi-Fi UDP cổng 19555. Ở góc trên có thể thấy 0 lỗi CRC-16 trên toàn bộ gói tin nhận về, thông lượng nền ổn định khoảng 59 kbps, và bộ lọc Whitelist đang chủ động chặn các khung chẩn đoán không đăng ký."*

### Cảnh 2 (`00:24 – 00:37` gốc) | Kiểm thử cảm biến ánh sáng LDR (`0x510` - Low)
> *"Đầu tiên em kiểm thử cảm biến ánh sáng LDR ở lớp ưu tiên Low mã 0x510. Khi độ sáng tăng lên 56%, hệ thống lập tức gửi khung tin qua bus CAN để tắt đèn LED trên Gateway. Ngược lại khi che tay làm tối còn 43%, đèn LED bật sáng trở lại ngay lập tức."*

### Cảnh 3 (`00:37 – 01:06` gốc) | Kiểm thử DHT11 (`0x240`) & Tự báo quá nhiệt (`0x020`)
> *"Tiếp theo em hà hơi vào cảm biến DHT11 mã 0x240: độ ẩm tăng nhanh từ 69% lên 100%, nhiệt độ tăng từ 27.1 lên 33.1 độ C vượt ngưỡng an toàn. Lúc này hệ thống tự động phát gói tin khẩn cấp lớp High mã 0x020 kèm cảnh báo quá nhiệt, thông lượng vọt lên 140 kbps nhưng nhờ thuật toán AAPQ, độ trễ gói High vẫn giữ an toàn quanh 7.5 ms rồi tự hồi phục."*

### Cảnh 4 (`01:27 – 01:36` gốc) | So sánh thuật toán `FIFO`
> *"Để thấy rõ sự khác biệt giữa 3 thuật toán khi xảy ra bão cảnh báo 225 gói/giây, đầu tiên em chọn thuật toán FIFO và kích hoạt bão. Do xếp chung một hàng đợi, gói khẩn cấp bị kẹt sau các gói thường, đẩy độ trễ High vọt lên tới 208.4 ms, vượt xa ngưỡng 25 ms và làm ô KPI báo đỏ."*

### Cảnh 5 (`01:36 – 01:45` gốc) | So sánh thuật toán `SPQ (Chung 2026)`
> *"Thứ hai, em chuyển sang thuật toán ưu tiên tuyệt đối SPQ. Khi kích bão, gói High được giữ an toàn quanh 10 ms, nhưng nhược điểm chí mạng của SPQ lộ rõ trên đồ thị: đường chấm xanh của gói Low bị bỏ đói hoàn toàn và vọt lên gần 400 ms, hàng đợi Giám sát bị ứ nghẽn."*

### Cảnh 6 (`01:45 – 01:58` gốc + `03:07` Slide kết) | Thuật toán `AAPQ (Đề xuất)` & Kết luận
> *"Cuối cùng là thuật toán đề xuất AAPQ tích hợp cơ chế Lão hóa, Deadline Guard 7.5 ms và gom cụm Micro-Batching. Khi kích hoạt cùng cơn bão cảnh báo, cả 3 đường High, Medium và Low đều duy trì cực thấp chỉ từ 3 đến 7 ms, hàng đợi xả sạch về 0, triệt tiêu hoàn toàn hiện tượng bỏ đói và đảm bảo thời gian thực cho toàn hệ thống. Nhóm 3 xin cảm ơn thầy đã theo dõi ạ."*

---

## PHẦN 3: CHÈN TEXT TIÊU ĐỀ NHỎ TRÊN CAPCUT (TÙY CHỌN CHO ĐẸP)
Bạn chỉ cần chèn 1 dòng **Văn bản (Text)** nhỏ ở góc trên hoặc dưới mỗi phân đoạn:
1. Đoạn 1: `Kết nối Phần cứng ESP32-C3 & Giám sát nền`
2. Đoạn 2: `Kiểm thử Cảm biến LDR (0x510)`
3. Đoạn 3: `Kiểm thử DHT11 (0x240) & Cảnh báo Quá nhiệt (0x020)`
4. Đoạn 4: `Thuật toán FIFO: Độ trễ High vọt 208.4 ms (>25 ms)`
5. Đoạn 5: `Thuật toán SPQ: High đạt, Low bị bỏ đói (~395 ms)`
6. Đoạn 6: `Thuật toán AAPQ (Đề xuất): Cả 3 lớp ổn định < 10 ms`
