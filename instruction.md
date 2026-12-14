# Hướng dẫn cài đặt và sử dụng Smart Virtual Assistant System

Ứng dụng giúp quản lý công việc, lập thời khoá biểu học tập (có AI gợi ý) và theo dõi tiến độ.

## 1. Yêu cầu

- **Cách 1 (khuyên dùng):** Docker Desktop.
- **Cách 2:** Python 3.13.
- Để dùng tính năng AI: API key của FIT AI và kết nối tới máy chủ AI. Các tính năng còn lại không cần key.

## 2. Tải dự án từ GitHub

Chọn một trong hai cách:

- Trên trang GitHub của dự án, bấm **Code → Download ZIP**, rồi giải nén.
- Hoặc dùng Git (thay địa chỉ bằng địa chỉ thật của dự án):

```bash
git clone https://github.com/allainexe69-dev/Group7_AI_Assistant.git
cd Group7_AI_Assistant
```

Thư mục cần có:

```text
├── app.py
├── calendar_component/index.html
├── requirements.txt
├── .env.example
├── Dockerfile
├── docker-compose.yml
└── .dockerignore
```

Mở terminal tại thư mục này (Windows: bấm vào thanh địa chỉ của File Explorer, gõ `powershell`, nhấn Enter).

## 3. Chuẩn bị (làm một lần)

Windows (PowerShell):

```powershell
if (!(Test-Path .env)) { copy .env.example .env }
if (!(Test-Path assistant.db)) { New-Item assistant.db -ItemType File }
notepad .env
```

macOS / Linux:

```bash
[ -f .env ] || cp .env.example .env
touch assistant.db
nano .env
```

Trong `.env`, điền key của bạn:

```text
FITAI_API_KEY=key_cua_ban
FITAI_BASE_URL=https://api-fit.hcmus.edu.vn/v1
FITAI_MODEL=Qwen-27B
```

- `assistant.db` là nơi lưu công việc và lịch. File này **phải tồn tại trước khi chạy Docker**, nếu không Docker sẽ tạo nhầm thành thư mục.
- **Không đưa `.env` lên GitHub** hoặc gửi cho người khác.

## 4. Build và chạy

### Cách 1: Docker

1. Mở Docker Desktop và đợi engine chạy.
2. Chạy:

```bash
docker compose up -d --build
```

3. Mở http://localhost:8501.

| Việc cần làm | Lệnh |
|---|---|
| Xem log | `docker compose logs -f` (thoát bằng `Ctrl + C`) |
| Dừng ứng dụng | `docker compose down` |
| Cập nhật sau khi tải code mới | `docker compose up -d --build` |
| Áp dụng thay đổi trong `.env` | `docker compose up -d` |

### Cách 2: Chạy bằng Python

Windows:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

macOS / Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py
```

Nhấn `Ctrl + C` để dừng. Những lần sau chỉ cần chạy lại lệnh cuối.

## 5. Cách sử dụng

Nên làm theo thứ tự: **thêm công việc → phân tích bằng AI → thêm vào lịch → theo dõi**.

### Quản lý công việc

- Nhập tên, mô tả, deadline, trình độ, mức độ quan trọng, số giờ dự kiến và tiến độ, rồi bấm **Lưu công việc**.
- Phía dưới có phần cập nhật tiến độ, trạng thái, số giờ đã học, hoặc xoá công việc.

### AI Assistant

1. Nhập **thời gian rảnh** vào bảng (thứ, từ giờ, đến giờ). Có thể thêm hoặc xoá dòng.
2. Chọn thời lượng một phiên, thời gian nghỉ và giới hạn học mỗi ngày.
3. Bấm **Analyse** và đợi AI trả kết quả.
4. Xem **Bảng thời khoá biểu gợi ý**: ô đậm là buổi mới, ô mờ ghi "(đã có)" là buổi đang có trên lịch.
5. Bấm **Thêm thời khoá biểu gợi ý vào thời khoá biểu chính**.

Có thể tải kết quả phân tích bằng nút **Accept and Export**. AI có thể sai, nên xem lại lịch trước khi thêm.

### Calendar & Báo cáo

| Thao tác | Cách làm |
|---|---|
| Thêm buổi học | Bấm vào ô trống, nhập thông tin, bấm **Lưu** |
| Sửa buổi học | Bấm vào buổi học, sửa, bấm **Lưu** |
| Xoá buổi học | Bấm vào buổi học, bấm **Xoá** rồi bấm lần nữa để xác nhận |
| Dời buổi học | Kéo sang giờ hoặc ngày khác |
| Đổi thời lượng | Kéo mép dưới của buổi học |
| Xem tuần khác | Dùng nút **‹**, **Hôm nay**, **›** |

Phía dưới lịch có thứ tự ưu tiên công việc và nút **Tải báo cáo tiến độ**.

### Dashboard

Gồm danh sách công việc và 3 biểu đồ:

- **Phần trăm hoàn thành của từng công việc.**
- **Số ngày còn khi trước deadline:** công việc quá hạn hiện 0 ngày.
- **Tình trạng công việc:** Chưa bắt đầu, Đang thực hiện, Đã hoàn thành, Quá hạn.

## 6. Lỗi thường gặp và cách xử lý

| Lỗi | Cách xử lý |
|---|---|
| "Dữ liệu nhập mâu thuẫn, xin hãy nhập lại!" | Kiểm tra deadline quá gần, thiếu giờ rảnh, giờ kết thúc sai, buổi học bị trùng hoặc vượt deadline |
| Lỗi AI 401 / 403 | Kiểm tra API key, quyền truy cập, mạng trường hoặc VPN |
| Lỗi AI 502 / 504 | Máy chủ AI lỗi hoặc quá tải. Thử lại sau hoặc báo quản trị viên |
| Không mở được Docker | Mở Docker Desktop. Trên Windows chạy `wsl --update` |
| Cổng 8501 đã được dùng | Trong `docker-compose.yml`, đổi thành `127.0.0.1:8600:8501` rồi mở cổng 8600 |
| Giao diện vẫn là bản cũ | Build lại, rồi nhấn `Ctrl + F5` |

## 7. Sao lưu dữ liệu

Dừng ứng dụng, sau đó copy file `assistant.db` ra nơi an toàn. Muốn khôi phục thì chép đè file này vào thư mục dự án.
