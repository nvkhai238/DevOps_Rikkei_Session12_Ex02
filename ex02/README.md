# Bài tập 2: Tối ưu Timeout cho Proxy

Tình huống: ứng dụng Spring Boot export báo cáo mất khoảng 90 giây, nhưng request qua Nginx bị ngắt và trả `504 Gateway Time-out` sau khoảng 60 giây (mặc định). Cần cho Nginx chờ backend tới 120 giây.

## Các file

| File | Nội dung |
|---|---|
| `api.example.com.before.conf` | Cấu hình ban đầu của đề bài (chưa có timeout) |
| `api.example.com.conf` | Cấu hình sau khi sửa, chép vào `/etc/nginx/sites-available/api.example.com` |
| `app.py` | Backend giả lập ở `127.0.0.1:8080`: `/api/export/...` chờ đúng 90 giây (hoặc `?seconds=N`) rồi mới trả kết quả |
| `run-output.txt` | Output thật khi chạy trong lab Ubuntu 24.04 (gồm cả lần thử đầu, xem mục 4) |
| `gateway_timeout_504.png` | Cấu hình mặc định: 504, kèm bằng chứng export bị chạy 2 lần |
| `timeout_fixed_120s.png` | Cấu hình mới: export 90 giây trả 200 |

Lab: container Ubuntu 24.04.5 LTS chạy systemd, `nginx 1.24.0`. Không có app Spring Boot thật: `app.py` mô phỏng đúng hành vi quan trọng là im lặng 90 giây rồi mới trả response. Container `client` gọi `http://api.example.com`.

## 1. Cấu hình sau khi cập nhật

```nginx
server {
    listen 80;
    server_name api.example.com;

    location /api/export/ {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;

        proxy_connect_timeout 10s;
        proxy_send_timeout    120s;
        proxy_read_timeout    120s;
        send_timeout          120s;

        proxy_next_upstream off;
    }
}
```

## 2. Ý nghĩa các thông số timeout

| Chỉ thị | Mặc định | Đặt | Ý nghĩa |
|---|---|---|---|
| `proxy_connect_timeout` | 60s | 10s | Thời gian tối đa để **mở kết nối TCP** tới backend. Không liên quan tới thời gian xử lý báo cáo; giữ ngắn để backend chết thì báo lỗi nhanh thay vì bắt khách chờ. Theo tài liệu Nginx, giá trị này thường không vượt quá 75 giây |
| `proxy_send_timeout` | 60s | 120s | Khoảng thời gian tối đa **giữa hai lần ghi liên tiếp** khi Nginx gửi request sang backend. Quan trọng khi request lớn (upload) mà backend đọc chậm |
| `proxy_read_timeout` | 60s | 120s | Khoảng thời gian tối đa **giữa hai lần đọc liên tiếp** response từ backend. **Đây là thông số gây ra lỗi 504**: backend im lặng 90 giây trước khi gửi byte đầu tiên, vượt mức mặc định 60 giây |
| `send_timeout` | 60s | 120s | Khoảng thời gian tối đa giữa hai lần ghi response **về phía client**. Giúp khách tải file báo cáo lớn trên mạng chậm không bị ngắt |
| `proxy_next_upstream off` | `error timeout` | `off` | Không gửi lại request sang server khác khi lỗi/timeout. Xem mục 4 |

Các timeout `send`/`read` tính **giữa hai lần đọc/ghi**, không phải tổng thời gian request. Nếu backend gửi dữ liệu dần dần (streaming) thì request có thể kéo dài hơn 120 giây mà không bị ngắt; ở đây backend im lặng 90 giây rồi mới trả lời một lần, nên cần `proxy_read_timeout` lớn hơn 90 giây. Đặt 120 giây để có khoảng dư 30 giây.

Chỉ đặt timeout dài trong `location /api/export/`. Các API khác giữ 60 giây mặc định: một API thường bị treo vẫn được phát hiện sớm, và không bị giữ worker/kết nối tới 2 phút.

## 3. Kết quả chạy

