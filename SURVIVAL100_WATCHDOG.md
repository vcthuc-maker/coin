# Survival100 · Watchdog Windows

Chương trình PowerShell riêng, không cần Python để thực hiện kiểm tra. Chỉ giám sát tác vụ mô phỏng Survival100 trên chính máy này. Không đặt lệnh thật, không đụng dữ liệu sổ tài khoản.

## Cài một lần từ CMD tại thư mục coin-main

```bat
curl.exe -fL -o WATCH_PAPER_WINDOWS.ps1 https://raw.githubusercontent.com/vcthuc-maker/coin/main/WATCH_PAPER_WINDOWS.ps1 && powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Install
```

Chế độ Install chạy 14 kiểm tra logic trước khi đăng ký tác vụ. Nếu thấy `WATCHDOG POLICY OK (14 checks)` và `WATCHDOG INSTALLED`, tác vụ đã đăng ký. Nó kiểm tra mỗi phút theo giờ Windows khi người dùng đang đăng nhập. Task Scheduler tiếp tục hoạt động khi khóa màn hình, nhưng không chạy khi máy tắt hoặc ngủ. Một cửa sổ PowerShell có thể thoáng xuất hiện; tác vụ không cần trình duyệt.

## Kiểm tra

```bat
powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Status
```

- HEALTHY: heartbeat gần đây (không bảo đảm có đủ dữ liệu MEXC hoặc có lệnh).
- STALE_CONFIRM: heartbeat cũ, cần xác nhận lần thứ hai.
- START_REQUESTED: đã yêu cầu Task Scheduler khởi động, chưa xác nhận worker đã chạy.
- WARMUP: đợi tác vụ khởi động.
- BACKOFF: chờ trước khi thử lại (tối thiểu 5 phút giữa các lần thử, tối đa 3 lần trong 30 phút).
- MISSING_DB hoặc MISSING_RUNTIME: cần khôi phục đúng sổ hoặc Python; không tự cài phần mềm hay tạo tài khoản mới.
- TASK_MISMATCH / TASK_DISABLED: không can thiệp vào tác vụ trỏ sang chỗ khác hoặc bị tắt có chủ ý.
- RECOVERY_FAILED / SNAPSHOT_UNCERTAIN / CLOCK_ERROR: kiểm tra nhật ký, vì không xác nhận được trạng thái.

Dữ liệu mới phải có timestamp heartbeat hợp lệ. Sau hai lần xác nhận heartbeat quá 180 giây, watchdog có thể dừng/khởi động đúng tác vụ đã xác minh; không kill Python bất kỳ. Nếu tác vụ worker không tồn tại nhưng sổ cũ và môi trường còn, watchdog có thể đăng ký lại đúng tác vụ. Nếu worker được chạy thủ công và heartbeat mới, không mở thêm worker. Nếu task hiện có ngăn dừng cưỡng bức, cần xử lý thủ công khi nó thực sự treo. Khóa worker và SQLite vẫn bảo vệ sổ.

## Tạm dừng khi cập nhật hoặc bảo trì

**Tạm dừng WATCHDOG trước khi dừng worker**; lệnh này không dừng worker, chỉ ngăn tự khởi động lại:

```bat
powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Pause
```

Dừng worker/đóng dashboard và cập nhật theo hướng dẫn. Sau đó khởi động worker và bật lại watchdog:

```bat
schtasks /Run /TN "PrePump-Survival100-Paper"
powershell -NoProfile -ExecutionPolicy Bypass -File ".\WATCH_PAPER_WINDOWS.ps1" -Mode Resume
```

File trạng thái và log: `data/paper_survival/watchdog-status.json`, `watchdog.log`. Không cần chia sẻ các file này hoặc sổ SQLite lên website. Watchdog không khôi phục dữ liệu khi cả máy/ổ đĩa hỏng; sao lưu đám mây vẫn cần cấu hình. Không có bảo đảm thật sự vận hành 24/7 nếu Windows, ổ đĩa, Task Scheduler, mạng hoặc dữ liệu sàn không hoạt động.
