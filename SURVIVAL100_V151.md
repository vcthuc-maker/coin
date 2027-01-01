# Survival100 V15.1 — chẩn đoán và nghiên cứu dòng tiền

Chỉ mô phỏng MEXC 1x. Không gửi lệnh thật. V15.1 vẫn là engine 17, strategy_version 10; giữ nguyên sổ, lịch sử, nhóm kiểm chứng V15, khóa vốn, SL, quyền mở lệnh, phí, bộ lọc và lựa chọn coin đang dùng. **Không reset hoặc nới điều kiện** chỉ vì một mẫu nhỏ.

## Các bảng mới

- **Chẩn đoán bộ lọc:** xem cả quyết định dưới 70 điểm, ngoài trọng tâm và chờ dữ liệu; thống kê lượt rà soát trong một giờ gần nhất. Một lượt bị loại có thể có nhiều lý do. Các lý do SHORT gộp không được suy diễn thành điều kiện con. Số bản tin tự khớp là bộ đếm tích lũy của các đăng ký trọng tâm hiện tại theo cách phân loại của bộ thu; không phải số giao dịch toàn thị trường.
- **Nghiên cứu thoát dòng tiền:** mỗi dự báo V15 thực sự khớp mới sau khi cập nhật được ghi vào bảng SQLite riêng. So sánh kết quả gốc 15s với 30s, 45s, 60s trên cùng thời điểm/giá vào đã quan sát, cùng SL, phí, funding và bảo vệ lợi nhuận. Kết quả chỉ dùng nghiên cứu; không được cấp quyền thích nghi hoặc tính vào số lệnh, PnL/vốn. Chỉ so sánh cặp đã hoàn tất; báo riêng đang chờ hoặc bị thiếu dữ liệu. Nếu mất flow/báo giá, ngừng đo biến thể thay vì giả định kết quả. Tối đa 64 nghiên cứu đang chạy và 2H mỗi nghiên cứu; không gửi thêm yêu cầu API hay chiếm thêm suất focus. Lưu kết quả nghiên cứu 7 ngày, hiển thị cohort vào trong 24H.
- **Chi phí:** so sánh PnL ròng đối chứng với biến động bid/ask quan sát trước phí, trượt bổ sung và funding; spread vẫn có trong giá. Không hồi tố dữ liệu cũ.
- **Sau flow_exit:** đo biến động giá theo hướng dự báo sau 1/3/5/15 phút, chỉ giá quan sát từ mốc đến 20 giây tiếp theo. Thiếu mốc được báo riêng. Biến động đó không phải PnL bị bỏ lỡ, không phải lệnh tái vào.
- Không tự động đổi ngưỡng 15 giây; cần đủ dữ liệu độc lập và đánh giá ngoài mẫu trước khi cân nhắc chiến lược mới. Không bảo đảm tỷ lệ thắng hoặc lợi nhuận.

## Cập nhật Windows từ V15 (đã cài .venv)

Đóng dashboard, mở CMD trong đúng thư mục hiện tại có `.venv` và `data`. Tạm dừng watchdog và worker:

```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
schtasks /End /TN "PrePump-Survival100-Paper"
```

Nếu chạy worker thủ công, dùng Ctrl+C ở cửa sổ worker. Xác nhận worker đã dừng hoàn toàn. Sau khi bản cập nhật được hợp nhất lên main, tải updater:

```bat
curl.exe -fL -o UPDATE_PAPER_V151.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V151.py && .venv\Scripts\python.exe UPDATE_PAPER_V151.py
```

Updater tải code từ commit cố định, kiểm tra SHA256, kiểm thử ở thư mục tạm, khóa worker, sao lưu code và SQLite rồi mới thay file. Không xóa `data`, `.venv` hoặc đổi thư mục sổ. Chỉ tiếp tục khi thấy **UPDATE V15.1 OK**:

```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
RUN_PAPER_DASHBOARD.bat
```

Nếu worker chạy thủ công, dùng RUN_PAPER_WORKER.bat thay schtasks; chỉ chạy một worker. Dashboard mới xác nhận worker V15.1 và các bảng nghiên cứu bắt đầu thu mẫu mới. Đồng bộ web giữ nguyên cấu hình; Streamlit main cần bản cập nhật trên main mới hiển thị bảng mới.

## Kiểm thử

`python -m unittest -v test_paper_v151 test_paper_v15 test_paper_v14 test_paper_campaign test_paper_sync test_paper_cloudfile`

Các ca kiểm thử tổng hợp mô phỏng kiểm tra cặp đối chứng, không thay đổi sổ, SL cứng, mất dữ liệu, SHORT, checkpoint, và xuất bản dữ liệu giới hạn. Không phải kiểm chứng hiệu quả đầu tư.
