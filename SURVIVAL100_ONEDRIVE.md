# Survival100 V8 — đồng bộ web không cần GitHub token

Bản này dành cho máy đã đăng nhập OneDrive (hoặc Google Drive for desktop) và đang đồng bộ. Nếu máy chưa đăng nhập OneDrive, bạn cần đăng nhập theo phương thức bảo mật của Microsoft; email Google không tự chứng minh tài khoản Microsoft đã được đăng nhập. Website không truy cập tài khoản Microsoft/Google cá nhân và không cần mật khẩu.

## Bước 1 — Cài trên Windows

[Tải ZIP mới](https://github.com/vcthuc-maker/coin/archive/refs/heads/main.zip), giải nén. Nếu đang chạy bản cũ, dừng worker, cập nhật tệp chương trình vào thư mục cũ, giữ nguyên `data`, `.venv` và cấu hình backup. Chạy `SETUP_PAPER_WINDOWS.bat` (cần Python 3.12). Chọn thư mục backup riêng trong OneDrive/Google Drive đã đồng bộ. Không chia sẻ thư mục backup.

## Bước 2 — Tạo file tóm tắt

Chạy `ENABLE_PAPER_ONEDRIVE_SYNC.bat`. Chương trình gợi ý thư mục con WebView trong thư mục backup hoặc thư mục Survival100-WebView trong OneDrive. Chọn đúng thư mục đã đồng bộ. Một tệp duy nhất **Survival100-public.json** được tạo hoặc giữ nguyên nếu đã có. File Explorer sẽ mở thư mục này. Sau khi chạy worker, chương trình ghi tóm tắt mỗi ~60 giây vào chính tệp đó, không thay tên và không xóa/tạo lại. Điều này giúp giữ link; vẫn cần kiểm tra client cloud giữ nguyên ID tệp sau cập nhật.

## Bước 3 — Chia sẻ đúng một tệp JSON

1. Chờ OneDrive/Drive báo đã đồng bộ tệp. Mở tệp này trong giao diện OneDrive/Drive hoặc File Explorer.
2. Chọn Share / Chia sẻ → Link settings / Cài đặt link → **Anyone with the link** (Bất kỳ ai có link) → **Can view** (Chỉ xem). Phải cho tải xuống; tắt Block download nếu có. Không cấp quyền chỉnh sửa. Không chia sẻ cả thư mục, ZIP backup, DB, thông tin riêng.
3. Copy link của duy nhất `Survival100-public.json`. Mở link ở cửa sổ Ẩn danh để kiểm tra có mở/tải tệp mà không cần đăng nhập. Gửi link cho ChatGPT để gắn nguồn vào website đúng một lần. Vì website và repo phần mềm công khai nên link cùng dữ liệu mô phỏng tóm tắt có thể được xem công khai; không gửi link chứa dữ liệu cá nhân.
4. Website sẽ thử tải qua link HTTPS hợp lệ, kiểm tra định dạng, ID tài khoản và độ mới. Nếu link trả trang đăng nhập/HTML, phải dùng link tải trực tiếp được hỗ trợ hoặc đổi sang Google Drive. Một số tổ chức không cho Anyone with the link — không cố bỏ qua chính sách. Nếu cả hai không hỗ trợ link công khai, dùng phương án token GitHub V7 sau khi đăng nhập được, hoặc một backend có xác thực.
5. Chạy `RUN_PAPER_WORKER.bat` (khởi động lại nếu đã chạy). Mở [website](https://prepump-scanner-vcthuc.streamlit.app/) để xem sau khi link đã được cấu hình. Khi có heartbeat, website hiển thị số dư kể cả chưa có giao dịch. Không cần bấm quét ngay. Dashboard localhost vẫn đọc dữ liệu trực tiếp.

## Thời gian và giới hạn

- Worker ghi file khoảng mỗi phút, OneDrive/Drive upload theo trạng thái đồng bộ của máy, website đọc khoảng mỗi phút. Tổng trễ phụ thuộc máy, mạng, provider và refresh; không cam kết tức thời. Website giữ bản hợp lệ cuối nếu file đang ghi/thiếu dữ liệu/mạng lỗi, và cảnh báo khi bản ghi cũ.
- Tệp public chỉ chứa số dư giả lập, tóm tắt giao dịch gần nhất, mẫu dự báo, dữ liệu thị trường quan sát và equity. Không chứa đường dẫn hệ thống, tên máy, token/mật khẩu, sổ DB hoặc ZIP. Không cung cấp tài khoản tiền thật. Không dùng tệp public để khôi phục ledger.
- Với file mode, worker sao lưu DB sang thư mục đã cấu hình khoảng 2 phút, nhưng thời điểm upload hoàn thành phụ thuộc cloud client. Máy chính phải bật, đăng nhập Windows, Internet ổn định và không sleep. Đóng trình duyệt không dừng worker.
- Máy dự phòng: dừng máy cũ, đồng bộ đúng thư mục cloud, [khôi phục backup](SURVIVAL100_WINDOWS.md) trước khi bật worker. Chạy ENABLE_PAPER_ONEDRIVE_SYNC chọn thư mục chứa **chính file** đã chia sẻ, không tạo tên khác. Worker kiểm tra ID tài khoản và không ghi đè bản cloud nếu backup tụt số giao dịch hoặc khác vị thế/số dư. Khi bất nhất, kiểm tra backup mới nhất; không reset $100. Không chạy hai máy đồng thời.
- Phương án GitHub token V7 vẫn dùng được khi không cấu hình file cloud, hướng dẫn [tại đây](SURVIVAL100_WEB_SYNC.md). Nếu đã cấu hình cả hai, worker ưu tiên file cloud. Để bỏ file mode, chạy `.venv\Scripts\python.exe paper_cloudfile.py disable`, khởi động lại worker. Việc tắt xuất không tự thu hồi link đã chia sẻ; muốn thu hồi hãy dùng Manage access trên OneDrive/Drive.
- Kiểm thử ngoại tuyến: `python -m unittest -v test_paper_survival test_paper_sync test_paper_cloudfile`. Mô phỏng link HTTP, dữ liệu không hoàn chỉnh và redirect. Chưa kiểm thử đường dẫn chia sẻ cụ thể của người dùng trước khi nhận link.

### Nếu Windows báo lỗi Python mặc định (pythoncore-3.15, 0x80070002)

Bản Python mặc định có thể bị thiếu hoặc hỏng. Trong thư mục chương trình, mở CMD và chạy `py install 3.12` (Python install manager chính thức), sau đó `py -3.12 --version` để kiểm tra. Chạy lại SETUP mới, luôn ưu tiên Python 3.12; với bản SETUP cũ, tạo trước môi trường bằng `py -3.12 -m venv .venv`. Nếu .venv cũ bị lỗi, đổi tên riêng thư mục .venv thành .venv_old, không đổi/xóa data, cấu hình hay backup. Nếu py install không được hỗ trợ, dùng Python install manager hoặc tải bản 3.12 từ https://www.python.org/downloads/windows/.

### Windows Installer bị thiếu/hỏng (0x80070641)

Dùng `SETUP_PAPER_PORTABLE.bat` trong thư mục chương trình. Script tải gói CPython 3.14.11 chính thức từ NuGet, giải nén cục bộ, tạo .venv và gọi SETUP thông thường; không dùng MSI, không cần quyền admin hoặc chỉnh PATH. Giữ thư mục .portable-python cạnh .venv vì môi trường ảo phụ thuộc Python gốc. Nếu tải thất bại hoặc Windows chặn thực thi, xem lỗi cụ thể; không tắt Windows Defender hay bỏ qua chính sách máy. Gói dành cho Windows x64, cần Internet tải thư viện. Chưa kiểm chứng trên máy Windows cụ thể của người dùng.
