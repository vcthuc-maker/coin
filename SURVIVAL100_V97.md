# Survival100 V9.7 — SHORT đảo chiều sau pump

Chỉ giao dịch mô phỏng 1x, không vay, không đặt lệnh thật. Vốn, lịch sử, bảo vệ rủi ro và cấu hình đồng bộ hiện tại được giữ nguyên. Nhánh LONG V9.6 giữ cách chấm điểm, vào/thoát, sizing và hiệu chuẩn nhóm cũ. Các lệnh đang mở tiếp tục theo chính sách lưu; tín hiệu cũ chưa vào được hủy/chờ quét lại khi đổi phiên bản. Nhóm SHORT sau pump mới (mã chiến lược 9, postpump) không mượn bằng chứng nhóm khác.

## Phát hiện và kiểm chứng

- Giữ radar tăng/giảm V9.6. Cảnh báo riêng **SAU PUMP — CHỜ SHORT** khi 24H tăng ≥15% và ticker giảm ≥0,5%/3M hoặc ≥1%/5M; ưu tiên trong nhóm chuyển động nhanh. Mỗi lượt vẫn tối đa 18 suất chuyên sâu, tối đa hai thay thế nhanh, không loại vị thế hoặc dự báo đang quản lý. Coin tăng trong giờ cũng có thể được phát hiện từ nến của các coin đang theo dõi chuyên sâu; không bảo đảm có dữ liệu nến/dòng tiền của mọi coin.
- Xét đỉnh đóng cửa 2–20 phút trước trên 65 nến 1M liên tục đã đóng. Nhịp tăng từ đáy đóng cửa trước đỉnh trong tối đa 60 phút ≥8% hoặc biến động 24H ≥15%. Đỉnh phải còn mới (tối đa 24 phút kể cả độ trễ nến), giá hỏi giảm 0,8–4% từ đỉnh. Nến đóng phá đáy 5 nến trước sau đỉnh và giá hỏi mới chưa vượt lại. EMA5 dưới EMA10, giá dưới EMA10; 3M giảm 0,25–2,5%, 5M giảm 0,5–4%; không cần lợi suất 15M/60M âm.
- Yêu cầu dòng lệnh quan sát 3M: bán ≥60%, CVD ratio ≤−12%, RVOL ≥1,5, GTGD 5M ≥2.000 USDT, GTGD 24H ≥100.000 USDT, đủ dữ liệu tươi. Bán ≥60% ở **hai** cửa sổ 60 giây liền nhau, GTGD bán cửa sổ mới không giảm. OI phải có số liệu nhưng không ép tăng (OI giảm có thể đi kèm xả vị thế, không tự chứng minh bán tháo).
- Giữ ngưỡng panic, funding và BTC, spread động tối đa 0,5% theo rủi ro V9.6; kiểm tra lại điều kiện ở báo giá kế tiếp, không dùng giá tín hiệu để giả lập khớp. Ưu tiên postpump trong hàng đợi SHORT, không thay thứ tự các vị trí LONG theo điểm. Nhóm SHORT giảm theo xu hướng cũ vẫn tồn tại.
- Vị thế postpump duy trì theo EMA5/10, giá, dòng bán ngắn hạn; không chờ 60M âm. Thoát khi dòng bán suy yếu/hồi phục xác nhận ≥15 giây hoặc chạm bảo vệ rủi ro. Bảo vệ lợi nhuận +1,5% ròng, stop, giới hạn vốn, khóa tài khoản và nghỉ 30 phút sau 3 lệnh lỗ liên tiếp giữ nguyên. Giá gap có thể vượt stop.
- Báo cáo riêng phiên bản/nhóm, tỷ lệ PnL dương, PnL ròng, bình quân và profit factor khi có lệnh lỗ. Dữ liệu web là tóm tắt có giới hạn; sổ chính trên Windows.
- Các ngưỡng trên là giả thuyết nghiên cứu. Kiểm thử tổng hợp không chứng minh tỷ lệ thắng hay khả năng sinh lời.

## Cập nhật trực tiếp từ V9.4/V9.5/V9.6 lên V9.7 (không cần điện thoại)

Mở CMD trong thư mục coin-main đang chạy. Không tải giải nén thành thư mục mới, không xóa data hoặc .venv. Dừng watchdog nếu có:
```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
```
Dừng đúng worker (Ctrl+C nếu chạy tay, hoặc `schtasks /End /TN "PrePump-Survival100-Paper"` nếu chạy lịch); đóng dashboard. Sau đó:
```bat
curl.exe -fL -o UPDATE_PAPER_V97.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V97.py && .venv\Scripts\python.exe UPDATE_PAPER_V97.py
```
Chương trình kiểm SHA256, kiểm thử trong thư mục tạm, khóa worker, sao lưu sổ/mã trước thay. Chỉ khởi động lại khi thấy UPDATE V9.7 OK. Nếu chạy lịch:
```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
```
Nếu chạy tay, mở RUN_PAPER_WORKER.bat. Mở RUN_PAPER_DASHBOARD.bat. Đợi heartbeat mới và nhãn "V9.7 · LONG giữ nguyên · ưu tiên SHORT sau pump". Nếu vẫn V9.4/V9.6 thì chưa nhận dữ liệu worker phiên bản mới. Website chỉ đọc bản đồng bộ, cần triển khai giao diện riêng.

Nếu updater báo lỗi, không xóa sổ hoặc cài đè từ ZIP. Gửi ảnh dòng lỗi; bản cập nhật có cơ chế từ chối khi worker còn giữ khóa và phục hồi mã nếu thay file lỗi.
