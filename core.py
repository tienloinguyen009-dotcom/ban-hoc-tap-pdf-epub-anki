"""Logic lõi: đọc PDF, gọi AI, dựng thẻ Anki theo mẫu Ban Học Tập (Future Learning Theme)."""
import hashlib, html, json, os, re, time
from pathlib import Path
import requests
from pypdf import PdfReader

BASE = Path(__file__).parent
ASSETS = BASE / "assets"
BOOKS = Path(os.environ.get("BOOK_DIR", "/tmp/books")); BOOKS.mkdir(parents=True, exist_ok=True)

# code: (tên cho AI, hệ cấp độ, kiểu phiên âm)
LANGS = {
    "en": ("English", "CEFR", "IPA"), "fr": ("French", "CEFR", "IPA"),
    "de": ("German", "CEFR", "IPA"), "it": ("Italian", "CEFR", "IPA"),
    "ja": ("Japanese", "JLPT", "hiragana reading (furigana), no slashes"),
    "zh": ("Simplified Chinese", "HSK", "pinyin with tone marks, no slashes"),
}
SLOGAN = "«Chăm lo học hỏi là yêu mến Đức Khôn ngoan.» (Kn 6,17)"
FIELDS = ["Từ vựng", "IPA", "Từ loại", "Nghĩa tiếng Việt", "Nghĩa tiếng Anh", "Ví dụ 1", "Nghĩa ví dụ 1",
          "Ví dụ 2", "Nghĩa ví dụ 2", "Classify", "Đồng nghĩa", "Trái nghĩa", "Sắc độ"]

# ---------------- SÁCH: PDF / EPUB / MOBI / AZW3 / DOC / DOCX ----------------
import json as _json, posixpath, shutil, subprocess, zipfile
from html.parser import HTMLParser
from urllib.parse import unquote
import xml.etree.ElementTree as ET

EXTS = {".pdf", ".epub", ".mobi", ".azw3", ".azw", ".doc", ".docx"}
PAGE_CHARS = 2500   # sách điện tử/Word không có trang: cắt "trang ảo" ~2.500 ký tự

def save_book(stream, ext, max_bytes):
    ext = ext.lower()
    if ext not in EXTS: raise ValueError("Định dạng không hỗ trợ: " + ext)
    h = hashlib.sha1(); tmp = BOOKS / f"up_{time.time_ns()}.tmp"; n = 0
    with open(tmp, "wb") as f:
        while chunk := stream.read(1 << 20):
            n += len(chunk)
            if n > max_bytes: f.close(); tmp.unlink(); raise ValueError("File quá lớn.")
            h.update(chunk); f.write(chunk)
    bid = h.hexdigest()[:20]; raw = BOOKS / f"{bid}{ext}"; tmp.replace(raw)
    if ext != ".pdf" and not (BOOKS / f"{bid}.json").exists():
        try: blocks = _blocks(raw, ext)
        except ValueError: raise
        except Exception as e: raise ValueError(f"Không đọc được file {ext}: {e}")
        pages, chs = _paginate(blocks)
        if not pages: raise ValueError("File không có chữ để đọc (có thể bị DRM hoặc chỉ là ảnh).")
        (BOOKS / f"{bid}.json").write_text(_json.dumps({"pages": pages, "chapters": chs}, ensure_ascii=False), encoding="utf8")
        raw.unlink()
    return bid
save_pdf = lambda stream, mx: save_book(stream, ".pdf", mx)

class _Pdf:
    def __init__(s, p): s.r = PdfReader(str(p)); s.n = len(s.r.pages)
    def chapters(s): return outline_chapters(s.r)
    def text(s, a, b, cap=14000):
        parts = []
        for i in range(a - 1, min(b, s.n)):
            try: t = s.r.pages[i].extract_text() or ""
            except Exception: t = ""
            parts.append(re.sub(r"[ \t]+", " ", t).strip())
        return "\n\n".join(x for x in parts if x)[:cap]

class _Txt:
    def __init__(s, p): d = _json.loads(p.read_text(encoding="utf8")); s.pages = d["pages"]; s.ch = d["chapters"]; s.n = len(s.pages)
    def chapters(s): return s.ch
    def text(s, a, b, cap=14000): return "\n\n".join(s.pages[a - 1:b])[:cap]

