"""Blanc documents: report, PDF, CSV, slides, dashboard, voice note, image."""
import base64
import csv
import html
import io
import json
import os
import re
import shutil
import urllib.request
from pathlib import Path


def _safe_path(workspace, filename):
    ws = Path(workspace).resolve()
    target = (ws / filename).resolve()
    if target != ws and ws not in target.parents:
        raise ValueError("This path is outside the workspace and is not allowed.")
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_ALLOWED_LINK_SCHEMES = ("http://", "https://", "mailto:")


def _link_sub(match):
    """[text](url) -> <a> only for http/https/mailto; otherwise plain text.

    The text is already HTML-escaped, so a quote or tag cannot break
    into the href. Even so, URLs containing escaped quotes/brackets are
    rejected, and schemes such as javascript:/data: never become links.
    """
    label, url = match.group(1), match.group(2)
    if not url.lower().startswith(_ALLOWED_LINK_SCHEMES):
        return label
    if any(bad in url for bad in ("&quot;", "&#x27;", "&lt;", "&gt;")):
        return label
    return f'<a href="{url}">{label}</a>'


def _inline(text):
    text = _LINK_RE.sub(_link_sub, text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"`([^`]+?)`", r"<code>\1</code>", text)
    return text


def _table_cells(line):
    """'| a | b |' -> ['a', 'b'] (outer pipes are optional)."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _table_alignments(line):
    """Separator row '| :--- | ---: |' -> alignments, otherwise None."""
    if "|" not in line:
        return None
    aligns = []
    for cell in _table_cells(line):
        if not re.fullmatch(r":?-{1,}:?", cell):
            return None
        if cell.startswith(":") and cell.endswith(":"):
            aligns.append("center")
        elif cell.endswith(":"):
            aligns.append("right")
        else:
            aligns.append("left")
    return aligns or None


def _render_table(header, aligns, rows):
    def cells(tag, values):
        out = []
        for i, value in enumerate(values):
            align = aligns[i] if i < len(aligns) else "left"
            style = f' style="text-align:{align}"' if align != "left" else ""
            out.append(f"<{tag}{style}>{_inline(value)}</{tag}>")
        return "".join(out)

    width = len(header)
    head = cells("th", header)
    body_rows = []
    for row in rows:
        padded = (row + [""] * width)[:width]
        body_rows.append(f"<tr>{cells('td', padded)}</tr>")
    return ("<table><thead><tr>" + head + "</tr></thead>"
            "<tbody>" + "".join(body_rows) + "</tbody></table>")


def markdown_to_html(md_text, title="Blanc Report"):
    # Escape the full text first (XSS-safe), then apply Markdown.
    escaped = html.escape(md_text or "")
    lines = escaped.splitlines()
    out, in_list = [], False
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        # Table: a --- separator row immediately after the header row.
        if "|" in line and i + 1 < len(lines):
            aligns = _table_alignments(lines[i + 1].strip())
            if aligns is not None:
                if in_list:
                    out.append("</ul>"); in_list = False
                header = _table_cells(line)
                rows = []
                i += 2
                while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                    rows.append(_table_cells(lines[i].strip()))
                    i += 1
                out.append(_render_table(header, aligns, rows))
                continue
        i += 1
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>"); in_list = True
            out.append(f"<li>{_inline(line[2:])}</li>")
            continue
        if in_list:
            out.append("</ul>"); in_list = False
        if not line:
            continue
        if line.startswith("### "):
            out.append(f"<h3>{_inline(line[4:])}</h3>")
        elif line.startswith("## "):
            out.append(f"<h2>{_inline(line[3:])}</h2>")
        elif line.startswith("# "):
            out.append(f"<h1>{_inline(line[2:])}</h1>")
        else:
            out.append(f"<p>{_inline(line)}</p>")
    if in_list:
        out.append("</ul>")
    body = "\n".join(out)
    return ("<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(title)}</title>"
            "<style>body{font-family:system-ui,sans-serif;max-width:800px;margin:40px auto;padding:0 16px;line-height:1.6}"
            "code{background:#eee;padding:2px 5px;border-radius:4px}"
            "table{border-collapse:collapse;margin:16px 0}"
            "th,td{border:1px solid #ccc;padding:6px 12px;text-align:left}"
            "th{background:#f0f0f5}</style></head>"
            f"<body>{body}</body></html>")


def create_report(workspace, filename, title, markdown_text):
    p = _safe_path(workspace, filename)
    p.write_text(markdown_to_html(markdown_text, title), encoding="utf-8")
    return str(p)


def _pdf_escape(s):
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _has_non_latin1(s):
    try:
        s.encode("latin-1")
        return False
    except UnicodeEncodeError:
        return True


# A4 page (points): 595 x 842, chaaron taraf 50pt margin.
_PDF_PAGE_W, _PDF_PAGE_H, _PDF_MARGIN = 595, 842, 50
_PDF_BODY_SIZE, _PDF_TITLE_SIZE = 11, 16
_PDF_BODY_LEADING, _PDF_TITLE_LEADING = 15, 22
# At Helvetica 11pt, ~85 characters fit comfortably on one line (495pt wide).
_PDF_BODY_CHARS, _PDF_TITLE_CHARS = 85, 52


def _wrap_pdf_lines(title, text):
    """List of (line, is_title): the title plus word-wrapped body lines."""
    import textwrap

    entries = []
    for raw in str(title).splitlines() or [""]:
        entries.extend((line, True) for line in
                       textwrap.wrap(raw, _PDF_TITLE_CHARS) or [""])
    entries.append(("", False))
    for raw in str(text).splitlines():
        if not raw.strip():
            entries.append(("", False))
        else:
            entries.extend((line, False) for line in
                           textwrap.wrap(raw, _PDF_BODY_CHARS,
                                         break_long_words=True,
                                         break_on_hyphens=False))
    return entries


def _paginate_pdf(entries):
    """Split entries into pages according to each page's height budget."""
    budget = _PDF_PAGE_H - 2 * _PDF_MARGIN
    pages, current, used = [], [], 0
    for line, is_title in entries:
        height = _PDF_TITLE_LEADING if is_title else _PDF_BODY_LEADING
        if current and used + height > budget:
            pages.append(current)
            current, used = [], 0
        current.append((line, is_title))
        used += height
    if current or not pages:
        pages.append(current)
    return pages


