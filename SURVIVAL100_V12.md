# Survival100 V12 — MEXC Spot + Futures Research

V12 tập trung duy nhất MEXC (Spot là dữ liệu nghiên cứu, Futures là sổ LONG/SHORT giả lập). Không API key giao dịch, không đặt lệnh thật, không tăng đòn bẩy/vốn. Giữ nguyên tài khoản SQLite, vị thế đang mở, lịch sử, mẫu V10/V11/V11.1, cloud và scheduled task. Worker V12 phát heartbeat engine_revision=13, strategy_version=10 vì mô hình khớp và thoát lệnh cơ sở giữ nguyên.

## Cập nhật Windows

Mở CMD tại đúng thư mục coin-main đã cài V11.1, đóng dashboard và dừng worker (Ctrl+C nếu chạy thủ công). Nếu dùng Scheduled Task:

```bat
schtasks /End /TN "PrePump-Survival100-Paper"
curl.exe -fL -o UPDATE_PAPER_V12.py https://raw.githubusercontent.com/vcthuc-maker/coin/main/UPDATE_PAPER_V12.py
.venv\Scripts\python.exe UPDATE_PAPER_V12.py
```

Chỉ chạy lại khi hiện **UPDATE V12 OK**. Nếu task tự chạy lại, updater sẽ từ chối thay file đang chạy; tạm dừng task rồi thử lại. Nếu báo không đủ dung lượng, giải phóng ổ lưu cài đặt; không xóa DB hay .venv.

```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
RUN_PAPER_DASHBOARD.bat
```

Nếu trước đây chạy thủ công, dùng RUN_PAPER_WORKER.bat và RUN_PAPER_DASHBOARD.bat như cũ. Dashboard localhost phải có **V12 Research — tiến độ thu mẫu**, heartbeat mới và mục **V12 — MEXC Spot + Futures**. Website chỉ nhận bản tóm tắt khi đồng bộ; không thay mã worker Windows.

## V12 nghiên cứu gì?

* Sửa lỗi đơn vị Spot: MEXC priceChangePercent là tỷ lệ, chuyển sang % bằng x100. Không trộn cache Spot trước sửa và sau sửa. Các commit dữ liệu gốc không bị sửa.
* Kèm 15 ảnh chụp MEXC top 24H (16–30/12/2026 UTC) từ kho GitHub, sửa đơn vị Spot, giữ SHA nguồn. Đối chiếu với ảnh chụp trước đó 24–48h, chỉ coin xuất hiện ở cả hai ảnh. Mục tiêu top 10 tăng >=10%; không giả định các lần lặp là mẫu độc lập. 3.192 lượt ghép Spot / 50 top; 7.543 lượt ghép Futures / 57 top. Vùng -3% đến +15% trước đó: Spot 22/2.722, Futures 42/7.022. Dữ liệu ticker 24h lăn không phải nến ngày và không chứng minh lợi nhuận. Bộ lọc tài sản phi crypto theo tên, chưa hoàn hảo.
* Worker tự chạy một lượt nghiên cứu mỗi ngày UTC: 30 ngày nến đã đóng + 8 ngày warmup. Tối đa 60 cặp thanh khoản hiện tại mỗi thị trường làm panel đối chứng và thêm tối đa 40 cặp top gainer lịch sử/hiện tại làm nhóm ca riêng, ưu tiên các cặp từng tăng mạnh. Không dùng nhóm ca trong mẫu đối chứng. Không gọi các sàn khác. Panel không phải toàn bộ sàn, có thiên lệch sống sót/niêm yết hiện tại. Top 5 panel tăng >=10% close-to-close từng ngày; loại ngày thiếu >20% panel. Không điền dữ liệu thiếu.
* So sánh 4 giả thuyết đặc trưng trước ngày tăng (động lượng, volume tăng, nền hẹp kèm volume, phá nền). Chọn trên 70% các ngày đầu, đo duy nhất giả thuyết được chọn ở 30% ngày cuối; báo tỷ lệ nền, số quan sát, tỷ lệ đúng, số coin/ngày. Nếu vượt nền với đủ số quan sát, chỉ gợi ý ưu tiên tối đa vài suất Focus theo dõi; **không** cấp quyền đặt lệnh. Phần sau pump hiển thị diễn biến ngày tiếp theo và giả định vào giá mở/ra giá đóng với chi phí 0,50%; không có dữ liệu spread, funding, OI, CVD lịch sử. Không phải tái hiện mô hình V10.
* V12 mở rộng bộ lọc forward từ 3 lên 8 nhánh, trong đó 5 nhánh mới: vùng giá sớm, volume, spread thấp, SHORT sau pump và bối cảnh lịch sử đã vượt nền. Chỉ dán nhãn mới cho tín hiệu V12 khi phát và khi thực sự khớp báo giá kế tiếp, giữ nguyên chuẩn thanh khoản, xác nhận và điều kiện cơ sở. Tự chọn theo nhóm chiến lược × chế độ thị trường; yêu cầu 40 mẫu học + 40 mẫu tương lai, >=5 ngày, >=8 coin mỗi tập, lãi >=75%, Wilson lower >=60%, PnL ròng trung bình >=0,10%, PF >=1,3, thiếu chuỗi <=10%. Tự khóa nhóm khi hiệu quả suy giảm, không tự sửa mã nguồn hay thay đổi stop hoặc tài sản. Ngưỡng là điều kiện nghiên cứu, **không phải cam kết thắng**.
* Báo cáo nến chi tiết nằm trong dashboard Windows, web chỉ hiện tiến độ. Không cộng mẫu lịch sử vào sổ mô phỏng.

## Tiến độ / tải máy

Chỉ khi MEXC WS/REST đang ổn định, chạy tác vụ nền riêng, một cặp mỗi 15 giây, giới hạn 200 cặp (tối đa khoảng 50 phút tải danh nghĩa, lâu hơn nếu lỗi/đợi dữ liệu), chia sẻ pacing/backoff REST. Lỗi cặp thử lại một lần; báo số lỗi; HTTP 429 chờ 5 phút. Nếu ổ đĩa chứa DB còn dưới 2 GiB, tạm dừng nghiên cứu lịch sử (không xóa dữ liệu). Báo cáo nhỏ, ghi đè mỗi ngày, giữ tối đa 90 ảnh chụp top 24H mới. Nếu tắt máy trong lần tải, lượt chưa hoàn thành chạy lại; lượt xong không chạy lại cùng ngày. Không ước tính thời gian thu đủ mẫu forward vì phụ thuộc thị trường và dữ liệu thực. 
