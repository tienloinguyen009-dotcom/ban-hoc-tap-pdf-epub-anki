import os, tempfile
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask
import core

MAX_MB = int(os.environ.get("MAX_PDF_MB", "300"))
app = FastAPI(title="Ban Học Tập · PDF → Anki")

@app.get("/healthz")
def health(): return {"ok": True}

@app.post("/api/inspect")
def inspect(file: UploadFile = File(...)):
    ext = os.path.splitext(file.filename or "")[1].lower()
    try: bid = core.save_book(file.file, ext, MAX_MB << 20)
    except ValueError as e: raise HTTPException(413 if "lớn" in str(e) else 400, str(e))
    try: b = core.reader(bid); ch = b.chapters(); sample = b.text(1, min(b.n, 5), 3000)
    except Exception as e: raise HTTPException(400, f"Không đọc được file: {e}")
    return {"book_id": bid, "pages": b.n, "filename": file.filename, "chapters": ch, "has_text": bool(sample.strip()),
            "virtual": ext != ".pdf", "ext": ext}

@app.post("/api/test-ai")
def test_ai(provider: str = Form(...), model: str = Form(...), api_key: str = Form(...)):
    try: core.call_ai(provider, model, api_key, 'Return JSON {"ok":true}')
    except Exception as e: raise HTTPException(400, str(e))
    return {"message": "Kết nối AI thành công."}

@app.post("/api/analyze")
def analyze(book_id: str = Form(...), start_page: int = Form(...), end_page: int = Form(...),
            lang: str = Form(...), level: str = Form(...), provider: str = Form(...),
            model: str = Form(...), api_key: str = Form(...)):
    if lang not in core.LANGS: raise HTTPException(400, "Ngôn ngữ không hỗ trợ")
    try: b = core.reader(book_id)
    except FileNotFoundError: raise HTTPException(404, "BOOK_MISSING: hãy tải lại file")
    text = b.text(start_page, end_page)
    if len(text) < 40: return {"cards": [], "blank": True}
    try: cards = core.parse_cards(core.call_ai(provider, model, api_key, core.build_prompt(lang, level, text)))
    except Exception as e: raise HTTPException(502, f"AI lỗi: {e}")
    for c in cards: c["page"] = start_page
    return {"cards": cards}

class ExportReq(BaseModel):
    deck_title: str = "Ban Học Tập"
    lang: str
    cards: list[dict]

@app.post("/api/export")
def export(req: ExportReq):
    if req.lang not in core.LANGS: raise HTTPException(400, "Ngôn ngữ không hỗ trợ")
    fd, path = tempfile.mkstemp(suffix=".apkg"); os.close(fd)
    try: n, d = core.build_apkg(path, req.deck_title.strip() or "Ban Học Tập", req.lang, req.cards)
    except Exception as e: os.unlink(path); raise HTTPException(500, f"Không xuất được: {e}")
    if not n: os.unlink(path); raise HTTPException(400, "Không có thẻ hợp lệ để xuất.")
    safe = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in req.deck_title)[:60] or "export"
    return FileResponse(path, media_type="application/octet-stream", filename=f"{safe}.apkg",
                        headers={"X-Exported-Count": str(n), "X-Deck-Count": str(d)},
                        background=BackgroundTask(os.unlink, path))

app.mount("/", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static"), html=True), name="static")
