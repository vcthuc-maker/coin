# Survival100 V15 Adaptive — bảo vệ lợi nhuận qua rung lắc

**Chỉ mô phỏng** MEXC LONG/SHORT 1x; không có API đặt lệnh, không giao dịch thật. Engine 17, strategy_version 10, giữ ID, vốn, PnL, vị thế, forecast, lịch sử, DB và đồng bộ của sổ V13/V14. Vị thế đang mở giữ chính sách ban đầu, không thay giữa lệnh.

## Thay đổi với tín hiệu mới V15

- SL cứng theo ATR/hỗ trợ/kháng cự, **1,2–2% ròng**, cố định từ thời điểm phát tín hiệu. Khóa tài khoản, giới hạn khối lượng, đòn bẩy 1x, phí, funding, spread và điều kiện vào lệnh không nới.
- Kích hoạt bảo vệ khi đỉnh PnL ròng đạt +1,5%. Không có TP cố định. Khoảng giảm cho phép theo ATR lúc phát tín hiệu: clamp(2,5 × ATR%, 1,5–2,5 điểm %). Sàn cứng = max(+0,15%, 35% đỉnh PnL nếu đỉnh ≥2,2%). Sàn mềm = max(sàn cứng, đỉnh − khoảng giảm). Sàn không hạ khi đỉnh tăng.
- Nếu PnL chạm sàn mềm, dữ liệu dòng lệnh mạnh hoặc trung tính và bid/ask mới: theo dõi ít nhất 15 giây trên tối thiểu hai báo giá riêng. Hồi lên trên sàn mềm trước khi xác nhận thì xóa bộ đếm. Đủ thời gian và chưa hồi thì thoát.
- Sàn cứng, SL cứng, khóa tài khoản, yếu/mất xác nhận tại sàn mềm hoặc gián đoạn báo giá trong lúc xác nhận: thoát ở báo giá hợp lệ quan sát tiếp theo, không đợi 15 giây. Logic xác nhận dòng tiền yếu cũ vẫn hoạt động độc lập. Không đảm bảo giá thực tế bằng sàn/SL; gap có thể vượt ngưỡng.
- Sau lệnh V15 đã chốt có lãi vì bảo vệ lợi nhuận/dòng tiền yếu, cho cơ hội tái vào cùng phía trong 30 phút: chờ tối thiểu 60 giây, điểm ≥85, phục hồi giá ≥0,35% theo đúng hướng, động lượng/dòng tiền xác nhận lại trên hai cửa sổ, không có forecast khác đang mở/chờ. Kiểm tra lại báo giá tiếp theo; tối đa một lần tái thử nhanh cho mỗi chuỗi. Giữ nguyên khóa rủi ro, bộ lọc 70+, spread, hạn mức vị thế và quyền thích nghi. Không mua đuổi vô điều kiện. Tín hiệu cắt lỗ cũ giữ quy tắc cũ.
- Dashboard hiển thị SL, hai sàn, giây theo dõi rung lắc; thống kê mốc quan sát 15/30/60/120 phút sau chốt bảo vệ (đảo dấu SHORT). Giá đi tiếp thuận hướng ≥0,35% chỉ là chỉ số mô tả trên các lệnh hiển thị có dữ liệu, không phải lợi nhuận giả định.
- Ví dụ giả lập: đỉnh +5%, ATR 0,8% cho sàn mềm +3%, sàn cứng +1,75%. Nếu lãi rung về +2,9% rồi phục hồi trên +3% trước xác nhận, có thể giữ; sàn cứng hoặc mất xác nhận vẫn thoát. Đây là giả thuyết kỹ thuật, không chứng minh V15 tốt hơn V14.

## Kiểm chứng không trộn phiên bản

Chính sách thoát thay đổi nên cohort engine 17 bắt đầu riêng; lưu trạng thái V14 và toàn bộ sổ, không hồi tố, không dùng quyền mở lệnh của V14 cho V15. Giữ quy tắc kiểm chứng V14: rà soát 1H; tập học và tập tương lai riêng, mỗi tập ≥60 mẫu / 12 coin / 4 block giờ có mẫu; chuẩn PnL, Wilson, PF, stress chi phí và đối chứng giữ nguyên. Chưa qua cổng V15 thì chỉ thu tín hiệu; không có cam kết khi nào phát sinh lệnh. Các vị thế V14 đang giữ tiếp tục quản lý bằng chính sách cũ.

## Cập nhật Windows tại chỗ từ V14

Đóng dashboard. Mở CMD trong thư mục cài đặt hiện tại (có .venv và data). Dừng watchdog/worker:

```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
schtasks /End /TN "PrePump-Survival100-Paper"
```

Nếu chạy worker thủ công, dừng Ctrl+C và xác nhận worker đã dừng. Sau đó:

```bat
curl.exe -fL -o UPDATE_PAPER_V15.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V15.py && .venv\Scripts\python.exe UPDATE_PAPER_V15.py
```

Updater tải từ commit cố định và đối chiếu SHA256; chạy kiểm thử trong thư mục tạm, giữ khóa worker, sao lưu ledger + code trước khi thay. Nếu báo lỗi, không xóa data hoặc .venv. Chỉ tiếp tục khi báo **UPDATE V15 OK**:

```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
RUN_PAPER_DASHBOARD.bat
```

Nếu chạy thủ công, dùng RUN_PAPER_WORKER.bat thay lệnh schtasks; chỉ chạy một worker. Kiểm tra dashboard báo V15, heartbeat mới, ID/ngày bắt đầu sổ và vốn không đổi do việc cập nhật. GitHub không tự cài lên Windows; Streamlit web chỉ đọc snapshot đã đồng bộ.

Kiểm thử tổng hợp: `python -m unittest -v test_paper_v15 test_paper_v14 test_paper_v13 test_paper_campaign`.
