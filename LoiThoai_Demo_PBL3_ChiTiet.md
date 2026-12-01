# KỊCH BẢN THUYẾT MINH KHỚP CHÍNH XÁC TỪNG KHUNG HÌNH (FRAME-BY-FRAME)
**File video:** `C:\Users\Lenovo\OneDrive\Videos\2026-11-26 20-05-31.mp4`  
**Thời lượng:** Đúng **`03:55`** (tổng 235 giây) | **Độ phân giải:** 1280x720 @ 30 fps  
**Đề tài PBL3:** Hệ thống Cổng giao tiếp Biên Edge Gateway CAN-to-IoT Cân bằng Tải Thời gian thực  
**Nhóm 3:** Quang Thế – Anh Khoa – Tinh Phong | **GVHD:** TS. Đào Duy Tuấn

---

## BẢNG LỜI THOẠI KHỚP THEO TỪNG GIÂY THAO TÁC CỦA BẠN TRÊN VIDEO

| Mốc giây trên Video | Bạn đang làm gì (Tay & Chuột) | Số liệu & Hiện tượng hiển thị trên màn hình | Lời thoại thuyết minh (Đọc hoặc dùng AI đọc khớp từng giây) |
| :---: | :--- | :--- | :--- |
| **`00:00 – 00:20`**<br>(20 giây) | • Màn hình ổn định.<br>• Bên trái: Web Dashboard chạy nhãn xanh `Phần cứng ESP32`.<br>• Bên phải: Camera Iriun quay cận cảnh 2 board ESP32-C3 và màn hình OLED. | • **`0 lỗi CRC-16`** (Hợp lệ: 49,820 UDP ~ 57,747 CAN).<br>• Thông lượng nền: **`60.3 kbps`** (81 gói/s).<br>• Trễ High P95: **`7.00 ms`**.<br>• Cảm biến: `29.6°C / 63%`, Sáng=`81%`, `LED=TẮT`. | *"Kính chào thầy và hội đồng đánh giá. Đây là video thực nghiệm hệ thống Edge Gateway CAN-to-IoT do Nhóm 3 phát triển. Hệ thống gồm hai node phần cứng ESP32-C3 giao tiếp qua mạng CAN vật lý vi sai và đẩy dữ liệu lên IoT Server qua Wi-Fi UDP. Như thầy có thể thấy, hệ thống đạt độ tin cậy tuyệt đối với 0 lỗi CRC-16 trên gần 50.000 gói tin, thông lượng nền ổn định 60 kbps và trễ gói khẩn cấp chỉ 7 mili-giây."* |
| **`00:20 – 00:45`**<br>(25 giây) | • **Kiểm thử LDR (0x510):**<br>• Ngón tay che cảm biến ánh sáng LDR trên board Node.<br>• Đèn LED trắng trên breadboard **bật sáng rực**.<br>• Rút tay ra $\rightarrow$ đèn tắt. | • Cột `Sáng` tụt từ `81%` xuống `53%` rồi **`20%`**.<br>• Dòng giải mã: **`LED=BẬT`** $\rightarrow$ đèn LED trắng sáng lên.<br>• Buông tay: Sáng phục hồi `81%`, **`LED=TẮT`**. | *"Đầu tiên, nhóm kiểm thử cơ chế điều khiển khép kín qua bus CAN với cảm biến ánh sáng LDR định danh 0x510. Khi lấy tay che cảm biến, độ sáng tụt xuống 20%, Gateway nhận diện thiếu sáng và lập tức phát lệnh bật đèn LED trắng trên board. Khi buông tay, độ sáng phục hồi 81% và đèn tự động tắt với độ trễ phản hồi dưới 3 mili-giây."* |
| **`00:45 – 01:10`**<br>(25 giây) | • **Kiểm thử DHT11 (0x240):**<br>• Tay chạm/tác động nhiệt ẩm vào cảm biến DHT11.<br>• Màn hình kích hoạt cảnh báo đỏ **`KHẨN (Quá nhiệt!)`**. | • Nhiệt độ tăng lên **`36.0°C – 37.0°C`**.<br>• Bảng tin CAN xuất hiện liên tục gói **`0x020 KHẨN (Quá nhiệt!)`**.<br>• Tốc độ truyền tăng lên 250 gói/giây. | *"Tiếp theo, khi tác động nhiệt ẩm vào cảm biến DHT11 định danh 0x240, nhiệt độ vượt ngưỡng an toàn đạt 37 độ C. Node cảm biến lập tức phát luồng khung khẩn cấp 0x020 với tần suất cao, chuyển hệ thống sang trạng thái báo động thời gian thực."* |
| **`01:10 – 02:45`**<br>(95 giây) | • **Khảo sát AAPQ dưới tải BÃO:**<br>• Nút **`Đang bão cảnh báo`** bật sáng màu xanh.<br>• Thông lượng tăng vọt lên đỉnh.<br>• Chuột rê chỉ vào 3 đường trễ và ô Gói bị chặn. | • Thông lượng đạt đỉnh: **`154.4 kbps`** (tốc độ **`400 gói/s`**).<br>• Trễ High P95 giữ cực êm: **`9.50 – 10.62 ms`** (dưới ngưỡng 25ms).<br>• Ô Gói bị chặn tăng lên **`7,572 gói`**.<br>• Hàng đợi Gateway xả sạch **`0/256`**. | *"Trong giai đoạn bão cảnh báo với thông lượng tăng vọt lên 154 kbps và tốc độ 400 gói/giây, thuật toán đề xuất AAPQ đã phát huy tối đa hiệu quả: cả ba đường trễ đều giữ phẳng dưới 10 mili-giây, cách rất xa ngưỡng nguy hiểm 25 mili-giây. Bộ lọc Whitelist tại Gateway đã chặn thành công hơn 7.500 khung chẩn đoán nội bộ, đồng thời cơ chế Micro-Batching giải phóng toàn bộ hàng đợi về 0 mà không làm tràn bộ đệm."* |
| **`02:45 – 03:08`**<br>(23 giây) | • **Đối sánh Thuật toán FIFO:**<br>• `02:48`: Chuột click nút **`FIFO`** (Hàng đợi chuyển thành `FIFO chung 0/768`).<br>• `02:58`: Ngón tay **bấm nút BOOT trên board Gateway**.<br>• Ô trễ High đổi màu **ĐỎ RỰC**! | • **Trễ High P95 vọt lên: `275.50 ms`** (ô KPI đỏ).<br>• Số gói vi phạm SLA >25ms: **`187 gói`**.<br>• Đồ thị: Cả 3 đường High, Med, Low cùng dựng đứng lên đỉnh ~170 ms. | *"Tại mốc 2 phút 48 giây, nhóm chuyển sang thuật toán FIFO truyền thống và bấm nút BOOT trên board để kích hoạt bão. Do FIFO dùng chung một hàng đợi không phân cấp, gói khẩn cấp bị nghẽn phía sau gói dữ liệu thường. Trễ gói High lập tức vọt lên 275.5 mili-giây với 187 gói vi phạm ngưỡng 25 mili-giây, gây nghẽn nghiêm trọng."* |
| **`03:08 – 03:32`**<br>(24 giây) | • **Đối sánh Thuật toán SPQ:**<br>• `03:12`: Chuột click nút **`SPQ (Chung 2026)`**.<br>• Kích hoạt bão.<br>• Chuột chỉ vào đường trễ Low màu xanh đứt nét dựng đứng. | • Đường High (đỏ): Giữ thấp `< 10 ms`.<br>• **Đường Low (xanh đứt nét): Vọt lên đỉnh `~600 ms`**!<br>• Đường Medium (vàng): Vọt lên `~130 ms`. | *"Đến mốc 3 phút 12 giây, nhóm chuyển sang thuật toán SPQ. Mặc dù gói High được bảo vệ dưới 10 mili-giây, nhưng đồ thị đã bộc lộ rõ hiện tượng Đói tài nguyên Starvation: luồng dữ liệu Low bị bỏ đói hoàn toàn, độ trễ vọt lên tới 600 mili-giây, làm gián đoạn việc giám sát hệ thống."* |
| **`03:32 – 03:55`**<br>(23 giây) | • **Quay lại AAPQ & Kết luận:**<br>• `03:35`: Chuột click lại nút **`AAPQ (Đề xuất)`**.<br>• 3 đường trễ lập tức rơi thẳng xuống đáy đồ thị.<br>• Kết thúc video. | • Trễ High P95 hạ về: **`6.54 ms`**.<br>• Cả 3 lớp: High `4.5 ms`, Med `5.0 ms`, Low `5.1 ms`.<br>• Tổng thể: Gần 100.000 khung CAN – **`0 lỗi CRC-16`**. | *"Ngay khi bấm quay lại thuật toán AAPQ ở mốc 3 phút 35 giây, cơ chế Lão hóa động và Deadline Guard 7.5 mili-giây lập tức kéo toàn bộ độ trễ về mức tối ưu 4 đến 5 mili-giây, P95 đạt 6.54 mili-giây. Phiên thực nghiệm kết thúc với gần 100.000 khung CAN truyền nhận hoàn hảo không một lỗi CRC. Nhóm 3 xin chân thành cảm ơn thầy Đào Duy Tuấn đã hướng dẫn và quý thầy cô đã theo dõi!"* |