def reader(bid):
    bid = re.sub(r"[^0-9a-f]", "", bid)
    if (BOOKS / f"{bid}.json").exists(): return _Txt(BOOKS / f"{bid}.json")
    if (BOOKS / f"{bid}.pdf").exists(): return _Pdf(BOOKS / f"{bid}.pdf")
    raise FileNotFoundError("BOOK_MISSING")

def outline_chapters(r):
    """Chương lấy từ bookmark PDF (cấp cao nhất; nếu chỉ có 1 mục thì lấy cấp con)."""
    n = len(r.pages)
    def walk(items, depth, out):
        for it in items:
            if isinstance(it, list): walk(it, depth + 1, out); continue
            try: out.append((depth, (it.title or "").strip(), r.get_destination_page_number(it) + 1))
            except Exception: pass
    raw = []
    try: walk(r.outline, 0, raw)
    except Exception: return []
    for d in (0, 1):
        lv = sorted({(p, t) for dd, t, p in raw if dd == d and t}, key=lambda x: x[0])
        if len(lv) >= 2: break
    else: return []
    return [{"title": t[:120], "start": p, "end": max(p, (lv[i + 1][0] - 1) if i + 1 < len(lv) else n)} for i, (p, t) in enumerate(lv)]

# --- HTML/XHTML → khối văn bản [(mức, chữ)], mức 1 = tiêu đề chương ---
_BLOCK = {"p", "div", "br", "li", "tr", "section", "article", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "dt", "dd", "pre"}
class _P(HTMLParser):
    def __init__(s, mark): super().__init__(convert_charrefs=True); s.mark = mark; s.out = []; s.buf = []; s.skip = 0
    def flush(s, lvl=0):
        t = re.sub(r"\s+", " ", "".join(s.buf)).strip(); s.buf = []
        if t: s.out.append((lvl, t))
    def handle_starttag(s, tag, a):
        if tag in ("script", "style", "head", "title"): s.skip += 1
        elif tag in _BLOCK: s.flush()
    def handle_endtag(s, tag):
        if tag in ("script", "style", "head", "title"): s.skip = max(0, s.skip - 1)
        elif tag in ("h1", "h2") and s.mark: s.flush(1)
        elif tag in _BLOCK: s.flush()
    def handle_data(s, d):
        if not s.skip: s.buf.append(d)
def _html_blocks(data, mark=False):
    p = _P(mark); p.feed(data if isinstance(data, str) else data.decode("utf-8", "replace")); p.flush(); return p.out

