# Survival100 — máy Windows chính và máy dự phòng

Survival100 là tài khoản **mô phỏng** độc lập, bắt đầu với 100 USD giả định. Không nạp tiền, không yêu cầu API key, không gửi lệnh thật. Phần mềm gốc vẫn là [PrePump Scanner](https://prepump-scanner-vcthuc.streamlit.app/).

## 1. Cài trên máy chính (một lần)

1. Tải [bản Windows (ZIP nguồn)](https://github.com/vcthuc-maker/coin/archive/refs/heads/main.zip), giải nén vào thư mục ổ đĩa cục bộ (không trực tiếp trong thư mục đồng bộ cloud). Cài Python 3.12 nếu chưa có; https://www.python.org/downloads/windows/.
2. Đăng nhập OneDrive hoặc Google Drive for desktop và bật đồng bộ. Tạo thư mục riêng, ví dụ `C:\Users\TênBạn\OneDrive\Survival100`. Không chọn ổ đĩa/tệp chỉ nằm trên máy.
3. Chạy `SETUP_PAPER_WINDOWS.bat`. Khi hỏi thư mục cloud, nhập đường dẫn đầy đủ ở bước 2. Cài đặt và các bài kiểm thử phải thành công.
4. Chạy `RUN_PAPER_WORKER.bat` (giữ cửa sổ này mở). Chạy `RUN_PAPER_DASHBOARD.bat` để theo dõi tại http://127.0.0.1:8501. Có thể đóng trình duyệt hoặc dashboard mà không dừng worker.
5. Kiểm tra dashboard có heartbeat, sau đó kiểm tra tệp `Survival100-latest.zip` **đã xuất hiện cả trong OneDrive/Drive trên web**, không chỉ trên ổ cục bộ. Dữ liệu chỉ được sao lưu khi đã cấu hình thư mục; chương trình ghi bản ZIP kiểm tra tính toàn vẹn định kỳ khoảng 5 phút. OneDrive/Drive chịu trách nhiệm tải lên cloud.
6. Để tự bật khi đăng nhập Windows, dừng cửa sổ worker chạy thủ công bằng Ctrl+C, mở PowerShell tại thư mục giải nén và chạy `powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\ENABLE_PAPER_AUTOSTART.ps1`. Nếu Windows chặn do đánh dấu tệp tải Internet, kiểm tra nội dung tập lệnh và bỏ chặn riêng tệp này nếu tin cậy. Sau khi đăng ký, chạy `Start-ScheduledTask -TaskName 'PrePump-Survival100-Paper'`. Task chỉ chạy trong phiên người dùng đã đăng nhập, có retry khi lỗi. Kiểm tra heartbeat. Máy phải bật, kết nối internet và không sleep/hibernate; khóa màn hình không cần dừng worker.

## 2. Khi máy chính hỏng hoặc ngừng hoạt động

1. Chỉ khi worker máy cũ chắc chắn đã dừng, mở link PrePump Scanner từ máy Windows khác và tải ZIP. Cài Python nếu chưa có.
2. Đăng nhập đúng tài khoản OneDrive/Drive, đồng bộ thư mục Survival100. Kiểm tra có tệp mới nhất đã tải về (`Survival100-latest.zip`, bản trước là `Survival100-previous.zip`).
3. Chạy SETUP như bước 1, chọn đường dẫn thư mục đã đồng bộ trên máy mới. **Chạy `RESTORE_PAPER_WINDOWS.bat` trước khi khởi chạy worker.** Nếu khôi phục báo lỗi, dừng lại, không bắt đầu tài khoản mới. Nếu đã có DB cục bộ, chương trình không ghi đè. 
4. Khi khôi phục thành công, chạy `RUN_PAPER_WORKER.bat`, rồi `RUN_PAPER_DASHBOARD.bat`. Số dư, vị thế, giao dịch, mẫu kiểm chứng và nhật ký V5 được lấy từ bản sao gần nhất. Dữ liệu giữa thời điểm sao lưu cuối và thời điểm máy hỏng, hoặc trong thời gian tắt máy, có thể không có. Không nội suy biến động hoặc kết quả dự báo trong khoảng trống. Vị thế cũ được quản lý ở báo giá mới thật sự nhận được.
5. Thiết lập task nếu muốn máy mới làm máy chính. Không chạy đồng thời hai worker trên hai máy: đây là backup/restore, không phải cơ sở dữ liệu đa máy đồng bộ thời gian thực. Nếu máy cũ hoạt động lại, dừng worker trên máy đó trước khi truy cập tài khoản, tránh ghi chồng bản sao.

Link web dùng để tải và khôi phục phần mềm ở máy khác; website Streamlit **không tự chạy tiến trình Windows** hoặc tự đọc OneDrive cá nhân. Từ V7, website cũng đọc bản tóm tắt từ GitHub nếu đã kích hoạt [đồng bộ web](SURVIVAL100_WEB_SYNC.md); dashboard localhost vẫn đọc sổ đầy đủ trên máy chạy. Muốn dùng đúng một link web cho mọi thiết bị và worker chạy không phụ thuộc máy cá nhân, cần một máy chủ luôn bật với lưu trữ bền vững và cơ chế truy cập xác thực; Dockerfile.paper và compose.paper.yml là cấu hình triển khai thử, chưa phải dịch vụ online đã triển khai.

## 3. Nguyên tắc mô phỏng

- Vốn ban đầu 100 USD, long giả lập, không đòn bẩy. Dữ liệu giá, bid/ask, OI, funding, nến MEXC Futures, giao dịch chủ động quan sát trên WebSocket; CVD không được suy ra từ volume nến. Theo dõi toàn thị trường ticker, chỉ nhóm trọng tâm tối đa 10 cặp lấy thêm giao dịch/nến. Ưu tiên không giao dịch nếu dữ liệu thiếu, mất kết nối, spread lớn, biến động thị trường hoặc coin quá xa nền.
- Bộ điểm quy tắc thử nghiệm không phải xác suất pump. Kiểm chứng tiến về phía trước, theo báo giá tiếp theo, mục tiêu +2,2%, stop -1,2% ròng trong 30 phút; khi thiếu đoạn quan sát, gắn nhãn thiếu dữ liệu. Tần suất thực nghiệm chỉ xuất hiện với đủ mẫu cùng nhóm điểm; chưa được kiểm chứng ngoài mẫu.
- Tối đa 2 vị thế đồng thời, tổng phơi nhiễm 40% vốn, tối đa 25% vốn/vị thế; mức rủi ro mục tiêu mỗi giao dịch 0,5% vốn (thăm dò 0,25%). Khóa mở mới khi sụt vốn trong ngày UTC 2,5% và khóa bảo toàn tại drawdown 10% từ đỉnh. Đây không phải bảo đảm giới hạn thua lỗ nếu giá nhảy gap/mất dữ liệu.
- Giá khớp mô phỏng từ bid/ask mới quan sát, phí giả định 0,05% mỗi chiều, trượt giá 0,08% mỗi chiều, thêm dự phòng funding. Không khẳng định có thể khớp như vậy trong giao dịch thật.
- Không đặt lại vốn sau thua, không tạo lợi nhuận giả, không dùng tiền thật. Mọi kết quả cần dữ liệu thực tế đủ dài để đánh giá, không cam kết sinh lời.

## V7 — Xem tài khoản từ website trên mọi thiết bị

Đọc [hướng dẫn đồng bộ web](SURVIVAL100_WEB_SYNC.md). Sau khi kích hoạt token trên Windows một lần, website tự hiển thị bản tóm tắt công khai; không cần cài chương trình trên máy chỉ dùng để xem. Backup đầy đủ vẫn qua cloud riêng, và chỉ máy chạy worker mới cần thiết lập. Khi bật web sync, backup mục tiêu khoảng 2 phút; không có cam kết thời gian OneDrive/Drive hoàn thành upload.

## V8 — Không có token GitHub?

Nếu OneDrive/Google Drive đã đăng nhập và đồng bộ trên Windows, dùng [hướng dẫn V8 không token](SURVIVAL100_ONEDRIVE.md). Chia sẻ duy nhất JSON tóm tắt, không chia sẻ backup riêng. Cần cấu hình link công khai đúng một lần trên website.
