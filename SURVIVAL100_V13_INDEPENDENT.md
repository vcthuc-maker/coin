# Survival100 V13 — Tài khoản mô phỏng độc lập

Bản này tách sổ đánh giá V13 khỏi toàn bộ sổ và chỉ số trước đó. Chỉ mô phỏng MEXC LONG/SHORT 1x bằng vốn giả định $100, không API key giao dịch, không gửi lệnh thật. Worker tự nghiên cứu và thử lệnh khi **đủ tất cả cổng V13**.

## Cập nhật máy Windows đang chạy V13

Đóng dashboard. Mở CMD tại đúng thư mục `coin-main` đang sử dụng (có `.venv`, `data`). Dừng worker; dừng luôn watchdog nếu đã cài.

```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
schtasks /End /TN "PrePump-Survival100-Paper"
```

Nếu worker chạy thủ công, Ctrl+C tại cửa sổ worker. Nếu task không tồn tại, chỉ tiếp tục khi worker thực sự dừng.

```bat
curl.exe -fL -o UPDATE_PAPER_V13_INDEPENDENT.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V13_INDEPENDENT.py && .venv\Scripts\python.exe UPDATE_PAPER_V13_INDEPENDENT.py
```

Updater kiểm tra SHA256, chạy bài kiểm thử trong thư mục tạm, lấy khóa worker, sao lưu SQLite và mã trước khi thay. Nếu báo lỗi, **không xóa dữ liệu**, kiểm tra thông báo và gửi log. Chỉ tiếp tục nếu có dòng **UPDATE V13 INDEPENDENT OK**.

Nếu dùng Scheduled Task, chạy:

```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
RUN_PAPER_DASHBOARD.bat
```

Nếu chạy thủ công, mở một cửa sổ `RUN_PAPER_WORKER.bat` rồi mở `RUN_PAPER_DASHBOARD.bat`. Không chạy đồng thời hai worker. Dashboard tại http://127.0.0.1:8501/ chỉ đọc; cập nhật GitHub không tự cài mã lên máy Windows hay tự chạy worker.

## Sổ đánh giá

- **Lần chạy đầu tiên:** kiểm tra đồng bộ hiện có, sao lưu SQLite đầy đủ vào `data/paper_survival/archive/pre-v13-*.sqlite3`, xác minh quick_check, rồi tạo sổ mới trong giao dịch SQLite. Vốn ảo $100, lãi/lỗ/phí/funding về 0, không vị thế và không lệnh thuộc sổ cũ. Nếu dùng biến môi trường PAPER_DB, thư mục archive nằm cạnh DB đó. Nếu có vị thế mô phỏng cũ, chúng chỉ được lưu trong bản sao và không quyết toán bằng giá giả. Không xóa backup cũ. **Các lần khởi động tiếp theo không reset lại.**
- Giữ mẫu dự báo có nhãn bộ thu V13 (engine 15) hợp lệ, kể cả thiếu chuỗi hợp lệ để tính tỷ lệ censor. Dự báo đang mở lúc reset được đánh dấu thiếu chuỗi, không thể mở lệnh sau reset; mẫu chờ giá cũ không đưa sang. Các dấu đã giao dịch trước đó không được tính vào sổ mới.
- Chỉ bốn hồ sơ Price Action V13 có thể được cấp quyền thử; dữ liệu từ những bản thu cũ không tham gia chọn/kiểm chứng. Bộ lọc tiêu chuẩn vẫn là đối chứng trên mẫu V13 cùng giai đoạn, không được tự mở lệnh. Giữ thời điểm chọn cohort V13 nếu xác minh được. Không tái sử dụng holdout đã thất bại.
- Hồ sơ V13 đã kích hoạt chỉ được giữ khi còn hiệu lực và có kết quả học/kiểm chứng đủ chuẩn, kiểm tra lại được cohort tương lai. Nếu thiếu bằng chứng, tiếp tục học và kiểm chứng mới, không ép mở lệnh.
- Giữ cổng V13: tối thiểu 60 mẫu học và 60 mẫu tương lai, mỗi tập 10 ngày UTC, 12 coin, 20 block giờ, 70% PnL dương, Wilson >=54%, PF >=1,3, thiếu chuỗi <=10%, stress chi phí +0,15 điểm %, đối chứng cùng giai đoạn. Giữ xác nhận báo giá kế tiếp, spread, khối lượng hợp đồng, tối đa 2 vị thế, giới hạn risk và stop, khóa sụt vốn/ngày. Không cam kết tỷ lệ thắng hay lợi nhuận.
- Đồng bộ giữ URL/tệp public hiện có. Cho phép chuyển duy nhất từ ID tài khoản ngay trước reset nếu snapshot không mới hơn DB đã lưu; tài khoản khác/snapshot mới hơn bị từ chối. Bản SQLite cũ vẫn ở archive và backup updater. Không chia sẻ file DB, thư mục archive hay token.
- Dashboard gọn chỉ hiển thị sổ V13 độc lập, equity, PnL, tỷ lệ thắng, radar, vị thế, tín hiệu, tiến độ cohort và lịch sử lệnh. Web chờ bản đồng bộ V13 độc lập thay vì hiển thị lại sổ cũ; công cụ nghiên cứu thị trường khác ở màn hình riêng.

## Kiểm tra sau cập nhật

Mở localhost; xem tiêu đề Survival100 · V13, thời điểm bắt đầu sổ, equity $100 (trừ khi worker đã mở lệnh theo cổng hợp lệ), lịch sử giao dịch mới và heartbeat. Khi chưa đủ cohort, dashboard ghi rõ đang kiểm chứng. Không khởi động lại liên tục vì radar và dòng lệnh phải làm nóng. Nếu worker bị chặn do cloud/backup xung đột, giữ dữ liệu và gửi `data/paper_survival/worker.log`.

Kiểm thử: `python -m unittest -v test_paper_v13 test_paper_campaign`. Đây là kiểm thử logic, không chứng minh hiệu quả giao dịch.
