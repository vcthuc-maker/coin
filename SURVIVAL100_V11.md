# Survival100 V11 Research — tăng tốc và chẩn đoán

> **Đã có V11.1:** người dùng V10/V11 hãy dùng [updater V11.1](SURVIVAL100_V111.md) thay cho lệnh tải updater cũ từ nhánh main. Manifest cũ không khớp mã mới.

V11 mở rộng bộ thu dữ liệu và nghiên cứu, **giữ nguyên mô hình V10 Adaptive** (strategy_version=10, adaptive revision=1), các mẫu đã có, cổng chọn lọc/kiểm chứng tương lai, số dư, lệnh mở, giới hạn vốn và toàn bộ SQLite. Không đặt lệnh thật, không vay, không thay đổi stop/đòn bẩy. Không hứa tỷ lệ thắng.

## Tăng tốc tự động

- Khởi động 24 coin trọng tâm (trước đây 18). Nếu dữ liệu ổn định sau giai đoạn làm nóng và kiểm tra, tăng 8 coin/lần tới 40; giảm 8 khi REST/WebSocket hoặc độ phủ nến/dòng lệnh không đạt. Giữ coin có dự báo đang chạy và vị thế trong sổ.
- Tối đa 20 dự báo song song, điều chỉnh theo phạm vi 18–40 coin, không hủy dự báo cũ khi giảm tải. Sổ vẫn giới hạn 2 vị thế, không đổi rủi ro.
- Bốn luồng tải nến, vẫn giữ giới hạn pacing REST chung, backoff 429 và điều kiện dữ liệu mới. Không cố tăng số lệnh bằng hạ điểm.
- Bảng V11 hiển thị trạng thái hiện tại của coin, số dự báo đang chạy, số trường dữ liệu hoàn chỉnh và lý do tăng/giảm phạm vi. Bảng V10 bổ sung kết quả mẫu học (lãi, PnL, coin, ngày, thiếu chuỗi), so sánh ba bộ lọc; bảng dự báo có số lãi/lỗ ròng, số hòa vốn, PnL trung bình, PF, thiếu chuỗi, bỏ lỡ giá. +2,2% vẫn là mốc đánh giá riêng.
- Việc mở rộng có thể thay đổi phân bố coin được quan sát. Không cam kết số mẫu/ngày hoặc tỷ lệ thắng. Kiểm tra dữ liệu trực tiếp và rate limit trước khi coi 40 coin là đạt được.

## Cập nhật tại máy Windows đang có V10 (không cài lại)

1. Dừng watchdog (nếu có), worker và dashboard. Trong CMD mở tại thư mục coin-main **đang có .venv và data**:

```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
schtasks /End /TN "PrePump-Survival100-Paper"
```

Nếu worker chạy tay, nhấn Ctrl+C ở cửa sổ worker. Đóng luôn dashboard. Nếu không có task lịch, thông báo không tìm thấy task không ảnh hưởng tới cập nhật khi worker thực sự đã dừng.

2. Tải và chạy updater. Nó kiểm tra SHA256, kiểm thử trong thư mục tạm, sử dụng khóa worker, sao lưu sổ và mã trước khi thay file. Không xóa data hoặc .venv.

```bat
curl.exe -fL -o UPDATE_PAPER_V11.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V11.py && .venv\Scripts\python.exe UPDATE_PAPER_V11.py
```

3. **Chỉ sau khi hiện UPDATE V11 OK**, chạy lại bằng cách cũ.

```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
```

Nếu chạy tay: mở RUN_PAPER_WORKER.bat. Mở RUN_PAPER_DASHBOARD.bat. Chờ heartbeat **V11 Research** và đối chiếu số mẫu cũ. Nếu báo lỗi, không xóa file: gửi ảnh CMD. Bản online chỉ đọc tóm tắt worker đã đồng bộ; cập nhật GitHub không tự thay file của máy tính đang chạy.

## Backtest lịch sử độc lập

Chạy trong CMD tại thư mục phần mềm, lần đầu mặc định 30 ngày (8 hợp đồng hiện còn giao dịch). Có thể chạy 60/90 ngày, hoặc chọn coin:

```bat
RUN_PAPER_RESEARCH.bat
RUN_PAPER_RESEARCH.bat --days 90 --coins BTC,ETH,SOL,DOGE
```

Chạy tác vụ nghiên cứu riêng, chỉ khi máy có đủ tài nguyên, tránh nhiều tiến trình tải lịch sử đồng thời. Nó dùng endpoint nến công khai MEXC, các chunk giới hạn và dừng nếu gặp 429. Có thể dùng tệp CSV nến 5 phút đã đóng: `--csv ten.csv` với cột `coin,time,open,high,low,close,amount` (time là Unix giây UTC, amount là GTGD).

Báo cáo lưu ở `data/paper_research/latest.json` và được đọc trong dashboard **Backtest V11**. Không ghi kết quả vào SQLite, không thay đổi điều kiện V10. Mỗi coin đánh giá cửa sổ 1 giờ không chồng lấn, chia theo thời gian 70%/30%, dùng nến đóng trước thời điểm vào, giả lập vào ở open tiếp theo, stop trước khi cùng nến chạm cả mục tiêu và stop. Chi phí tổng giả định 0,50%, mục tiêu giá 2,2%, stop giá 1,5%, không phải giá khớp thực. So sánh baseline định kỳ với momentum, breakout, compression-breakout cho LONG/SHORT; các bộ lọc lồng nhau không phải mẫu độc lập. Báo cáo riêng train và holdout, độ phủ, tỷ lệ lời ròng, PnL TB, PF, target/stop/timeout. Không tự chọn từ holdout và không tự kích hoạt sổ.

Đây là **proxy OHLCV**, không phải backtest trọn vẹn của V10: thiếu dòng lệnh CVD, OI, spread, funding và dữ liệu quote lịch sử; vũ trụ hợp đồng hiện hành có thiên lệch sống sót. Nến thiếu bỏ cửa sổ và đếm thiếu; lỗi tải phải báo rõ. Không dùng báo cáo để suy ra xác suất thắng hoặc lợi nhuận tương lai. Để thay đổi điều kiện thật trong mô phỏng vẫn cần kiểm chứng trực tiếp mới.
