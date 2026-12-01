# NỘI DUNG CHI TIẾT 64 SLIDE: THIẾT KẾ MẠNG CAN CHO THIẾT BỊ IoT

Quy ước nguồn: **B1** = Bài báo 1 (CAN–Wi-Fi gateway, Electronics 2026); **B2** = Bài báo 2 (CAN cho máy lâm nghiệp, Computers 2021); **Ch.x** = slide chương x của sách Kurose & Ross.
Mỗi slide gồm: nội dung đưa lên slide, gợi ý hình, và lời thuyết trình ngắn.
Phần I (slide 3–16) chỉ nói kiến thức mạng thuần túy, không nhắc CAN, đúng yêu cầu của thầy.

---

## MỞ ĐẦU

### Slide 1. Trang bìa
- Tên đề tài: **Thiết kế mạng CAN cho thiết bị IoT**
- Môn: Mạng máy tính
- Sinh viên thực hiện: [họ tên, MSSV, lớp]
- Giảng viên hướng dẫn: [tên thầy]
- Hình: logo trường, ảnh nền mạch điện tử hoặc xe/máy công nghiệp.

### Slide 2. Nội dung báo cáo
- I. Kiến thức mạng máy tính liên quan
- II. Tổng quan đề tài
- III. Cơ sở lý thuyết mạng CAN
- IV. Thiết kế node CAN cho thiết bị IoT
- V. Gateway CAN–Wi-Fi cho giám sát từ xa
- VI. Thực nghiệm và đánh giá
- VII. Thảo luận và kết luận

---

## PHẦN I. KIẾN THỨC MẠNG MÁY TÍNH LIÊN QUAN

### Slide 3. Năm từ khóa mạng máy tính
- 1. Protocol layers & Encapsulation
- 2. Delay, Loss & Throughput
- 3. Multiple Access & Error Detection
- 4. UDP & Socket programming
- 5. Wi-Fi 802.11
- Hình: 5 ô icon xếp hàng ngang.
- Lời nói: "Nhóm chọn 5 khái niệm nền tảng, lấy từ giáo trình Computer Networking: A Top-Down Approach."

### Slide 4. Mô hình phân tầng giao thức
- Giao thức (protocol): quy định khuôn dạng, thứ tự thông điệp và hành động khi gửi/nhận.
- Vì sao chia tầng: chia hệ thống phức tạp thành các phần nhỏ, mỗi tầng cung cấp dịch vụ cho tầng trên, thay đổi một tầng không ảnh hưởng tầng khác.
- Ngăn xếp 5 tầng Internet: ứng dụng (HTTP, SMTP, DNS), giao vận (TCP, UDP), mạng (IP), liên kết (Ethernet, 802.11), vật lý (bit trên đường truyền).
- Hình: ngăn xếp 5 tầng (Ch.1, slide 71).
- Nguồn: Ch.1 slide 67–71.

### Slide 5. Encapsulation (đóng gói dữ liệu)
- Mỗi tầng thêm header của mình vào dữ liệu nhận từ tầng trên.
- Tên đơn vị dữ liệu theo tầng: message (ứng dụng) → segment (giao vận) → datagram (mạng) → frame (liên kết).
- Bên nhận làm ngược lại: tháo header từng tầng (decapsulation).
- Hình: các lớp lồng nhau như búp bê Matryoshka (Ch.1, slide 75).
- Nguồn: Ch.1 slide 72–75.

### Slide 6. Bốn nguồn gây trễ gói tin
- d_nodal = d_proc + d_queue + d_trans + d_prop
- d_proc: xử lý tại nút (kiểm tra lỗi bit, chọn cổng ra), thường dưới micro giây.
- d_queue: thời gian chờ tại cổng ra, phụ thuộc mức tắc nghẽn.
- d_trans = L/R: thời gian đẩy toàn bộ L bit lên đường truyền tốc độ R.
- d_prop = d/s: thời gian lan truyền trên đường dài d với tốc độ s.
- Hình: sơ đồ nút A → B có 4 loại trễ (Ch.1, slide 48).
- Nguồn: Ch.1 slide 48–49.

### Slide 7. Trễ hàng đợi và mất gói
- Cường độ lưu lượng = L·a / R (a: tốc độ gói đến, L: độ dài gói, R: băng thông).
- L·a/R gần 0: trễ hàng đợi nhỏ. Gần 1: trễ tăng mạnh. Lớn hơn 1: lượng việc đến vượt khả năng phục vụ, trễ tăng không giới hạn.
- Bộ đệm có dung lượng hữu hạn: gói đến khi hàng đầy bị loại (packet loss).
- Gói mất có thể được truyền lại bởi nút trước, bởi máy gửi, hoặc không truyền lại.
- Hình: đồ thị trễ trung bình theo cường độ lưu lượng (Ch.1, slide 52).
- Nguồn: Ch.1 slide 52, 55.

### Slide 8. Throughput (thông lượng)
- Thông lượng: tốc độ bit được chuyển thành công từ bên gửi sang bên nhận (bit/giây).
- Tức thời: tại một thời điểm. Trung bình: trên khoảng thời gian dài.
- Thông lượng đầu-cuối bị giới hạn bởi liên kết hẹp nhất (bottleneck link): min(Rs, Rc).
- Hình: hai ống nước có tiết diện khác nhau (Ch.1, slide 56–58).
- Nguồn: Ch.1 slide 56–58.

