# Survival100 V12.1 — MEXC: chuẩn kiểm chứng 70%

Bản cập nhật nhanh trên nền V12, chỉ cho tài khoản mô phỏng MEXC. Tỷ lệ PnL dương yêu cầu 70% (cũ 75%), cận dưới Wilson 95% yêu cầu 54% (cũ 60%). Ví dụ 28/40 mẫu có lãi có cận dưới khoảng 54,57%: đủ **hai** điều kiện này, nhưng vẫn phải qua tất cả điều kiện khác. Không phải cam kết tỷ lệ thắng thực tế, không phải mục tiêu lợi nhuận 70%.

Không thay đổi 40 mẫu học + 40 mẫu tương lai độc lập, mỗi tập >=5 ngày và >=8 coin; PnL ròng TB >=0,10%; profit factor >=1,3 (trường hợp không có lỗ thì cần PnL dương); thiếu chuỗi <=10%; giới hạn vốn, vị thế, stop, phí và khớp báo giá giữ nguyên. Sổ giả lập và kiểm tra suy giảm sử dụng chuẩn 70%. Worker tự đánh giá lại nhóm một lần dưới chuẩn mới; các nhóm đã bị loại không được hồi sinh bằng mẫu kiểm chứng đã thất bại. Tất cả mẫu cũ giữ nguyên phiên bản. Giữ 8 bộ lọc, nghiên cứu lịch sử MEXC 30 ngày, không giao dịch tiền thật.

V12.1 cũng sửa tiêu đề bị nhầm, đồng bộ web chuyển sang bản tóm tắt rút gọn khi quá dung lượng (không xóa dữ liệu cục bộ), ghi rõ loại lỗi đồng bộ trong worker.log; đổi tên thống kê lịch sử mới từ `mean_next_day_pct` thành `mean_target_day_return_pct` cho đúng nghĩa. Báo cáo lịch sử đã có không bị xóa, bản nghiên cứu kế tiếp có trường mới. Không khẳng định lỗi đồng bộ trên máy cụ thể sẽ hết; cần kiểm tra heartbeat và log sau cập nhật.

## Cập nhật Windows (giữ nguyên dữ liệu V12)

1. Dừng worker và đóng dashboard. Nếu chạy thủ công, Ctrl+C cửa sổ worker. Mở CMD tại thư mục `coin-main` đang sử dụng.
2. Chạy:

```bat
schtasks /End /TN "PrePump-Survival100-Paper"
curl.exe -fL -o UPDATE_PAPER_V121.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V121.py
.venv\Scripts\python.exe UPDATE_PAPER_V121.py
```

Nếu Scheduled Task không tồn tại, dừng cửa sổ worker thủ công rồi chạy hai lệnh sau. Nếu updater báo task còn chạy hoặc ổ đĩa thiếu chỗ, dừng task hoặc giải phóng chỗ; không xóa DB, .venv, thư mục data.

Chỉ khởi động sau khi hiện **UPDATE V12.1 OK**.

```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
RUN_PAPER_DASHBOARD.bat
```

Hoặc chạy RUN_PAPER_WORKER.bat theo cách cũ. Kiểm tra localhost: **V12.1 Research — tiến độ thu mẫu**, heartbeat mới, **Mục tiêu PnL dương 70%**. Nếu website vẫn hiển thị 75%, đó có thể là snapshot worker cũ; xác nhận bản Windows trước. Bản web không tự cập nhật worker.

Đây là bản điều chỉnh nhanh 70%, không bao gồm toàn bộ bộ nghiên cứu V13 đa khung thời gian/RSI/MACD. Không tự sửa mã nguồn và không đảm bảo lợi nhuận.