def _epub_blocks(path):
    z = zipfile.ZipFile(path)
    opf = re.search(r'full-path="([^"]+)"', z.read("META-INF/container.xml").decode("utf8", "replace")).group(1)
    od = posixpath.dirname(opf); root = ET.fromstring(z.read(opf))
    loc = lambda e: e.tag.rsplit("}", 1)[-1]
    man = {e.get("id"): e for e in root.iter() if loc(e) == "item"}
    spine = [man[e.get("idref")] for e in root.iter() if loc(e) == "itemref" and e.get("idref") in man]
    full = lambda h: posixpath.normpath(posixpath.join(od, unquote(h.split("#")[0])))
    toc = {}
    for it in man.values():
        try:
            if it.get("media-type") == "application/x-dtbncx+xml":
                for np in ET.fromstring(z.read(full(it.get("href")))).iter():
                    if loc(np) == "navPoint":
                        t = next((x.text for x in np.iter() if loc(x) == "text" and x.text), "")
                        c = next((x.get("src") for x in np.iter() if loc(x) == "content"), "")
                        if t and c: toc.setdefault(full(c), t.strip())
            elif "nav" in (it.get("properties") or ""):
                h = z.read(full(it.get("href"))).decode("utf8", "replace")
                m = re.search(r'<nav[^>]*epub:type="toc"[^>]*>(.*?)</nav>', h, re.S) or re.search(r"<nav.*?</nav>", h, re.S)
                for href, txt in re.findall(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', m.group(1) if m and m.lastindex else (m.group(0) if m else ""), re.S):
                    t = re.sub(r"<[^>]+>|\s+", " ", txt).strip()
                    if t: toc.setdefault(full(href), t)
        except Exception: pass
    use_toc = sum(full(i.get("href")) in toc for i in spine) >= 2
    out = []
    for it in spine:
        if "html" not in (it.get("media-type") or ""): continue
        p = full(it.get("href"))
        try: data = z.read(p)
        except KeyError: continue
        if use_toc and p in toc: out.append((1, toc[p]))
        out += _html_blocks(data, mark=not use_toc)
    return out

def _docx_blocks(path):
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    root = ET.fromstring(zipfile.ZipFile(path).read("word/document.xml")); out = []
    for p in root.iter(W + "p"):
        st = p.find(f"{W}pPr/{W}pStyle"); sty = st.get(W + "val", "") if st is not None else ""
        t = "".join(e.text or "" if e.tag == W + "t" else "\t" if e.tag == W + "tab" else " " if e.tag == W + "br" else "" for e in p.iter()).strip()
        if t: out.append((1 if re.fullmatch(r"(?i)(heading|title|titre|titolo)\s*[12]?|berschrift\s*[12]", sty.replace("Ü", "")) and len(t) < 150 else 0, t))
    return out

def _doc_blocks(path):
    for cmd in (["antiword", "-w", "0", "-m", "UTF-8", str(path)], ["catdoc", "-w", "-d", "utf-8", str(path)]):
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=180)
            if r.returncode == 0 and r.stdout.strip(): return [(0, l.strip()) for l in r.stdout.decode("utf8", "replace").splitlines() if l.strip()]
        except FileNotFoundError: continue
    if shutil.which("soffice"):
        d = BOOKS / f"conv_{time.time_ns()}"; d.mkdir()
        try:
            subprocess.run(["soffice", "--headless", "--convert-to", "docx", "--outdir", str(d), str(path)], capture_output=True, timeout=240)
            return _docx_blocks(next(d.glob("*.docx")))
        finally: shutil.rmtree(d, ignore_errors=True)
    raise ValueError("Máy chủ chưa có antiword/LibreOffice nên chưa đọc được .doc. Hãy lưu thành .docx, hoặc triển khai bằng Docker (đã kèm Dockerfile).")

def _mobi_blocks(path):
    import mobi
    tmp, fp = mobi.extract(str(path))
    try:
        if fp.lower().endswith(".epub"): return _epub_blocks(fp)
        return _html_blocks(Path(fp).read_bytes(), mark=True)
    finally: shutil.rmtree(tmp, ignore_errors=True)

def _blocks(path, ext):
    return {".epub": _epub_blocks, ".docx": _docx_blocks, ".doc": _doc_blocks}.get(ext, _mobi_blocks)(path)

def _paginate(blocks):
    pages, starts, cur, size = [], [], [], 0
    def flush():
        nonlocal cur, size
        if cur: pages.append("\n".join(cur)); cur, size = [], 0
    for lvl, t in blocks:
        if lvl == 1 and len(t) < 150:
            flush(); starts.append((len(pages) + 1, t[:120]))
        cur.append(t); size += len(t)
        if size >= PAGE_CHARS: flush()
    flush()
    seen, chs = set(), []
    for p, t in starts:
        if p <= len(pages) and p not in seen: seen.add(p); chs.append({"title": t, "start": p})
    for i, c in enumerate(chs): c["end"] = chs[i + 1]["start"] - 1 if i + 1 < len(chs) else len(pages)
    return pages, chs

# ---------------- AI ----------------
def build_prompt(lang, level, text, support="Vietnamese"):
    name, scale, rd = LANGS[lang]
    return f"""You are a lexicographer building Anki vocabulary cards from a {name} text.
Select ONLY words/phrases at level {level} or harder ({scale} scale) that actually appear in the text (max 25, skip names, numbers, trivial words). Use dictionary form.
Return JSON: {{"cards":[{{
 "term": dictionary form in {name} (for Japanese use kanji form if normal),
 "reading": {rd},
 "pos": part of speech written in {support},
 "level": the {scale} level only (e.g. B2, C1 / N2 / HSK5),
 "vi": concise meaning in {support},
 "en": short English definition (one clause),
 "ex1": natural example sentence in {name} using the term (prefer a sentence from the text), "ex1_vi": {support} translation,
 "ex2": a second, different example in {name}, "ex2_vi": {support} translation,
 "synonyms": up to 4 near-synonyms in {name}, each as {{"w":word,"vi":short {support} gloss}},
 "antonyms": up to 3 antonyms in {name} in the same format ([] if none exist),
 "shade": ONE line in {support} placing the term on a thesaurus intensity/register scale, e.g. "nhẹ → mạnh: dislike < loathe < detest < abhor — 'detest' mạnh hơn, trang trọng hơn"
}}]}}
Output valid JSON only, no markdown.

TEXT:
{text}"""