### Slide 9. Tầng liên kết dữ liệu và phát hiện lỗi
- Dịch vụ tầng liên kết: đóng khung (thêm header, trailer), truy cập kênh khi dùng chung môi trường, truyền tin cậy giữa các nút kề nhau.
- Phát hiện lỗi dùng bit dư EDC kèm dữ liệu D. Không đảm bảo 100%, nhưng EDC càng dài càng phát hiện tốt.
- Ba kỹ thuật: kiểm tra chẵn lẻ (parity), checksum, CRC.
- Hình: khung gồm D + EDC đi qua đường truyền có lỗi bit (Ch.6, slide 12).
- Nguồn: Ch.6 slide 7, 12–14.

### Slide 10. CRC (Cyclic Redundancy Check)
- D: dữ liệu; G: mẫu sinh gồm r+1 bit (cho trước theo chuẩn).
- Bên gửi tính r bit CRC là R sao cho chuỗi <D,R> chia hết cho G theo mod 2.
- Bên nhận chia <D,R> cho G: dư khác 0 thì có lỗi.
- Phát hiện mọi lỗi chùm ngắn hơn r+1 bit. Dùng rộng rãi trong Ethernet và 802.11.
- Ví dụ: D = 101110, G = 1001 (r = 3) cho R = 011, chuỗi gửi 101110011.
- Hình: phép chia mod 2 từng bước (Ch.6, slide 16).
- Nguồn: Ch.6 slide 15–16.

### Slide 11. Giao thức đa truy cập (Multiple Access)
- Một kênh quảng bá dùng chung: hai nút phát cùng lúc gây va chạm.
- Giao thức đa truy cập là thuật toán phân tán quyết định khi nào nút được phát, và việc điều phối phải đi qua chính kênh đó.
- Lý tưởng: một nút gửi được ở tốc độ R, M nút gửi mỗi nút R/M, phi tập trung, đơn giản.
- Ba nhóm: chia kênh (TDMA, FDMA), truy cập ngẫu nhiên, luân phiên (taking turns).
- Hình: phân loại 3 nhóm MAC (Ch.6, slide 21).
- Nguồn: Ch.6 slide 19–21.

### Slide 12. Truy cập ngẫu nhiên: CSMA và CSMA/CD
- Truy cập ngẫu nhiên: không chia kênh, cho phép va chạm và có cách phục hồi (ALOHA, CSMA, CSMA/CD, CSMA/CA).
- CSMA: nghe trước khi nói. Kênh rỗi thì gửi cả khung, kênh bận thì hoãn.
- CSMA/CD: phát hiện va chạm trong thời gian ngắn và hủy truyền để giảm lãng phí. Dễ làm với mạng có dây, khó với không dây.
- Hình: sơ đồ không gian và thời gian của va chạm (Ch.6, slide 30–31).
- Nguồn: Ch.6 slide 24, 29–32.

### Slide 13. UDP (User Datagram Protocol)
- Giao thức giao vận tối giản, dịch vụ best-effort: segment có thể mất hoặc đến sai thứ tự.
- Không kết nối: không bắt tay, mỗi segment xử lý độc lập, không có trễ thiết lập.
- Header nhỏ, không kiểm soát nghẽn nên gửi nhanh theo ý ứng dụng.
- Header UDP gồm 4 trường 16 bit: cổng nguồn, cổng đích, độ dài, checksum.
- Checksum phát hiện bit bị đảo, nhưng bảo vệ yếu (Ch.3, slide 37).
- Hình: khuôn dạng segment UDP (Ch.3, slide 33).
- Nguồn: Ch.3 slide 27–38.

### Slide 14. Lập trình socket với UDP
- Socket là "cánh cửa" giữa tiến trình ứng dụng và tầng giao vận, do lập trình viên điều khiển ở phía ứng dụng.
- UDP không có kết nối: bên gửi gắn địa chỉ IP và cổng đích vào từng gói, bên nhận lấy địa chỉ bên gửi từ gói nhận được.
- Luồng client: tạo socket `SOCK_DGRAM` → gửi datagram tới (IP, cổng) → đọc phản hồi → đóng socket.
- Luồng server: tạo socket gắn cổng x → đọc datagram → ghi phản hồi tới địa chỉ client.
- Hình: sơ đồ client/server UDP và đoạn code Python ví dụ (Ch.2, slide 103–105).
- Nguồn: Ch.2 slide 9, 102–105.

### Slide 15. Wi-Fi 802.11: giao thức MAC CSMA/CA
- Không phát hiện được va chạm trên không dây, nên dùng tránh va chạm (CA).
- Bên gửi: nghe kênh rỗi trong thời gian DIFS thì gửi cả khung. Kênh bận thì chạy bộ đếm lùi ngẫu nhiên (backoff).
- Bên nhận: nhận đúng thì trả ACK sau SIFS. Không có ACK thì tăng khoảng backoff và thử lại.
- RTS/CTS: bên gửi "đặt chỗ" kênh bằng gói RTS ngắn, trạm gốc trả CTS để các nút khác hoãn gửi (giải quyết hidden terminal).
- Hình: biểu đồ thời gian DIFS, data, SIFS, ACK (Ch.7, slide 61, 64).
- Nguồn: Ch.7 slide 60–64.