| Cấu hình | Export 90 giây | Export 130 giây (vượt giới hạn mới) |
|---|---|---|
| Ban đầu (mặc định) | `HTTP 504 after 120.09s` (xem mục 4) | |
| Sau khi sửa | **`HTTP 200 after 90.00s`** | `HTTP 504 after 120.10s` |

Log lỗi khi timeout:

```text
[error] upstream timed out (110: Connection timed out) while reading response header from upstream,
client: 192.168.160.3, server: api.example.com, request: "GET /api/export/sales HTTP/1.1", upstream: "http://127.0.0.1:8080/api/export/sales"
```

`while reading response header from upstream` cho biết Nginx đã kết nối được và gửi xong request, chỉ là chờ response quá lâu, tức đúng `proxy_read_timeout`.

![504](gateway_timeout_504.png)

![fixed](timeout_fixed_120s.png)

## 4. Phát hiện khi chạy thật: 504 sau 120 giây và báo cáo bị chạy 2 lần

Với cấu hình mặc định, đề bài nói lỗi xuất hiện sau khoảng 60 giây, nhưng trong lab client nhận 504 sau **120 giây**. Log cho thấy lý do:

```text
2026/12/23 15:19:11 ... upstream timed out ...     <- lần 1, sau 60 giây
2026/12/23 15:20:11 ... upstream timed out ...     <- lần 2, sau 60 giây nữa
[report-service:8080] 127.0.0.1 "GET /api/export/sales" 200     15:19:41
[report-service:8080] 127.0.0.1 "GET /api/export/sales" 200     15:20:41   <- backend chạy export 2 lần
root@rikkei-lab:~/ex02# getent ahosts localhost | grep STREAM
127.0.0.1       STREAM localhost
127.0.0.1       STREAM
```

- `proxy_pass http://localhost:8080` để Nginx tự phân giải tên `localhost`. Trong máy này `localhost` trả về 2 địa chỉ (trên VPS có IPv6 thường là `127.0.0.1` và `::1`), nên Nginx tạo ngầm một upstream có **2 server**.
- Chỉ thị `proxy_next_upstream` mặc định là `error timeout`: khi server thứ nhất timeout, Nginx **gửi lại nguyên request** sang server thứ hai. Cả hai địa chỉ thật ra là cùng một ứng dụng, nên báo cáo nặng 90 giây bị chạy **2 lần**, tốn gấp đôi tài nguyên backend/database, còn khách phải chờ gấp đôi.
- Lần thử đầu của cấu hình mới (vẫn dùng `localhost`) cho thấy rõ hơn: export 130 giây trả 504 sau **240 giây** = 2 x 120 giây (log ở cuối `run-output.txt`).

Vì vậy cấu hình cuối cùng có thêm hai điểm:

- `proxy_pass http://127.0.0.1:8080`: một địa chỉ, một server.
- `proxy_next_upstream off`: không bao giờ tự gửi lại một request export tốn kém. Với các thao tác không idempotent (tạo đơn hàng, thanh toán) cũng nên tắt hoặc giới hạn retry.

Sau khi sửa, mỗi request chỉ chạy export đúng một lần và 504 xuất hiện đúng sau 120 giây.

## 5. Lưu ý thêm

- Nếu phía trước Nginx còn Cloudflare, AWS ALB hoặc load balancer khác, chúng có timeout riêng (ví dụ ALB mặc định 60 giây, Cloudflare gói miễn phí 100 giây), phải tăng cả ở đó.
- Spring Boot/Tomcat cũng có timeout riêng (`server.tomcat.connection-timeout`, timeout của DB query), phải đủ lớn để chạy xong 90 giây.
- Về lâu dài, việc tốn 90 giây nên chuyển sang xử lý bất đồng bộ: API trả `202 Accepted` kèm mã job, client hỏi trạng thái hoặc nhận link tải khi báo cáo xong. Như vậy không phải giữ kết nối HTTP mở lâu.

## Lệnh áp dụng

```bash
sudo cp api.example.com.conf /etc/nginx/sites-available/api.example.com
sudo nginx -t && sudo systemctl reload nginx
curl -s -o /dev/null -w 'HTTP %{http_code} after %{time_total}s\n' http://api.example.com/api/export/sales
```
