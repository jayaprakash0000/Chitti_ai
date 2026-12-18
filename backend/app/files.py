import csv
import io
import json
import subprocess
import tempfile
import zipfile
from pathlib import Path

from .config import env

TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv", ".json": "application/json",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".webm": "audio/webm", ".ogg": "audio/ogg",
}
AUDIO = {".mp3", ".wav", ".m4a", ".webm", ".ogg"}


class ExtractionError(Exception):
    pass


def validate(name: str, data: bytes) -> str:
    """Check extension and content signature. The browser's MIME type is not trusted."""
    ext = Path(name).suffix.lower()
    if ext not in TYPES:
        raise ExtractionError(f"Unsupported file type '{ext or name}'.")
    if not data:
        raise ExtractionError("The file is empty.")
    head = data[:16]
    checks = {
        ".pdf": head.startswith(b"%PDF"),
        ".docx": head.startswith(b"PK"), ".xlsx": head.startswith(b"PK"),
        ".doc": head.startswith(b"\xd0\xcf\x11\xe0"),
        ".png": head.startswith(b"\x89PNG"),
        ".jpg": head.startswith(b"\xff\xd8"), ".jpeg": head.startswith(b"\xff\xd8"),
        ".webp": head[:4] == b"RIFF" and head[8:12] == b"WEBP",
        ".wav": head[:4] == b"RIFF" and head[8:12] == b"WAVE",
        ".mp3": head.startswith(b"ID3") or (head[0] == 0xFF and head[1] & 0xE0 == 0xE0),
        ".m4a": head[4:8] == b"ftyp",
        ".webm": head.startswith(b"\x1a\x45\xdf\xa3"),
        ".ogg": head.startswith(b"OggS"),
    }
    if ext in checks:
        if not checks[ext]:
            raise ExtractionError(f"The content does not match a {ext} file.")
    elif b"\x00" in data[:4096]:
        raise ExtractionError("The file looks binary, not text.")
    if ext in (".docx", ".xlsx"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(i.file_size for i in z.infolist()) > 200 * 1024 * 1024:
                    raise ExtractionError("The file expands to an unsafe size.")
        except zipfile.BadZipFile as e:
            raise ExtractionError("The file is corrupted.") from e
    return ext


def _ocr(image) -> str:
    import pytesseract
    wanted = env("OCR_LANGS", "eng+hin")
    have = set(pytesseract.get_languages(config=""))
    langs = "+".join(x for x in wanted.split("+") if x in have) or "eng"
    return pytesseract.image_to_string(image, lang=langs, timeout=60)


def _pdf(data: bytes):
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ExtractionError("The PDF is password protected.")
    if len(reader.pages) > 500:
        raise ExtractionError("PDFs over 500 pages are not supported.")
    rendered, ocr_used = None, 0
    for i, page in enumerate(reader.pages):
        text = (page.extract_text() or "").strip()
        if len(text) < 20 and ocr_used < 30:
            import pypdfium2
            rendered = rendered or pypdfium2.PdfDocument(data)
            ocr_used += 1
            text = _ocr(rendered[i].render(scale=2).to_pil()).strip() or text
            yield f"page {i + 1} (OCR)", text
        else:
            yield f"page {i + 1}", text


def _docx(data: bytes):
    from docx import Document
    doc = Document(io.BytesIO(data))
    heading, buf = "start", []
    for p in doc.paragraphs:
        if p.style.name.startswith("Heading") and p.text.strip():
            if buf:
                yield f"section: {heading}", "\n".join(buf)
            heading, buf = p.text.strip()[:80], []
        buf.append(p.text)
    yield f"section: {heading}", "\n".join(buf)
    for n, table in enumerate(doc.tables, 1):
        yield f"table {n}", "\n".join(" | ".join(c.text for c in r.cells) for r in table.rows)


def _doc(data: bytes):
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.doc"
        src.write_bytes(data)
        try:
            subprocess.run(["soffice", "--headless", "--convert-to", "docx", "--outdir", tmp, str(src)],
                           check=True, capture_output=True, timeout=90)
            converted = (Path(tmp) / "in.docx").read_bytes()
        except (OSError, subprocess.SubprocessError) as e:
            raise ExtractionError("Legacy .doc conversion failed (LibreOffice is required).") from e
    yield from _docx(converted)


def _rows(label: str, rows):
    block, start = [], 1
    for i, row in enumerate(rows, 1):
        if i > 20000:
            raise ExtractionError("Spreadsheets over 20,000 rows are not supported.")
        block.append(" | ".join("" if v is None else str(v) for v in row))
        if len(block) == 40:
            yield f"{label} rows {start}-{i}", "\n".join(block)
            block, start = [], i + 1
    if block:
        yield f"{label} rows {start}-{start + len(block) - 1}", "\n".join(block)


def _xlsx(data: bytes):
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    for ws in wb.worksheets:
        yield from _rows(f"sheet '{ws.title}'", ws.iter_rows(values_only=True))


def extract(ext: str, data: bytes) -> list[tuple[str, str]]:
    try:
        if ext == ".pdf":
            parts = list(_pdf(data))
        elif ext == ".docx":
            parts = list(_docx(data))
        elif ext == ".doc":
            parts = list(_doc(data))
        elif ext == ".xlsx":
            parts = list(_xlsx(data))
        elif ext in (".png", ".jpg", ".jpeg", ".webp"):
            from PIL import Image
            parts = [("image (OCR)", _ocr(Image.open(io.BytesIO(data))))]
        else:
            text = data.decode("utf-8-sig", errors="replace")
            if ext == ".csv":
                parts = list(_rows("csv", csv.reader(io.StringIO(text))))
            elif ext == ".json":
                parts = [("json", json.dumps(json.loads(text), indent=1, ensure_ascii=False))]
            else:
                parts = [("text", text)]
    except ExtractionError:
        raise
    except Exception as e:
        raise ExtractionError(f"Could not read the file ({type(e).__name__}).") from e
    parts = [(loc, t.strip()) for loc, t in parts if t.strip()]
    if not parts:
        raise ExtractionError("No readable text was found in this file.")
    return parts


def chunk(parts: list[tuple[str, str]], size: int = 1500, overlap: int = 200) -> list[tuple[str, str]]:
    out = []
    for loc, text in parts:
        i = 0
        while i < len(text):
            out.append((loc, text[i:i + size]))
            if i + size >= len(text):
                break
            i += size - overlap
    if len(out) > 3000:
        raise ExtractionError("The document is too large to index.")
    return out