### Slide 16. Khung 802.11
- Các trường (byte): frame control 2, duration 2, address 1–3 mỗi trường 6, sequence control 2, address 4 là 6, payload 0–2312, CRC 4.
- Duration: thời gian đặt trước cho RTS/CTS. Sequence control: số thứ tự khung để truyền tin cậy.
- Payload chứa datagram IP hoặc bản tin quản lý/điều khiển.
- CRC dùng để phát hiện lỗi bit.
- Hình: khuôn dạng khung 802.11 (Ch.7, slide 73).
- Nguồn: Ch.7 slide 71–73.

---

## PHẦN II. TỔNG QUAN ĐỀ TÀI

### Slide 17. Bối cảnh
- Công nghiệp 4.0 đưa IIoT, điện toán đám mây, dữ liệu lớn vào sản xuất và vận hành máy móc (B2).
- Nhu cầu truy cập dữ liệu thời gian thực: giám sát từ xa, chẩn đoán, bảo trì dự đoán, quản lý đội xe (B1, B2).
- IoT có vô số ca sử dụng: giám sát nhiệt độ, rung, mức chứa, đo thông minh, chẩn đoán từ xa (Ch.7, slide 151).
- Số thiết bị IoT tăng nhanh, vượt cả máy tính, điện thoại (Ch.7, slide 152).
- Hình: ảnh máy thu hoạch (B2, hình 1) hoặc biểu đồ số thiết bị IoT.

### Slide 18. Vấn đề đặt ra
- Mạng CAN bền vững nhưng thiết kế cho truyền có dây: dữ liệu bị giới hạn trong mạng cục bộ của phương tiện hoặc máy (B1).
- Module I/O thương mại có số cổng cố định: cần thêm 1 ngõ vào thì phải lắp thêm cả module 8 cổng, chỉ dùng 1 cổng (B2).
- Thiết bị nối bằng nhiều dây riêng lẻ, khó chuẩn hóa, khó mở rộng (B2).
- Thiếu cơ chế đưa dữ liệu CAN sang không dây/Internet để giám sát từ xa (B1).
- Chưa có phân tích về việc bản tin quan trọng bị chậm khi gateway quá tải (B1).

### Slide 19. Mục tiêu và phạm vi
- Mục tiêu 1: trình bày thiết kế node CAN dạng module cho thiết bị IoT (thu thập cảm biến, điều khiển actuator).
- Mục tiêu 2: trình bày gateway CAN–Wi-Fi để đưa dữ liệu lên giám sát cục bộ và từ xa.
- Mục tiêu 3: phân tích hiệu năng gateway, đặc biệt lập lịch ưu tiên so với FIFO.
- Phạm vi: tổng hợp và phân tích từ hai bài báo, kết hợp kiến thức mạng máy tính.

### Slide 20. Bố cục báo cáo
- Sơ đồ nối các phần: Cơ sở CAN (III) → Node CAN (IV) → Gateway (V) → Thực nghiệm (VI) → Kết luận (VII).
- Một dòng cho mỗi phần nói trả lời câu hỏi gì.
- Hình: sơ đồ khối ngang năm hộp nối mũi tên.

---

## PHẦN III. CƠ SỞ LÝ THUYẾT MẠNG CAN

### Slide 21. Giới thiệu CAN
- Controller Area Network: giao thức truyền thông nối tiếp, dựa trên bản tin chứ không dựa trên địa chỉ.
- Bản tin được phát quảng bá, nút nhận tự quyết định xử lý bản tin hay không (B2).
- Cấu trúc đa chủ (multi-master): mọi nút đều có thể gửi và nhận.
- Ưu điểm: bền vững, đơn giản, linh hoạt; dùng trong ô tô, xe công nghiệp, máy móc (B1, B2).
- Tiêu chuẩn: ISO 11898-1 (tầng liên kết dữ liệu), ISO 11898-2 (tầng vật lý).