def _pdf_page_stream(entries):
    parts = ["BT", f"{_PDF_MARGIN} {_PDF_PAGE_H - _PDF_MARGIN} Td"]
    font = None
    for i, (line, is_title) in enumerate(entries):
        want = ("/F2", _PDF_TITLE_SIZE) if is_title else ("/F1", _PDF_BODY_SIZE)
        if want != font:
            parts.append(f"{want[0]} {want[1]} Tf")
            font = want
        if i:
            leading = _PDF_TITLE_LEADING if is_title else _PDF_BODY_LEADING
            parts.append(f"0 -{leading} Td")
        safe = _pdf_escape(line.encode("latin-1", "replace").decode("latin-1"))
        parts.append(f"({safe}) Tj")
    parts.append("ET")
    return "\n".join(parts).encode("latin-1", "replace")


def _create_pdf_stdlib(path, title, text):
    """Multi-page PDF using only the standard library. Characters outside Latin-1 become '?'."""
    pages = _paginate_pdf(_wrap_pdf_lines(title, text))
    # Objects: 1=Catalog, 2=Pages, 3=F1 Helvetica, 4=F2 Helvetica-Bold,
    # then a Page + Contents object for each page.
    page_ids = [5 + 2 * i for i in range(len(pages))]
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
    ]
    for page_id, entries in zip(page_ids, pages):
        stream = _pdf_page_stream(entries)
        objects.append(
            ("<< /Type /Page /Parent 2 0 R "
             f"/MediaBox [0 0 {_PDF_PAGE_W} {_PDF_PAGE_H}] "
             f"/Contents {page_id + 1} 0 R "
             "/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>").encode())
        objects.append(b"<< /Length " + str(len(stream)).encode()
                       + b" >>\nstream\n" + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects)+1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    path.write_bytes(bytes(out))


# System fonts for Unicode (Hindi/Devanagari), Windows first.
_UNICODE_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\nirmala.ttf",
    r"C:\Windows\Fonts\mangal.ttf",
    r"C:\Windows\Fonts\arialuni.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def _create_pdf_reportlab(path, title, text):
    """If reportlab is available, build the PDF with it (full Unicode font).

    True only if the PDF was actually created. If reportlab is missing,
    or no Unicode font is available for Hindi text, returns False — the
    caller then takes the standard-library path and adds a clear note
    instead of making a false claim.
    """
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    except Exception:
        return False
    font = bold = None
    for candidate in _UNICODE_FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                pdfmetrics.registerFont(TTFont("BlancUnicode", candidate))
                font = bold = "BlancUnicode"
                break
            except Exception:
                continue
    if font is None:
        if _has_non_latin1(str(title) + str(text)):
            return False  # Hindi will not render correctly without a Unicode font
        font, bold = "Helvetica", "Helvetica-Bold"
    title_style = ParagraphStyle("BlancTitle", fontName=bold, fontSize=16,
                                 leading=22, spaceAfter=6 * mm)
    body_style = ParagraphStyle("BlancBody", fontName=font, fontSize=11,
                                leading=15, spaceAfter=3 * mm)
    story = [Paragraph(html.escape(str(title)) or " ", title_style)]
    for para in str(text).split("\n\n"):
        lines = [html.escape(line) for line in para.splitlines()]
        story.append(Paragraph("<br/>".join(lines) or " ", body_style))
        story.append(Spacer(1, 2 * mm))
    try:
        SimpleDocTemplate(str(path), pagesize=A4,
                          leftMargin=18 * mm, rightMargin=18 * mm,
                          topMargin=18 * mm, bottomMargin=18 * mm,
                          title=str(title)).build(story)
    except Exception:
        return False
    return True


