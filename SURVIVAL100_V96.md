# Survival100 V9.6 — kiểm soát chi phí và chất lượng vào lệnh

Chỉ mô phỏng, không lệnh thật, không khóa API giao dịch, không vay. Giữ nguyên sổ $100, giới hạn vốn, lịch sử, cấu hình đồng bộ và lệnh cũ theo chính sách được lưu. Mã chiến lược 8 kiểm chứng riêng, không gộp với mã 7 trở về trước.

## Rà soát
Ảnh người dùng cung cấp gồm 10 lệnh đã đóng (18–19/12/2026 VN): 2 lời, 8 lỗ; PnL ròng -0,3586 USDT; phí đã nằm trong PnL 0,1207 USDT; 7 lệnh đóng dưới 120 giây. Tất cả 10 lệnh đóng do bán áp đảo hoặc co lực mua. 7 lệnh không có đỉnh PnL dương quan sát. Không phải toàn bộ 20 lệnh; chưa thể kết luận nguyên nhân chính xác hay hiệu quả ngoài mẫu. Trọng tâm sửa: xác nhận bền vững trước khi vào, không nới cắt lỗ để che dấu sai lệnh.

## Thay đổi
- Spread tính từ bid/ask mới, giới hạn động: min(0,50%; max(0,20%; 0,75 × ATR% 1M); 45% mức stop ròng trừ hai phí và hai khoản trượt giá mô hình). Đơn vị là điểm phần trăm. Giữ stop không quá 2%; không mở lệnh spread cực rộng (CLAWDE ảnh chụp khoảng 3,50%). Không đổi giá khớp giả lập; kiểm lại ở báo giá tiếp theo và không nới giới hạn đã lưu. Ngưỡng là giả thuyết chưa backtest; 0,50% là trần, không phải mục tiêu.
- LONG và SHORT cần xu hướng/dòng lệnh mạnh ở cả 2 cửa sổ 60 giây liền nhau, phía chủ động đạt ít nhất 55%, GTGD phía chủ động ít nhất 200 USDT cửa sổ trước, đủ ít nhất 3 giao dịch; còn đầy đủ điều kiện 3M, EMA, RVOL, OI và điểm chiến lược. Kiểm lại tại báo giá mở. Không vào chỉ vì ticker tăng/giảm mạnh.
- Radar ticker độc lập với quyết định mở lệnh: ±1%/3M, ±2%/5M hoặc +15%/-10%/24H trong mẫu theo dõi. Có spread nếu báo giá hợp lệ; luôn giải thích lý do chờ/loại. Trong 18 suất chuyên sâu, mỗi lượt chọn ưu tiên tối đa hai mã mới tăng/giảm tốc; chỉ thay suất không có vị thế/dự báo và đã theo dõi ≥180 giây, giữ tốc độ gọi API.
- Sau ba lệnh ròng âm liên tiếp, tạm khóa mở lệnh mới 30 phút kể từ lệnh đóng gần nhất. Vẫn quản lý vị thế đang mở và tiếp tục kiểm chứng nếu còn dữ liệu; không bỏ qua khóa vốn cũ. Các lệnh cũ cũng được xét cho tạm nghỉ, không xóa chúng.
- Vị thế V9.6: kích hoạt sàn bảo vệ lợi nhuận khi đỉnh PnL ròng ≥1,5%; sàn = max(0,15%; đỉnh -1,5 điểm %; 35% đỉnh sau khi đạt ≥2,2%). Giữ xu hướng khi còn xác nhận; stop ròng, thanh khoản và dòng lệnh cũ vẫn độc lập. Giá nhảy gap có thể vượt sàn hoặc stop; không bảo đảm lợi nhuận. Không thay đổi bảo vệ của lệnh cũ.
- Hiệu quả: 20 lệnh đóng gần nhất, PnL ròng, phí, phân nhóm theo phiên bản/chiều/chiến lược/lý do đóng trên toàn sổ. Ghi spread vào/ra, giới hạn động và cực tiểu PnL quan sát cho lệnh mới; không hồi tố số thiếu. Web chỉ đồng bộ bản tóm tắt giới hạn kích thước.

## Cập nhật Windows, không cần điện thoại
Trong CMD tại thư mục coin-main hiện có: tạm dừng watchdog nếu đã cài, dừng worker và dashboard. Không xóa data hoặc .venv.
```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
```
Dừng worker bằng Ctrl+C hoặc dừng đúng task PrePump-Survival100-Paper nếu đang chạy lịch.
```bat
curl.exe -fL -o UPDATE_PAPER_V96.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V96.py && .venv\Scripts\python.exe UPDATE_PAPER_V96.py
```
Updater kiểm SHA256, chạy kiểm thử trong thư mục tạm, khóa worker, sao lưu sổ và mã trước khi thay. Chỉ khởi động lại khi UPDATE V9.6 OK:
```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
```
Hoặc chạy RUN_PAPER_WORKER.bat nếu trước đây chạy tay. Mở RUN_PAPER_DASHBOARD.bat; xem chiến lược V9.6, heartbeat, radar và sổ. Website Streamlit chỉ đọc đồng bộ; cần nhận bản triển khai V9.6 riêng.

Kiểm thử tổng hợp xác nhận cơ chế, không chứng minh cải thiện lợi nhuận. Theo dõi riêng V9.6 trên dữ liệu mới trước khi đánh giá.
