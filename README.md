# Task Manager for Ubuntu

Ứng dụng desktop viết bằng Python và PySide6, lấy số liệu từ Linux/Ubuntu để theo dõi process và tài nguyên hệ thống. Ứng dụng chạy bên trong Ubuntu guest trên VirtualBox; số liệu phản ánh tài nguyên mà guest nhìn thấy.

## Môi trường dự án

- Ubuntu 26.04.1 LTS trong Oracle VirtualBox.
- Python 3.14.
- PySide6 6.12.0.
- psutil 7.2.2.

## Cài đặt và chạy

Mở Terminal trong Ubuntu, cài Python virtual environment nếu máy chưa có:

```bash
sudo apt update
sudo apt install python3-venv python3-pip
```

Tạo môi trường và cài thư viện:

```bash
cd ~/task-manager
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --upgrade pip
python3 -m pip install -r requirements.txt
```

Khởi chạy ứng dụng:

```bash
cd ~/task-manager
source .venv/bin/activate
python3 task_manager.py
```

Nếu dùng thư mục chia sẻ VirtualBox `Task_Manager_on_Linux`, các file nguồn thường nằm tại `/media/sf_Task_Manager_on_Linux`. Chép các file `.py` đã cập nhật vào `~/task-manager/task_manager_app/`, sau đó chạy lại ứng dụng bằng các lệnh trên.

## Các trang chính

- **Processes:** xem danh sách process, lọc theo tên/user/PID, sắp xếp theo tài nguyên, xem cây process và thao tác với process được chọn.
- **Performance:** biểu đồ CPU, memory, disk và network của Ubuntu guest; GPU chỉ xuất hiện khi GPU và driver cung cấp số liệu cho guest.
- **App History:** cộng dồn CPU time, disk read và disk write theo tên process; dữ liệu được lưu cục bộ và có thể xóa từ trang này.
- **Startup apps:** đọc các mục XDG Autostart, tìm kiếm, sắp xếp và bật/tắt mục khởi động. Các mục hệ thống được xử lý bằng override ở cấp user.
- **Users:** xem user/session và thông tin process theo user; có thể yêu cầu đăng xuất session khác với session desktop hiện tại.
- **Details:** xem thông tin process chi tiết, chọn cột, đặt priority/CPU affinity, xem trạng thái chờ thread, tạo core dump và chuyển tới systemd service khi xác định được service.
- **Services:** xem và quản lý systemd service theo quyền Linux hiện có.
- **Settings:** đặt trang mở đầu, tốc độ refresh, xác nhận khi kết thúc process, trạng thái cửa sổ/sidebar và xem phím tắt.

## Giới hạn dữ liệu trên Linux và VirtualBox

- Mọi số liệu CPU, memory, disk và network là số liệu guest Ubuntu; chúng không đại diện đầy đủ cho phần cứng Windows host.
- VirtualBox thường cung cấp GPU ảo. Ứng dụng bỏ GPU VirtualBox khỏi danh sách và chỉ hiển thị GPU khác khi Ubuntu cùng driver cung cấp được số liệu.
- Linux không có phép đo startup impact chuẩn cho từng file autostart. Trang Startup apps ghi **Not measured** cho mục đang hoạt động; publisher chỉ hiện khi desktop entry có metadata tương ứng.
- Linux thread state và kernel wait channel hữu ích để chẩn đoán nhưng không tạo được dependency chain đầy đủ như Windows Wait Chain.
- Core dump cần `gcore` (có trong gói `gdb`) và quyền truy cập process. Ứng dụng không tự xin quyền quản trị; kernel có thể từ chối thao tác.
- Đăng xuất session phụ phụ thuộc systemd-logind và quyền user hiện tại. Session desktop đang dùng được bảo vệ.
- App History không đo network theo từng process; network được đo theo từng interface ở trang Performance.

## Cấu trúc mã nguồn

```text
task_manager.py                 Điểm khởi chạy
task_manager_app/
  main.py                       Tạo QApplication
  main_window.py                Cửa sổ chính, điều hướng và cập nhật dữ liệu
  core/
    monitor.py                  Thu thập process và thông tin hệ thống
    preferences.py              Lưu tùy chọn ứng dụng
  ui/
    theme.py                    Bảng màu và kiểu giao diện
    widgets.py                  Widget dùng chung
  features/
    processes/                  Danh sách process, điều khiển và hộp thoại
    performance/                Biểu đồ và số liệu CPU/RAM/disk/network/GPU
    app_history/                Lịch sử CPU time và I/O theo ứng dụng
    startup_apps/               Mục tự khởi chạy XDG
    users/                      Người dùng và phiên đăng nhập
    details/                    Chi tiết process, priority, affinity, dump
    services/                   Quản lý dịch vụ systemd
    settings/                   Trang cài đặt
assets/                         Tài nguyên giao diện
requirements.txt                Thư viện Python cần cài
PERFORMANCE_VM_NOTES.md          Giới hạn số liệu trong Ubuntu/VirtualBox
```

## Checklist chạy thử trong Ubuntu VM

1. Chạy `python3 task_manager.py` và xác nhận ứng dụng mở không có traceback.
2. Mở từng trang; thử tìm kiếm, nút reload và menu `…` ở các trang có tìm kiếm. Performance không có ô tìm kiếm.
3. Trong Performance, thu/mở Resources; xác nhận CPU có thang 0–100% chia mỗi 10%, và hai biểu đồ Disk xếp dọc.
4. Trong App History, kiểm tra bộ đếm cập nhật và hộp xác nhận khi xóa lịch sử.
5. Trong Startup apps, thử tìm kiếm/sắp xếp; chỉ bật/tắt mục mà bạn biết rõ.
6. Trong Users, kiểm tra session hiện tại được bảo vệ; chỉ thử đăng xuất session phụ không chứa công việc cần giữ.
7. Trong Details, thử chọn cột, xem thread wait states và kiểm tra thông báo nếu `gcore` hoặc quyền truy cập chưa có.
8. Trong Settings, đổi một tùy chọn, khởi động lại ứng dụng khi cần và xác nhận lựa chọn được lưu.

## Kiểm tra tự động

Repo hiện chưa có bộ automated test. Giao diện, quyền systemd và khả năng đọc số liệu phần cứng cần được xác nhận trực tiếp trong Ubuntu VM.

