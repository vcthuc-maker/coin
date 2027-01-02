# Survival100 V15.2 — tăng tốc thu mẫu kiểm chứng

Chỉ mô phỏng MEXC 1x. Không có API đặt lệnh thật. Giữ engine 17, strategy_version 10, sổ, vốn, chính sách thoát, phí, SL và dữ liệu cũ. Không cộng lại mẫu đã đo.

## Mở rộng có kiểm soát

- Worker bật V15.2 mặc định. Mẫu chuẩn V15 được ưu tiên và dùng tiêu chuẩn cũ. Mẫu gần đạt được xếp vào luồng mở rộng, điểm nghiên cứu từ 50; RVOL cơ sở từ 1,0 (so với 1,3; riêng LONG pump vẫn giữ 1,8). Quan sát dòng lệnh 180 giây vẫn bắt buộc, số giao dịch từ 10 thay vì 20 và GTGD từ 750 thay vì 1.500 USDT. Các ngưỡng dòng lệnh LONG/SHORT được nới về cùng hướng; không chấp nhận dòng lệnh suy yếu/thiếu hoặc mâu thuẫn. Hai cửa sổ 60 giây phải thực sự có ít nhất ba giao dịch mỗi cửa và tỷ lệ chủ động theo phía ≥50% cả hai. Không thay thế dữ liệu mất bằng số 0.
- Giữ bộ lọc thanh khoản tối thiểu, spread động, funding, OI (khi vốn đã áp dụng điều kiện OI), chống panic, cấu trúc giá, độ mới dữ liệu, báo giá tiếp theo (20s) và giới hạn lệch giá 0,45%. Không tái vào lệnh nhanh bằng tín hiệu nới lỏng.
- Giữ tổng giới hạn dự báo động 8–20 của V15. Tối đa 8 mẫu đang đo mở rộng và không quá nửa suất; ưu tiên mẫu chuẩn trước, không tăng yêu cầu API. Không trùng dự báo đang đo một coin và không tạo mẫu mở rộng lặp trong cùng giờ; bộ kiểm chứng tiếp tục khử trùng theo coin/giờ.
- Tập mở rộng có nhãn riêng (sampling_revision 1): so sánh các hồ sơ động lượng, dòng lệnh, thanh khoản với baseline mở rộng cùng thời kỳ. Mẫu mở rộng không được tính vào báo cáo hồ sơ chuẩn V15, và mẫu V15 cũ không được dùng để cấp quyền cho hồ sơ mới. Baseline chỉ là đối chứng.
- Từng nhóm chiến lược/trạng thái thị trường được rà soát mỗi 15 phút thay vì 1 giờ khi bật V15.2. Cổng cấp quyền thử vẫn cần **hai tập độc lập**, học và tương lai, mỗi tập ≥60 mẫu / ≥12 coin / ≥4 block giờ, tỷ lệ lãi ≥70%, Wilson, lợi nhuận ròng, PF, stress chi phí, đối chứng như V15. Chỉ hồ sơ đã đạt mới được phép mở lệnh giả lập rủi ro thấp; khi mẫu tương lai không đạt, nhóm quay lại thu mẫu; khi kết quả thực thi suy giảm, khóa nhóm theo quy tắc V15.
- Giữ nguyên giới hạn 2 vị thế, rủi ro, khóa vốn, cắt lỗ, bảo vệ lợi nhuận, trượt giá và funding. Các vị thế đang mở không đổi chính sách. Không cam kết đạt ngưỡng hoặc thời điểm mở lệnh.
- Dashboard hiện số mẫu mở rộng 24H, đang đo, đã đo, lãi/lỗ và tên hồ sơ đang kiểm chứng. Tổng dự báo V15 bao gồm mẫu mở rộng; số mẫu đủ chuẩn mỗi hồ sơ vẫn được tách riêng. Nghiên cứu thoát dòng tiền V15.1 giữ tập gốc không trộn mẫu mở rộng.

## Cập nhật Windows tại chỗ từ V15.1 (hoặc V15)

Đóng dashboard. Mở CMD trong thư mục cài đặt có `.venv` và `data`. Dừng watchdog và worker:

```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
schtasks /End /TN "PrePump-Survival100-Paper"
```

Nếu chạy thủ công, dừng worker bằng Ctrl+C. Xác nhận worker dừng hoàn toàn. Sau khi bản cập nhật được hợp nhất lên main:

```bat
curl.exe -fL -o UPDATE_PAPER_V152.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V152.py && .venv\Scripts\python.exe UPDATE_PAPER_V152.py
```

Updater tải code từ commit cố định, đối chiếu SHA256, kiểm thử ở thư mục tạm, khóa worker và sao lưu SQLite + code trước khi thay. Không xóa `data` hoặc `.venv`. Chỉ tiếp tục khi có **UPDATE V15.2 OK**:

```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
RUN_PAPER_DASHBOARD.bat
```

Nếu chạy thủ công, dùng RUN_PAPER_WORKER.bat thay schtasks, chỉ một worker. Kiểm tra dashboard có mục V15.2 mở rộng mẫu và heartbeat mới. Vốn, ID sổ và lịch sử không đổi do việc cập nhật.

## Thu hẹp lại khi cần

Tạo file rỗng `wide-sampling-off.flag` trong cùng thư mục với account.sqlite3 (thường là data/paper_survival). Worker tự đọc ở vòng sau, ngừng xếp mẫu mở rộng và ngừng cấp quyền cho hồ sơ mở rộng. Dự báo đang chờ không khớp mới; dự báo và vị thế đang giữ tiếp tục được quản lý; lịch sử không xóa. Xóa flag để bật lại. Nếu trước đó đã có hồ sơ mở rộng active, khi bật lại phải kiểm chứng lại, không tự khôi phục quyền cũ.

```bat
type nul > data\paper_survival\wide-sampling-off.flag
rem Bat lai:
del data\paper_survival\wide-sampling-off.flag
```

## Kiểm thử

`python -m unittest -v test_paper_v152 test_paper_v151 test_paper_v15 test_paper_v14 test_paper_v13 test_paper_campaign`

Ca kiểm thử tổng hợp xác minh LONG/SHORT mở rộng, giữ luồng chuẩn, không mở giả lập trước khi kiểm chứng tương lai, chống trùng, opt-out, giới hạn suất, đồng bộ, và loại hồ sơ không đạt. Không phải kết quả thực tế hoặc kiểm chứng hiệu quả đầu tư.
