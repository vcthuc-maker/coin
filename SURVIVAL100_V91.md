# Survival100 V9.1 · sửa thu thập dữ liệu

Không đổi vốn ban đầu, kích thước vị thế, spread, yêu cầu dòng lệnh 3 phút, điều kiện 70/85 điểm hay kiểm chứng. Vẫn hoàn toàn giả lập.

- REST công khai chỉ thử lại một lần với lỗi kết nối/timeout; dùng TLS bình thường. Dùng chung pacing và backoff khi HTTP 429.
- Hai đường tải nến độc lập có giới hạn; ghi lý do cụ thể nếu số nến, chuỗi nến, tuổi nến hoặc API không đạt. Tách nhật ký V5 và sao lưu ra luồng riêng khỏi vòng xử lý tài khoản.
- WebSocket giao dịch công khai: một số bản tin theo tài liệu không có trường ID. Khi ID thiếu, chống trùng theo dấu vân tay thời gian chính xác/giá/khối lượng/hướng/cờ; có thể bỏ bớt giao dịch trùng hoàn toàn, không tự tạo dữ liệu. Vẫn loại tự giao dịch, dữ liệu cũ và hướng không hợp lệ.
- Giữ coin đủ lâu để giảm khởi động lại luồng 3 phút: tối thiểu 7 phút cho các coin bình thường; sau đó đổi tối đa 3 coin mỗi lần xét, trừ ưu tiên vị thế và suất thiếu. Vẫn giới hạn 18 coin trọng tâm.
- Dashboard có bộ đếm nến mới, dòng lệnh mới, trường số liệu đủ, số lần WebSocket kết nối lại. Nhật ký nêu lý do cụ thể.
- Kết quả kiểm chứng từ bộ thu cũ không cấp quyền mở lệnh bộ thu mới. Chiến lược V2.1, mã phiên bản nội bộ 3. Sổ, vị thế và lịch sử cũ vẫn giữ.

## Cập nhật máy Windows

Dừng đúng worker đang chạy (Ctrl+C, đợi thoát), đóng dashboard. Mở CMD tại coin-main:

```bat
curl.exe -fL -o UPDATE_PAPER_V91.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V91.py && .venv\Scripts\python.exe UPDATE_PAPER_V91.py
```

Khi có UPDATE V9.1 OK, khởi động lại tác vụ `schtasks /Run /TN "PrePump-Survival100-Paper"` rồi mở `RUN_PAPER_DASHBOARD.bat`. Chờ 5–10 phút để có dữ liệu quan sát mới. Không hứa số coin đủ dữ liệu hay số giao dịch cụ thể; timeout mạng, dữ liệu thưa và giới hạn sàn vẫn có thể xảy ra.
