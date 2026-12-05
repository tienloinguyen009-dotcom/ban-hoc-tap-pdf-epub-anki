# Ban Học Tập · PDF → Anki

Web app đổi sách/tài liệu **PDF, EPUB, MOBI, AZW3, DOC, DOCX** (English, Français, Deutsch, Italiano, 日本語, 中文) thành bộ thẻ Anki theo mẫu **Future Learning Theme 10 Fields** của Ban Học Tập (logo `_brand_logo.png` + khẩu hiệu Kn 6,17), thêm 3 trường **Thesaurus**: Đồng nghĩa, Trái nghĩa, Sắc độ.

## Chạy thử trên máy
```
pip install -r requirements.txt
uvicorn app:app --reload
```
Mở http://localhost:8000

## Đưa lên GitHub + Render
1. Tạo repo mới trên GitHub, đẩy toàn bộ thư mục này lên (`git init && git add . && git commit -m "init" && git remote add origin <url> && git push -u origin main`).
2. Vào render.com → **New → Blueprint** → chọn repo (Render đọc `render.yaml`, build bằng `Dockerfile`) → Apply. Dùng Docker để máy chủ có `antiword`, cần cho file `.doc`.
3. Mở URL `*.onrender.com`, tải file, nhập API key Gemini/OpenAI, phân tích và xuất `.apkg`.

Lưu ý: gói free của Render ngủ sau ~15 phút và đĩa tạm bị xóa khi khởi động lại (app tự nhờ bạn tải lại PDF khi cần). API key chỉ nằm trong trình duyệt, không lưu trên máy chủ.

## Cấu trúc thẻ
Trường: Từ vựng · IPA (hoặc furigana/pinyin) · Từ loại · Nghĩa tiếng Việt · Nghĩa tiếng Anh · Ví dụ 1/2 + nghĩa · Classify (CEFR/JLPT/HSK) · Đồng nghĩa · Trái nghĩa · Sắc độ. Giao diện thẻ ở `assets/` (`front.html`, `back.html`, `base.css`).

## Định dạng đầu vào
- **PDF**: chương theo bookmark; cần PDF có lớp chữ (PDF scan chưa hỗ trợ OCR).
- **EPUB / MOBI / AZW3**: chương theo mục lục; sách có DRM thì không đọc được.
- **DOCX**: chương theo kiểu Heading 1/2. **DOC**: đọc bằng antiword, không có chương tự động (tự thêm trong bảng).
- Với định dạng không có trang (EPUB, MOBI, AZW3, DOC, DOCX), app cắt thành "đoạn" ≈ 2.500 ký tự để chọn khoảng và theo dõi tiến độ.