---

## 7 ĐOẠN VĂN ĐỂ DÁN VÀO CAPCUT "TEXT TO SPEECH" (TỰ ĐỘNG KHỚP KHUNG HÌNH)

Nếu bạn dùng tính năng **Text to Speech (Chuyển văn bản thành giọng nói)** trong CapCut, bạn chỉ cần tạo 7 đoạn chữ (Text) và đặt đầu của mỗi đoạn vào đúng mốc giây sau:

* **Đoạn 1 (Đặt ở mốc `00:00`):**
  > *"Kính chào thầy và hội đồng đánh giá. Đây là video thực nghiệm hệ thống Edge Gateway CAN-to-IoT do Nhóm 3 phát triển. Hệ thống gồm hai node phần cứng ESP32-C3 giao tiếp qua mạng CAN vật lý vi sai và đẩy dữ liệu lên IoT Server qua Wi-Fi UDP. Như thầy có thể thấy, hệ thống đạt độ tin cậy tuyệt đối với 0 lỗi CRC-16 trên gần 50.000 gói tin, thông lượng nền ổn định 60 kbps và trễ gói khẩn cấp chỉ 7 mili-giây."*

* **Đoạn 2 (Đặt ở mốc `00:20`):**
  > *"Đầu tiên, nhóm kiểm thử cơ chế điều khiển khép kín qua bus CAN với cảm biến ánh sáng LDR định danh 0x510. Khi lấy tay che cảm biến, độ sáng tụt xuống 20%, Gateway nhận diện thiếu sáng và lập tức phát lệnh bật đèn LED trắng trên board. Khi buông tay, độ sáng phục hồi 81% và đèn tự động tắt với độ trễ phản hồi dưới 3 mili-giây."*

