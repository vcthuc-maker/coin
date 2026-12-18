# Survival100 V9.2 · ngưỡng GTGD 24h từ 100.000 USDT

Theo yêu cầu, hạ ngưỡng chọn coin trọng tâm và điều kiện tín hiệu giao dịch mô phỏng từ 500.000 xuống 100.000 USDT/24h (bao gồm đúng 100.000). Đây là giá trị giao dịch của thị trường, không phải số tiền giao dịch của tài khoản $100.

- Không thay đổi spread, lực mua, CVD, RVOL, xác nhận nến, OI, funding, độ mới dữ liệu, chi phí mô phỏng, mức điểm, kích thước vị thế hay khóa vốn.
- Giữ điểm cộng thanh khoản cho thị trường từ 1 triệu USDT với spread chặt hơn: ngưỡng tối thiểu không đồng nghĩa mọi coin thanh khoản thấp được cộng điểm.
- 18 coin trọng tâm vẫn có giới hạn, nên coin như STAR đủ ngưỡng không mặc định được chọn hay giao dịch.
- Mã phiên bản kiểm chứng mới (4) không dùng kết quả phiên bản trước để cấp quyền; sổ và lịch sử cũ được giữ nguyên.

## Cập nhật tại chỗ

Nếu đã bật Watchdog, tạm dừng trước khi dừng worker:
```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
```

Dừng worker đang chạy bằng Ctrl+C, đóng dashboard. Tại CMD trong coin-main:
```bat
curl.exe -fL -o UPDATE_PAPER_V92.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V92.py && .venv\Scripts\python.exe UPDATE_PAPER_V92.py
```

Sau UPDATE V9.2 OK, chạy lại worker và bật Watchdog nếu đã cài:
```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
```

Mở RUN_PAPER_DASHBOARD.bat. V9.2 chỉ giao dịch mô phỏng; không bảo đảm lợi nhuận.