### Slide 22. Kiến trúc một node CAN
- Node gồm: MCU (xử lý, nối cảm biến/actuator), CAN controller (chuyển dữ liệu thành khung CAN và ngược lại), transceiver (chuyển mức logic thành tín hiệu vi sai trên bus).
- Bus là cặp dây xoắn CAN High và CAN Low.
- Hai điện trở 120 Ω đặt ở hai đầu bus.
- Hình: B2, hình 3 (Node #1, #2, #n trên bus).

### Slide 23. Tầng vật lý của CAN
- Tín hiệu vi sai trên cặp dây xoắn giúp chống nhiễu điện từ.
- Điện trở 120 Ω ở hai đầu để kết thúc đường truyền, tránh phản xạ tín hiệu không mong muốn.
- Tốc độ: tối đa 1 Mbit/s (CAN cổ điển), 5 Mbit/s (CAN FD).
- Tốc độ tỷ lệ nghịch với chiều dài bus: 1 Mbit/s khoảng 40 m, 125 kbit/s khoảng 500 m (B2).
- Mọi nút phải dùng cùng tốc độ bit và cùng thiết lập định thời bit.

### Slide 24. Tầng liên kết dữ liệu: bốn loại frame
- Data frame: dùng nhiều nhất, mang dữ liệu từ nút gửi đến nút nhận.
- Remote frame: yêu cầu một bản tin từ nút có ID chỉ định.
- Error frame: do bất kỳ nút nào phát hiện lỗi trên bus gửi ra.
- Overload frame: tạo thêm độ trễ để nút xử lý xong frame trước.
- Tầng này còn lo định dạng bản tin, quy tắc truyền, đồng bộ, phát hiện và xử lý lỗi.

### Slide 25. Cấu trúc khung CAN 2.0A (ID 11 bit)
- SOF 1 bit (bit trội 0, đánh dấu đầu khung).
- ID 11 bit: xác định bản tin và mức ưu tiên, giá trị càng thấp ưu tiên càng cao.
- RTR 1 bit (0: data frame, 1: remote frame); IDE 1 bit; r0 1 bit; DLC (số byte dữ liệu, từ 0 đến 8).
- Data 0–8 byte (tối đa 64 bit).
- CRC 16 bit, ACK 2 bit (ACK slot và delimiter), EOF 7 bit, IFS 7 bit.
- Hình: B2, hình 4 (khung chuẩn có kích thước bit từng trường).

### Slide 26. CAN 2.0B (ID 29 bit) và so sánh với 2.0A
- CAN 2.0B là bản nâng cấp tương thích hoàn toàn với 2.0A, ID dài 29 bit.
- Khung mở rộng: ID 11 bit + SRR + IDE + ID mở rộng 18 bit + RTR + r1, r0 + DLC.
- SRR thay thế vị trí bit RTR; IDE là bit lặn báo còn 18 bit ID theo sau.
- Bộ điều khiển 2.0B có chế độ "active" (nhận và phát khung mở rộng) hoặc "passive" (lặng lẽ bỏ khung mở rộng).
- Bảng so sánh nhanh: 2.0A 11 bit (2048 ID), 2.0B 29 bit.
- Hình: B2, hình 5.

### Slide 27. Cơ chế phân xử (arbitration)
- Khi bus rảnh, mọi nút có thể bắt đầu truyền. Nếu nhiều nút cùng bắt đầu, phân xử không phá hủy bằng ID xác định nút thắng (B1).
- Mỗi nút vừa gửi vừa theo dõi bus. Bit trội (0) ghi đè bit lặn (1).
- Nút gửi bit lặn nhưng thấy bit trội thì thua cuộc, dừng truyền ngay.
- Nút thua giữ lại khung chờ gửi và thử lại khi bus rảnh. Đây là hoạt động bình thường, không phải lỗi (B1).
- Khung có ID nhỏ nhất thắng và truyền tiếp không bị hỏng.
- Đồng bộ bit dựa vào cạnh của bit SOF, không dùng xung nhịp ngoài (B2).

### Slide 28. Ví dụ phân xử ba node
- Bảng từng bit theo B2 (bảng 1): Node 1 truyền hết khung, Node 2 bị ngắt tại bit ID thứ 6, Node 3 bị ngắt tại bit ID thứ 7.
- Node 1 có ID thấp nhất nên thắng; bus mang đúng dữ liệu của Node 1.
- Kết luận: không có va chạm làm mất dữ liệu, không mất thời gian truyền lại như CSMA/CD.
- Hình: bảng arbitration (B2, bảng 1) và lưu đồ truyền (B1, hình 1).

### Slide 29. Ưu và nhược điểm của CAN
- Ưu điểm: ít dây, nhẹ, rẻ; mạng tập trung cho các ECU; chống nhiễu điện và nhiễu từ tốt; nút thua phân xử vẫn gửi được sau mà không mất dữ liệu.
- Nhược điểm: giới hạn số nút trên bus (B2 nêu 64 nút), nguy cơ về tính toàn vẹn dữ liệu, tương tác không mong muốn giữa các nút, giới hạn độ dài và lượng dữ liệu mỗi bản tin, chi phí phát triển phần mềm cao.
- Lưu ý khi thuyết trình: ghi "theo [Spencer et al., 2021]" cho con số 64 nút vì giới hạn thực tế phụ thuộc transceiver.

---

## PHẦN IV. THIẾT KẾ NODE CAN CHO THIẾT BỊ IoT

### Slide 30. Yêu cầu thiết kế
- Module hóa: mở rộng từng đơn vị khi thêm cảm biến, không phải thêm cả module nhiều cổng.
- Chuẩn hóa truyền thông giữa bộ điều khiển và các thiết bị trên máy.
- Giảm cáp nối còn 4 dây: 2 dây nguồn và cặp CAN High/CAN Low.
- Cho phép truy cập từ xa tới cảm biến, actuator phục vụ bảo trì và hỗ trợ từ xa.
- Bền vững trong môi trường khắc nghiệt (máy thu hoạch trong rừng).

### Slide 31. Kiến trúc tổng thể hệ thống
- Các module I/O CAN slave gắn với cảm biến, nối vào bus CAN của máy.
- Bộ điều khiển thu hoạch (master) nằm trong cabin.
- Cổng LTE/CAN đưa dữ liệu lên mạng di động, giao tiếp với nền tảng giám sát và điều khiển qua OPC UA hoặc MQTT.
- Nền tảng giám sát lưu dữ liệu vào cơ sở dữ liệu.
- Hình: B2, hình 2.

### Slide 32. Lựa chọn linh kiện
- MCU PIC18F26K83 (Microchip): giá thấp, nhiều chip tương thích, có sẵn mô-đun CAN và thư viện giao thức, chân CAN_Tx/CAN_Rx cấu hình được trong 28 chân nên không cần CAN controller rời.
- Transceiver MCP2551: chuyển mức tín hiệu bus CAN cho PIC, hỗ trợ 1 Mbps, chịu đến 24 V trên bus, có bảo vệ ngắn mạch và tự ngắt.
- MAX232 (RS232): giao tiếp với máy tính để kiểm thử.
- Điện trở kết thúc 120 Ω giữa CAN_H và CAN_L.

### Slide 33. Sơ đồ khối node CAN
- MCU nối với transceiver qua Tx/Rx, transceiver nối bus qua CAN_H, CAN_L.
- MCU nối khối RS232 để truyền dữ liệu phân tích lên máy tính.
- Điện trở 120 Ω ở đầu bus.
- Hình: B2, hình 6.

### Slide 34. Prototype 1: "IPCB SMARTCUT V00.2021"
- Bản mạch ECU CAN 2.0B đầu tiên, linh hoạt trong thu thập tín hiệu số, analog và có RS232 để phân tích dữ liệu.
- Có cổng RJ45, MAX232, các cụm đầu nối vít cho: cổng lập trình PICkit 4, nguồn +5 V, bus CAN.
- Một số chân MCU dành riêng, không đưa ra đầu nối: dao động ngoài RA6/RA7, CAN_Rx/CAN_Tx tại RB3/RB4, ICSP tại RB6/RB7, TXPIC/RXPIC tại RC6/RC7 nối MAX232.
- Hình: B2, hình 7 (ảnh bản mạch có chú thích I/O, nguồn, lập trình, RS232).

### Slide 35. Prototype 2: "IPCB SMARTCUT v02.2021"
- Thiết kế bằng linh kiện SMD 0805 cho linh kiện thụ động và SOIC cho vi mạch.
- Dùng trong tay điều khiển (joystick) của máy VICORT: lệnh vận hành được đóng gói thành bản tin CAN 2.0B gửi về bộ điều khiển chính.
- Dây nối với bộ điều khiển rút còn 4 dây, truyền thông chuẩn hóa cho nhiều hãng bộ điều khiển.
- Hình: B2, hình 10 (mặt trước và mặt sau).

### Slide 36. Mạch bảo vệ
- Chống đảo cực nguồn: diode D1 nối tiếp đường nguồn, kèm LED và điện trở 330 Ω báo nguồn (B2, hình 8).
- Chống ngắn mạch: cặp transistor Q1 (2N3904) và Q2 (2N3906) cùng điện trở 1 kΩ, 10 kΩ, LED báo ngắn mạch (B2, hình 9).
- Có điện trở pull-down trên các ngõ vào.
- Hai chân phụ để nối bộ phân tích mạng CAN giám sát bản tin.
- Hình: hai sơ đồ mạch (B2, hình 8–9).

### Slide 37. Cấu hình ngõ vào/ra
- 14 ngõ vào số cho các nút bấm joystick.
- 2 nhóm, mỗi nhóm 2 ngõ vào analog.
- 2 ngõ vào số cho các con lăn joystick.
- 1 cổng bus CAN, 1 cổng lập trình, nguồn +5 V/GND.
- Mở rộng: ghép nhiều ECU thành mảng; yêu cầu duy nhất là mỗi ECU phải có ID khác nhau (B2, phần kết luận).

### Slide 38. Công cụ phần mềm
- MPLAB X IDE v5.45: viết, cấu hình, gỡ lỗi chương trình cho MCU.
- Trình biên dịch XC8: biên dịch mã nguồn C (.c) thành mã máy (.hex).
- MPLAB Code Configurator (MCC): cấu hình chân và ngoại vi bằng giao diện đồ họa.
- Mạch nạp PICkit 4.

### Slide 39. Lưu đồ truyền và nhận CAN
- Truyền: cấu hình CAN → kiểm tra cảm biến kích hoạt → nếu có: bật LED xanh, tắt LED đỏ, gửi bản tin CAN; nếu không: LED đỏ sáng, không gửi.
- Cấu hình truyền: định thời CAN, chọn chân CAN_Tx/CAN_Rx, chọn bộ đệm truyền, gắn ID với bản tin.
- Nhận: đọc dữ liệu từ bus → so sánh ID → ID đúng thì lấy bản tin, LED xanh sáng; sai thì bỏ qua.
- Hình: B2, hình 13 (a) và (b).

---

## PHẦN V. GATEWAY CAN–Wi-Fi CHO GIÁM SÁT TỪ XA

### Slide 40. Vì sao cần gateway
- CAN không có giao diện gốc để nối mạng không dây, nền tảng giám sát từ xa hay ứng dụng đám mây (B1).
- Gateway nhận khung CAN, kiểm tra hoặc lọc ID, trích payload, ánh xạ sang định dạng khác và gửi qua giao diện ngoài.
- Hai loại gateway: trong xe (CAN-to-CAN, CAN-to-FlexRay...) và xe-ra-ngoài (CAN-to-USB, CAN-to-Ethernet, CAN-to-GPRS, CAN-to-Wi-Fi).
- Hiệu năng gateway bị ảnh hưởng bởi lọc, đệm, lập lịch, xử lý giao thức và truyền qua mạng đích.
- Hình: B1, hình 3 (ngăn xếp CAN và mạng ngoài với khối xử lý, ánh xạ, điều phối).

### Slide 41. Kiến trúc hai miền
- Miền cục bộ trong xe: cảm biến → bus CAN → gateway và bộ điều khiển → HMI/thiết bị di động qua Wi-Fi.
- Thiết bị di động có GPS và kết nối di động, vừa hiển thị cục bộ vừa chuyển tiếp lên server.
- Miền giám sát từ xa: server/trung tâm dữ liệu, cơ sở dữ liệu dịch vụ lái xe và chẩn đoán, nhiều thiết bị người dùng truy cập.
- Hình: B1, hình 4.

### Slide 42. Phần cứng gateway
- Ba phần chức năng: giao diện CAN phía xe, giao diện giám sát cục bộ, giao diện giám sát từ xa.
- Nguyên mẫu: vi điều khiển tương thích Arduino, bộ điều khiển và transceiver CAN, module WiShield giao tiếp SPI, chuẩn IEEE 802.11b.
- Thiết bị di động/tablet làm HMI, kết nối Wi-Fi hoặc di động.
- Phần cứng thiết kế dạng module, có thể thay bằng vi điều khiển và module Wi-Fi mới hơn mà không đổi luồng dữ liệu.
- Hình: B1, hình 5.

### Slide 43. Khung phần mềm ba khối
- Firmware gateway: driver CAN, bộ đệm bản tin (có timestamp), lọc và giải mã, định dạng gói, tác vụ truyền Wi-Fi.
- Ứng dụng HMI: nhận và kiểm tra gói, hiển thị trạng thái xe và cảnh báo, định vị GPS, lưu 20 bản ghi gần nhất, chuyển tiếp lên server.
- Phần mềm server: dịch vụ TCP/IP (MQTT hoặc HTTP), API, cơ sở dữ liệu chuỗi thời gian, quản lý chẩn đoán, giao diện giám sát từ xa.
- Hình: B1, hình 6.

### Slide 44. Lọc ID
- Bước 1: chỉ chọn các ID cần cho giám sát, chẩn đoán, hiển thị.
- Bản tin không liên quan bị loại ngay để giảm xử lý và lưu lượng không dây.
- Tránh gửi cả luồng CAN, giảm tải cho gateway và Wi-Fi.
- Bảng điều phối có thể thêm ID hay biến giám sát mới mà không phải truyền toàn bộ lưu lượng CAN.

### Slide 45. Phân loại ba mức ưu tiên
- High: cảnh báo, sự kiện bất thường, thông tin lỗi, cần chuyển nhanh.
- Medium: thông số vận hành cập nhật định kỳ như tốc độ xe, thông số động cơ.
- Low: trạng thái không quan trọng, ghi nhật ký, thông tin phụ, chấp nhận lưu lại lâu hơn.
- Chu kỳ cập nhật khác nhau phản ánh chức năng giám sát, không phải cơ chế phân xử CAN.

### Slide 46. Hàng đợi và bộ lập lịch
- Ba hàng đợi độc lập (High, Medium, Low), mỗi hàng chứa tối đa 256 gói, thứ tự FIFO trong từng hàng.
- Bộ lập lịch ưu tiên nghiêm ngặt: mỗi lần có cơ hội truyền, xét hàng High trước, rồi Medium, rồi Low.
- Hàng đầy thì bỏ gói cũ nhất để giữ dữ liệu mới.
- Không có aging hay công bằng có trọng số, nên quá tải kéo dài làm hàng thấp phải chờ lâu.
- Hình: B1, hình 7 (luồng: nhận khung → lọc ID → phân loại → bộ đệm → lập lịch → đóng gói).

### Slide 47. Định dạng gói tin truyền không dây
- Header gói: đánh dấu đầu gói hợp lệ, có thể kèm loại gói hoặc phiên bản giao thức.
- Device ID: nhận dạng gateway hoặc xe.
- Sequence number: tăng dần để phát hiện gói mất, trùng hoặc đảo thứ tự.
- CAN ID, timestamp, priority level, data length, payload (dữ liệu đã giải mã hoặc byte CAN gốc).
- GPS (tùy chọn, do thiết bị di động thêm vào) và checksum kiểm tra toàn vẹn.
- Bảng: B1, bảng 2.

### Slide 48. Kết nối lên server
- Gateway gửi gói đến HMI qua Wi-Fi bằng giao thức socket.
- HMI ghép thêm GPS rồi chuyển tiếp lên server qua Wi-Fi hoặc mạng di động, dùng giao thức TCP/IP tầng ứng dụng như HTTP hoặc MQTT.
- Trong dự án rừng: cổng LTE/CAN đưa dữ liệu lên nền tảng qua OPC UA hoặc MQTT (B2).
- Server kiểm tra, lưu bản ghi và cung cấp API cho thiết bị người dùng truy xuất dữ liệu hiện tại hoặc lịch sử.

### Slide 49. Giao diện giám sát
- HMI cục bộ: tốc độ xe, tốc độ động cơ, nhiệt độ nước làm mát, bướm ga, số, vị trí GPS, trạng thái kết nối; bảng bản tin gần nhất có giờ nhận, CAN ID, mô tả tín hiệu, giá trị, mức ưu tiên.
- Dashboard server từ xa: trạng thái hoạt động, mã thiết bị, tổng số gói nhận, thời điểm cập nhật cuối, bảng gói dữ liệu gần nhất.
- Hình: B1, hình 8 và hình 9.

---

## PHẦN VI. THỰC NGHIỆM VÀ ĐÁNH GIÁ

### Slide 50. Mô hình thử nghiệm node CAN
- Ba node: Node 1 phát, Node 2 và Node 3 nhận; hai đầu bus có điện trở 120 Ω.
- Cảm biến nối vào Node 1: hai cảm biến tiệm cận cảm ứng (tín hiệu số) và một biến trở (tín hiệu analog, chuyển đổi và lưu vào thanh ghi ADRESL/ADRESH).
- Node 2 nhận tín hiệu số; Node 3 nhận tín hiệu analog (hiển thị bằng PWM).
- LED báo: đỏ khi không truyền, xanh khi có bản tin.
- Hình: B2, hình 11 và 12.

### Slide 51. Kết quả đo bằng CAN Analyzer
- LED đổi màu chưa chứng minh bản tin đã truyền, nên dùng CAN Analyzer của Microchip nối trực tiếp CAN_High, CAN_Low, CAN_Tx, CAN_Rx.
- Bảng cảm biến (B2, bảng 2): cả ba cảm biến dùng ID 0x120; biến trở có DLC 0x02, dữ liệu ADRESL/ADRESH; cảm biến tiệm cận 1 có DLC 0x01, dữ liệu 0x10; cảm biến tiệm cận 2 có DLC 0x01, dữ liệu 0x01.
- Phần mềm hiển thị ID, DLC, dữ liệu, timestamp và time delta (khoảng cách tới bản tin trước trên bus).
- Hình: B2, hình 14, 15, 16.

### Slide 52. Thiết lập đánh giá gateway
- Hai cấu hình: nguyên mẫu Arduino dùng kiểm chứng chức năng, và nền tảng iPad–MacBook Pro dùng đo hiệu năng có kiểm soát.
- iPad làm bộ giả lập gateway (sinh lưu lượng, lọc, phân loại, đệm, điều phối); MacBook Pro làm server UDP nhận gói và trả ACK; đo RTT bằng đồng hồ đơn điệu của iPad.
- Lưu lượng cấu hình theo bản tin Saab P-bus công khai (P-bus 500 kbit/s, khung 8 byte): ví dụ 0x1A0 động cơ chu kỳ 10 ms, 0x2F0 tốc độ xe 20 ms, 0x5C0 nhiệt độ nước làm mát 1 s.
- Lưu ý: kết quả định lượng đo trên nền tảng iPad/MacBook, không phải đo trực tiếp trên phần cứng Arduino.
- Bảng: B1, bảng 3, 4 và 6.

### Slide 53. Các chỉ số đánh giá
- Chỉ số truyền thông: trễ đầu-cuối, PDR = Nr/Nt × 100%, PLR = (1 − Nr/Nt) × 100%, thông lượng T = Br/Δt.
- Trễ một chiều ước lượng: D_OW,est = RTT/2 (giả định hai chiều đối xứng, chỉ là ước lượng).
- Thời gian chờ hàng đợi: Tq,i = t_dispatch − t_arrive.
- Thống kê: trung bình, độ lệch chuẩn, trung vị, P95, tối đa.
- Tỷ lệ vượt ngưỡng 25 ms cho gói High: R25 = Nq>25 / NH × 100%.
- Bảng: B1, bảng 5.

### Slide 54. Kết quả truyền thông ba mức tải
- Tải nhẹ 20 khung/giây: nhận 20,035; thông lượng 33,811 kbps; PDR 100%; trễ ước lượng 4,121 ms.
- Tải đại diện 50 khung/giây: nhận 50,185; 84,888 kbps; 100%; 10,548 ms.
- Tải tăng 100 khung/giây: nhận 100,315; 169,950 kbps; 100%; 10,773 ms.
- Nhận xét: tốc độ nhận bám sát tốc độ gửi, không mất gói; mức 100 khung/giây là tình huống căng thẳng có chủ ý, không phản ánh lưu lượng danh nghĩa của P-bus.
- Hình: biểu đồ cột thông lượng theo tải. Bảng: B1, bảng 7.

### Slide 55. Kịch bản bùng nổ lưu lượng
- Lưu lượng nền: High chu kỳ 25 ms (40 khung/giây), Medium 50 ms (20), Low 1500 ms (khoảng 0,667).
- Thêm đợt cảnh báo High 160 khung/giây kéo dài 0,5 s, lặp mỗi 5 s; tổng lưu lượng lúc bùng nổ khoảng 220,7 khung/giây.
- Bộ điều phối phục vụ mỗi 5 ms (tối đa 200 gói/giây) nên hàng đợi tích lại trong lúc bùng nổ.
- So sánh hai chính sách: ưu tiên nghiêm ngặt (3 hàng, mỗi hàng 256) và FIFO đơn (768 gói, bằng tổng dung lượng).
- Mỗi chính sách chạy 10 lần, mỗi lần 30 giây.
- Lưu ý: kịch bản mô tả bản tin cảnh báo dồn dập ở tầng điều phối của gateway, không phải phân xử trên bus CAN.

### Slide 56. Kết quả: ưu tiên và FIFO (hàng High, đợt bùng nổ)
- Trung bình: 31,116 → 2,268 ms. Trung vị: 31,717 → 2,576 ms.
- P95: 53,560 → 4,808 ms. Tối đa: 64,570 → 7,413 ms.
- Tỷ lệ vượt 25 ms: 61,720% → 0%.
- Nhận xét: ưu tiên giảm cả trễ điển hình lẫn trễ ở đuôi phân phối cho bản tin khẩn.
- Hình: B1, hình 10 (cột trung bình và P95) và hình 11 (trễ theo thời gian). Bảng: B1, bảng 9 (giá trị là trung bình ± độ lệch chuẩn của 10 lần chạy, tính cho gói High trong đợt bùng nổ).

### Slide 57. Đánh đổi của ưu tiên nghiêm ngặt
- Bảng B1 (bảng 10), trung bình thời gian chờ theo lớp: High 12,116 → 0,786 ms; Medium 9,907 → 39,626 ms; Low 17,192 → 74,972 ms (FIFO → ưu tiên).
- Chú thích: con số High ở đây tính trên toàn bộ gói lớp High nên khác với slide 56, chỉ tính các gói trong đợt bùng nổ.
- Cơ chế này phân biệt dịch vụ chứ không giảm trễ đồng đều cho mọi lớp.
- Chưa có aging hay công bằng có trọng số nên quá tải kéo dài có thể làm lớp thấp chờ rất lâu.
- Hình: biểu đồ cột 3 lớp hai chính sách (tự vẽ từ bảng 10).

### Slide 58. Tổng kết thực nghiệm
- Node CAN (B2): xác nhận truyền, nhận đúng ID, DLC và dữ liệu giữa 3 node, nhưng mới là kiểm chứng chức năng, chưa có số liệu hiệu năng.
- Gateway (B1): 100% gói nhận ở 20–100 khung/giây, trễ ước lượng 4,1–10,8 ms; ưu tiên giảm trễ bản tin khẩn khoảng 14 lần về trung bình trong đợt bùng nổ.
- Cả hai kết quả đều ở điều kiện có kiểm soát.

---

## PHẦN VII. THẢO LUẬN VÀ KẾT LUẬN

### Slide 59. So sánh hai hướng thiết kế
| Tiêu chí | Node I/O (B2) | Gateway CAN–Wi-Fi (B1) |
|---|---|---|
| Mức thiết kế | Thiết bị, phần cứng | Hệ thống, phần mềm dữ liệu |
| Mục tiêu chính | Chuẩn hóa, mở rộng từng cổng, giảm dây | Đưa dữ liệu CAN lên Wi-Fi và server |
| Phần cứng | PIC18F26K83, MCP2551, MAX232 | Arduino, WiShield, iPad/MacBook (đánh giá) |
| Giao thức ra ngoài | LTE gateway, OPC UA, MQTT | Wi-Fi, UDP, HTTP, MQTT |
| Kiểm chứng | Phân tích bus CAN | PDR, trễ, hàng đợi |

### Slide 60. Hạn chế
- B1: lưu lượng dựng từ tài liệu P-bus công khai chứ không từ bản ghi xe thật; đo trên iPad/MacBook không phải trên Arduino; trễ một chiều là ước lượng RTT/2.
- B1: chưa có aging hay trọng số, chưa mô phỏng lỗi CAN hay nhiễu Wi-Fi.
- B2: mới có kiểm thử chức năng, chưa đo hiệu năng và độ bền trong môi trường khắc nghiệt.
- Cả hai: chưa đánh giá bảo mật.

### Slide 61. Hướng phát triển
- Thêm aging, hàng đợi có trọng số hoặc giới hạn phục vụ để tránh đói tài nguyên cho lớp thấp (B1).
- Hỗ trợ CAN FD và giao thức SAE J1939 (B2, B1).
- Thu gọn bản mạch, đạt tiêu chuẩn an toàn và độ bền (B2).
- Đo trên xe/máy thật và trên phần cứng nhúng thật.
- Bổ sung bảo mật cho đường truyền dữ liệu lên server.

### Slide 62. Kết luận
- Mạng CAN bền vững nhưng cần node linh hoạt và gateway để dùng cho IoT.
- Node CAN module hóa (PIC18F26K83 + MCP2551) cho phép mở rộng từng cổng, rút gọn cáp còn 4 dây, và kiểm chứng được truyền nhận giữa các node.
- Gateway CAN–Wi-Fi gồm lọc ID, phân loại ưu tiên, đóng gói và đưa dữ liệu lên HMI, server.
- Lập lịch ưu tiên giảm trễ trung bình cho bản tin khẩn từ 31,116 xuống 2,268 ms, đổi lại lớp thấp bị chậm hơn.

### Slide 63. Tài liệu tham khảo
1. Chung, Y.-C.; Lee, C.-H. Design and Performance Analysis of an Embedded CAN–Wi-Fi Gateway for Connected Vehicle Networks. *Electronics* 2026, 15, 4207.
2. Spencer, G.; Mateus, F.; Torres, P.; Dionísio, R.; Martins, R. Design of CAN Bus Communication Interfaces for Forestry Machines. *Computers* 2021, 10, 144.
3. Kurose, J.; Ross, K. *Computer Networking: A Top-Down Approach*.
4. ISO 11898-1, ISO 11898-2: Road vehicles, Controller Area Network (CAN).

### Slide 64. Cảm ơn và hỏi đáp
- "Xin cảm ơn thầy và các bạn đã lắng nghe."
- Thông tin liên hệ nếu cần.

---

## GỢI Ý CÂU HỎI THẦY CÓ THỂ HỎI
1. Vì sao CAN dùng ID để phân xử mà không dùng CSMA/CD như Ethernet? (slide 27–28; đối chiếu slide 12)
2. Vì sao đánh giá hiệu năng dùng UDP chứ không dùng TCP? (slide 13, 52)
3. Vì sao bản tin cảnh báo cần hàng đợi ưu tiên riêng? (slide 7, 46, 56)
4. Trễ một chiều RTT/2 có chính xác không? (slide 53, 60)
5. Vì sao cùng ID 0x120 mà vẫn phân biệt được ba cảm biến? (slide 51: nhờ DLC và dữ liệu khác nhau; tuy nhiên B2 khuyến nghị mỗi ECU nên dùng ID khác nhau)
