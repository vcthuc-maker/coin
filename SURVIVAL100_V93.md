# Survival100 V9.3 · quản lý thích ứng và kiểm chứng sau khi đóng

Chỉ giao dịch giả lập, không API key sàn, không đòn bẩy, không đặt lệnh thật. Giữ nguyên DB, số dư, lịch sử TAKE/DOGE và cài đặt đồng bộ. GTGD 24h tối thiểu vẫn 100.000 USDT. Không chỉnh quy tắc giao dịch đang mở từ phiên bản cũ; tín hiệu chờ khớp của phiên bản cũ không mở vị thế mới.

## Thay đổi

- ATR14 tính từ nến 1M đã đóng, hỗ trợ từ đáy 5 nến gần nhất; ngưỡng lỗ ròng cố định tại lúc phát tín hiệu = max(1,2%, 2,5 × ATR%, khoảng cách hỗ trợ + dự phòng), chặn ở 2%. Không nới stop đang mở. Stop rộng hơn thì vốn vị thế nhỏ hơn; ngân sách rủi ro thử 0,25% equity, đã kiểm chứng 0,5% như cũ. Giá nhảy có thể vượt mức lỗ mô hình. Mục tiêu +2,2% và trailing hiện tại giữ nguyên.
- Xác nhận 1M/3M/5M/15M/60M, dòng mua/CVD, OI, spread và dữ liệu mới. Kiểm tra lại ở báo giá tiếp theo; không dùng nến đang mở để tính ATR.
- Giữ theo nhóm: pre-pump 60 phút (tối đa 120), tăng tốc 25 (45), tiếp diễn 45 (90), hồi phục 30 (60). Chỉ gia hạn nếu xu hướng và dòng mua vẫn xác nhận, PnL ròng không dưới -0,4%, không có khóa rủi ro. Không có dữ liệu xác nhận thì không gia hạn ở báo giá mới.
- Sau cắt lỗ, ưu tiên giữ tối đa hai coin mới stop trong danh sách giám sát. Có thể thử lại một lần trước hết cooldown sau ít nhất 5 phút nếu tín hiệu mới đủ ≥85 điểm, tăng 1/3/5/15/60M đồng thuận (60M không âm), mua chủ động ≥60%, CVD ≥20%, giá hồi ít nhất 0,35% từ giá thoát, đủ điều kiện rủi ro; kiểm tra lại ở báo giá tiếp theo. Không thử vô hạn; thử lại không được tính là mẫu độc lập cho quyền mở lệnh. 
- Tab **Sau đóng lệnh**: mức đổi giá quan sát từ giá thoát ở +15/30/60/120 phút, cao/thấp trên các mẫu nhận được, số mẫu và khoảng trống; thời gian đo trễ tối đa 60 giây, không điền dữ liệu bị thiếu. Các lệnh đóng trước khi cài V9.3 không được hồi tố. Không sửa số dư hay PnL lịch sử. CSV giao dịch vẫn giữ giá đầy đủ; bảng hiển thị 8 chữ số thập phân.
- Mã kiểm chứng mới 5, thống kê cũ giữ riêng. Mô hình quy tắc này cần theo dõi ngoài mẫu, 54 kiểm thử kỹ thuật không chứng minh hiệu suất sinh lời; chưa replay được dữ liệu lịch sử đầy đủ của TAKE/DOGE. Nguồn public web chỉ nhận nếu đã cấu hình đồng bộ.

## Cập nhật Windows tại chỗ

Trong CMD tại thư mục coin-main, nếu đã cài Watchdog:
```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
```
Dừng worker bằng Ctrl+C (hoặc dừng đúng scheduled task nếu chạy nền), đóng Dashboard đang chạy. Sau đó:
```bat
curl.exe -fL -o UPDATE_PAPER_V93.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V93.py && .venv\Scripts\python.exe UPDATE_PAPER_V93.py
```
Chờ **UPDATE V9.3 OK**, sau đó:
```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
```
Mở RUN_PAPER_DASHBOARD.bat (nếu cổng 8501 đang chạy dashboard cũ, đóng đúng cửa sổ server cũ rồi mở lại). Kiểm tra V9.3 và heartbeat mới. Không xóa data hoặc .venv.
