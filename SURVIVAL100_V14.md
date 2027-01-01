# Survival100 V14 Adaptive — nâng cấp từ V13 độc lập

**Chỉ mô phỏng**, MEXC LONG/SHORT 1x, không API key đặt lệnh, không giao dịch thật. Engine 16; giữ strategy_version 10 và ID sổ V13 độc lập. Không reset vốn, vị thế, PnL, lịch sử, forecast, DB hay cấu hình đồng bộ.

## Chu kỳ hoạt động và quyền thử

- Worker vẫn nhận ticker công khai khoảng 15 giây và quét/giám sát liên tục; radar và nhật ký 5M hiện hữu không bị giảm tần suất. Không dùng GitHub Actions cron để đặt lệnh.
- Mỗi giờ UTC, rà soát chọn/kiểm chứng challenger Price Action của từng nhóm chiến lược × BULL/BEAR/MIXED. Giám sát an toàn, báo giá, vị thế và giới hạn rủi ro vẫn nhanh như V13 (review 5 phút hoặc khi đóng lệnh).
- Điểm ứng viên **70+** cho bộ lọc cơ sở, cả lúc phát tín hiệu và lúc xác nhận báo giá kế tiếp. Không nới spread, dòng lệnh, RVOL, thanh khoản, tiêu chí cấu trúc, stop, khối lượng, khóa sụt vốn hay xác nhận đặc biệt khi thử lại sau stop. Giữ Price Action từ 4 nến 1H đã đóng/15M/5M; không thêm dữ liệu 4H giả.
- Chọn trên tập học; sau đó dùng **cohort tương lai riêng**. Mỗi tập tối thiểu 60 mẫu hợp lệ, 12 coin, 4 block giờ UTC có mẫu (thay cho 10 ngày và 20 block cũ); chỉ mẫu đầu tiên của mỗi coin/block được tính trong một nhóm. Không có thời gian chờ theo ngày. Không đảm bảo đạt chuẩn trong 1H/4H.
- Giữ tỷ lệ PnL dương >=70%, Wilson >=54%, mean >=0,10 điểm %, PF >=1,3, censor <=10%, stress chi phí +0,15 điểm %, trung bình PnL theo block giờ dương sau stress, >=60% block có kỳ vọng dương sau stress và lợi thế >=0,10 điểm % so với baseline 70+ cùng giai đoạn.
- Chỉ thử vốn thấp nếu challenger đã qua cả hai tập. Nếu không vượt incumbent, giữ hồ sơ cũ; nếu hồ sơ hoạt động suy giảm, khóa quyền và thu cohort mới. Sau thất bại, chờ ít nhất 1H trước khi chọn lại, không dùng lại holdout thất bại. Không tự sửa mã nguồn hoặc tự hạ điều kiện. Đây là chọn lọc giữa bốn hồ sơ định trước, không phải tối ưu vô hạn trọng số.
- Tách dữ liệu engine 15 (85+) khỏi cohort engine 16 (70+). Giữ lịch sử mẫu/ledger V13 và trạng thái nghiên cứu cũ; không dùng sai cohort để cấp quyền 70+. Các vị thế đang mở giữ quy tắc thoát lệnh cũ; tín hiệu chờ của engine cũ không được mở lệnh mới.
- Dashboard thêm thời điểm rà soát, block giờ / 4, danh sách 70+, kết quả trong cửa sổ 1H/4H/24H. Các cửa sổ là thống kê forecast đã kết thúc, không phải ba forecast có thời hạn giữ lệnh, không cộng chúng lại làm số mẫu độc lập.
- 4 block giờ, 70 điểm và 1H là giả thuyết kỹ thuật thử nghiệm. Kiểm thử tổng hợp không chứng minh khả năng sinh lời, độc lập thống kê hay hiệu quả hơn V13.

## Cập nhật Windows (chỉ từ sổ V13 độc lập)

Đóng dashboard. Mở CMD trong đúng thư mục đang chạy (có .venv và data). Dừng worker và watchdog nếu dùng:

```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
schtasks /End /TN "PrePump-Survival100-Paper"
```

Nếu worker chạy thủ công, dừng bằng Ctrl+C. Chỉ tiếp tục sau khi worker thực sự dừng.

```bat
curl.exe -fL -o UPDATE_PAPER_V14.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V14.py && .venv\Scripts\python.exe UPDATE_PAPER_V14.py
```

Updater xác minh SHA256 của bộ mã đã kiểm thử, kiểm tra sổ V13 độc lập, chạy tests trong thư mục tạm, lấy khóa worker và backup ledger/mã trước khi thay. Nếu có lỗi, không xóa DB hoặc .venv. Chỉ khởi động lại khi báo **UPDATE V14 OK**.

```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
RUN_PAPER_DASHBOARD.bat
```

Nếu dùng worker thủ công, chạy RUN_PAPER_WORKER.bat và RUN_PAPER_DASHBOARD.bat; không chạy hai worker. Kiểm tra dashboard localhost hiển thị worker V14, heartbeat mới, ID/bắt đầu sổ không đổi và tiến độ block giờ.
Cập nhật GitHub **không** tự cài mã mới lên Windows. Web Streamlit chỉ đọc snapshot đã đồng bộ.

Kiểm thử: `python -m unittest -v test_paper_v14 test_paper_v13 test_paper_campaign`.
