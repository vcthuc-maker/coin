# Survival100 V13 — Adaptive Price Action & Local Guard

> **Bản hiện hành:** [V13 độc lập — mở sổ 100 USD mới](SURVIVAL100_V13_INDEPENDENT.md). Các lệnh cập nhật bên dưới lưu cho lịch sử, không dùng để hạ cấp.

Worker engine_revision=15, strategy_version=10, adaptive revision=1. Chỉ mô phỏng LONG/SHORT 1x, vốn giả định $100, không giao dịch thật, không API key đặt lệnh, không tự sửa mã nguồn. Không reset sổ SQLite, vị thế, forecast, lịch sử, mẫu cũ hay cấu hình cloud. Giữ bộ lọc và giới hạn rủi ro V12.1, bao gồm mục tiêu PnL dương 70%, Wilson 54%, PF >=1,3, drawdown, phí, stop, kích thước vị thế và cổng dữ liệu.

## Cập nhật Windows một lần (từ V12.1)

Đóng dashboard; dừng worker thực sự. Nếu đang dùng watchdog thì tạm ngưng watchdog trước để không tự chạy lại worker khi đang cập nhật.

```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
schtasks /End /TN "PrePump-Survival100-Paper"
curl.exe -fL -o UPDATE_PAPER_V13.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V13.py
.venv\Scripts\python.exe UPDATE_PAPER_V13.py
```

Nếu chạy worker thủ công thì Ctrl+C. Cài đặt tại thư mục coin-main hiện tại; không giải nén đè hay xóa data, .venv hoặc DB. Updater xác minh SHA256, chạy tests trong thư mục tạm, lấy khóa worker, backup SQLite/mã, rollback tệp mã nếu thay thế lỗi. Chỉ làm tiếp khi hiện **UPDATE V13 OK**.

```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
RUN_PAPER_DASHBOARD.bat
```

Nếu không dùng task, mở RUN_PAPER_WORKER.bat rồi RUN_PAPER_DASHBOARD.bat. Kiểm tra V13 Research, heartbeat mới và báo cáo radar. GitHub/website cập nhật không tự thay mã hay khởi động worker trên máy Windows. Giữ backup trước khi nâng cấp.

## Những gì thay đổi

- **Radar cục bộ:** tận dụng bản ticker REST toàn thị trường mà worker đã tải khoảng mỗi 15 giây, không gọi thêm API. Chỉ có giá quan sát thật và so mốc gần với 1M/3M/5M/15M/60M trong dung sai; báo số cặp đủ mốc, khoảng cách snapshot và độ cũ. Không nội suy, không biến ticker thành nến hay xác suất. RAM giữ tối đa 300 snapshot / 70 phút; khởi động lại phải làm nóng (khoảng 5 phút để đủ mốc 5M, 60 phút để đủ mốc 60M nếu kết nối ổn định). Các cặp thiếu không bị gán giá 0. Lịch GitHub Actions tiếp tục dùng cho lưu trữ công khai, không phải feed realtime.
- **4 challenger Price Action:** cùng lần tải nến 1M hiện tại lấy tối đa khoảng 370 phút thay vì 70; vẫn chỉ dùng 65 nến đã đóng cho các đặc trưng V12.1. V13 gộp nến UTC 5M/15M/1H hoàn chỉnh, không dùng nến đang mở, bỏ qua dữ liệu thiếu. Bốn bộ lọc cố định: động lượng thuận 1H/15M (cấu trúc high/low), breakout 5M có RVOL, phá vỡ ngược xu hướng thất bại (wick vượt biên rồi đóng trở lại), hồi yếu + nến tiếp diễn. Đây là các giả thuyết định lượng, không suy diễn tâm lý của từng trader. Chỉ dán nhãn cùng dự báo có cổng gốc >=85+ và khi tái xác nhận ở báo giá kế tiếp; không hồi tố V12.1. Nếu không đủ lịch sử 1H vẫn chạy logic V12.1.
- **Challenger tự kiểm chứng theo chiến lược × trạng thái thị trường:** nghiên cứu song song bộ lọc mới và bộ lọc đang chạy; không buộc dừng bộ lọc đang chạy để học. Chọn chỉ trên cohort học; cohort tương lai bắt đầu sau thời điểm chọn, không dùng lại mẫu học. Mỗi cohort mới >=60 dự báo đã đo, >=10 ngày UTC, >=12 coin, >=20 block giờ; vẫn giữ toàn bộ chuẩn 70%, Wilson, PnL, PF, censor của V12.1. Thêm stress chi phí +0,15 điểm % mỗi giao dịch, trung bình theo ngày và >=60% ngày có kỳ vọng dương sau stress, vượt standard cùng giai đoạn >=0,10 điểm %. Nếu có bộ lọc incumbent đang active, challenger phải vượt PnL trung bình của incumbent trên cùng giai đoạn tương lai với đủ mẫu, ngày, coin, censor. Dữ liệu theo ngày/giờ và coin vẫn tương quan, không coi số mẫu là độc lập. Các ngưỡng là giả định nghiên cứu được khóa, không phải cam kết. Nếu không đạt hoặc hết hạn 30 ngày, thu cohort hoàn toàn mới sau thời gian nghỉ; không tự nới chuẩn hay tự sửa code. Sau khi kích hoạt tiếp tục giám sát thực nghiệm và tái xác nhận theo cơ chế cũ, stress âm sẽ khóa V13.
- **Pump AI V4** tiếp tục là nghiên cứu xác suất sự kiện tăng giá, không được biến thành xác suất lợi nhuận hoặc cho phép vào lệnh; kết quả lịch sử 30 ngày và sổ mô phỏng vẫn tách riêng. Chưa có evidence đầy đủ về hiệu quả V13 trên dữ liệu tương lai.
- Điều chỉnh này không phải thực thi các công thức bí mật của chuyên gia, không bảo đảm tỷ lệ thắng hoặc lợi nhuận. Test tổng hợp kiểm tra logic, không chứng minh hiệu quả. Thời gian thu đủ mẫu tùy thị trường; nếu không đạt thì không kích hoạt.

## Tài liệu tham khảo và phạm vi áp dụng
- Moskowitz, Ooi & Pedersen, *Time Series Momentum* (2012): https://doi.org/10.1016/j.jfineco.2011.11.003 — giả thuyết động lượng, phạm vi nghiên cứu dài hơn nhiều so với coin 5M; không suy ra hiệu quả intraday.
- Hurst, Ooi & Pedersen, *A Century of Evidence on Trend-Following Investing* (2017): https://www.aqr.com/Insights/Research/Journal-Article/A-Century-of-Evidence-on-Trend-Following-Investing — theo xu hướng là điểm xuất phát nghiên cứu, không phải tín hiệu chắc thắng.
- Bailey và cộng sự, *The Probability of Backtest Overfitting*: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2326253 — hạn chế số bộ lọc, giữ holdout tương lai, không tối ưu lại tập đã thất bại.
- Andrew W. Lo, *The Adaptive Markets Hypothesis* (2004): https://www.mit.edu/~alo/Papers/JPM2004.pdf — sử dụng nhóm trạng thái thị trường và kiểm chứng lại. Không suy diễn rằng regime gate tự nó có lợi thế.
- GitHub, *Events that trigger workflows*: https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule — cron có thể trễ hoặc bị bỏ; không giao realtime bằng cron.