def _post(url, **kw):
    err = None
    for i in range(3):
        try:
            r = requests.post(url, timeout=150, **kw)
            if r.status_code in (429, 500, 502, 503, 504): err = f"HTTP {r.status_code}"; time.sleep(4 * (i + 1)); continue
            if r.status_code >= 400:
                try: msg = r.json()["error"]["message"]
                except Exception: msg = r.text[:200]
                raise RuntimeError(f"{r.status_code}: {msg}")
            return r.json()
        except requests.RequestException as e: err = str(e); time.sleep(3)
    raise RuntimeError(err or "Lỗi mạng")

def call_ai(provider, model, key, prompt):
    if provider == "openai":
        d = _post("https://api.openai.com/v1/chat/completions", headers={"Authorization": f"Bearer {key}"},
                  json={"model": model, "response_format": {"type": "json_object"},
                        "messages": [{"role": "user", "content": prompt}]})
        return d["choices"][0]["message"]["content"]
    d = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
              headers={"x-goog-api-key": key},
              json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json"}})
    return "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"])

def parse_cards(raw):
    s = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    d = json.loads(s)
    d = d.get("cards", []) if isinstance(d, dict) else d
    return [c for c in d if isinstance(c, dict) and str(c.get("term", "")).strip() and str(c.get("vi", "")).strip()]

# ---------------- ANKI ----------------
def _chips(items):
    out = []
    for x in items or []:
        w, vi = (x.get("w"), x.get("vi")) if isinstance(x, dict) else (x, "")
        if w: out.append(f'<span class="chip">{html.escape(str(w))}' + (f' <small>({html.escape(str(vi))})</small>' if vi else "") + "</span>")
    return "".join(out)

def card_fields(c, lang):
    e = lambda k: html.escape(str(c.get(k, "") or "").strip())
    rd = e("reading")
    if rd and LANGS[lang][2] == "IPA" and not rd.startswith("/"): rd = f"/{rd.strip('/')}/"
    return [e("term"), rd, e("pos"), e("vi"), e("en"), e("ex1"), e("ex1_vi"), e("ex2"), e("ex2_vi"),
            e("level"), _chips(c.get("synonyms")), _chips(c.get("antonyms")), e("shade")]

def build_apkg(path, deck_title, lang, cards):
    import genanki  # cài qua requirements.txt
    rd = lambda n: (ASSETS / n).read_text(encoding="utf8")
    model = genanki.Model(1794662185727, "Future Learning Theme 10 Fields",
        fields=[{"name": n} for n in FIELDS],
        templates=[{"name": "Card 1", "qfmt": rd("front.html"), "afmt": rd("back.html")}], css=rd("base.css"))
    sid = lambda s: int(hashlib.sha1(s.encode()).hexdigest()[:8], 16) | 1 << 30
    decks, order = {}, []
    for c in cards:
        ch = (c.get("chapter") or "").strip()
        if ch not in order: order.append(ch)
    for i, ch in enumerate(order, 1):
        name = f"{deck_title}::{i:02d}. {ch}" if ch and len(order) > 1 else deck_title
        decks[ch] = genanki.Deck(sid(name), name)
    seen = set(); n = 0
    for c in cards:
        f = card_fields(c, lang)
        if not (f[0] and f[3]) or (c.get("chapter"), f[0].lower()) in seen: continue
        seen.add((c.get("chapter"), f[0].lower()))
        decks[(c.get("chapter") or "").strip()].add_note(genanki.Note(model=model, fields=f,
            guid=genanki.guid_for(deck_title, lang, f[0]), tags=[f"lang_{lang}", "BanHocTap"]))
        n += 1
    pkg = genanki.Package(list(decks.values())); pkg.media_files = [str(ASSETS / "_brand_logo.png")]
    pkg.write_to_file(path)
    return n, len(decks)
