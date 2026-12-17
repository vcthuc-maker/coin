# Survival100 V7 — đồng bộ website tự động

Website: https://prepump-scanner-vcthuc.streamlit.app/

## Trạng thái website

- **CHƯA NHẬN DỮ LIỆU GIAO DỊCH:** chưa xác nhận worker Windows hoạt động. Bảng V5 bên dưới vẫn đang quét coin; chưa có nghĩa tài khoản đang giao dịch.
- **ĐÃ NHẬN DỮ LIỆU:** worker đã gửi snapshot, số dư và số lệnh hiển thị ngay cả khi chưa có lệnh nào.
- **ĐANG THEO DÕI:** đang chờ điều kiện/đủ dữ liệu; 0 vị thế và 0 giao dịch là bình thường.
- **DỮ LIỆU CŨ/MẤT KẾT NỐI:** giữ bản cuối đã đọc; không giả định worker vẫn giao dịch hoặc giá hiện tại.

## Kích hoạt một lần trên máy Windows chính

1. Nếu chưa cài, [tải ZIP mới](https://github.com/vcthuc-maker/coin/archive/refs/heads/main.zip), giải nén, cài Python 3.12 nếu chưa có. Nếu đã cài bản V6, **dừng worker cũ** rồi giải nén/chồng các tệp chương trình mới vào đúng thư mục cũ; không xóa thư mục `data`, `.venv` hoặc cấu hình backup. Chạy `SETUP_PAPER_WINDOWS.bat` để cập nhật thư viện/kiểm thử; chọn thư mục OneDrive/Google Drive cá nhân để backup.
2. Đăng nhập GitHub bằng tài khoản quản lý repo `vcthuc-maker/coin`. [Tạo token fine-grained](https://github.com/settings/personal-access-tokens/new?name=Survival100-Web-Sync&target_name=vcthuc-maker&contents=write&expires_in=90). Chọn **Only select repositories → coin**; quyền **Contents → Read and write** (Metadata tự có), không cấp thêm quyền. Chọn hạn 90 ngày hoặc ngắn hơn nếu muốn. Token có quyền ghi nội dung repo coin, cần giữ bí mật. Không dùng token sàn hoặc mật khẩu Github.
3. Chạy `ENABLE_PAPER_WEB_SYNC.bat`, nhập token tại cửa sổ máy mình (ký tự không hiện). Token được lưu trong Windows Credential Manager của tài khoản Windows đang đăng nhập, không lưu vào mã nguồn, bản sao OneDrive hoặc website. Kiểm tra ban đầu chỉ xác minh quyền đọc repo; quyền ghi được xác nhận ở lần gửi đầu tiên. **Không gửi token cho bất kỳ ai, không gửi qua chat.**
4. Chạy `RUN_PAPER_WORKER.bat`. Worker kiểm tra dữ liệu, bắt đầu mô phỏng và gửi tóm tắt ngay khi có tài khoản. Chạy `RUN_PAPER_DASHBOARD.bat` nếu muốn xem trạng thái gửi ở localhost. Sau đó mở website từ máy/điện thoại bất kỳ. Worker gửi mỗi ~2 phút; website kiểm tra ~130 giây một lần, vì vậy dữ liệu cụ thể có thể trễ khoảng 2–5 phút hoặc lâu hơn khi GitHub/mạng có lỗi. Website tự cập nhật khi tab đang mở, không cần bấm QUÉT NGAY.
5. Sau khi xác nhận đã có heartbeat, [đăng ký tự bật khi đăng nhập Windows](SURVIVAL100_WINDOWS.md). Có thể đóng browser/dashboard, nhưng máy chạy worker cần bật, đăng nhập, Internet ổn định và không sleep. Không mở hai worker cùng lúc.
6. Nếu GitHub báo lỗi 401/403, kiểm tra hạn token và quyền Contents Read and write; tạo lại token khi hết hạn, chạy ENABLE rồi khởi động lại worker. Lỗi mạng/giới hạn API: chương trình vẫn lưu dữ liệu cục bộ và thử lại có giãn cách. DISABLE_PAPER_WEB_SYNC.bat xóa token cục bộ, khởi động lại worker để dừng gửi; không xóa bản public cũ. Muốn gỡ bản public cũ, chủ repo có thể xóa prerelease tên Survival100 (chỉ khi đã dừng đồng bộ).

## Chuyển máy

OneDrive/Google Drive vẫn là bản sao lưu đầy đủ của bạn, không dùng dữ liệu public làm DB khôi phục. Khi máy cũ dừng, đồng bộ đúng thư mục cloud trên máy mới, chạy SETUP và RESTORE trước khi khởi chạy worker. Cấu hình token trên máy mới (tạo token mới nếu cần; không chuyển credential qua cloud). Không chạy đồng thời hai máy. Nếu ID tài khoản, số giao dịch, tiền mặt/vị thế của backup không khớp bản online mới hơn, chương trình từ chối ghi đè/khởi chạy để tránh vô tình tạo lại vốn 100 USD; kiểm tra bản backup mới nhất. Bản backup có thể chậm hơn giờ máy hỏng hoặc mất mạng. Khôi phục không tái tạo dữ liệu bị mất. Khi bật web sync, worker ghi ZIP backup khoảng 2 phút một lần nếu đã cấu hình cloud; còn tải lên cloud phụ thuộc OneDrive/Drive.

## Kiến trúc và quyền riêng tư

Worker Windows tạo snapshot tóm tắt qua GitHub REST API vào một prerelease cố định `survival100-live-snapshot`; cập nhật release thay vì tạo commit mỗi lần. Website đọc release công khai, không cần token và không cần tài khoản đăng nhập. Tóm tắt công khai có số dư giả lập, ứng viên, vị thế, giao dịch, kết quả dự báo, curve lấy mẫu, thời gian heartbeat và trạng thái. Không truyền hostname, đường dẫn, lỗi thô, mật khẩu, API key hoặc bản DB/ZIP. GitHub repo và website công khai: bất kỳ ai mở link đều thấy số liệu mô phỏng. Không dùng cơ chế này với dữ liệu tài chính thật hoặc bí mật. GitHub có giới hạn API và có thể gián đoạn; trạng thái stale hiển thị rõ, không bịa dữ liệu. Nếu repo bật release bất biến hoặc quyền ghi bị hạn chế, cần một kênh lưu trữ riêng khác.

Website hiển thị tối đa 100 giao dịch và 100 dự báo gần nhất (có thể ít hơn để giới hạn kích thước), đường equity lấy mẫu 7 ngày; tổng số lệnh, vốn, PnL là số liệu tích lũy. Bản đầy đủ nằm trên máy chạy và backup cá nhân. Vốn chỉ giả định, không giao dịch thật.

Kiểm thử offline: `python -m unittest -v test_paper_survival test_paper_sync`. Mô phỏng HTTP để kiểm tra tạo/cập nhật release, quyền riêng tư, dữ liệu cũ, xung đột ID và phục hồi. Cần token Windows thực tế để kiểm tra đường gửi GitHub đầu cuối.
