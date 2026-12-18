# Survival100 V9 · chiến lược mô phỏng đa nhóm

**Bản cập nhật mới nhất:** [V9.1 và hướng dẫn cập nhật](SURVIVAL100_V91.md). Dùng updater V9.1, không dùng lại updater V9 cũ.

Chỉ dữ liệu công khai, không đặt lệnh thật, không đòn bẩy. Giữ nguyên cơ sở dữ liệu SQLite, tài khoản 100 USD, lịch sử, khóa rủi ro, phí và trượt giá của bản trước.

- Ticker toàn bộ hợp đồng hợp lệ; phân tích chuyên sâu tối đa 18 coin. Chọn lại mỗi phút, giữ ứng viên ít nhất 4 phút trừ khi cần ưu tiên vị thế/tín hiệu đang kiểm chứng. Dành suất cho top tăng 24h và gia tốc 3/5 phút, không loại mọi coin trên +15%/24h.
- Bốn bộ điều kiện: pre-pump, tăng tốc, tiếp diễn, hồi phục. Chọn duy nhất nhóm có điểm cao nhất mỗi coin để không tính một tín hiệu thành bốn mẫu. Không dùng nến chưa đóng như nến xác nhận.
- Ứng viên từ 70 điểm có thể được kiểm chứng trên báo giá tiếp theo; từ 85 điểm khi chưa đủ 25 mẫu cùng nhóm/nhóm điểm mới được phép thử lệnh với rủi ro mô hình 0,25% vốn. Không mở lệnh nếu dữ liệu thiếu/không mới, spread rộng, giá chạy xa, khóa vốn hoặc khối lượng tối thiểu không đạt.
- Tách kết quả kiểm chứng V2 theo nhóm; mẫu V1 không dùng để cấp quyền V2. Kết quả kiểm chứng không phải xác suất đã hiệu chỉnh hoặc bảo đảm sinh lời.
- Tab Nhật ký quyết định: trọng tâm, top tăng, tăng tốc; lý do loại/chờ và lịch sử cục bộ lấy mẫu mỗi 5 phút (tối đa 10.000 hàng hoặc 7 ngày). Website chỉ xem tóm tắt nếu đã kết nối nguồn đồng bộ; đây không phải máy chủ worker.

## Cập nhật Windows hiện có

Dừng worker bằng Ctrl+C trong đúng cửa sổ worker, đóng dashboard cục bộ. Trong CMD tại thư mục coin-main:

```bat
curl.exe -fL -o UPDATE_PAPER_V9.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V9.py && .venv\Scripts\python.exe UPDATE_PAPER_V9.py
```

Updater tải riêng các tệp mã cần thiết, kiểm SHA-256, chạy kiểm thử trong thư mục tạm, kiểm tra khóa worker, sao lưu ledger và mã cũ, rồi thay mã. Không sửa `data`, `.venv`, cấu hình đồng bộ hay tác vụ Windows. Nếu báo lỗi không xóa dữ liệu; gửi ảnh lỗi.

Sau khi thấy UPDATE V9 OK, khởi động lại:

```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
RUN_PAPER_DASHBOARD.bat
```

Đợi đủ dữ liệu 3–5 phút để xác nhận tín hiệu; có thể lâu hơn nếu mạng yếu hoặc không có cơ hội đạt điều kiện. Không đảm bảo sẽ mở lệnh trong thời gian xác định.
