# Survival100 V9.5 — PrePump & Dump

Mô phỏng duy nhất, không khóa API giao dịch, không gửi lệnh thật. Giữ tài khoản $100, database, lịch sử, thiết lập cloud, giới hạn rủi ro cũ và chính sách thoát đã lưu của vị thế cũ. Tín hiệu mới sử dụng mã chiến lược 7; kết quả V9.4 (mã 6) vẫn được giữ nhưng không gộp vào kiểm chứng V9.5.

## Bổ sung
- Quét 4 sàn: giữ nhóm hợp đồng thanh khoản cao, thêm tối đa 50% số hợp đồng giảm 24H. Nến 1H đóng, không dùng dữ liệu có khoảng trống. PRE-DUMP (suy yếu gần hỗ trợ), BREAKDOWN (phá hỗ trợ), PANIC SELL (cảnh báo giảm sâu). Khối lượng nến giảm chỉ là proxy, không phải dòng bán/CVD. Bảng gộp theo coin hiển thị số sàn và bất đồng; CSV riêng.
- Worker MEXC Futures: giữ 18 suất theo dõi, ưu tiên vị thế/dự báo đã mở; thêm nhóm top giảm 24H và giảm tốc 3/5M, luân phiên ưu tiên hai chiều. Tín hiệu SHORT độc lập dựa trên hỗ trợ, EMA giảm, CVD quan sát, áp lực bán 3M/60s, RVOL, OI, thanh khoản và BTC. Không mở nếu thiếu dữ liệu, hồi phục, quá bán tháo, spread quá rộng, xung đột hoặc vượt giới hạn vốn. PANIC SELL là cảnh báo, không mở SHORT đuổi. Tất cả ngưỡng là giả thuyết chưa backtest.
- SHORT dự phòng vốn giả lập 1x, không vay; không ghi tiền bán khống thành tiền mặt tự do. Giá vào = bid trừ slippage; giá đóng = ask cộng slippage; tính PnL giảm giá sau hai phí và dự phòng funding bất lợi, không ghi khoản funding có lợi chưa kiểm chứng. Nếu gap lớn, mất tối đa vốn phân bổ trong mô hình ký quỹ cô lập; không phải mô phỏng chính xác thanh lý của sàn. Net return trên forecast cùng hướng với vị thế.
- Quản lý SHORT: giữ khi xu hướng giảm và bán chủ động mạnh, xác nhận mua áp đảo/hồi phục/co dòng bán qua các cửa sổ riêng; stop ATR/cản và bảo vệ lợi nhuận như trước. Không ép mở SHORT hoặc LONG. Không tự cân bằng tỷ lệ lệnh.
- Dashboard: chiều LONG/SHORT, PnL ước tính đúng chiều, bảng kết quả đóng theo chiều tính toàn bộ sổ, cảnh báo bán tháo trong nhật ký, đồng bộ cloud theo allowlist. Trạng thái BULL/BEAR/MIXED chỉ mô tả độ rộng giảm 24h của mẫu ticker MEXC thanh khoản đủ; không phải tín hiệu độc lập.

## Cập nhật trên Windows (cài đặt hiện hữu)
Tại thư mục coin-main đã cài, tạm dừng watchdog nếu có:
```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
```
Dừng worker bằng Ctrl+C (nếu chạy theo lịch, dừng đúng task PrePump-Survival100-Paper), đóng Dashboard. Không xóa data hay .venv.
```bat
curl.exe -fL -o UPDATE_PAPER_V95.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V95.py && .venv\Scripts\python.exe UPDATE_PAPER_V95.py
```
Updater tải từng tệp, kiểm SHA256 và chạy kiểm thử trong thư mục tạm, khóa worker, sao lưu sổ và mã nguồn rồi mới thay tệp. Chỉ khi có thông báo UPDATE V9.5 OK, khởi động lại worker theo cách cũ (ví dụ nếu đã cài tác vụ):
```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
```
Hoặc chạy RUN_PAPER_WORKER.bat nếu chạy thủ công. Mở RUN_PAPER_DASHBOARD.bat, kiểm tra phiên bản V9.5, heartbeat, tài khoản và đồng bộ. Website chỉ đọc dữ liệu; worker Windows phải cập nhật thì mới có giao dịch giả lập SHORT.

## Kiểm thử
Các kiểm thử kỹ thuật mô phỏng dữ liệu tổng hợp, không kết luận lợi nhuận hoặc tỷ lệ thắng thực tế. Không thay đổi đòn bẩy thực hoặc cấu hình tài khoản giao dịch.
