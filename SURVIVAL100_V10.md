# Survival100 V10 Adaptive — tự thích nghi có kiểm chứng, chỉ giả lập

Mục tiêu nghiên cứu: ≥75% kết quả ròng dương, kỳ vọng ròng dương và bảo toàn vốn. Không phải cam kết lợi nhuận, xác suất dự báo chính xác hay đạt 1 triệu USD. Từ 100 USD lên 1 triệu USD trong một năm đòi hỏi tăng gấp 10.000 lần. Không thay đổi mục tiêu thành việc gỡ lỗ, tăng vốn mỗi lệnh hay nới stop. Worker vẫn chỉ dùng dữ liệu thị trường công khai, không API key đặt lệnh, không vay, không tiền thật.

## Cơ chế tự động
- Giữ nguyên bộ chấm điểm và thoát lệnh V9.7 (LONG / SHORT, ưu tiên SHORT sau pump, spread động, hai cửa sổ dòng lệnh, phí/trượt giá/funding mô hình). V10 thêm cổng chọn lọc. Ba hồ sơ cố định Standard (điểm ≥85, spread ≤0,50%, dòng chủ động cả 2 cửa sổ ≥55%, RVOL ≥1,3), Selective (90, 0,15%, 60%, 1,5), Strict (95, 0,10%, 65%, 1,8). Các giới hạn động V9.6 vẫn bắt buộc, không dùng giới hạn hồ sơ để nới bộ lọc.
- Các nhóm độc lập: chiến lược × thị trường BULL/BEAR/MIXED. Không phân bổ vốn nếu không có phân loại. Mỗi ứng viên chỉ có một dự báo mô phỏng theo báo giá kế tiếp; hồ sơ đạt ở cả tín hiệu và báo giá mới dùng chung kết quả, không tính chúng thành các giao dịch độc lập. Không tạo lệnh thật hay kết quả hồi tố.
- Thu mẫu mới từ V10, không lấy lịch sử V9 làm bằng chứng cho cổng V10. Chọn tối đa một hồ sơ theo cận dưới Wilson, PnL trung bình và số mẫu trong giai đoạn học. Mỗi tập cần ≥40 kết quả hoàn tất, ≥5 ngày UTC, ≥8 coin; tỷ lệ PnL ròng dương ≥75%, cận dưới Wilson ≥60%, PnL TB ≥0,10 điểm %, profit factor ≥1,3 (nếu không có lệnh lỗ thì phải có lãi). Thiếu chuỗi ≤10%. PnL ròng đã trừ phí, bid/ask, trượt giá và funding mô hình. Không tính PnL =0 là thắng. Dự báo chưa khớp không có kết quả PnL; dự báo khớp rồi thiếu chuỗi được tính vào tỷ lệ thiếu. Các coin có thể tương quan, cận Wilson là mô tả thống kê, không phải bảo đảm xác suất tương lai.
- Hồ sơ được chọn phải tích lũy tập tương lai riêng, chỉ tính tín hiệu khớp sau thời điểm chọn. Chưa đạt thì chỉ nghiên cứu dự báo, không trừ tiền sổ chính. Khi đạt, chỉ phân bổ theo mức thử vốn thấp: ngân sách rủi ro 0,25% equity/lệnh trước giới hạn khác. Không tăng tự động; giới hạn 2 vị thế, tổng vốn 40%, tối đa 25% vốn/vị thế và khóa 3 lệnh lỗ liên tiếp/30 phút, stop ròng 1,2–2%, khóa sụt vốn ngày/từ đỉnh giữ nguyên. Các mức stop không đảm bảo khớp ở giá đặt khi gap.
- Tự kiểm tra mỗi 5 phút (và ngay khi đóng giao dịch sổ chính). Với ≥20 mẫu theo dõi trở đi, nếu tỷ lệ lời <75%, PnL TB ≤0, profit factor <1 hoặc tỷ lệ thiếu chuỗi >10% thì ngừng mở lệnh nhóm. Với 10 giao dịch sổ chính gần nhất trong lần kích hoạt, nếu tỷ lệ lời <75% hoặc PnL ròng USD ≤0, ngừng nhóm. Sau 30 ngày phải tái xác nhận trên tập mới. Hạ cấp về giữ tiền mặt/thu mẫu mới, nghỉ tuyển chọn tối thiểu 7 ngày; không tái sử dụng tập đã thất bại, không tự thay lại bằng hồ sơ chưa được kiểm chứng.
- Trạng thái học/kiểm chứng/đã đạt, thống kê, mốc thời gian và nhật ký được lưu cùng SQLite account. Khởi động lại/backup không xóa trạng thái. Sổ tiền, lệnh cũ và dự báo được giữ; vị thế cũ thoát theo quy tắc đã lưu, tín hiệu queued từ phiên bản cũ cần quét lại. Không trộn dự báo kiểm chứng với giao dịch ảnh hưởng số dư.
- Bản V10 đầu tiên chỉ tự chọn các điều kiện vào lệnh đã định trước; không tự viết mã, tải mã mới hoặc tự thay đổi logic thoát/rủi ro. Nếu người dùng muốn giữ mô hình: tạo tệp trống data/paper_survival/adaptive-freeze.flag (hoặc cạnh PAPER_DB tùy cấu hình). Nó dừng chọn/kích hoạt hồ sơ mới; chặn nhóm suy giảm và tái kiểm chứng an toàn vẫn hoạt động. Xóa cờ để tiếp tục tự chọn. Giao diện báo trạng thái cờ.
- Có thể cần nhiều ngày/tuần hoặc lâu hơn mới đủ mẫu, đặc biệt mỗi nhóm thị trường. Không có hạn chót mở lệnh; nếu không đạt, số dư có thể đứng yên. Kiểm thử tổng hợp chỉ xác nhận cơ chế, không chứng minh lợi nhuận.

## Cập nhật trực tiếp từ V9.4/V9.5/V9.6/V9.7 (không cần điện thoại)
Mở CMD trong thư mục coin-main hiện có. Không xóa data/.venv. Dừng watchdog nếu có:
```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
```
Dừng worker (Ctrl+C nếu chạy tay, hoặc `schtasks /End /TN "PrePump-Survival100-Paper"` nếu chạy lịch), đóng dashboard. Chạy cập nhật:
```bat
curl.exe -fL -o UPDATE_PAPER_V10.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V10.py && .venv\Scripts\python.exe UPDATE_PAPER_V10.py
```
Chỉ khi UPDATE V10 OK: chạy lại worker và dashboard theo cách cũ. Nếu chạy lịch:
```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
```
Nếu chạy tay, RUN_PAPER_WORKER.bat; sau đó RUN_PAPER_DASHBOARD.bat. Xác nhận nhãn V10 Adaptive **và heartbeat mới**; khi chưa có nhóm đạt thì không mở vị thế mới là đúng thiết kế. Website chỉ đọc dữ liệu đồng bộ, không thay worker. Updater kiểm tra SHA256, chạy test trong thư mục tạm, khóa worker, backup sổ và mã; nếu lỗi không xóa dữ liệu, gửi ảnh CMD.
