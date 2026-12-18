# Survival100 V9.4 · giữ theo xu hướng và dòng mua

Chỉ mô phỏng, giữ nguyên tài khoản $100, sổ, lịch sử, ngưỡng GTGD 24h 100.000 USDT, không đặt lệnh thật. Mã chiến lược 6; vị thế và dự báo mở từ phiên bản trước giữ quy tắc cũ.

## Chính sách cho lệnh mới
- Dùng EMA5/10/30 trên 65 nến 1M đã đóng, lợi suất 3/5/15/60 phút, CVD 3M quan sát và hai cửa sổ giao dịch chủ động 60 giây liên tiếp không chồng lên nhau. Cửa sổ hoàn chỉnh trễ 5–9 giây; không dùng nến đang mở hoặc coi không nhận dữ liệu là không có giao dịch.
- Giữ khi EMA5 ≥ EMA10 ≥ EMA30, bid ≥ EMA30, 5/15/60M không âm, 3M ≥ -0,35%, CVD 3M ≥8%, tỷ lệ mua 3M ≥54%, mua 60s ≥55%, giá trị mua quan sát ≥200 USDT và đạt ít nhất 80% của 60s trước (hoặc tăng từ 0). Không ép thoát ở +2,2%, không dùng trailing cố định 0,9 điểm phần trăm, không thoát do mốc thời gian cũ khi xu hướng/dòng mua xác nhận mạnh.
- Thoát do bán áp đảo (mua 60s ≤45%, bán ≥200 USDT, xác nhận thêm từ CVD/động lượng/khối lượng), phá cấu trúc EMA kèm động lượng giảm, hoặc giá trị mua 60s co xuống ≤60% của 60s trước (nền ≥200 USDT) hoặc <100 USDT khi có đủ mẫu. Yêu cầu ≥15 giây với ≥3 cửa sổ mới, không đếm lặp cửa sổ; khoảng cách quan sát tối đa 10 giây cho chuỗi xác nhận. Hồi phục sẽ hủy chuỗi yếu. Không mở lệnh mới nếu đang có dấu hiệu yếu hoặc thiếu dữ liệu dòng mua.
- Ngoại lệ bảo toàn: stop ATR/hỗ trợ 1,2–2% ròng không thay đổi, khóa drawdown/ngày không thay đổi. Sau khi đỉnh ròng đạt 2,2%, bảo vệ tại max(+0,1%, đỉnh ròng trừ 3 điểm phần trăm). Khi thiếu xác nhận liên tục ≥30s, có báo giá mới và đã từng đạt +1,4% hoặc tới thời gian cơ sở thì thoát an toàn. Nếu tới mốc tối đa cũ mà chưa xác nhận xu hướng mạnh, có thể thoát theo thời gian. Không xử lý giá cũ; mất báo giá có thể gây gap vượt các mức bảo vệ.
- Dashboard Vị thế giả lập hiện lý do giữ, mua 60s, mua 60s trước, bán 60s, % thay đổi, đỉnh PnL và sàn bảo vệ. Nhật ký và đồng bộ chỉ đọc nếu đã cấu hình; tab Sau đóng lệnh vẫn giữ nguyên.
- Kết quả kiểm chứng tính theo PnL khi đóng (2,2% là mốc đánh giá, không phải xác suất thắng/chốt lời tự động). Những vị thế giữ lâu hơn có thể chiếm suất quan sát lâu hơn. 63 kiểm thử kỹ thuật gồm đường giá giả lập giống trường hợp ICNT; không phải replay ICNT và chưa chứng minh lợi nhuận. Các ngưỡng mới là giả thuyết nghiên cứu và cần đánh giá ngoài mẫu.

## Cập nhật

Trong CMD tại thư mục coin-main, tạm dừng Watchdog (nếu đã cài):
```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
```
Dừng Worker bằng Ctrl+C, đóng cửa sổ chạy Dashboard. Nếu Worker chạy ẩn theo lịch, dừng đúng tác vụ PrePump-Survival100-Paper trước khi cập nhật. Chạy:
```bat
curl.exe -fL -o UPDATE_PAPER_V94.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V94.py && .venv\Scripts\python.exe UPDATE_PAPER_V94.py
```
Chỉ khi thấy UPDATE V9.4 OK mới khởi động lại:
```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
```
Mở RUN_PAPER_DASHBOARD.bat; kiểm tra heartbeat và V9.4 tại http://127.0.0.1:8501. Không xóa data/.venv, không đặt lại vốn.