def create_pdf(workspace, filename, title, text):
    """Create a PDF and return its path (str) — for existing callers.

    If reportlab is installed, a full-Unicode PDF is produced. Otherwise
    a standard-library multi-page PDF is produced; for Hindi (non-Latin-1)
    text, the returned string includes a clear note next to the path
    explaining that some characters became '?' and that reportlab or an
    HTML report should be used for Hindi.
    """
    p = _safe_path(workspace, filename)
    if _create_pdf_reportlab(p, title, text):
        return str(p)
    _create_pdf_stdlib(p, title, text)
    if _has_non_latin1(str(title) + str(text)):
        return (f"{p} (Note: Hindi/Unicode characters in this PDF became '?' "
                "because reportlab is not installed. For correct Hindi, "
                "run: pip install reportlab, or create an HTML report instead.)")
    return str(p)


def create_csv(workspace, filename, rows):
    p = _safe_path(workspace, filename)
    with p.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)
    return str(p)


def create_slides(workspace, filename, title, slides):
    p = _safe_path(workspace, filename)
    sections = "\n".join(
        f'<section class="slide"><h2>{html.escape(str(h))}</h2><p>{html.escape(str(b))}</p></section>'
        for h, b in slides)
    doc = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font-family:system-ui,sans-serif;margin:0;background:#111;color:#fff}}
.slide{{display:none;padding:60px;min-height:70vh}}.slide.active{{display:block}}
button{{padding:10px 20px;margin:10px;cursor:pointer}}</style></head>
<body><h1 style="padding:20px 60px">{html.escape(title)}</h1>
{sections}
<div><button onclick="move(-1)">Previous</button><button onclick="move(1)">Next</button></div>
<script>let i=0;const s=document.querySelectorAll('.slide');
function show(){{s.forEach((e,j)=>e.classList.toggle('active',j===i));}}
function move(d){{i=Math.max(0,Math.min(s.length-1,i+d));show();}}show();</script>
</body></html>"""
    p.write_text(doc, encoding="utf-8")
    return str(p)


def create_dashboard(workspace, filename, title, cards):
    p = _safe_path(workspace, filename)
    card_html = "\n".join(
        f'<div class="card"><div class="label">{html.escape(str(l))}</div>'
        f'<div class="value">{html.escape(str(v))}</div></div>' for l, v in cards)
    doc = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font-family:system-ui,sans-serif;margin:40px;background:#f5f5f7}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px}}
.card{{background:#fff;border-radius:12px;padding:24px;box-shadow:0 2px 8px rgba(0,0,0,.08)}}
.label{{color:#666;font-size:14px}}.value{{font-size:32px;font-weight:700;margin-top:8px}}</style></head>
<body><h1>{html.escape(title)}</h1><div class="grid">{card_html}</div></body></html>"""
    p.write_text(doc, encoding="utf-8")
    return str(p)


def voice_note(text, workspace, filename):
    try:
        p = _safe_path(workspace, filename)
    except ValueError:
        raise
    try:
        import edge_tts  # type: ignore
        import asyncio
        async def _make():
            await edge_tts.Communicate(str(text), "hi-IN-SwaraNeural").save(str(p))
        asyncio.run(_make())
        return str(p)
    except ImportError:
        pass
    except Exception as e:
        return f"Voice note could not be created: {e}. Try again or run 'pip install edge-tts'."
    exe = shutil.which("edge-tts")
    if exe:
        import subprocess
        try:
            subprocess.run([exe, "--voice", "hi-IN-SwaraNeural", "--text", str(text),
                            "--write-media", str(p)], timeout=60, check=True, capture_output=True)
            return str(p)
        except Exception as e:
            return f"Voice note could not be created: {e}. Please try again."
    return ("Voice note could not be created: edge-tts is not installed. "
            "To install it, run: pip install edge-tts, then try again.")


def _default_transport(url, headers, data):
    req = urllib.request.Request(url, data=json.dumps(data).encode(),
                                 headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def generate_image(prompt, workspace, filename, env=None, transport=None):
    env = dict(os.environ if env is None else env)
    api_key = env.get("OPENAI_API_KEY", "")
    if not api_key:
        return ("Image could not be generated: OPENAI_API_KEY is not set. "
                "In the .env file, set OPENAI_API_KEY=your-key, then try again.")
    p = _safe_path(workspace, filename)
    base = (env.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    url = f"{base}/images/generations"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    data = {"model": env.get("OPENAI_IMAGE_MODEL", "gpt-image-1"),
            "prompt": str(prompt), "n": 1, "response_format": "b64_json"}
    try:
        resp = (transport or _default_transport)(url, headers, data)
        b64 = resp["data"][0]["b64_json"]
        p.write_bytes(base64.b64decode(b64))
        return str(p)
    except Exception as e:
        return f"Image could not be generated: {e}. Check the key and your internet connection, then try again."
