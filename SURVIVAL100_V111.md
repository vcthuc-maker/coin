# Survival100 V11.1 Research — tối ưu chất lượng và tốc độ thu mẫu

Bản cập nhật tổng hợp trên V11. **Engine revision 12 / V11.1**, strategy_version=10, adaptive revision=1. Chỉ chạy mô phỏng, không API key giao dịch, không đặt lệnh thật. Không reset số dư, vị thế, lịch sử, dữ liệu cũ hay tiêu chuẩn V10.

## Sửa điểm nghẽn

- Chia lý do từ chối deal MEXC theo thiếu quy mô hợp đồng, cấu trúc/trường sai, tự khớp M=1, cờ M không hợp lệ, thời gian tương lai/trước đăng ký/quá trễ, trùng lặp. Vẫn chỉ dùng M=2 với dữ liệu hợp lệ; không biến deal tự khớp thành dòng mua/bán. Tham chiếu [MEXC Futures WS Deal](https://www.mexc.com/api-docs/futures/websocket-api/deal). Bộ đếm cục bộ không phải tổng 24h, reset khi buffer đăng ký lại.
- Tách chất lượng dòng lệnh khỏi kết nối chung: giữ coin đã làm nóng và đủ thanh khoản, dùng dữ liệu mới có ≥20 deal, ≥1.500 USDT, spread ≤0,5% để ưu tiên slot. Tránh chọn mới coin đang có spread vượt trần, dành một phần slot phát hiện mới theo biến động LONG/SHORT và một phần cho nhóm thanh khoản. Không bỏ coin có lệnh/forecast đang chạy.
- Sau dwell tối thiểu 7 phút và hai quan sát cách 60s không đạt chất lượng (đã có ít nhất 3 phút đăng ký), coin kém được tạm nhường suất 12 phút; không blacklist vĩnh viễn. Thay dần tối đa 3 slot khi giới hạn ổn định; tăng công suất/pin có thể cần slot bổ sung. Mất kết nối không phải lý do phạt riêng coin. Nếu thiếu lựa chọn tốt hơn, giữ slot cũ cho tới vòng tiếp theo. Trạng thái lập lịch trong RAM, không sửa hồ sơ V10.
- Khi WS/REST và nến tốt nhưng dòng lệnh thưa, giữ tải thận trọng tối đa 24 thay vì chỉ giảm tải. Hạ tải nếu lỗi kết nối/candle; tăng dần 8 đến tối đa 40 khi đủ chất lượng. Tính độ phủ chỉ cho focus hiện tại, không cộng coin vừa bị xoay. Pacing REST, backoff 429, trần 20 forecast và 2 vị thế mô phỏng không đổi.
- Tách nguyên nhân miss ở báo giá kế tiếp: timeout giá, thiếu dữ liệu, spread, giá lệch hoặc cả hai, mất xác nhận, mất xác nhận hồi phục. Giữ y hệt giới hạn 20 giây, 0,45% và spread động, kiểm chứng giá kế tiếp và cách mô phỏng giá vào/ra. Bản ghi cũ gộp spread/giá vẫn ghi là gộp, không suy đoán lại.
- Nhãn bộ thu V11.1 cho tín hiệu mới, riêng báo cáo 24h gồm phát, đang chờ, kết quả, lãi/lỗ ròng/hòa, PnL trung bình, PF, số có hồ sơ V10 khi khớp, bỏ lỡ và chiến lược. Chỉ mẫu hoàn tất có return mới được tính PnL. Không xem miss là thua; không hồi tố nhãn cũ. Chất lượng mẫu còn phụ thuộc vào điều kiện thị trường, phân bố coin và sự tương quan; không đảm bảo tỷ lệ thắng hoặc lợi nhuận. Mẫu có hồ sơ khi khớp chưa chắc thuộc cohort đang xét.

*Quyết định kỹ thuật:* Giữ cố định các cổng V10 (hồ sơ 85/90/95, 40 mẫu học + 40 mẫu kiểm chứng tương lai, đủ ngày/coin, tiêu chí PnL, PF, Wilson). Việc ưu tiên feed ảnh hưởng phân bố coin nên theo dõi riêng bộ thu trước/sau. Không dùng backtest OHLCV thay cho kiểm chứng thực tế và không hạ chuẩn để tăng số mẫu.

## Cập nhật tại máy Windows (V10/V11, không cài lại)

Mở CMD trong thư mục coin-main đang hoạt động (có `.venv`, `data`). Đóng dashboard. Dừng watchdog nếu có và worker trước khi cập nhật:

```bat
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
schtasks /End /TN "PrePump-Survival100-Paper"
```

Nếu chạy worker thủ công, Ctrl+C trong cửa sổ worker. Nếu task không tồn tại, chỉ tiếp tục khi worker thực sự dừng.

```bat
curl.exe -fL -o UPDATE_PAPER_V111.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V111.py && .venv\Scripts\python.exe UPDATE_PAPER_V111.py
```

Updater kiểm tra SHA256 từng tệp, chạy kiểm thử trong thư mục tạm với dữ liệu kiểm thử riêng, lấy khóa worker, sao lưu DB và mã, rollback nếu thay tệp lỗi. Giữ nguyên thư mục data, .venv, cài đặt cloud, tác vụ Windows. Nếu lỗi, không xóa dữ liệu.

**Chỉ khi hiện UPDATE V11.1 OK** khởi động worker theo cách cũ:

```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
if exist WATCH_PAPER_WINDOWS.ps1 powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
```

Nếu chạy thủ công, mở `RUN_PAPER_WORKER.bat`. Mở `RUN_PAPER_DASHBOARD.bat`. Quan sát heartbeat mới có mục **V11.1 Research**; đối chiếu equity, lệnh cũ và dự báo cũ. Sau khi ấm dữ liệu ≥7 phút, kiểm tra mục chẩn đoán dòng lệnh và coin tạm nhường suất. Không khởi động lại liên tục vì buffer phải thu lại. Sau 24h so số mẫu, chất lượng, tỷ lệ bỏ lỡ và PnL chỉ của V11.1 với số liệu trước đó; không suy diễn hiệu quả từ một ảnh chụp.

## Kiểm thử lịch sử (tách sổ)

Vẫn chạy `RUN_PAPER_RESEARCH.bat` khi muốn lấy proxy nến 5m 30–90 ngày. Xem [V11 - backtest độc lập](SURVIVAL100_V11.md#backtest-lịch-sử-độc-lập) để biết giới hạn. Báo cáo không nhập vào V10 hoặc thay thế thử nghiệm tương lai.

Website Streamlit chỉ nhận bản tóm tắt nếu worker đã đồng bộ file cloud hoặc GitHub; cập nhật repo không tự cài chương trình Windows và không tự cấp link cloud. Không gửi mật khẩu, API key hoặc file backup riêng. 