* **Đoạn 3 (Đặt ở mốc `00:45`):**
  > *"Tiếp theo, khi tác động nhiệt ẩm vào cảm biến DHT11 định danh 0x240, nhiệt độ vượt ngưỡng an toàn đạt 37 độ C. Node cảm biến lập tức phát luồng khung khẩn cấp 0x020 với tần suất cao, chuyển hệ thống sang trạng thái báo động thời gian thực."*

* **Đoạn 4 (Đặt ở mốc `01:10`):**
  > *"Trong giai đoạn bão cảnh báo với thông lượng tăng vọt lên 154 kbps và tốc độ 400 gói/giây, thuật toán đề xuất AAPQ đã phát huy tối đa hiệu quả: cả ba đường trễ đều giữ phẳng dưới 10 mili-giây, cách rất xa ngưỡng nguy hiểm 25 mili-giây. Bộ lọc Whitelist tại Gateway đã chặn thành công hơn 7.500 khung chẩn đoán nội bộ, đồng thời cơ chế Micro-Batching giải phóng toàn bộ hàng đợi về 0 mà không làm tràn bộ đệm."*

* **Đoạn 5 (Đặt ở mốc `02:45`):**
  > *"Tại mốc 2 phút 48 giây, nhóm chuyển sang thuật toán FIFO truyền thống và bấm nút BOOT trên board để kích hoạt bão. Do FIFO dùng chung một hàng đợi không phân cấp, gói khẩn cấp bị nghẽn phía sau gói dữ liệu thường. Trễ gói High lập tức vọt lên 275.5 mili-giây với 187 gói vi phạm ngưỡng 25 mili-giây, gây nghẽn nghiêm trọng."*

* **Đoạn 6 (Đặt ở mốc `03:08`):**
  > *"Đến mốc 3 phút 12 giây, nhóm chuyển sang thuật toán SPQ. Mặc dù gói High được bảo vệ dưới 10 mili-giây, nhưng đồ thị đã bộc lộ rõ hiện tượng Đói tài nguyên Starvation: luồng dữ liệu Low bị bỏ đói hoàn toàn, độ trễ vọt lên tới 600 mili-giây, làm gián đoạn việc giám sát hệ thống."*

* **Đoạn 7 (Đặt ở mốc `03:32`):**
  > *"Ngay khi bấm quay lại thuật toán AAPQ ở mốc 3 phút 35 giây, cơ chế Lão hóa động và Deadline Guard 7.5 mili-giây lập tức kéo toàn bộ độ trễ về mức tối ưu 4 đến 5 mili-giây, P95 đạt 6.54 mili-giây. Phiên thực nghiệm kết thúc với gần 100.000 khung CAN truyền nhận hoàn hảo không một lỗi CRC. Nhóm 3 xin chân thành cảm ơn thầy Đào Duy Tuấn đã hướng dẫn và quý thầy cô đã theo dõi!"*
