# Dữ liệu của Flash Clock

Các tệp dữ liệu app Flash Clock tải về, phát qua GitHub Pages.

- `v1/`: các tệp app tải; `v1/index.json` ghi `version` của từng tệp.
- `check.py`: kiểm tra các tệp trong `v1/` theo luật app dùng khi nhận tệp.
- `codes/`: tác vụ ghi `v1/codes-*.json` (workflow `.github/workflows/codes.yml`) và test của nó.

Sửa một tệp trong `v1/` thì tăng `version` trong tệp đó, ghi đúng số đó vào `v1/index.json`, rồi chạy `check.py`.

Chạy từ thư mục gốc của kho (Python 3, chỉ thư viện chuẩn):

```bash
python3 check.py
python3 -m unittest discover -s codes -p "test_*.py"
```
