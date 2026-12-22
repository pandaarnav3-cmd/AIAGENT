"""PANDAOX AI Studio: AI PPT Maker, AI Docs Maker & Plan-Based Q&A Document Converter."""

import base64
import html as html_lib
import io
import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import quote

import requests
from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor
from flask import Blueprint, Response, g, jsonify, request, send_file
from admin_features import _today_key
from math_fmt import (
    format_math_in_text,
    latex_to_unicode,
    split_docx_math_runs,
    unicode_scripts_to_reportlab_xml,
)
from pypdf import PdfReader
from pymongo import DESCENDING
from pymongo.errors import PyMongoError
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    Image as RLImage,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

SUPPORTED_LANGUAGES = [
    {"code": "auto", "name": "Auto-Detect"},
    {"code": "en", "name": "English"},
    {"code": "hi", "name": "Hindi (हिन्दी)"},
    {"code": "or", "name": "Odia (ଓଡ଼ିଆ)"},
    {"code": "bn", "name": "Bengali (বাংলা)"},
    {"code": "ta", "name": "Tamil (தமிழ்)"},
    {"code": "te", "name": "Telugu (తెలుగు)"},
    {"code": "mr", "name": "Marathi (मराठी)"},
    {"code": "gu", "name": "Gujarati (ગુજરાતી)"},
    {"code": "kn", "name": "Kannada (ಕನ್ನಡ)"},
    {"code": "ml", "name": "Malayalam (മലയാളം)"},
    {"code": "pa", "name": "Punjabi (ਪੰਜਾਬੀ)"},
    {"code": "ur", "name": "Urdu (اردو)"},
    {"code": "es", "name": "Spanish"},
    {"code": "fr", "name": "French"},
    {"code": "de", "name": "German"},
    {"code": "zh", "name": "Chinese"},
    {"code": "ja", "name": "Japanese"},
    {"code": "ko", "name": "Korean"},
    {"code": "ar", "name": "Arabic"},
    {"code": "pt", "name": "Portuguese"},
    {"code": "ru", "name": "Russian"},
]
LANG_NAME_MAP = {x["code"]: x["name"] for x in SUPPORTED_LANGUAGES}

DOC_TEMPLATES = {
    "assignment": "College Assignment",
    "project_report": "Project Report",
    "research_paper": "Research Paper",
    "business_proposal": "Business Proposal",
    "official_letter": "Official Letter",
    "application": "Application",
    "meeting_report": "Meeting Report",
    "custom": "Custom Document",
}

MARGIN_MAP_IN = {
    "narrow": 0.5,
    "normal": 0.85,
    "wide": 1.25,
}


def _utc_now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.isoformat() if isinstance(dt, datetime) else None


def _safe_filename(name: str, ext: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_\- ]+", "", (name or "PANDAOX-Document")).strip().replace(" ", "_")
    clean = clean[:60] or "PANDAOX_Document"
    return f"{clean}.{ext.lstrip('.')}"


MAX_STUDIO_UPLOAD_BYTES = 5 * 1024 * 1024


def _extract_uploaded_text(filename: str, raw_bytes: bytes) -> str:
    """Extract plain text from uploaded PDF, DOCX, PPTX, or TXT bytes."""
    ext = (filename.rsplit(".", 1)[-1] if "." in (filename or "") else "").lower()
    if ext == "pdf":
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = []
        for page in reader.pages[:40]:
            t = (page.extract_text() or "").strip()
            if t:
                pages.append(t)
        return "\n\n".join(pages).strip()
    if ext == "docx":
        doc = DocxDocument(io.BytesIO(raw_bytes))
        parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for tbl in doc.tables:
            for row in tbl.rows:
                vals = [c.text.strip() for c in row.cells if c.text.strip()]
                if vals:
                    parts.append(" | ".join(vals))
        return "\n".join(parts).strip()
    if ext == "pptx":
        slides_txt = []
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            slide_files = sorted(
                (n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                key=lambda s: int(re.search(r"(\d+)\.xml$", s).group(1)),
            )
            for idx, sname in enumerate(slide_files[:40], start=1):
                root = ET.fromstring(zf.read(sname))
                texts = [el.text.strip() for el in root.iter() if el.tag.endswith("}t") and el.text and el.text.strip()]
                if texts:
                    slides_txt.append(f"Slide {idx}: " + " | ".join(texts))
        return "\n".join(slides_txt).strip()
    # Default: TXT / MD / CSV
    try:
        return raw_bytes.decode("utf-8", errors="replace").strip()
    except Exception:
        return ""


def _read_request_file_text(
    data: dict,
    extract_image_text_fn=None,
    *,
    name_key: str = "file_name",
    data_key: str = "file_data",
    form_key: str = "file",
) -> tuple:
    """Support either multipart file upload or base64 JSON {file_name, file_data} for PDF, DOCX, PPTX, TXT, and Images (max 5 MB)."""
    fname = ""
    raw = b""
    mime_hint = ""
    if request.files and form_key in request.files:
        f = request.files[form_key]
        fname = f.filename or "upload.txt"
        raw = f.read()
        mime_hint = (f.mimetype or "").lower()
    else:
        fname = (data.get(name_key) or "").strip()
        b64 = (data.get(data_key) or "").strip()
        if fname and b64:
            if "," in b64 and b64.startswith("data:"):
                hdr, b64 = b64.split(",", 1)
                mime_hint = hdr[5:].split(";", 1)[0].strip().lower()
            raw = base64.b64decode(b64)

    if not raw:
        return "", ""
    if len(raw) > MAX_STUDIO_UPLOAD_BYTES:
        raise ValueError("Uploaded file must be 5 MB or smaller.")

    ext = (fname.rsplit(".", 1)[-1] if "." in (fname or "") else "").lower()
    is_img = mime_hint.startswith("image/") or ext in ("png", "jpg", "jpeg", "webp", "gif")
    if is_img:
        if not extract_image_text_fn:
            raise ValueError("Image OCR is not configured on the server.")
        if not mime_hint.startswith("image/"):
            mime_hint = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext or 'png'}"
        text = extract_image_text_fn(mime_hint, base64.b64encode(raw).decode("ascii"))
        return fname, (text or "").strip()

    return fname, _extract_uploaded_text(fname, raw)


def _extract_json_block(text: str):
    """Extract first valid JSON object from an LLM response."""
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw, strict=False)
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", raw)
    if m:
        return json.loads(m.group(0), strict=False)
    raise ValueError("AI did not return valid JSON.")


def _format_html_math(content_html: str) -> str:
    """Convert LaTeX display/inline math inside HTML into styled .math-block & Unicode math, keeping tags intact."""
    if not content_html:
        return ""
    s = content_html

    def _display_repl(m):
        expr = m.group(1) if m.group(1) is not None else m.group(2)
        # Strip any accidental <br> inside multi-line equations
        expr_clean = re.sub(r"<br\s*/?>", " ", expr, flags=re.IGNORECASE)
        expr_clean = html_lib.unescape(re.sub(r"<[^>]+>", "", expr_clean)).strip()
        uni = latex_to_unicode(expr_clean)
        return f'<div class="math-block">{html_lib.escape(uni)}</div>'

    s = re.sub(r"\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]", _display_repl, s)

    # Convert inline math ONLY inside text nodes (outside <tag ...> attributes)
    parts = re.split(r"(<[^>]+>)", s)
    for i in range(0, len(parts), 2):
        if parts[i] and ("$" in parts[i] or "\\(" in parts[i]):
            unesc = html_lib.unescape(parts[i])
            conv = format_math_in_text(unesc)
            parts[i] = html_lib.escape(conv)
    return "".join(parts)


def _strip_code_fences(text: str, lang_hint: str = "html") -> str:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(rf"^```(?:{lang_hint}|markdown|md)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw)
    return raw.strip()


def _markdown_to_simple_html(md: str) -> str:
    """Convert AI markdown (including single- & multi-line LaTeX math) into clean HTML blocks."""
    raw = (md or "").replace("\r\n", "\n")

    # Pre-extract display math blocks ($$...$$ and \[...\]) before line splitting
    # so multi-line equations stay intact as dedicated centered math blocks.
    math_slots = {}

    def _stash_math(m):
        idx = len(math_slots)
        token = f"__PANDAOX_MATH_{idx}__"
        expr = m.group(1) if m.group(1) is not None else m.group(2)
        math_slots[token] = latex_to_unicode(expr)
        return f"\n{token}\n"

    raw = re.sub(r"\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]", _stash_math, raw)
    lines = raw.split("\n")
    out = []
    in_ul = False
    in_ol = False
    in_code = False
    code_buf = []

    def close_lists():
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    def inline_fmt(s: str) -> str:
        s = format_math_in_text(s)
        s = html_lib.escape(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", s)
        s = re.sub(r"`([^`]+?)`", r"<b>\1</b>", s)
        return s

    for line in lines:
        stripped = line.strip()
        if stripped in math_slots:
            close_lists()
            out.append(f'<div class="math-block">{html_lib.escape(math_slots[stripped])}</div>')
            continue
        if stripped.startswith("```"):
            close_lists()
            if in_code:
                out.append(f"<p>{html_lib.escape(chr(10).join(code_buf))}</p>")
                code_buf = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(line)
            continue
        if not stripped:
            close_lists()
            continue
        if re.fullmatch(r"[-*_]{3,}", stripped):
            close_lists()
            out.append("<hr/>")
            continue
        if stripped.startswith("### "):
            close_lists()
            out.append(f"<h3>{inline_fmt(stripped[4:])}</h3>")
        elif stripped.startswith("## "):
            close_lists()
            out.append(f"<h2>{inline_fmt(stripped[3:])}</h2>")
        elif stripped.startswith("# "):
            close_lists()
            out.append(f"<h1>{inline_fmt(stripped[2:])}</h1>")
        elif re.match(r"^[-*•]\s+", stripped):
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            bullet_txt = re.sub(r"^[-*•]\s+", "", stripped)
            out.append(f"<li>{inline_fmt(bullet_txt)}</li>")
        elif re.match(r"^(\d+)[.)]\s+", stripped):
            if in_ul:
                out.append("</ul>")
                in_ul = False
            m_num = re.match(r"^(\d+)[.)]\s+", stripped)
            start_num = int(m_num.group(1))
            if not in_ol:
                out.append(f'<ol start="{start_num}">' if start_num > 1 else "<ol>")
                in_ol = True
            num_txt = stripped[m_num.end():]
            out.append(f"<li>{inline_fmt(num_txt)}</li>")
        else:
            close_lists()
            out.append(f"<p>{inline_fmt(stripped)}</p>")

    close_lists()
    if in_code and code_buf:
        out.append(f"<p>{html_lib.escape(chr(10).join(code_buf))}</p>")
    result = "\n".join(out)
    for tok, uni in math_slots.items():
        if tok in result:
            result = result.replace(tok, html_lib.escape(uni))
    return result


class _SimpleHTMLBlockParser(HTMLParser):
    """Parse rich-editor HTML into structured blocks (h1/h2/h3, p, ul/ol, table, img, hr, pagebreak)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self._block_tag = None
        self._buf = []
        self._list_type = None
        self._list_start = 1
        self._list_items = []
        self._in_table = False
        self._rows = []
        self._current_row = []
        self._in_cell = False
        self._cell_buf = []
        self._bold = False
        self._italic = False
        self._underline = False

    def _flush_block(self):
        if self._block_tag:
            text = "".join(self._buf).strip()
            if text:
                if self._block_tag == "li":
                    self._list_items.append(text)
                else:
                    self.blocks.append({"type": self._block_tag, "text": text})
            self._buf = []
            self._block_tag = None

    def _flush_list(self):
        if self._list_items:
            self.blocks.append({"type": self._list_type or "ul", "start": self._list_start, "items": list(self._list_items)})
            self._list_items = []
        self._list_type = None
        self._list_start = 1

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attr_map = dict(attrs)
        if tag in ("h1", "h2", "h3", "p", "div", "blockquote"):
            if self._in_cell:
                if self._cell_buf:
                    self._cell_buf.append(" ")
                return
            self._flush_block()
            if self._list_type and tag != "li":
                self._flush_list()
            cls = attr_map.get("class", "")
            if "page-break" in cls:
                self.blocks.append({"type": "pagebreak"})
                return
            if "math-block" in cls:
                self._block_tag = "math"
                return
            self._block_tag = tag if tag in ("h1", "h2", "h3") else "p"
        elif tag in ("ul", "ol"):
            self._flush_block()
            self._flush_list()
            self._list_type = tag
            try:
                self._list_start = max(1, int(attr_map.get("start", 1)))
            except (TypeError, ValueError):
                self._list_start = 1
        elif tag == "li":
            self._flush_block()
            self._block_tag = "li"
        elif tag == "br":
            if self._in_cell:
                self._cell_buf.append(" ")
            else:
                self._buf.append("\n")
        elif tag == "hr":
            self._flush_block()
            self._flush_list()
            self.blocks.append({"type": "hr"})
        elif tag == "table":
            self._flush_block()
            self._flush_list()
            self._in_table = True
            self._rows = []
        elif tag == "tr" and self._in_table:
            self._current_row = []
        elif tag in ("td", "th") and self._in_table:
            self._in_cell = True
            self._cell_buf = []
        elif tag == "img":
            src = (attr_map.get("src") or "").strip()
            if src:
                self._flush_block()
                self.blocks.append({"type": "img", "src": src, "alt": attr_map.get("alt", "")})
        elif tag in ("b", "strong"):
            self._bold = True
        elif tag in ("i", "em"):
            self._italic = True
        elif tag == "u":
            self._underline = True

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("h1", "h2", "h3", "p", "div", "blockquote", "li"):
            if not self._in_cell:
                self._flush_block()
        elif tag in ("ul", "ol"):
            self._flush_block()
            self._flush_list()
        elif tag in ("td", "th") and self._in_table:
            self._current_row.append("".join(self._cell_buf).strip())
            self._in_cell = False
            self._cell_buf = []
        elif tag == "tr" and self._in_table:
            if self._current_row:
                self._rows.append(self._current_row)
            self._current_row = []
        elif tag == "table" and self._in_table:
            if self._rows:
                self.blocks.append({"type": "table", "rows": self._rows})
            self._in_table = False
            self._rows = []
        elif tag in ("b", "strong"):
            self._bold = False
        elif tag in ("i", "em"):
            self._italic = False
        elif tag == "u":
            self._underline = False

    def handle_data(self, data):
        if not data:
            return
        if self._in_cell:
            self._cell_buf.append(data)
        else:
            if not self._block_tag and data.strip():
                self._block_tag = "p"
            self._buf.append(data)

    def get_blocks(self):
        self._flush_block()
        self._flush_list()
        return self.blocks


def _html_to_blocks(content_html: str) -> list:
    parser = _SimpleHTMLBlockParser()
    parser.feed(content_html or "")
    blocks = parser.get_blocks()
    if not blocks and (content_html or "").strip():
        clean = re.sub(r"<[^>]+>", " ", content_html).strip()
        if clean:
            blocks = [{"type": "p", "text": clean}]
    # Ensure every text block (including Docs Maker editor content) converts any raw LaTeX math cleanly.
    for b in blocks:
        if b["type"] == "math":
            b["text"] = format_math_in_text(b.get("text", ""))
        elif b["type"] in ("h1", "h2", "h3", "p"):
            b["text"] = format_math_in_text(b.get("text", ""))
        elif b["type"] in ("ul", "ol"):
            b["items"] = [format_math_in_text(it) for it in b.get("items", [])]
        elif b["type"] == "table":
            b["rows"] = [[format_math_in_text(c) for c in r] for r in b.get("rows", [])]
    return blocks


_PDF_FONT_CACHE = {"name": None, "bold": None}


def _register_unicode_pdf_font() -> tuple:
    """Register a Unicode TTF font for ReportLab so math symbols (√, ∑, ∫, π, ≤, ≥, ²) render sharply."""
    if _PDF_FONT_CACHE["name"]:
        return _PDF_FONT_CACHE["name"], _PDF_FONT_CACHE["bold"]

    candidates = [
        ("DejaVuSans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("DejaVuSansUsr", "/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
        ("FreeSans", "/usr/share/fonts/truetype/freefont/FreeSans.ttf", "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
        ("NotoSans", "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
        ("ArialUnicode", "/Library/Fonts/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf"),
        ("ArialUnicodeSys", "/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
        ("LiberationSans", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    ]
    for fam, reg_path, bold_path in candidates:
        if os.path.exists(reg_path):
            try:
                pdfmetrics.registerFont(TTFont(fam, reg_path))
                bold_name = fam
                if bold_path != reg_path and os.path.exists(bold_path):
                    pdfmetrics.registerFont(TTFont(fam + "-Bold", bold_path))
                    bold_name = fam + "-Bold"
                _PDF_FONT_CACHE["name"] = fam
                _PDF_FONT_CACHE["bold"] = bold_name
                return fam, bold_name
            except Exception:
                continue
    _PDF_FONT_CACHE["name"] = "Helvetica"
    _PDF_FONT_CACHE["bold"] = "Helvetica-Bold"
    return "Helvetica", "Helvetica-Bold"


def _fetch_image_bytes(src: str):
    """Load data-URI or safe HTTPS image bytes for embedding into DOCX/PDF."""
    if not src:
        return None
    try:
        if src.startswith("data:image/"):
            b64 = src.split(",", 1)[1]
            return base64.b64decode(b64)
        if src.startswith(("https://", "http://")):
            r = requests.get(src, timeout=10)
            if r.ok and r.content and len(r.content) <= 5 * 1024 * 1024:
                return r.content
    except Exception:
        return None
    return None


def _add_word_page_number_field(paragraph):
    run = paragraph.add_run("Page ")
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(110, 118, 134)

    fld1 = OxmlElement("w:fldSimple")
    fld1.set(qn("w:instr"), "PAGE")
    paragraph._p.append(fld1)

    r_of = paragraph.add_run(" of ")
    r_of.font.size = Pt(9)
    r_of.font.color.rgb = RGBColor(110, 118, 134)

    fld2 = OxmlElement("w:fldSimple")
    fld2.set(qn("w:instr"), "NUMPAGES")
    paragraph._p.append(fld2)


def _add_docx_math_runs(
    paragraph,
    text: str,
    *,
    font_name=None,
    size_pt=None,
    color_rgb=None,
    bold: bool = False,
    italic: bool = False,
):
    """Add runs to a python-docx paragraph with native Word superscript/subscript formatting."""
    for kind, chunk in split_docx_math_runs(text or ""):
        if not chunk:
            continue
        r = paragraph.add_run(chunk)
        if font_name:
            r.font.name = font_name
        if size_pt is not None:
            r.font.size = Pt(size_pt)
        if color_rgb is not None:
            r.font.color.rgb = color_rgb
        if bold:
            r.bold = True
        if italic:
            r.italic = True
        if kind == "sup":
            r.font.superscript = True
        elif kind == "sub":
            r.font.subscript = True


def _enforce_mandatory_footer(footer_text: str) -> str:
    """Ensure 'Generated by PANDAOX AI' is always present in every document footer."""
    eff = (footer_text or "").strip()
    if not eff:
        return "Generated by PANDAOX AI"
    if "generated by pandaox ai" not in eff.lower():
        return f"{eff}   |   Generated by PANDAOX AI"
    return eff


def _build_docx_bytes(
    *,
    title: str,
    content_html: str,
    margin_name: str = "normal",
    header_text: str = "",
    footer_text: str = "",
    page_numbers: bool = True,
    font_name: str = "Calibri",
) -> bytes:
    doc = DocxDocument()
    margin_in = MARGIN_MAP_IN.get(margin_name, 0.85)
    for sec in doc.sections:
        sec.top_margin = Inches(margin_in)
        sec.bottom_margin = Inches(margin_in)
        sec.left_margin = Inches(margin_in)
        sec.right_margin = Inches(margin_in)
        if header_text:
            hp = sec.header.paragraphs[0]
            hp.text = header_text
            hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            if hp.runs:
                hp.runs[0].font.size = Pt(9)
                hp.runs[0].font.color.rgb = RGBColor(100, 110, 130)
        eff_footer = _enforce_mandatory_footer(footer_text)
        fp = sec.footer.paragraphs[0]
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fr = fp.add_run(eff_footer + ("   |   " if page_numbers else ""))
        fr.font.size = Pt(9)
        fr.font.color.rgb = RGBColor(100, 110, 130)
        if page_numbers:
            _add_word_page_number_field(fp)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = font_name or "Calibri"
    normal_style.font.size = Pt(11)

    if title:
        h = doc.add_heading(title, level=0)
        h.alignment = WD_ALIGN_PARAGRAPH.LEFT
        for r in h.runs:
            r.font.color.rgb = RGBColor(17, 24, 39)

    for b in _html_to_blocks(content_html):
        t = b["type"]
        if t == "h1":
            doc.add_heading(b["text"], level=1)
        elif t == "h2":
            doc.add_heading(b["text"], level=2)
        elif t == "h3":
            doc.add_heading(b["text"], level=3)
        elif t == "math":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(8)
            p.paragraph_format.left_indent = Inches(0.25)
            p.paragraph_format.right_indent = Inches(0.25)
            # Soft textbook callout shading + subtle accent left border
            pPr = p._p.get_or_add_pPr()
            pPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="F1F5F9"/>'))
            pPr.append(parse_xml(f'<w:pBdr {nsdecls("w")}><w:left w:val="single" w:sz="12" w:space="8" w:color="4F46E5"/></w:pBdr>'))
            _add_docx_math_runs(
                p,
                b["text"],
                font_name="Cambria Math",
                size_pt=12,
                color_rgb=RGBColor(15, 23, 42),
            )
        elif t == "p":
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.line_spacing = 1.2
            _add_docx_math_runs(p, b["text"])
        elif t == "ul":
            for item in b["items"]:
                p = doc.add_paragraph(style="List Bullet")
                _add_docx_math_runs(p, item)
        elif t == "ol":
            for item in b["items"]:
                p = doc.add_paragraph(style="List Number")
                _add_docx_math_runs(p, item)
        elif t == "table":
            rows = b["rows"]
            max_cols = max((len(r) for r in rows), default=0)
            if max_cols:
                tbl = doc.add_table(rows=len(rows), cols=max_cols)
                tbl.style = "Light Grid Accent 1"
                for ri, row in enumerate(rows):
                    for ci in range(max_cols):
                        cell_txt = row[ci] if ci < len(row) else ""
                        cp = tbl.cell(ri, ci).paragraphs[0]
                        cp.text = ""
                        _add_docx_math_runs(cp, cell_txt)
                doc.add_paragraph("")
        elif t == "img":
            raw_img = _fetch_image_bytes(b["src"])
            if raw_img:
                try:
                    p_img = doc.add_paragraph()
                    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p_img.add_run().add_picture(io.BytesIO(raw_img), width=Inches(4.8))
                except Exception:
                    pass
        elif t == "hr":
            doc.add_paragraph("_" * 55)
        elif t == "pagebreak":
            doc.add_page_break()

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _build_pdf_bytes(
    *,
    title: str,
    content_html: str,
    margin_name: str = "normal",
    header_text: str = "",
    footer_text: str = "",
    page_numbers: bool = True,
) -> bytes:
    buf = io.BytesIO()
    m = MARGIN_MAP_IN.get(margin_name, 0.85) * inch
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=m,
        rightMargin=m,
        topMargin=m + (0.2 * inch if header_text else 0),
        bottomMargin=m + 0.2 * inch,
        title=title or "PANDAOX Document",
    )

    pdf_font, pdf_font_bold = _register_unicode_pdf_font()
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("PxTitle", parent=styles["Title"], fontName=pdf_font_bold, fontSize=20, leading=25, textColor=colors.HexColor("#111827"), spaceAfter=12, alignment=TA_LEFT)
    h1_st = ParagraphStyle("PxH1", parent=styles["Heading1"], fontName=pdf_font_bold, fontSize=15, leading=20, textColor=colors.HexColor("#1e293b"), spaceBefore=10, spaceAfter=5)
    h2_st = ParagraphStyle("PxH2", parent=styles["Heading2"], fontName=pdf_font_bold, fontSize=12.5, leading=17, textColor=colors.HexColor("#334155"), spaceBefore=8, spaceAfter=4)
    h3_st = ParagraphStyle("PxH3", parent=styles["Heading3"], fontName=pdf_font_bold, fontSize=11, leading=15, textColor=colors.HexColor("#475569"), spaceBefore=6, spaceAfter=3)
    body_st = ParagraphStyle("PxBody", parent=styles["Normal"], fontName=pdf_font, fontSize=10.5, leading=15, textColor=colors.HexColor("#1f2937"), spaceAfter=6, alignment=TA_LEFT)
    math_st = ParagraphStyle("PxMath", parent=styles["Normal"], fontName=pdf_font, fontSize=10.5, leading=20, textColor=colors.HexColor("#0f172a"), alignment=TA_CENTER, backColor=colors.HexColor("#f1f5f9"), borderPadding=(8, 10, 8, 10), spaceBefore=6, spaceAfter=8)

    story = []
    if title:
        story.append(Paragraph(html_lib.escape(title), title_st))
        story.append(HRFlowable(width="100%", thickness=1.2, color=colors.HexColor("#4f46e5"), spaceAfter=10))

    def _rl_safe(txt: str) -> str:
        # Escape XML first, then convert Unicode super/sub scripts into native ReportLab <super>/<sub> tags
        # so glyphs like ᵢ or ₐ never render as blank boxes in PDF viewers.
        return unicode_scripts_to_reportlab_xml(html_lib.escape(txt or "")).replace("\n", "<br/>")

    for b in _html_to_blocks(content_html):
        t = b["type"]
        safe_txt = _rl_safe(b.get("text", ""))
        if t == "h1":
            story.append(Paragraph(safe_txt, h1_st))
        elif t == "h2":
            story.append(Paragraph(safe_txt, h2_st))
        elif t == "h3":
            story.append(Paragraph(safe_txt, h3_st))
        elif t == "math":
            story.append(Paragraph(safe_txt, math_st))
        elif t == "p":
            story.append(Paragraph(safe_txt, body_st))
        elif t in ("ul", "ol"):
            items = [ListItem(Paragraph(_rl_safe(it), body_st)) for it in b["items"]]
            lf_kwargs = {
                "bulletType": "bullet" if t == "ul" else "1",
                "leftIndent": 16,
                "spaceAfter": 6,
            }
            if t == "ol":
                lf_kwargs["start"] = int(b.get("start", 1))
                lf_kwargs["bulletFormat"] = "%s."
            story.append(ListFlowable(items, **lf_kwargs))
        elif t == "table":
            rows = [[Paragraph(_rl_safe(c), body_st) for c in r] for r in b["rows"]]
            max_cols = max((len(r) for r in rows), default=0)
            if max_cols:
                norm_rows = [r + [""] * (max_cols - len(r)) for r in rows]
                tbl = Table(norm_rows, repeatRows=1)
                tbl.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2ff")),
                            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                            ("FONTNAME", (0, 0), (-1, 0), pdf_font_bold),
                            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("TOPPADDING", (0, 0), (-1, -1), 5),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                        ]
                    )
                )
                story.append(tbl)
                story.append(Spacer(1, 8))
        elif t == "img":
            raw_img = _fetch_image_bytes(b["src"])
            if raw_img:
                try:
                    img = RLImage(io.BytesIO(raw_img), width=4.6 * inch, height=2.9 * inch, kind="proportional")
                    story.append(Spacer(1, 6))
                    story.append(img)
                    story.append(Spacer(1, 8))
                except Exception:
                    pass
        elif t == "hr":
            story.append(HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#cbd5e1"), spaceBefore=4, spaceAfter=6))
        elif t == "pagebreak":
            story.append(PageBreak())

    if not story:
        story.append(Paragraph(" ", body_st))

    def draw_hf(canvas, doc_obj):
        canvas.saveState()
        w, h = A4
        canvas.setFont(pdf_font, 8.5)
        canvas.setFillColor(colors.HexColor("#64748b"))
        if header_text:
            canvas.drawRightString(w - m, h - 0.45 * inch, header_text[:90])
        eff_footer = _enforce_mandatory_footer(footer_text)
        foot_parts = [eff_footer[:110]]
        if page_numbers:
            foot_parts.append(f"Page {doc_obj.page}")
        canvas.drawCentredString(w / 2.0, 0.42 * inch, "   |   ".join(foot_parts))
        canvas.restoreState()

    doc.build(story, onFirstPage=draw_hf, onLaterPages=draw_hf)
    return buf.getvalue()


def _html_to_plain_text(title: str, content_html: str) -> str:
    parts = [title.strip(), "=" * max(12, len(title.strip())), ""] if title.strip() else []
    for b in _html_to_blocks(content_html):
        t = b["type"]
        if t in ("h1", "h2", "h3"):
            parts.append(b["text"].upper() if t == "h1" else b["text"])
            parts.append("")
        elif t == "math":
            parts.append("    " + b["text"])
            parts.append("")
        elif t == "p":
            parts.append(b["text"])
            parts.append("")
        elif t == "ul":
            for it in b["items"]:
                parts.append(f"- {it}")
            parts.append("")
        elif t == "ol":
            for i, it in enumerate(b["items"], 1):
                parts.append(f"{i}. {it}")
            parts.append("")
        elif t == "table":
            for r in b["rows"]:
                parts.append(" | ".join(r))
            parts.append("")
        elif t == "hr":
            parts.append("-" * 40)
        elif t == "pagebreak":
            parts.append("\n--- PAGE BREAK ---\n")
    return "\n".join(parts).strip()


def _parse_docx_cell_shading(cell, hex_color: str):
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>'))


def _set_docx_cell_margins(cell, top=110, bottom=110, left=160, right=160):
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(
        parse_xml(
            f'<w:tcMar {nsdecls("w")}>'
            f'<w:top w:w="{top}" w:type="dxa"/><w:bottom w:w="{bottom}" w:type="dxa"/>'
            f'<w:left w:w="{left}" w:type="dxa"/><w:right w:w="{right}" w:type="dxa"/>'
            f'</w:tcMar>'
        )
    )


def _set_docx_table_borders(table, border_hex="CBD5E1", sz="4", val="single"):
    tblPr = table._tbl.tblPr
    tblPr.append(
        parse_xml(
            f'<w:tblBorders {nsdecls("w")}>'
            f'<w:top w:val="{val}" w:sz="{sz}" w:space="0" w:color="{border_hex}"/>'
            f'<w:bottom w:val="{val}" w:sz="{sz}" w:space="0" w:color="{border_hex}"/>'
            f'<w:left w:val="{val}" w:sz="{sz}" w:space="0" w:color="{border_hex}"/>'
            f'<w:right w:val="{val}" w:sz="{sz}" w:space="0" w:color="{border_hex}"/>'
            f'<w:insideH w:val="{val}" w:sz="{sz}" w:space="0" w:color="{border_hex}"/>'
            f'<w:insideV w:val="{val}" w:sz="{sz}" w:space="0" w:color="{border_hex}"/>'
            f'</w:tblBorders>'
        )
    )


def _add_inline_md_runs_docx(paragraph, text: str, base_rgb=RGBColor(30, 41, 59), size_pt=10.5):
    """Render **bold**, *italic*, and `code` inline markdown nicely inside a python-docx paragraph."""
    cleaned = format_math_in_text(text or "")
    parts = re.split(r"(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)", cleaned)
    for part in parts:
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            _add_docx_math_runs(paragraph, part[2:-2], size_pt=size_pt, color_rgb=RGBColor(15, 23, 42), bold=True)
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            _add_docx_math_runs(paragraph, part[1:-1], size_pt=size_pt, color_rgb=base_rgb, italic=True)
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            _add_docx_math_runs(paragraph, part[1:-1], font_name="Consolas", size_pt=size_pt, color_rgb=RGBColor(79, 70, 229))
        else:
            _add_docx_math_runs(paragraph, part, size_pt=size_pt, color_rgb=base_rgb)


def _build_career_docx_bytes(data: dict) -> bytes:
    """Build a colorful, executive-quality Career Roadmap DOCX report."""
    role = str(data.get("role_title") or "Career Roadmap").strip()
    cat = str(data.get("category") or "AI-Analyzed Career Path").strip()
    desc = str(data.get("description") or "").strip()
    req = [str(x).strip() for x in (data.get("required_skills") or []) if str(x).strip()]
    matched = [str(x).strip() for x in (data.get("matched_skills") or []) if str(x).strip()]
    missing = [str(x).strip() for x in (data.get("missing_skills") or []) if str(x).strip()]
    pct = max(0, min(100, int(data.get("match_percent") or 0)))
    roadmap = [str(x).strip() for x in (data.get("roadmap") or []) if str(x).strip()]
    projects = [str(x).strip() for x in (data.get("projects") or []) if str(x).strip()]
    ai_roadmap = str(data.get("ai_roadmap") or "").strip()
    user_name = str(data.get("user_name") or "").strip()
    user_email = str(data.get("user_email") or "").strip()
    prepared_for = "  ·  ".join(x for x in (user_name, user_email) if x)

    doc = DocxDocument()
    for sec in doc.sections:
        sec.top_margin = Inches(0.55)
        sec.bottom_margin = Inches(0.6)
        sec.left_margin = Inches(0.65)
        sec.right_margin = Inches(0.65)
        hp = sec.header.paragraphs[0]
        hp.text = "PANDAOX  ·  Smart Career Path Knowledge Advisor"
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        if hp.runs:
            hp.runs[0].font.size = Pt(8.5)
            hp.runs[0].font.color.rgb = RGBColor(100, 116, 139)
        fp = sec.footer.paragraphs[0]
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fr = fp.add_run(f"{('Prepared for ' + user_name + '   |   ') if user_name else ''}Generated by PANDAOX AI   |   ")
        fr.font.size = Pt(8.5)
        fr.font.color.rgb = RGBColor(100, 116, 139)
        _add_word_page_number_field(fp)

    doc.styles["Normal"].font.name = "Calibri"

    # 1. Hero Banner Table (Deep Indigo)
    hero = doc.add_table(rows=1, cols=1)
    _set_docx_table_borders(hero, "312E81", sz="0", val="none")
    hcell = hero.cell(0, 0)
    _parse_docx_cell_shading(hcell, "312E81")
    _set_docx_cell_margins(hcell, top=220, bottom=220, left=260, right=260)
    pk = hcell.paragraphs[0]
    pk.paragraph_format.space_after = Pt(3)
    rk = pk.add_run("PANDAOX  ·  CAREER PATH & SKILL GAP REPORT")
    rk.font.size = Pt(8.5)
    rk.bold = True
    rk.font.color.rgb = RGBColor(165, 180, 252)
    pt_p = hcell.add_paragraph()
    pt_p.paragraph_format.space_after = Pt(4)
    rt = pt_p.add_run(role)
    rt.font.size = Pt(22)
    rt.bold = True
    rt.font.color.rgb = RGBColor(255, 255, 255)
    ps = hcell.add_paragraph()
    ps.paragraph_format.space_after = Pt(2 if prepared_for else 0)
    rs = ps.add_run(f"{cat}   ·   Personalized Skill Gap Analysis & 8-Week Roadmap")
    rs.font.size = Pt(10.5)
    rs.font.color.rgb = RGBColor(224, 231, 255)
    if prepared_for:
        pu = hcell.add_paragraph()
        pu.paragraph_format.space_after = Pt(0)
        ru_lbl = pu.add_run("Prepared for:  ")
        ru_lbl.font.size = Pt(9.2)
        ru_lbl.font.color.rgb = RGBColor(165, 180, 252)
        ru_val = pu.add_run(prepared_for)
        ru_val.font.size = Pt(9.5)
        ru_val.bold = True
        ru_val.font.color.rgb = RGBColor(255, 255, 255)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)

    # 2. KPI Summary Cards (3 colorful tinted columns)
    kpi = doc.add_table(rows=1, cols=3)
    _set_docx_table_borders(kpi, "E2E8F0", sz="6", val="single")
    kpi_data = [
        ("EEF2FF", RGBColor(67, 56, 202), "READINESS SCORE", f"{pct}%", f"{len(matched)} of {len(req) or (len(matched)+len(missing))} skills"),
        ("ECFDF5", RGBColor(4, 120, 87), "SKILLS YOU HAVE", str(len(matched)), "Matched core skills"),
        ("FFF7ED", RGBColor(194, 65, 12), "SKILL GAPS", str(len(missing)), "Focus areas to learn"),
    ]
    for ci, (bg, fg, lbl, big, sub) in enumerate(kpi_data):
        c = kpi.cell(0, ci)
        _parse_docx_cell_shading(c, bg)
        _set_docx_cell_margins(c, top=140, bottom=140, left=140, right=140)
        p1 = c.paragraphs[0]
        p1.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p1.paragraph_format.space_after = Pt(2)
        r1 = p1.add_run(lbl)
        r1.font.size = Pt(7.5)
        r1.bold = True
        r1.font.color.rgb = fg
        p2 = c.add_paragraph()
        p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p2.paragraph_format.space_after = Pt(1)
        r2 = p2.add_run(big)
        r2.font.size = Pt(20)
        r2.bold = True
        r2.font.color.rgb = fg
        p3 = c.add_paragraph()
        p3.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p3.paragraph_format.space_after = Pt(0)
        r3 = p3.add_run(sub)
        r3.font.size = Pt(8.5)
        r3.font.color.rgb = RGBColor(71, 85, 105)

    if desc:
        dp = doc.add_paragraph()
        dp.paragraph_format.space_before = Pt(10)
        dp.paragraph_format.space_after = Pt(8)
        dr = dp.add_run(desc)
        dr.font.size = Pt(10.5)
        dr.font.color.rgb = RGBColor(51, 65, 85)

    def section_banner(title_txt: str, accent_hex: str, bg_hex: str):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(11)
        p.paragraph_format.space_after = Pt(5)
        pPr = p._p.get_or_add_pPr()
        pPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{bg_hex}"/>'))
        pPr.append(parse_xml(f'<w:pBdr {nsdecls("w")}><w:left w:val="single" w:sz="18" w:space="8" w:color="{accent_hex}"/></w:pBdr>'))
        r = p.add_run(f"  {title_txt}")
        r.bold = True
        r.font.size = Pt(12)
        r.font.color.rgb = RGBColor(15, 23, 42)

    # 3. Side-by-Side Skills Comparison Table
    if matched or missing:
        section_banner("Skills Comparison Breakdown", "4F46E5", "EEF2FF")
        st = doc.add_table(rows=2, cols=2)
        _set_docx_table_borders(st, "CBD5E1", sz="4", val="single")
        h_left, h_right = st.cell(0, 0), st.cell(0, 1)
        _parse_docx_cell_shading(h_left, "059669")
        _parse_docx_cell_shading(h_right, "EA580C")
        _set_docx_cell_margins(h_left, top=90, bottom=90, left=140, right=140)
        _set_docx_cell_margins(h_right, top=90, bottom=90, left=140, right=140)
        hlr = h_left.paragraphs[0].add_run("✓  Skills You Already Have")
        hlr.bold = True
        hlr.font.size = Pt(10)
        hlr.font.color.rgb = RGBColor(255, 255, 255)
        hrr = h_right.paragraphs[0].add_run("→  Skill Gaps to Learn Next")
        hrr.bold = True
        hrr.font.size = Pt(10)
        hrr.font.color.rgb = RGBColor(255, 255, 255)

        b_left, b_right = st.cell(1, 0), st.cell(1, 1)
        _parse_docx_cell_shading(b_left, "F0FDF4")
        _parse_docx_cell_shading(b_right, "FFF7ED")
        _set_docx_cell_margins(b_left, top=110, bottom=110, left=140, right=140)
        _set_docx_cell_margins(b_right, top=110, bottom=110, left=140, right=140)
        b_left.paragraphs[0].text = "\n".join(f"•  {x}" for x in matched) if matched else "None matched yet — great place to start!"
        b_right.paragraphs[0].text = "\n".join(f"•  {x}" for x in missing) if missing else "All core skills matched!"
        for cell_p in (b_left.paragraphs[0], b_right.paragraphs[0]):
            cell_p.paragraph_format.line_spacing = 1.35
            for r in cell_p.runs:
                r.font.size = Pt(9.8)
                r.font.color.rgb = RGBColor(30, 41, 59)

    # 4. Core Learning Roadmap Phases
    if roadmap:
        section_banner("Core Learning Roadmap", "4F46E5", "EEF2FF")
        phase_colors = [("EEF2FF", "4F46E5"), ("ECFEFF", "0891B2"), ("F0FDF4", "059669"), ("FAF5FF", "7C3AED")]
        for idx, step in enumerate(roadmap, 1):
            bg, ac = phase_colors[(idx - 1) % len(phase_colors)]
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(3)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.left_indent = Inches(0.1)
            pPr = p._p.get_or_add_pPr()
            pPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{bg}"/>'))
            pPr.append(parse_xml(f'<w:pBdr {nsdecls("w")}><w:left w:val="single" w:sz="14" w:space="8" w:color="{ac}"/></w:pBdr>'))
            rb = p.add_run(f" {idx}.  ")
            rb.bold = True
            rb.font.size = Pt(10.5)
            rb.font.color.rgb = RGBColor.from_string(ac)
            _add_inline_md_runs_docx(p, step, size_pt=10.2)

    # 5. Recommended Hands-On Projects
    if projects:
        section_banner("Recommended Hands-On Projects", "0D9488", "F0FDFA")
        for prj in projects:
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.space_after = Pt(3)
            _add_inline_md_runs_docx(p, prj, size_pt=10.2)

    # 6. Personalized 8-Week AI Learning Roadmap
    if ai_roadmap:
        section_banner("Personalized 8-Week AI Learning Plan", "7C3AED", "F5F3FF")
        week_palette = ["4F46E5", "0891B2", "059669", "7C3AED", "DB2777", "EA580C", "0284C7", "0D9488"]
        wk_i = 0
        for raw_line in ai_roadmap.replace("\r\n", "\n").split("\n"):
            line = raw_line.strip()
            if not line or line.startswith("```"):
                continue
            if line.startswith("# "):
                p = doc.add_paragraph()
                p.paragraph_format.space_before = Pt(9)
                p.paragraph_format.space_after = Pt(3)
                r = p.add_run(format_math_in_text(line[2:].strip()))
                r.bold = True
                r.font.size = Pt(13)
                r.font.color.rgb = RGBColor(49, 46, 129)
            elif line.startswith("## ") or line.startswith("### "):
                txt = line[3:].strip() if line.startswith("## ") else line[4:].strip()
                ac = week_palette[wk_i % len(week_palette)]
                wk_i += 1
                p = doc.add_paragraph()
                p.paragraph_format.space_before = Pt(8)
                p.paragraph_format.space_after = Pt(3)
                pPr = p._p.get_or_add_pPr()
                pPr.append(parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="2" w:color="{ac}"/></w:pBdr>'))
                r = p.add_run(format_math_in_text(txt))
                r.bold = True
                r.font.size = Pt(11)
                r.font.color.rgb = RGBColor.from_string(ac)
            elif re.match(r"^[-*•]\s+", line):
                btxt = re.sub(r"^[-*•]\s+", "", line)
                p = doc.add_paragraph(style="List Bullet")
                p.paragraph_format.space_after = Pt(2.5)
                _add_inline_md_runs_docx(p, btxt, size_pt=10)
            elif re.match(r"^\d+[.)]\s+", line):
                ntxt = re.sub(r"^\d+[.)]\s+", "", line)
                p = doc.add_paragraph(style="List Number")
                p.paragraph_format.space_after = Pt(2.5)
                _add_inline_md_runs_docx(p, ntxt, size_pt=10)
            else:
                p = doc.add_paragraph()
                p.paragraph_format.space_after = Pt(4)
                p.paragraph_format.line_spacing = 1.2
                _add_inline_md_runs_docx(p, line, size_pt=10)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _md_inline_to_rl(text: str) -> str:
    s = html_lib.escape(format_math_in_text(text or ""))
    s = unicode_scripts_to_reportlab_xml(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", s)
    s = re.sub(r"`([^`]+?)`", r'<font color="#4f46e5"><b>\1</b></font>', s)
    return s


def _build_career_pdf_bytes(data: dict) -> bytes:
    """Build a colorful, modern Career Roadmap PDF report using ReportLab."""
    role = str(data.get("role_title") or "Career Roadmap").strip()
    cat = str(data.get("category") or "AI-Analyzed Career Path").strip()
    desc = str(data.get("description") or "").strip()
    req = [str(x).strip() for x in (data.get("required_skills") or []) if str(x).strip()]
    matched = [str(x).strip() for x in (data.get("matched_skills") or []) if str(x).strip()]
    missing = [str(x).strip() for x in (data.get("missing_skills") or []) if str(x).strip()]
    pct = max(0, min(100, int(data.get("match_percent") or 0)))
    roadmap = [str(x).strip() for x in (data.get("roadmap") or []) if str(x).strip()]
    projects = [str(x).strip() for x in (data.get("projects") or []) if str(x).strip()]
    ai_roadmap = str(data.get("ai_roadmap") or "").strip()
    user_name = str(data.get("user_name") or "").strip()
    user_email = str(data.get("user_email") or "").strip()
    prepared_for = "  ·  ".join(x for x in (user_name, user_email) if x)

    buf = io.BytesIO()
    m = 0.55 * inch
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=m, rightMargin=m, topMargin=0.6 * inch, bottomMargin=0.65 * inch, title=f"{role} — Career Roadmap")
    usable_w = A4[0] - 2 * m

    pf, pfb = _register_unicode_pdf_font()
    styles = getSampleStyleSheet()
    body_st = ParagraphStyle("CB", parent=styles["Normal"], fontName=pf, fontSize=9.6, leading=14, textColor=colors.HexColor("#1e293b"))
    small_w = ParagraphStyle("CSW", parent=body_st, fontName=pfb, fontSize=8, leading=11, textColor=colors.HexColor("#a5b4fc"))
    hero_t = ParagraphStyle("CHT", parent=body_st, fontName=pfb, fontSize=20, leading=25, textColor=colors.white, spaceAfter=3)
    hero_s = ParagraphStyle("CHS", parent=body_st, fontName=pf, fontSize=9.8, leading=13, textColor=colors.HexColor("#e0e7ff"))
    kpi_lbl = ParagraphStyle("CKL", parent=body_st, fontName=pfb, fontSize=7.2, leading=9.5, alignment=TA_CENTER)
    kpi_big = ParagraphStyle("CKB", parent=body_st, fontName=pfb, fontSize=18, leading=22, alignment=TA_CENTER)
    kpi_sub = ParagraphStyle("CKS", parent=body_st, fontName=pf, fontSize=7.8, leading=10, alignment=TA_CENTER, textColor=colors.HexColor("#475569"))

    story = []

    # 1. Hero Banner
    hero_lines = [
        Paragraph("PANDAOX  ·  CAREER PATH & SKILL GAP REPORT", small_w),
        Paragraph(html_lib.escape(role), hero_t),
        Paragraph(html_lib.escape(f"{cat}   ·   Personalized Readiness & 8-Week Roadmap"), hero_s),
    ]
    if prepared_for:
        hero_lines.append(
            Paragraph(
                f'<font color="#a5b4fc">Prepared for:</font>  <b><font color="#ffffff">{html_lib.escape(prepared_for)}</font></b>',
                ParagraphStyle("CHU", parent=body_st, fontName=pf, fontSize=9, leading=13, spaceBefore=3),
            )
        )
    hero_tbl = Table([[hero_lines]], colWidths=[usable_w])
    hero_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#312e81")),
                ("TOPPADDING", (0, 0), (-1, -1), 16),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 16),
                ("LEFTPADDING", (0, 0), (-1, -1), 18),
                ("RIGHTPADDING", (0, 0), (-1, -1), 18),
                ("ROUNDEDCORNERS", [8, 8, 8, 8]),
            ]
        )
    )
    story.append(hero_tbl)
    story.append(Spacer(1, 10))

    # 2. KPI Cards
    def _kpi_cell(lbl, big, sub, fg_hex):
        return [
            Paragraph(f'<font color="{fg_hex}">{lbl}</font>', kpi_lbl),
            Paragraph(f'<font color="{fg_hex}">{big}</font>', kpi_big),
            Paragraph(sub, kpi_sub),
        ]

    kpi_tbl = Table(
        [[
            _kpi_cell("READINESS SCORE", f"{pct}%", f"{len(matched)} of {len(req) or (len(matched)+len(missing))} skills", "#4338ca"),
            _kpi_cell("SKILLS YOU HAVE", str(len(matched)), "Matched core skills", "#047857"),
            _kpi_cell("SKILL GAPS", str(len(missing)), "Focus areas to learn", "#c2410c"),
        ]],
        colWidths=[usable_w / 3.0] * 3,
    )
    kpi_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#eef2ff")),
                ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#ecfdf5")),
                ("BACKGROUND", (2, 0), (2, 0), colors.HexColor("#fff7ed")),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#e2e8f0")),
                ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.white),
                ("TOPPADDING", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(kpi_tbl)

    if desc:
        story.append(Spacer(1, 8))
        story.append(Paragraph(html_lib.escape(desc), ParagraphStyle("CD", parent=body_st, textColor=colors.HexColor("#334155"), spaceAfter=4)))

    def sec_bar(label_txt, accent_hex, bg_hex):
        tbl = Table([[Paragraph(f"<b>{html_lib.escape(label_txt)}</b>", ParagraphStyle("CSB", parent=body_st, fontName=pfb, fontSize=11, textColor=colors.HexColor("#0f172a")))]], colWidths=[usable_w])
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg_hex)),
                    ("LINEBEFORE", (0, 0), (0, -1), 3.5, colors.HexColor(accent_hex)),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ]
            )
        )
        story.append(Spacer(1, 10))
        story.append(tbl)
        story.append(Spacer(1, 5))

    # 3. Skills Breakdown Table
    if matched or missing:
        sec_bar("Skills Comparison Breakdown", "#4f46e5", "#eef2ff")
        have_txt = "<br/>".join(f"•  {html_lib.escape(x)}" for x in matched) if matched else "None matched yet — great place to start!"
        gap_txt = "<br/>".join(f"•  {html_lib.escape(x)}" for x in missing) if missing else "All core skills matched!"
        sk_tbl = Table(
            [
                [Paragraph("<b>✓  Skills You Already Have</b>", ParagraphStyle("SH1", parent=body_st, fontName=pfb, textColor=colors.white)),
                 Paragraph("<b>→  Skill Gaps to Learn Next</b>", ParagraphStyle("SH2", parent=body_st, fontName=pfb, textColor=colors.white))],
                [Paragraph(have_txt, body_st), Paragraph(gap_txt, body_st)],
            ],
            colWidths=[usable_w / 2.0, usable_w / 2.0],
        )
        sk_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#059669")),
                    ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#ea580c")),
                    ("BACKGROUND", (0, 1), (0, 1), colors.HexColor("#f0fdf4")),
                    ("BACKGROUND", (1, 1), (1, 1), colors.HexColor("#fff7ed")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                    ("LEFTPADDING", (0, 0), (-1, -1), 9),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                ]
            )
        )
        story.append(sk_tbl)

    # 4. Core Roadmap Steps
    if roadmap:
        sec_bar("Core Learning Roadmap", "#4f46e5", "#eef2ff")
        pcols = [("#eef2ff", "#4f46e5"), ("#ecfeff", "#0891b2"), ("#f0fdf4", "#059669"), ("#faf5ff", "#7c3aed")]
        for idx, step in enumerate(roadmap, 1):
            bg, ac = pcols[(idx - 1) % len(pcols)]
            row_t = Table([[Paragraph(f'<font color="{ac}"><b>{idx}.</b></font>  {_md_inline_to_rl(step)}', body_st)]], colWidths=[usable_w])
            row_t.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)),
                        ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor(ac)),
                        ("TOPPADDING", (0, 0), (-1, -1), 6),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                        ("LEFTPADDING", (0, 0), (-1, -1), 10),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ]
                )
            )
            story.append(row_t)
            story.append(Spacer(1, 3))

    # 5. Projects
    if projects:
        sec_bar("Recommended Hands-On Projects", "#0d9488", "#f0fdfa")
        items = [ListItem(Paragraph(_md_inline_to_rl(pr), body_st)) for pr in projects]
        story.append(ListFlowable(items, bulletType="bullet", leftIndent=14, spaceAfter=4))

    # 6. Personalized 8-Week AI Learning Plan
    if ai_roadmap:
        sec_bar("Personalized 8-Week AI Learning Plan", "#7c3aed", "#f5f3ff")
        week_pal = ["#4f46e5", "#0891b2", "#059669", "#7c3aed", "#db2777", "#ea580c", "#0284c7", "#0d9488"]
        wi = 0
        bullet_buf = []

        def flush_bullets():
            if bullet_buf:
                items = [ListItem(Paragraph(_md_inline_to_rl(x), body_st)) for x in bullet_buf]
                story.append(ListFlowable(items, bulletType="bullet", leftIndent=14, spaceAfter=4))
                bullet_buf.clear()

        for raw_line in ai_roadmap.replace("\r\n", "\n").split("\n"):
            line = raw_line.strip()
            if not line or line.startswith("```"):
                continue
            if line.startswith("# "):
                flush_bullets()
                story.append(Paragraph(_md_inline_to_rl(line[2:].strip()), ParagraphStyle("CRH1", parent=body_st, fontName=pfb, fontSize=12.5, textColor=colors.HexColor("#312e81"), spaceBefore=7, spaceAfter=3)))
            elif line.startswith("## ") or line.startswith("### "):
                flush_bullets()
                txt = line[3:].strip() if line.startswith("## ") else line[4:].strip()
                ac = week_pal[wi % len(week_pal)]
                wi += 1
                story.append(Paragraph(f'<font color="{ac}"><b>{_md_inline_to_rl(txt)}</b></font>', ParagraphStyle("CRH2", parent=body_st, fontName=pfb, fontSize=10.6, spaceBefore=7, spaceAfter=2)))
                story.append(HRFlowable(width="100%", thickness=1.0, color=colors.HexColor(ac), spaceAfter=4))
            elif re.match(r"^[-*•]\s+", line):
                bullet_buf.append(re.sub(r"^[-*•]\s+", "", line))
            elif re.match(r"^\d+[.)]\s+", line):
                flush_bullets()
                story.append(Paragraph(_md_inline_to_rl(line), ParagraphStyle("CRN", parent=body_st, leftIndent=10, spaceAfter=2.5)))
            else:
                flush_bullets()
                story.append(Paragraph(_md_inline_to_rl(line), ParagraphStyle("CRP", parent=body_st, spaceAfter=3.5)))
        flush_bullets()

    def draw_hf(canvas, doc_obj):
        canvas.saveState()
        w, h = A4
        canvas.setFont(pf, 8)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawRightString(w - m, h - 0.36 * inch, "PANDAOX  ·  Smart Career Path Knowledge Advisor")
        canvas.drawCentredString(w / 2.0, 0.35 * inch, f"{('Prepared for ' + user_name + '   |   ') if user_name else ''}Generated by PANDAOX AI   |   Page {doc_obj.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=draw_hf, onLaterPages=draw_hf)
    return buf.getvalue()


def _build_qa_html(title: str, items: list) -> str:
    parts = []
    for idx, item in enumerate(items, 1):
        q = (item.get("question") or "").strip()
        a = (item.get("answer") or "").strip()
        if q:
            parts.append(f"<h2>Q{idx}. {html_lib.escape(q)}</h2>")
        if a:
            parts.append(_markdown_to_simple_html(a))
        parts.append("<hr/>")
    return "\n".join(parts)


def create_ai_studio_blueprint(
    *,
    db,
    users_col,
    require_auth,
    generate_reply,
    parse_object_id,
    get_settings,
    get_plan_map,
    call_image_fn=None,
    extract_image_text_fn=None,
    record_api_usage_fn=None,
):
    bp = Blueprint("ai_studio", __name__)
    ppt_col = db["pilot_presentations"]
    docs_col = db["pilot_documents"]
    conv_col = db["pilot_doc_conversions"]
    mindmap_col = db["pilot_mindmaps"]
    qpaper_col = db["pilot_question_papers"]

    def _call_ollama_for_studio(prompt: str):
        """Use dedicated GROQ_API_KEY_2 exclusively for Mind Map & Question Paper."""
        groq_key_2 = os.environ.get("GROQ_API_KEY_2", "").strip()
        if not groq_key_2:
            raise RuntimeError("GROQ_API_KEY_2 is not configured.")
        primary = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b"
        fallback = os.environ.get("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b").strip() or "openai/gpt-oss-20b"
        extra = os.environ.get("GROQ_EXTRA_FALLBACK_MODEL", "qwen/qwen3.8-27b").strip() or "qwen/qwen3.8-27b"
        last_err = "Unknown Groq API error"
        for model_name in dict.fromkeys([primary, fallback, extra]):
            try:
                payload = {
                    "model": model_name,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.4,
                    "max_tokens": 4096,
                }
                if "gpt-oss" in model_name:
                    payload["reasoning_effort"] = "low"
                resp = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {groq_key_2}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                    timeout=45,
                )
                if resp.ok:
                    if record_api_usage_fn:
                        record_api_usage_fn("groq_2", status_code=resp.status_code, model=model_name, headers=resp.headers)
                    content = (
                        (resp.json().get("choices") or [{}])[0]
                        .get("message", {})
                        .get("content", "")
                        .strip()
                    )
                    if content:
                        return content, f"Groq #2 ({model_name})"
                    last_err = f"Groq #2 ({model_name}) returned an empty response."
                else:
                    msg = resp.text[:220]
                    try:
                        err_json = resp.json()
                        msg = (err_json.get("error") or {}).get("message") or msg
                    except Exception:
                        pass
                    if record_api_usage_fn:
                        record_api_usage_fn("groq_2", status_code=resp.status_code, model=model_name, error=msg, headers=resp.headers)
                    last_err = f"Groq #2 ({model_name}) HTTP {resp.status_code}: {msg}"
                    print(f"[groq2-studio] {last_err}")
            except Exception as exc:
                if record_api_usage_fn:
                    record_api_usage_fn("groq_2", status_code=0, model=model_name, error=str(exc))
                last_err = f"Groq #2 ({model_name}) error: {exc}"
                print(f"[groq2-studio] {last_err}")
        raise RuntimeError(last_err)

    def ensure_studio_indexes():
        try:
            ppt_col.create_index([("user_id", 1), ("updated_at", DESCENDING)])
            docs_col.create_index([("user_id", 1), ("updated_at", DESCENDING)])
            conv_col.create_index([("user_id", 1), ("created_at", DESCENDING)])
            mindmap_col.create_index([("user_id", 1), ("updated_at", DESCENDING)])
            qpaper_col.create_index([("user_id", 1), ("updated_at", DESCENDING)])
        except PyMongoError as exc:
            print(f"Warning: studio index error: {exc}")

    def delete_user_studio_data(uid):
        ppt_col.delete_many({"user_id": uid})
        docs_col.delete_many({"user_id": uid})
        conv_col.delete_many({"user_id": uid})
        mindmap_col.delete_many({"user_id": uid})
        qpaper_col.delete_many({"user_id": uid})
        db["pilot_studio_usage"].delete_many({"user_id": uid})

    studio_usage_col = db["pilot_studio_usage"]
    TOOL_META = {
        "ppt": ("ppt_maker_enabled", "ppt_default_limit", "ppt_limit_override", "ppt_used", "AI PPT Maker", 5),
        "docs": ("docs_maker_enabled", "docs_default_limit", "docs_limit_override", "docs_used", "AI Docs Maker", 10),
        "career": ("career_advisor_enabled", "career_default_limit", "career_limit_override", "career_used", "Career & Skill Advisor", 10),
        "mindmap": ("mindmap_enabled", "mindmap_default_limit", "mindmap_limit_override", "mindmap_used", "AI Mind Map & Diagram Maker", 10),
        "qpaper": ("qpaper_enabled", "qpaper_default_limit", "qpaper_limit_override", "qpaper_used", "AI Question Paper Generator", 10),
    }

    def get_tool_quota(user: dict, tool: str, settings=None) -> dict:
        if settings is None:
            settings = get_settings()
        en_key, def_key, ov_key, used_key, label, fallback_def = TOOL_META[tool]
        if not bool(settings.get(en_key, True)):
            return {
                "enabled": False,
                "can_use": False,
                "is_unlimited": False,
                "limit": 0,
                "used": 0,
                "remaining": 0,
                "source": "disabled",
                "reason": f"{label} is currently disabled by the administrator.",
            }
        u_doc = studio_usage_col.find_one({"user_id": user["_id"]}) or {}
        is_daily_tool = tool in ("mindmap", "qpaper")
        if is_daily_tool:
            today_str = _today_key()
            used = int(((u_doc.get("daily") or {}).get(today_str) or {}).get(used_key, 0))
        else:
            used = int(u_doc.get(used_key, 0))

        override = user.get(ov_key)
        if isinstance(override, (int, float)):
            limit = int(override)
            source = "custom"
        elif is_daily_tool:
            pslug = user.get("plan_slug") or "free"
            pdoc = get_plan_map().get(pslug) or {}
            if bool(user.get("is_unlimited")) or int(pdoc.get("daily_limit", 0) or 0) < 0:
                limit = -1
                source = "unlimited"
            else:
                plan_field = "mindmap_limit" if tool == "mindmap" else "qpaper_limit"
                raw_plan_lim = pdoc.get(plan_field)
                if isinstance(raw_plan_lim, (int, float)):
                    limit = int(raw_plan_lim)
                else:
                    limit = -1 if pslug == "enterprise" else (15 if pslug == "pro" else 0)
                source = "plan"
        elif tool == "career":
            pslug = user.get("plan_slug") or "free"
            pdoc = get_plan_map().get(pslug) or {}
            raw_plan_lim = pdoc.get("career_limit")
            if isinstance(raw_plan_lim, (int, float)):
                limit = int(raw_plan_lim)
            else:
                limit = 50 if pslug == "enterprise" else (20 if pslug == "pro" else 5)
            source = "plan"
        else:
            raw_def = settings.get(def_key)
            limit = int(raw_def) if isinstance(raw_def, (int, float)) else fallback_def
            source = "default"

        if limit == 0:
            return {
                "enabled": False,
                "can_use": False,
                "locked": True,
                "requires_plan": is_daily_tool,
                "daily": is_daily_tool,
                "is_unlimited": False,
                "limit": 0,
                "used": used,
                "remaining": 0,
                "source": source,
                "reason": (
                    f"{label} is locked on your current plan. Upgrade to a paid plan or contact admin to unlock it."
                    if is_daily_tool
                    else f"{label} usage is currently turned off for your account. Contact admin to unlock access."
                ),
            }
        if limit < 0:
            return {
                "enabled": True,
                "can_use": True,
                "locked": False,
                "requires_plan": False,
                "daily": is_daily_tool,
                "is_unlimited": True,
                "limit": -1,
                "used": used,
                "remaining": None,
                "source": source,
                "reason": "",
            }
        rem = max(0, limit - used)
        return {
            "enabled": True,
            "can_use": rem > 0,
            "locked": rem <= 0,
            "requires_plan": is_daily_tool and rem <= 0,
            "daily": is_daily_tool,
            "is_unlimited": False,
            "limit": limit,
            "used": used,
            "remaining": rem,
            "source": source,
            "reason": ""
            if rem > 0
            else (
                f"You have used all {limit} daily request(s) for {label}. Upgrade to a paid plan or contact admin for more."
                if is_daily_tool
                else f"You have reached your {label} limit ({used} / {limit}). Contact admin for more access or unlimited use."
            ),
        }

    def increment_tool_usage(uid, tool: str):
        used_key = TOOL_META[tool][3]
        inc_fields = {used_key: 1}
        if tool in ("mindmap", "qpaper"):
            inc_fields[f"daily.{_today_key()}.{used_key}"] = 1
        studio_usage_col.update_one(
            {"user_id": uid},
            {"$inc": inc_fields, "$set": {"updated_at": _utc_now()}},
            upsert=True,
        )

    def _format_slide_math(sl: dict) -> dict:
        if not isinstance(sl, dict):
            return sl
        return {
            **sl,
            "title": format_math_in_text(str(sl.get("title") or "")),
            "bullets": [format_math_in_text(str(x)) for x in (sl.get("bullets") or []) if str(x).strip()],
            "left_col": [format_math_in_text(str(x)) for x in (sl.get("left_col") or []) if str(x).strip()],
            "right_col": [format_math_in_text(str(x)) for x in (sl.get("right_col") or []) if str(x).strip()],
            "highlight": format_math_in_text(str(sl.get("highlight") or "")),
            "notes": format_math_in_text(str(sl.get("notes") or "")),
        }

    def get_doc_convert_status(user: dict, settings=None, plan_map=None) -> dict:
        """Compute exact plan-based + admin-override Q&A DOCX/PDF conversion quota."""
        if settings is None:
            settings = get_settings()
        if plan_map is None:
            plan_map = get_plan_map()

        uid = user["_id"]
        used = conv_col.count_documents({"user_id": uid})
        plan_slug = user.get("plan_slug") or "free"
        plan = plan_map.get(plan_slug) or {}
        plan_name = plan.get("name") or plan_slug.title()

        if not bool(settings.get("qa_convert_enabled", True)):
            return {
                "enabled": False,
                "can_convert": False,
                "is_unlimited": False,
                "limit": 0,
                "used": used,
                "remaining": 0,
                "plan_slug": plan_slug,
                "plan_name": plan_name,
                "reason": "Document conversion is currently disabled by the administrator.",
            }

        # Admin per-user override takes precedence when explicitly set (-1=unlimited, 0=disabled, N=limit)
        override = user.get("doc_convert_override")
        if isinstance(override, (int, float)):
            ov = int(override)
            if ov == -1:
                return {
                    "enabled": True,
                    "can_convert": True,
                    "is_unlimited": True,
                    "limit": -1,
                    "used": used,
                    "remaining": None,
                    "plan_slug": plan_slug,
                    "plan_name": plan_name,
                    "reason": "",
                }
            if ov <= 0:
                return {
                    "enabled": False,
                    "can_convert": False,
                    "is_unlimited": False,
                    "limit": 0,
                    "used": used,
                    "remaining": 0,
                    "plan_slug": plan_slug,
                    "plan_name": plan_name,
                    "reason": "Document conversion is disabled for your account by the administrator.",
                }
            rem = max(0, ov - used)
            return {
                "enabled": True,
                "can_convert": rem > 0,
                "is_unlimited": False,
                "limit": ov,
                "used": used,
                "remaining": rem,
                "plan_slug": plan_slug,
                "plan_name": plan_name,
                "reason": "" if rem > 0 else f"You have used all {ov} document conversions allowed for your account.",
            }

        # Otherwise follow the assigned subscription plan
        plan_enabled = bool(plan.get("doc_convert_enabled", False))
        plan_limit = plan.get("doc_convert_limit")
        if plan_limit is None:
            plan_limit = 20 if (plan_enabled and plan_slug == "enterprise") else (10 if (plan_enabled and plan_slug == "pro") else 0)
        plan_limit = int(plan_limit)

        if not plan_enabled or plan_limit == 0:
            return {
                "enabled": False,
                "can_convert": False,
                "is_unlimited": False,
                "limit": 0,
                "used": used,
                "remaining": 0,
                "plan_slug": plan_slug,
                "plan_name": plan_name,
                "reason": f"Convert to Document (DOCX/PDF) is not included in your {plan_name} plan. Upgrade or contact admin to unlock it.",
            }
        if plan_limit < 0:
            return {
                "enabled": True,
                "can_convert": True,
                "is_unlimited": True,
                "limit": -1,
                "used": used,
                "remaining": None,
                "plan_slug": plan_slug,
                "plan_name": plan_name,
                "reason": "",
            }
        rem = max(0, plan_limit - used)
        return {
            "enabled": True,
            "can_convert": rem > 0,
            "is_unlimited": False,
            "limit": plan_limit,
            "used": used,
            "remaining": rem,
            "plan_slug": plan_slug,
            "plan_name": plan_name,
            "reason": "" if rem > 0 else f"You have used all {plan_limit} document conversions included in your {plan_name} plan.",
        }

    # ---------- Studio Capability Status ----------
    @bp.get("/api/studio/status")
    def studio_status():
        s = get_settings()
        drive_ok = bool(os.environ.get("GOOGLE_DRIVE_CLIENT_SECRET") and os.environ.get("GOOGLE_DOCS_API_ENABLED") == "true")
        return jsonify(
            {
                "ppt_maker_enabled": bool(s.get("ppt_maker_enabled", True)),
                "docs_maker_enabled": bool(s.get("docs_maker_enabled", True)),
                "mindmap_enabled": bool(s.get("mindmap_enabled", True)),
                "qpaper_enabled": bool(s.get("qpaper_enabled", True)),
                "qa_convert_enabled": bool(s.get("qa_convert_enabled", True)),
                "google_drive_enabled": drive_ok,
                "doc_templates": DOC_TEMPLATES,
            }
        )

    @bp.get("/api/studio/quotas")
    @require_auth
    def studio_quotas():
        s = get_settings()
        return jsonify(
            {
                "ppt": get_tool_quota(g.user, "ppt", settings=s),
                "docs": get_tool_quota(g.user, "docs", settings=s),
                "career": get_tool_quota(g.user, "career", settings=s),
                "mindmap": get_tool_quota(g.user, "mindmap", settings=s),
                "qpaper": get_tool_quota(g.user, "qpaper", settings=s),
                "qa_convert": get_doc_convert_status(g.user, settings=s),
            }
        )

    # ==========================================================
    # MODULE 1: AI PPT MAKER
    # ==========================================================
    def _serialize_ppt(doc: dict) -> dict:
        return {
            "id": str(doc["_id"]),
            "title": format_math_in_text(doc.get("title", "Untitled Presentation")),
            "subtitle": format_math_in_text(doc.get("subtitle", "")),
            "theme": doc.get("theme", "midnight"),
            "font": doc.get("font", "Calibri"),
            "slides": [_format_slide_math(sl) for sl in (doc.get("slides") or [])],
            "provider": doc.get("provider", ""),
            "updated_at": _iso(doc.get("updated_at")),
            "created_at": _iso(doc.get("created_at")),
        }

    @bp.get("/api/studio/ppt")
    @require_auth
    def list_presentations():
        docs = ppt_col.find({"user_id": g.user["_id"]}).sort("updated_at", DESCENDING).limit(40)
        return jsonify({"presentations": [_serialize_ppt(d) for d in docs]})

    @bp.post("/api/studio/ppt/generate")
    @require_auth
    def generate_presentation():
        s = get_settings()
        q = get_tool_quota(g.user, "ppt", settings=s)
        if not q["enabled"]:
            return jsonify({"error": q["reason"], "quota": q}), 403
        if not q["can_use"]:
            return jsonify({"error": q["reason"], "quota": q}), 429
        data = request.get_json(silent=True) or {}
        prompt = (data.get("prompt") or request.form.get("prompt") or "").strip()
        title_hint = (data.get("title") or request.form.get("title") or "").strip()
        theme = (data.get("theme") or request.form.get("theme") or "midnight").strip()
        font = (data.get("font") or request.form.get("font") or "Calibri").strip()
        layout = (data.get("layout") or request.form.get("layout") or "auto").strip()
        include_images = str(data.get("include_images", request.form.get("include_images", "false"))).lower() in ("true", "1", "yes")
        try:
            slide_count = int(data.get("slide_count") or request.form.get("slide_count") or 8)
        except (TypeError, ValueError):
            slide_count = 8
        slide_count = max(5, min(30, slide_count))

        try:
            fname, extracted = _read_request_file_text(data, extract_image_text_fn=extract_image_text_fn)
            ref_name, ref_extracted = _read_request_file_text(
                data,
                extract_image_text_fn=extract_image_text_fn,
                name_key="ref_file_name",
                data_key="ref_file_data",
                form_key="ref_file",
            )
        except Exception as exc:
            return jsonify({"error": f"Could not read uploaded file: {exc}"}), 400

        if not prompt and not extracted:
            return jsonify({"error": "Enter a topic/prompt or upload a PDF/DOCX file."}), 400

        source_block = f"\n\nSource Document ({fname}):\n{extracted[:9000]}" if extracted else ""
        ref_block = (
            f"\n\nReference Presentation/PDF ({ref_name}) — follow this reference file's slide flow, section cadence, tone, and formatting style when structuring the new presentation:\n{ref_extracted[:6000]}"
            if ref_extracted
            else ""
        )
        sys_prompt = (
            f"Create a professional, presentation-ready PowerPoint deck with EXACTLY {slide_count} slides.\n"
            f"Title preference: {title_hint or 'Choose a compelling title'}\n"
            f"Preferred layout style: {layout} (allowed per-slide values: title, bullets, two_col, highlight, summary)\n"
            f"Topic / Instructions: {prompt or 'Summarize and present the attached document clearly.'}"
            f"{source_block}{ref_block}\n\n"
            "Return STRICT JSON ONLY (no markdown prose outside JSON) in this exact format:\n"
            "{\n"
            '  "title": "Main Deck Title",\n'
            '  "subtitle": "Concise subtitle",\n'
            '  "slides": [\n'
            "    {\n"
            '      "title": "Slide Title",\n'
            '      "layout": "bullets",\n'
            '      "bullets": ["Concise point 1", "Concise point 2", "Concise point 3", "Concise point 4"],\n'
            '      "left_col": ["Left point 1", "Left point 2"],\n'
            '      "right_col": ["Right point 1", "Right point 2"],\n'
            '      "highlight": "Key takeaway or metric",\n'
            '      "notes": "Helpful speaker notes for presenter",\n'
            '      "image_prompt": "Minimal flat vector or photo prompt describing a fitting visual"\n'
            "    }\n"
            "  ]\n"
            "}\n"
            f"Slide 1 should use layout 'title'. The last slide should use layout 'summary'. Total slides must be {slide_count}."
        )
        try:
            raw_reply, provider = generate_reply([{"role": "user", "content": sys_prompt}], "general")
            parsed = _extract_json_block(raw_reply)
        except Exception as exc:
            return jsonify({"error": f"Failed to generate presentation: {exc}"}), 502

        slides = parsed.get("slides") or []
        if not isinstance(slides, list) or not slides:
            return jsonify({"error": "AI returned an empty slide deck. Please try again."}), 502

        clean_slides = []
        for idx, sl in enumerate(slides[:30]):
            if not isinstance(sl, dict):
                continue
            bullets = [str(x).strip() for x in (sl.get("bullets") or []) if str(x).strip()][:8]
            left_col = [str(x).strip() for x in (sl.get("left_col") or []) if str(x).strip()][:6]
            right_col = [str(x).strip() for x in (sl.get("right_col") or []) if str(x).strip()][:6]
            clean_slides.append(
                {
                    "id": f"s{idx + 1}",
                    "title": str(sl.get("title") or f"Slide {idx + 1}").strip()[:120],
                    "layout": str(sl.get("layout") or ("title" if idx == 0 else "bullets")).strip(),
                    "bullets": bullets,
                    "left_col": left_col,
                    "right_col": right_col,
                    "highlight": str(sl.get("highlight") or "").strip()[:160],
                    "notes": str(sl.get("notes") or "").strip()[:600],
                    "image_prompt": str(sl.get("image_prompt") or "").strip()[:240],
                    "image_url": "",
                }
            )

        # If requested, generate a crisp cover image automatically (non-blocking fallback if image API unavailable)
        if include_images and call_image_fn and clean_slides:
            cover_prompt = clean_slides[0].get("image_prompt") or f"Clean modern corporate abstract visual for {parsed.get('title', prompt)}"
            try:
                img_url, _ = call_image_fn(cover_prompt)
                if img_url:
                    clean_slides[0]["image_url"] = img_url
            except Exception:
                pass

        now = _utc_now()
        doc = {
            "user_id": g.user["_id"],
            "title": str(title_hint or parsed.get("title") or "AI Presentation").strip()[:120],
            "subtitle": str(parsed.get("subtitle") or "").strip()[:200],
            "theme": theme,
            "font": font,
            "slides": clean_slides,
            "provider": provider,
            "created_at": now,
            "updated_at": now,
        }
        ins = ppt_col.insert_one(doc)
        doc["_id"] = ins.inserted_id
        increment_tool_usage(g.user["_id"], "ppt")
        return jsonify({"presentation": _serialize_ppt(doc), "quota": get_tool_quota(g.user, "ppt", settings=s)}), 201

    @bp.post("/api/studio/ppt/format-math")
    @require_auth
    def format_ppt_math():
        data = request.get_json(silent=True) or {}
        slides = data.get("slides") or []
        return jsonify({"slides": [_format_slide_math(sl) for sl in slides[:30]]})

    @bp.post("/api/studio/ppt/image")
    @require_auth
    def generate_slide_image():
        if not call_image_fn:
            return jsonify({"error": "Image generation is not configured on the server."}), 503
        data = request.get_json(silent=True) or {}
        prompt = (data.get("prompt") or "").strip()
        if not prompt:
            return jsonify({"error": "Enter an image description."}), 400
        try:
            img_url, provider = call_image_fn(prompt)
            return jsonify({"image_url": img_url, "provider": provider})
        except Exception as exc:
            return jsonify({"error": f"Could not generate slide image: {exc}"}), 502

    @bp.put("/api/studio/ppt/<ppt_id>")
    @require_auth
    def update_presentation(ppt_id):
        oid = parse_object_id(ppt_id)
        if not oid:
            return jsonify({"error": "Presentation not found."}), 404
        existing = ppt_col.find_one({"_id": oid, "user_id": g.user["_id"]})
        if not existing:
            return jsonify({"error": "Presentation not found."}), 404
        data = request.get_json(silent=True) or {}
        updates = {"updated_at": _utc_now()}
        for k in ("title", "subtitle", "theme", "font"):
            if k in data:
                updates[k] = str(data.get(k) or "").strip()
        if isinstance(data.get("slides"), list):
            updates["slides"] = data["slides"][:30]
        ppt_col.update_one({"_id": oid}, {"$set": updates})
        return jsonify({"presentation": _serialize_ppt(ppt_col.find_one({"_id": oid}))})

    @bp.delete("/api/studio/ppt/<ppt_id>")
    @require_auth
    def delete_presentation(ppt_id):
        oid = parse_object_id(ppt_id)
        if not oid:
            return jsonify({"error": "Presentation not found."}), 404
        res = ppt_col.delete_one({"_id": oid, "user_id": g.user["_id"]})
        if res.deleted_count == 0:
            return jsonify({"error": "Presentation not found."}), 404
        return jsonify({"ok": True})

    # ==========================================================
    # MODULE 2: AI GOOGLE DOCS MAKER
    # ==========================================================
    def _serialize_doc(doc: dict) -> dict:
        return {
            "id": str(doc["_id"]),
            "title": doc.get("title", "Untitled Document"),
            "doc_type": doc.get("doc_type", "custom"),
            "content_html": _format_html_math(doc.get("content_html", "")),
            "margin": doc.get("margin", "normal"),
            "header_text": doc.get("header_text", ""),
            "footer_text": doc.get("footer_text", ""),
            "page_numbers": bool(doc.get("page_numbers", True)),
            "font": doc.get("font", "Calibri"),
            "updated_at": _iso(doc.get("updated_at")),
            "created_at": _iso(doc.get("created_at")),
        }

    @bp.get("/api/studio/docs")
    @require_auth
    def list_documents():
        docs = docs_col.find({"user_id": g.user["_id"]}).sort("updated_at", DESCENDING).limit(50)
        return jsonify({"documents": [_serialize_doc(d) for d in docs]})

    @bp.post("/api/studio/docs/generate")
    @require_auth
    def generate_document():
        s = get_settings()
        q = get_tool_quota(g.user, "docs", settings=s)
        if not q["enabled"]:
            return jsonify({"error": q["reason"], "quota": q}), 403
        if not q["can_use"]:
            return jsonify({"error": q["reason"], "quota": q}), 429
        data = request.get_json(silent=True) or {}
        doc_type = (data.get("doc_type") or "assignment").strip()
        title = (data.get("title") or "").strip()
        prompt = (data.get("prompt") or "").strip()
        try:
            ref_name, ref_extracted = _read_request_file_text(
                data,
                extract_image_text_fn=extract_image_text_fn,
                name_key="ref_file_name",
                data_key="ref_file_data",
                form_key="ref_file",
            )
        except Exception as exc:
            return jsonify({"error": f"Could not read reference file: {exc}"}), 400
        if not prompt and not title and not ref_extracted:
            return jsonify({"error": "Enter a document topic or upload a reference DOCX/PDF."}), 400
        label = DOC_TEMPLATES.get(doc_type, "Professional Document")
        ref_block = (
            f"\n\nReference Document ({ref_name}) — mirror this reference file's heading hierarchy, section structure, tone, and formatting style:\n{ref_extracted[:7000]}"
            if ref_extracted
            else ""
        )
        sys_prompt = (
            f"Write a thorough, cleanly structured, publication-ready **{label}**.\n"
            f"Title: {title or 'Create an appropriate formal title'}\n"
            f"Instructions / Topic: {prompt or title or 'Follow the structure and style of the reference document.'}{ref_block}\n\n"
            "Format the response as clean semantic HTML body content ONLY (no <html>, <head>, <body>, or markdown code fences). "
            "Use <h1>, <h2>, <h3>, <p>, <ul>/<li>, <ol>/<li>, <b>, <i>, and <table><tr><th>/<td> where helpful so it renders beautifully in an editable document editor and exports cleanly to DOCX and PDF. "
            "For any mathematical equations, wrap standalone formulas in <div class=\"math-block\">...</div> using clean Unicode math symbols (e.g., x², √, ±, ∫, ∑, π, α, β, ≤, ≥, ≠, →) or LaTeX $$...$$ / $...$."
        )
        try:
            raw_html, provider = generate_reply([{"role": "user", "content": sys_prompt}], "general")
        except Exception as exc:
            return jsonify({"error": f"Failed to generate document: {exc}"}), 502

        clean_html = _strip_code_fences(raw_html, "html")
        # If the model responded in Markdown rather than HTML, convert smoothly
        if "<h" not in clean_html and "<p" not in clean_html:
            clean_html = _markdown_to_simple_html(clean_html)
        else:
            clean_html = _format_html_math(clean_html)

        now = _utc_now()
        doc = {
            "user_id": g.user["_id"],
            "title": (title or f"{label}")[:140],
            "doc_type": doc_type,
            "content_html": clean_html,
            "margin": (data.get("margin") or "normal").strip(),
            "header_text": (data.get("header_text") or "").strip()[:100],
            "footer_text": (data.get("footer_text") or "Generated by PANDAOX AI").strip()[:100],
            "page_numbers": bool(data.get("page_numbers", True)),
            "font": (data.get("font") or "Calibri").strip(),
            "provider": provider,
            "created_at": now,
            "updated_at": now,
        }
        ins = docs_col.insert_one(doc)
        doc["_id"] = ins.inserted_id
        increment_tool_usage(g.user["_id"], "docs")
        return jsonify({"document": _serialize_doc(doc), "quota": get_tool_quota(g.user, "docs", settings=s)}), 201

    @bp.post("/api/studio/docs/ai-action")
    @require_auth
    def document_ai_action():
        s = get_settings()
        if not bool(s.get("docs_maker_enabled", True)):
            return jsonify({"error": "AI Docs Maker is currently disabled by the administrator."}), 403
        data = request.get_json(silent=True) or {}
        action = (data.get("action") or "rewrite").strip().lower()
        text = (data.get("text") or "").strip()
        if not text:
            return jsonify({"error": "Provide or select some text first."}), 400
        action_prompts = {
            "rewrite": "Rewrite the following document content more clearly, professionally, and smoothly while keeping all facts:",
            "summarize": "Provide a concise, well-structured executive summary of the following document content:",
            "grammar": "Correct all grammar, spelling, punctuation, and sentence-structure errors in the following text without changing its meaning:",
            "expand": "Expand the following text with richer detail, clear examples, and well-structured paragraphs/headings:",
            "formalize": "Convert the following text into a formal, polished academic/business tone:",
        }
        inst = action_prompts.get(action, action_prompts["rewrite"])
        prompt = (
            f"{inst}\n\n"
            "Return clean semantic HTML body tags only (<p>, <h2>, <h3>, <ul>/<li>, <b>, <i>, <div class=\"math-block\"> for standalone equations) with no code fences.\n\n"
            f"CONTENT:\n{text[:12000]}"
        )
        try:
            reply, _ = generate_reply([{"role": "user", "content": prompt}], "general")
        except Exception as exc:
            return jsonify({"error": f"AI action failed: {exc}"}), 502
        clean = _strip_code_fences(reply, "html")
        if "<p" not in clean and "<h" not in clean and "<ul" not in clean:
            clean = _markdown_to_simple_html(clean)
        else:
            clean = _format_html_math(clean)
        return jsonify({"html": clean})

    @bp.post("/api/studio/docs/format-math")
    @require_auth
    def format_document_math():
        data = request.get_json(silent=True) or {}
        raw_html = data.get("content_html") or ""
        return jsonify({"html": _format_html_math(raw_html)})

    @bp.put("/api/studio/docs/<doc_id>")
    @require_auth
    def update_document(doc_id):
        oid = parse_object_id(doc_id)
        if not oid:
            return jsonify({"error": "Document not found."}), 404
        existing = docs_col.find_one({"_id": oid, "user_id": g.user["_id"]})
        if not existing:
            return jsonify({"error": "Document not found."}), 404
        data = request.get_json(silent=True) or {}
        updates = {"updated_at": _utc_now()}
        for k in ("title", "doc_type", "content_html", "margin", "header_text", "footer_text", "font"):
            if k in data:
                updates[k] = data[k]
        if "page_numbers" in data:
            updates["page_numbers"] = bool(data["page_numbers"])
        docs_col.update_one({"_id": oid}, {"$set": updates})
        return jsonify({"document": _serialize_doc(docs_col.find_one({"_id": oid}))})

    @bp.delete("/api/studio/docs/<doc_id>")
    @require_auth
    def delete_document(doc_id):
        oid = parse_object_id(doc_id)
        if not oid:
            return jsonify({"error": "Document not found."}), 404
        res = docs_col.delete_one({"_id": oid, "user_id": g.user["_id"]})
        if res.deleted_count == 0:
            return jsonify({"error": "Document not found."}), 404
        return jsonify({"ok": True})

    @bp.post("/api/studio/docs/export")
    @require_auth
    def export_document():
        data = request.get_json(silent=True) or {}
        fmt = (data.get("format") or "docx").strip().lower()
        title = (data.get("title") or "PANDAOX Document").strip()
        content_html = data.get("content_html") or ""
        margin = (data.get("margin") or "normal").strip()
        header_text = (data.get("header_text") or "").strip()
        footer_text = (data.get("footer_text") or "").strip()
        page_numbers = bool(data.get("page_numbers", True))
        font = (data.get("font") or "Calibri").strip()

        if fmt == "txt":
            txt = _html_to_plain_text(title, content_html).rstrip() + f"\n\n---\n{_enforce_mandatory_footer(footer_text)}\n"
            return Response(
                txt,
                mimetype="text/plain; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{_safe_filename(title, "txt")}"'},
            )
        if fmt == "pdf":
            raw = _build_pdf_bytes(
                title=title,
                content_html=content_html,
                margin_name=margin,
                header_text=header_text,
                footer_text=footer_text,
                page_numbers=page_numbers,
            )
            return send_file(
                io.BytesIO(raw),
                mimetype="application/pdf",
                as_attachment=True,
                download_name=_safe_filename(title, "pdf"),
            )
        raw = _build_docx_bytes(
            title=title,
            content_html=content_html,
            margin_name=margin,
            header_text=header_text,
            footer_text=footer_text,
            page_numbers=page_numbers,
            font_name=font,
        )
        return send_file(
            io.BytesIO(raw),
            mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            as_attachment=True,
            download_name=_safe_filename(title, "docx"),
        )

    # ==========================================================
    # MODULE 3: Q&A -> DOCX/PDF CONVERSION (PLAN-BASED & ADMIN-CONTROLLED)
    # ==========================================================
    @bp.get("/api/studio/qa-convert/status")
    @require_auth
    def qa_convert_status():
        return jsonify(get_doc_convert_status(g.user))

    @bp.post("/api/studio/qa-convert")
    @require_auth
    def qa_convert_document():
        status = get_doc_convert_status(g.user)
        if not status["enabled"]:
            return jsonify({"error": status["reason"], "conversion_status": status}), 403
        if not status["can_convert"]:
            return jsonify({"error": status["reason"], "conversion_status": status}), 429

        data = request.get_json(silent=True) or {}
        fmt = (data.get("format") or "docx").strip().lower()
        if fmt not in ("docx", "pdf"):
            return jsonify({"error": "Format must be 'docx' or 'pdf'."}), 400
        title = (data.get("title") or "PANDAOX Study Q&A").strip()[:140]
        items = data.get("items") or []
        if not isinstance(items, list) or not items:
            return jsonify({"error": "No Q&A content provided to convert."}), 400
        header_text = (data.get("header_text") or "").strip()[:100]
        footer_text = (data.get("footer_text") or "Generated by PANDAOX AI").strip()[:100]
        page_numbers = bool(data.get("page_numbers", True))

        content_html = _build_qa_html(title, items)
        if fmt == "pdf":
            raw = _build_pdf_bytes(
                title=title,
                content_html=content_html,
                margin_name="normal",
                header_text=header_text,
                footer_text=footer_text,
                page_numbers=page_numbers,
            )
            mime = "application/pdf"
        else:
            raw = _build_docx_bytes(
                title=title,
                content_html=content_html,
                margin_name="normal",
                header_text=header_text,
                footer_text=footer_text,
                page_numbers=page_numbers,
            )
            mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

        # Log conversion ONLY after file builds successfully
        conv_col.insert_one(
            {
                "user_id": g.user["_id"],
                "title": title,
                "format": fmt,
                "qa_count": len(items),
                "size_bytes": len(raw),
                "created_at": _utc_now(),
            }
        )
        updated = get_doc_convert_status(g.user)
        resp = send_file(
            io.BytesIO(raw),
            mimetype=mime,
            as_attachment=True,
            download_name=_safe_filename(title, fmt),
        )
        resp.headers["X-Conversions-Used"] = str(updated["used"])
        resp.headers["X-Conversions-Limit"] = str(updated["limit"])
        resp.headers["X-Conversions-Remaining"] = "" if updated["remaining"] is None else str(updated["remaining"])
        resp.headers["Access-Control-Expose-Headers"] = "X-Conversions-Used, X-Conversions-Limit, X-Conversions-Remaining, Content-Disposition"
        return resp

    @bp.post("/api/studio/career/export")
    @require_auth
    def export_career_roadmap():
        data = dict(request.get_json(silent=True) or {})
        # Automatically attach the authenticated user's name and email from the database session.
        data["user_name"] = (g.user.get("name") or "").strip() or (g.user.get("email") or "").split("@")[0]
        data["user_email"] = (g.user.get("email") or "").strip()
        fmt = (data.get("format") or "pdf").strip().lower()
        role = (data.get("role_title") or "Career Roadmap").strip()
        if fmt == "docx":
            raw = _build_career_docx_bytes(data)
            mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        else:
            fmt = "pdf"
            raw = _build_career_pdf_bytes(data)
            mime = "application/pdf"
        return send_file(
            io.BytesIO(raw),
            mimetype=mime,
            as_attachment=True,
            download_name=_safe_filename(f"{role}_Career_Roadmap", fmt),
        )

    # ==========================================================
    # MODULE 5: AI MIND MAP & DIAGRAM MAKER (Ollama -> Gemini/Groq fallback)
    # ==========================================================
    def _serialize_mindmap(doc: dict) -> dict:
        return {
            "id": str(doc["_id"]),
            "title": doc.get("title", "Untitled Diagram"),
            "diagram_type": doc.get("diagram_type", "mindmap"),
            "nodes": doc.get("nodes", []),
            "edges": doc.get("edges", []),
            "provider": doc.get("provider", ""),
            "updated_at": _iso(doc.get("updated_at")),
            "created_at": _iso(doc.get("created_at")),
        }

    @bp.get("/api/studio/mindmap")
    @require_auth
    def list_mindmaps():
        docs = mindmap_col.find({"user_id": g.user["_id"]}).sort("updated_at", DESCENDING).limit(40)
        return jsonify({"diagrams": [_serialize_mindmap(d) for d in docs]})

    @bp.post("/api/studio/mindmap/generate")
    @require_auth
    def generate_mindmap():
        s = get_settings()
        q = get_tool_quota(g.user, "mindmap", settings=s)
        if not q["enabled"]:
            return jsonify({"error": q["reason"], "quota": q}), 403
        if not q["can_use"]:
            return jsonify({"error": q["reason"], "quota": q}), 429

        data = request.get_json(silent=True) or {}
        prompt = (data.get("prompt") or "").strip()
        diagram_type = (data.get("diagram_type") or "mindmap").strip().lower()
        try:
            fname, extracted = _read_request_file_text(data, extract_image_text_fn=extract_image_text_fn)
        except Exception as exc:
            return jsonify({"error": f"Could not read uploaded file: {exc}"}), 400
        if not prompt and not extracted:
            return jsonify({"error": "Enter a topic, paste notes, or upload study material."}), 400

        type_labels = {
            "mindmap": "Hierarchical Mind Map",
            "flowchart": "Process Flowchart",
            "uml": "UML Class / Sequence Diagram",
            "er": "Entity-Relationship (ER) Diagram",
            "concept": "Concept Map",
            "architecture": "System Architecture Diagram",
            "educational": "Educational Study Diagram",
        }
        d_label = type_labels.get(diagram_type, "Structured Educational Diagram")
        source_text = f"\n\nStudy Material ({fname}):\n{extracted[:8000]}" if extracted else ""

        sys_prompt = (
            f"Create a clear, structured, well-organized **{d_label}** on the topic/notes below.\n"
            f"Topic / Notes: {prompt or 'Summarize the attached study material into a diagram.'}{source_text}\n\n"
            "Return STRICT JSON ONLY (no prose outside JSON) in this exact format:\n"
            "{\n"
            '  "title": "Short Diagram Title",\n'
            '  "nodes": [\n'
            '    {"id": "n1", "label": "Central Topic", "level": 0, "color": "#4f46e5", "shape": "pill", "details": "1-line note"}\n'
            "  ],\n"
            '  "edges": [\n'
            '    {"id": "e1", "from": "n1", "to": "n2", "label": "optional relation"}\n'
            "  ]\n"
            "}\n"
            "Guidelines:\n"
            "- Include 9 to 18 concise, meaningful nodes (labels 2–6 words max).\n"
            "- Level 0 is the root/start node; levels 1, 2, 3 are branches/steps/components.\n"
            "- Use distinct pleasant hex colors (#4f46e5, #0891b2, #059669, #7c3aed, #ea580c, #db2777) by branch.\n"
            "- Shapes allowed: 'pill', 'rect', 'diamond' (for flowchart decisions)."
        )
        try:
            raw_reply, provider = _call_ollama_for_studio(sys_prompt)
            parsed = _extract_json_block(raw_reply)
        except Exception as exc:
            return jsonify({"error": f"Failed to generate diagram: {exc}"}), 502

        raw_nodes = parsed.get("nodes") or []
        raw_edges = parsed.get("edges") or []
        if not isinstance(raw_nodes, list) or not raw_nodes:
            return jsonify({"error": "AI returned an empty diagram. Please try again."}), 502

        # Compute clean initial (x, y) layout so nodes never overlap on first render
        palette = ["#4f46e5", "#0891b2", "#059669", "#7c3aed", "#ea580c", "#db2777"]
        nodes = []
        by_level = {}
        for idx, n in enumerate(raw_nodes[:28]):
            if not isinstance(n, dict):
                continue
            nid = str(n.get("id") or f"n{idx + 1}")
            lvl = max(0, min(4, int(n.get("level") or (0 if idx == 0 else 1))))
            item = {
                "id": nid,
                "label": str(n.get("label") or f"Node {idx + 1}").strip()[:80],
                "level": lvl,
                "color": str(n.get("color") or palette[idx % len(palette)]).strip(),
                "shape": str(n.get("shape") or ("pill" if lvl == 0 else "rect")).strip(),
                "details": str(n.get("details") or "").strip()[:200],
                "x": 500,
                "y": 320,
            }
            nodes.append(item)
            by_level.setdefault(lvl, []).append(item)

        if diagram_type in ("flowchart", "uml", "architecture"):
            # Left-to-right / top-to-bottom layered layout
            levels = sorted(by_level.keys())
            for li, lvl in enumerate(levels):
                grp = by_level[lvl]
                y = 95 + li * 135
                span = max(1, len(grp))
                step_x = 920 / (span + 1)
                for gi, node in enumerate(grp):
                    node["x"] = int(80 + step_x * (gi + 1))
                    node["y"] = int(y)
        else:
            # Radial mind map layout around root
            import math
            roots = by_level.get(0) or [nodes[0]]
            roots[0]["x"] = 540
            roots[0]["y"] = 340
            ring_nodes = [n for n in nodes if n is not roots[0]]
            for i, node in enumerate(ring_nodes):
                lvl = max(1, node["level"])
                angle = (2 * math.pi * i) / max(1, len(ring_nodes))
                radius = 185 if lvl == 1 else (305 if lvl == 2 else 390)
                node["x"] = int(540 + radius * math.cos(angle))
                node["y"] = int(340 + radius * 0.72 * math.sin(angle))

        node_ids = {n["id"] for n in nodes}
        edges = []
        for idx, e in enumerate(raw_edges[:40]):
            if not isinstance(e, dict):
                continue
            src = str(e.get("from") or "")
            dst = str(e.get("to") or "")
            if src in node_ids and dst in node_ids and src != dst:
                edges.append(
                    {
                        "id": str(e.get("id") or f"e{idx + 1}"),
                        "from": src,
                        "to": dst,
                        "label": str(e.get("label") or "").strip()[:40],
                    }
                )

        now = _utc_now()
        doc = {
            "user_id": g.user["_id"],
            "title": str(parsed.get("title") or prompt[:60] or "AI Diagram").strip()[:120],
            "diagram_type": diagram_type,
            "nodes": nodes,
            "edges": edges,
            "provider": provider,
            "created_at": now,
            "updated_at": now,
        }
        ins = mindmap_col.insert_one(doc)
        doc["_id"] = ins.inserted_id
        increment_tool_usage(g.user["_id"], "mindmap")
        return jsonify({"diagram": _serialize_mindmap(doc), "quota": get_tool_quota(g.user, "mindmap", settings=s)}), 201

    @bp.put("/api/studio/mindmap/<mid>")
    @require_auth
    def update_mindmap(mid):
        oid = parse_object_id(mid)
        if not oid:
            return jsonify({"error": "Diagram not found."}), 404
        existing = mindmap_col.find_one({"_id": oid, "user_id": g.user["_id"]})
        if not existing:
            return jsonify({"error": "Diagram not found."}), 404
        data = request.get_json(silent=True) or {}
        updates = {"updated_at": _utc_now()}
        for k in ("title", "diagram_type"):
            if k in data:
                updates[k] = str(data.get(k) or "").strip()
        if isinstance(data.get("nodes"), list):
            updates["nodes"] = data["nodes"][:40]
        if isinstance(data.get("edges"), list):
            updates["edges"] = data["edges"][:60]
        mindmap_col.update_one({"_id": oid}, {"$set": updates})
        return jsonify({"diagram": _serialize_mindmap(mindmap_col.find_one({"_id": oid}))})

    @bp.delete("/api/studio/mindmap/<mid>")
    @require_auth
    def delete_mindmap(mid):
        oid = parse_object_id(mid)
        if not oid:
            return jsonify({"error": "Diagram not found."}), 404
        res = mindmap_col.delete_one({"_id": oid, "user_id": g.user["_id"]})
        if res.deleted_count == 0:
            return jsonify({"error": "Diagram not found."}), 404
        return jsonify({"ok": True})

    @bp.post("/api/studio/mindmap/export-pdf")
    @require_auth
    def export_mindmap_pdf():
        from reportlab.lib.pagesizes import landscape
        data = request.get_json(silent=True) or {}
        title = (data.get("title") or "PANDAOX Diagram").strip()
        img_data = (data.get("png_data") or "").strip()
        buf = io.BytesIO()
        page_sz = landscape(A4)
        doc = SimpleDocTemplate(buf, pagesize=page_sz, leftMargin=0.45 * inch, rightMargin=0.45 * inch, topMargin=0.45 * inch, bottomMargin=0.45 * inch, title=title)
        pf, pfb = _register_unicode_pdf_font()
        styles = getSampleStyleSheet()
        story = [
            Paragraph(html_lib.escape(title), ParagraphStyle("MMT", parent=styles["Title"], fontName=pfb, fontSize=16, textColor=colors.HexColor("#1e293b"), spaceAfter=8)),
        ]
        raw_img = _fetch_image_bytes(img_data)
        if raw_img:
            story.append(RLImage(io.BytesIO(raw_img), width=10.4 * inch, height=6.5 * inch, kind="proportional"))
        else:
            nodes = data.get("nodes") or []
            for n in nodes:
                story.append(Paragraph(f"• {html_lib.escape(str(n.get('label', '')))}", ParagraphStyle("MMN", parent=styles["Normal"], fontName=pf, fontSize=10.5)))
        doc.build(story)
        return send_file(io.BytesIO(buf.getvalue()), mimetype="application/pdf", as_attachment=True, download_name=_safe_filename(title, "pdf"))

    # ==========================================================
    # MODULE 6: AI QUESTION PAPER GENERATOR (Ollama -> Gemini/Groq fallback)
    # ==========================================================
    def _serialize_qpaper(doc: dict) -> dict:
        return {
            "id": str(doc["_id"]),
            "subject": doc.get("subject", "Examination Paper"),
            "topics": doc.get("topics", ""),
            "total_marks": int(doc.get("total_marks", 100)),
            "duration": doc.get("duration", "3 Hours"),
            "difficulty": doc.get("difficulty", "Medium"),
            "sets": doc.get("sets", []),
            "provider": doc.get("provider", ""),
            "updated_at": _iso(doc.get("updated_at")),
            "created_at": _iso(doc.get("created_at")),
        }

    @bp.get("/api/studio/qpaper")
    @require_auth
    def list_qpapers():
        docs = qpaper_col.find({"user_id": g.user["_id"]}).sort("updated_at", DESCENDING).limit(40)
        return jsonify({"papers": [_serialize_qpaper(d) for d in docs]})

    @bp.post("/api/studio/qpaper/generate")
    @require_auth
    def generate_qpaper():
        s = get_settings()
        q = get_tool_quota(g.user, "qpaper", settings=s)
        if not q["enabled"]:
            return jsonify({"error": q["reason"], "quota": q}), 403
        if not q["can_use"]:
            return jsonify({"error": q["reason"], "quota": q}), 429

        data = request.get_json(silent=True) or {}
        subject = (data.get("subject") or "").strip()
        topics = (data.get("topics") or "").strip()
        difficulty = (data.get("difficulty") or "Medium").strip()
        duration = (data.get("duration") or "3 Hours").strip()
        raw_pattern = data.get("pattern")
        qtypes = data.get("question_types") or ["mcq", "short", "long"]
        if not isinstance(qtypes, list) or not qtypes:
            qtypes = ["mcq", "short", "long"]
        try:
            total_marks = max(1, min(500, int(data.get("total_marks") or 50)))
        except (TypeError, ValueError):
            total_marks = 50
        try:
            sets_count = max(1, min(3, int(data.get("sets_count") or 1)))
        except (TypeError, ValueError):
            sets_count = 1
        include_solutions = bool(data.get("include_solutions", True))

        try:
            fname, extracted = _read_request_file_text(data, extract_image_text_fn=extract_image_text_fn)
        except Exception as exc:
            return jsonify({"error": f"Could not read syllabus file: {exc}"}), 400
        if not subject and not topics and not extracted:
            return jsonify({"error": "Enter a subject, topics, or upload a syllabus (DOCX, PDF, TXT, or Image)."}), 400

        set_labels = ["Set A", "Set B", "Set C"][:sets_count]
        type_names = {
            "mcq": "Multiple Choice Questions (MCQ with 4 options)",
            "short": "Short Answer Questions",
            "long": "Long / Descriptive Answer Questions",
            "numerical": "Numerical / Problem-Solving Questions",
            "true_false": "True / False Questions",
            "fill_blank": "Fill in the Blanks",
        }

        # Support custom per-type pattern rows:
        # [{type, count, attempt, marks_each}] e.g. 10 MCQs, answer any 8, 2 marks each = 16 marks
        pattern_rows = []
        if isinstance(raw_pattern, list) and raw_pattern:
            for item in raw_pattern:
                if not isinstance(item, dict):
                    continue
                tkey = str(item.get("type") or "short").strip().lower()
                cnt = max(1, min(50, int(item.get("count") or 5)))
                att = max(1, min(cnt, int(item.get("attempt") or cnt)))
                meach = max(1, min(100, int(item.get("marks_each") or 2)))
                pattern_rows.append({"type": tkey, "count": cnt, "attempt": att, "marks_each": meach})

        if pattern_rows:
            total_marks = sum(r["attempt"] * r["marks_each"] for r in pattern_rows)
            pat_lines = []
            for idx_r, r in enumerate(pattern_rows):
                sec_letter = chr(65 + idx_r)
                tname = type_names.get(r["type"], r["type"])
                eff = r["attempt"] * r["marks_each"]
                choice_txt = f"Answer any {r['attempt']} out of {r['count']}" if r["attempt"] < r["count"] else f"Answer all {r['count']}"
                pat_lines.append(
                    f"- Section {sec_letter} ({tname}, type='{r['type']}'): Generate EXACTLY {r['count']} questions, {r['marks_each']} marks each. "
                    f"Section instruction: '{choice_txt} ({r['marks_each']} Marks each = {eff} Marks)'."
                )
            pattern_instr = "STRICT SECTION PATTERN (follow exact counts, choices & marks):\n" + "\n".join(pat_lines)
        else:
            chosen_types = ", ".join(type_names.get(t, t) for t in qtypes)
            pattern_instr = f"Question Types to Include: {chosen_types}\nTotal Marks per Set: {total_marks} (sections' question marks MUST sum to EXACTLY {total_marks})"

        syl_block = f"\n\nUploaded Syllabus ({fname}):\n{extracted[:8000]}" if extracted else ""

        sys_prompt = (
            f"Create a professional academic examination question paper with {sets_count} distinct parallel paper set(s): {', '.join(set_labels)}.\n"
            f"Subject: {subject or 'General Subject'}\n"
            f"Topics / Syllabus: {topics or 'Use attached syllabus'}\n"
            f"Total Marks per Set: {total_marks}\n"
            f"Duration: {duration}\n"
            f"Difficulty: {difficulty}\n"
            f"{pattern_instr}\n"
            f"Include Answer Key & Detailed Solutions: {'Yes' if include_solutions else 'Brief answer key only'}{syl_block}\n\n"
            "Return STRICT JSON ONLY (no prose outside JSON):\n"
            "{\n"
            '  "subject": "Subject Name",\n'
            '  "sets": [\n'
            "    {\n"
            '      "set_name": "Set A",\n'
            '      "instructions": "General exam instructions...",\n'
            '      "sections": [\n'
            "        {\n"
            '          "title": "Section A – Multiple Choice Questions",\n'
            '          "section_instruction": "Answer any 8 out of 10 questions (2 Marks each = 16 Marks)",\n'
            '          "questions": [\n'
            "            {\n"
            '              "id": "q1",\n'
            '              "type": "mcq",\n'
            '              "question": "Question text (use $...$ for any math formulas)",\n'
            '              "options": ["A) ...", "B) ...", "C) ...", "D) ..."],\n'
            '              "marks": 2,\n'
            '              "answer": "Correct option / short answer",\n'
            '              "solution": "Step-by-step explanation"\n'
            "            }\n"
            "          ]\n"
            "        }\n"
            "      ]\n"
            "    }\n"
            "  ]\n"
            "}"
        )
        try:
            raw_reply, provider = _call_ollama_for_studio(sys_prompt)
            parsed = _extract_json_block(raw_reply)
        except Exception as exc:
            return jsonify({"error": f"Failed to generate question paper: {exc}"}), 502

        sets = parsed.get("sets") or []
        if not isinstance(sets, list) or not sets:
            return jsonify({"error": "AI returned an empty question paper. Please try again."}), 502

        now = _utc_now()
        doc = {
            "user_id": g.user["_id"],
            "subject": str(parsed.get("subject") or subject or "Examination Paper").strip()[:120],
            "topics": topics[:500],
            "total_marks": total_marks,
            "duration": duration,
            "difficulty": difficulty,
            "sets": sets[:3],
            "provider": provider,
            "created_at": now,
            "updated_at": now,
        }
        ins = qpaper_col.insert_one(doc)
        doc["_id"] = ins.inserted_id
        increment_tool_usage(g.user["_id"], "qpaper")
        return jsonify({"paper": _serialize_qpaper(doc), "quota": get_tool_quota(g.user, "qpaper", settings=s)}), 201

    @bp.post("/api/studio/qpaper/regenerate-question")
    @require_auth
    def regenerate_single_question():
        s = get_settings()
        if not bool(s.get("qpaper_enabled", True)):
            return jsonify({"error": "AI Question Paper Generator is disabled."}), 403
        data = request.get_json(silent=True) or {}
        subject = (data.get("subject") or "").strip()
        topics = (data.get("topics") or "").strip()
        qtype = (data.get("type") or "short").strip()
        marks = int(data.get("marks") or 2)
        difficulty = (data.get("difficulty") or "Medium").strip()
        old_q = (data.get("old_question") or "").strip()

        prompt = (
            f"Generate ONE brand-new replacement exam question.\n"
            f"Subject: {subject} | Topics: {topics} | Type: {qtype} | Marks: {marks} | Difficulty: {difficulty}\n"
            f"Must be different from: {old_q}\n"
            'Return STRICT JSON ONLY: {"type":"' + qtype + '","question":"...","options":["A) ...","B) ...","C) ...","D) ..."],"marks":' + str(marks) + ',"answer":"...","solution":"..."}'
            "\n(Set options to [] if not MCQ.)"
        )
        try:
            raw, _ = _call_ollama_for_studio(prompt)
            qobj = _extract_json_block(raw)
            return jsonify({"question": qobj})
        except Exception as exc:
            return jsonify({"error": f"Could not regenerate question: {exc}"}), 502

    @bp.put("/api/studio/qpaper/<qpid>")
    @require_auth
    def update_qpaper(qpid):
        oid = parse_object_id(qpid)
        if not oid:
            return jsonify({"error": "Question paper not found."}), 404
        existing = qpaper_col.find_one({"_id": oid, "user_id": g.user["_id"]})
        if not existing:
            return jsonify({"error": "Question paper not found."}), 404
        data = request.get_json(silent=True) or {}
        updates = {"updated_at": _utc_now()}
        for k in ("subject", "topics", "duration", "difficulty"):
            if k in data:
                updates[k] = str(data.get(k) or "").strip()
        if "total_marks" in data:
            updates["total_marks"] = int(data["total_marks"])
        if isinstance(data.get("sets"), list):
            updates["sets"] = data["sets"][:3]
        qpaper_col.update_one({"_id": oid}, {"$set": updates})
        return jsonify({"paper": _serialize_qpaper(qpaper_col.find_one({"_id": oid}))})

    @bp.delete("/api/studio/qpaper/<qpid>")
    @require_auth
    def delete_qpaper(qpid):
        oid = parse_object_id(qpid)
        if not oid:
            return jsonify({"error": "Question paper not found."}), 404
        res = qpaper_col.delete_one({"_id": oid, "user_id": g.user["_id"]})
        if res.deleted_count == 0:
            return jsonify({"error": "Question paper not found."}), 404
        return jsonify({"ok": True})

    def _build_qpaper_docx_bytes(
        *,
        subject: str,
        set_name: str,
        duration: str,
        total_marks: int,
        difficulty: str,
        instructions: str,
        sections: list,
        mode: str,
    ) -> bytes:
        """Build a formal, university-exam-styled Question Paper DOCX."""
        doc = DocxDocument()
        for sec in doc.sections:
            sec.top_margin = Inches(0.65)
            sec.bottom_margin = Inches(0.65)
            sec.left_margin = Inches(0.75)
            sec.right_margin = Inches(0.75)
            hp = sec.header.paragraphs[0]
            hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            hr = hp.add_run(f"PANDAOX EXAMINATION PAPER  ·  {subject} ({set_name})")
            hr.font.size = Pt(8.5)
            hr.font.color.rgb = RGBColor(100, 116, 139)
            fp = sec.footer.paragraphs[0]
            fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            fr = fp.add_run(f"{subject}   |   Generated by PANDAOX AI   |   ")
            fr.font.size = Pt(8.5)
            fr.font.color.rgb = RGBColor(100, 116, 139)
            _add_word_page_number_field(fp)

        # Formal Exam Header Banner Table
        htbl = doc.add_table(rows=2, cols=1)
        htbl.autofit = False
        c_top = htbl.cell(0, 0)
        c_top._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="1E1B4B"/>'))
        c_top._tc.get_or_add_tcPr().append(
            parse_xml(
                f'<w:tcMar {nsdecls("w")}><w:top w:w="140" w:type="dxa"/><w:bottom w:w="140" w:type="dxa"/>'
                f'<w:left w:w="180" w:type="dxa"/><w:right w:w="180" w:type="dxa"/></w:tcMar>'
            )
        )
        pk = c_top.paragraphs[0]
        pk.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pk.paragraph_format.space_after = Pt(2)
        rk = pk.add_run("PANDAOX  ·  EXAMINATION QUESTION PAPER")
        rk.bold = True
        rk.font.size = Pt(9)
        rk.font.color.rgb = RGBColor(165, 180, 252)

        ps = c_top.add_paragraph()
        ps.alignment = WD_ALIGN_PARAGRAPH.CENTER
        ps.paragraph_format.space_after = Pt(0)
        rs = ps.add_run(subject + (" — Answer Key & Solutions" if mode == "key" else ""))
        rs.bold = True
        rs.font.size = Pt(17)
        rs.font.color.rgb = RGBColor(255, 255, 255)

        c_meta = htbl.cell(1, 0)
        c_meta._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="EEF2FF"/>'))
        c_meta._tc.get_or_add_tcPr().append(
            parse_xml(
                f'<w:tcMar {nsdecls("w")}><w:top w:w="90" w:type="dxa"/><w:bottom w:w="90" w:type="dxa"/>'
                f'<w:left w:w="180" w:type="dxa"/><w:right w:w="180" w:type="dxa"/></w:tcMar>'
            )
        )
        pm = c_meta.paragraphs[0]
        pm.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pm.paragraph_format.space_after = Pt(0)
        rm = pm.add_run(
            f"Paper Set: {set_name}     |     Time Allowed: {duration}     |     Maximum Marks: {total_marks}     |     Level: {difficulty}"
        )
        rm.bold = True
        rm.font.size = Pt(9.5)
        rm.font.color.rgb = RGBColor(30, 41, 59)

        # Candidate fill-in line
        if mode in ("paper", "both"):
            pc = doc.add_paragraph()
            pc.paragraph_format.space_before = Pt(8)
            pc.paragraph_format.space_after = Pt(6)
            rc = pc.add_run("Candidate Name: ____________________________    Roll No.: ______________    Date: ____________")
            rc.font.size = Pt(9.5)
            rc.font.color.rgb = RGBColor(71, 85, 105)

            # General Instructions Box
            itbl = doc.add_table(rows=1, cols=1)
            ic = itbl.cell(0, 0)
            ic._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="F8FAFC"/>'))
            ic._tc.get_or_add_tcPr().append(
                parse_xml(
                    f'<w:tcBorders {nsdecls("w")}><w:left w:val="single" w:sz="18" w:space="0" w:color="4F46E5"/>'
                    f'<w:top w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
                    f'<w:right w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
                    f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/></w:tcBorders>'
                )
            )
            ic._tc.get_or_add_tcPr().append(
                parse_xml(
                    f'<w:tcMar {nsdecls("w")}><w:top w:w="80" w:type="dxa"/><w:bottom w:w="80" w:type="dxa"/>'
                    f'<w:left w:w="140" w:type="dxa"/><w:right w:w="120" w:type="dxa"/></w:tcMar>'
                )
            )
            ip = ic.paragraphs[0]
            ip.paragraph_format.space_after = Pt(0)
            ri_lbl = ip.add_run("General Instructions:  ")
            ri_lbl.bold = True
            ri_lbl.font.size = Pt(9.5)
            ri_lbl.font.color.rgb = RGBColor(67, 56, 202)
            _add_docx_math_runs(ip, format_math_in_text(instructions), size_pt=9.5, color_rgb=RGBColor(51, 65, 85), italic=True)

            qnum = 1
            for sec in sections:
                sp = doc.add_paragraph()
                sp.paragraph_format.space_before = Pt(12)
                sp.paragraph_format.space_after = Pt(3)
                sp._p.get_or_add_pPr().append(
                    parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="10" w:space="3" w:color="4F46E5"/></w:pBdr>')
                )
                rs_t = sp.add_run(str(sec.get("title") or "Section"))
                rs_t.bold = True
                rs_t.font.size = Pt(12.5)
                rs_t.font.color.rgb = RGBColor(30, 27, 75)

                sec_inst = str(sec.get("section_instruction") or "").strip()
                if sec_inst:
                    sip = doc.add_paragraph()
                    sip.paragraph_format.space_after = Pt(6)
                    _add_docx_math_runs(sip, format_math_in_text(sec_inst), size_pt=9.5, color_rgb=RGBColor(79, 70, 229), italic=True, bold=True)

                for q in (sec.get("questions") or []):
                    qp = doc.add_paragraph()
                    qp.paragraph_format.space_before = Pt(4)
                    qp.paragraph_format.space_after = Pt(3)
                    qp.paragraph_format.line_spacing = 1.18
                    rq_num = qp.add_run(f"Q{qnum}.  ")
                    rq_num.bold = True
                    rq_num.font.size = Pt(10.5)
                    rq_num.font.color.rgb = RGBColor(15, 23, 42)
                    qtxt = format_math_in_text(str(q.get("question") or ""))
                    _add_docx_math_runs(qp, qtxt, size_pt=10.5, color_rgb=RGBColor(15, 23, 42))
                    marks = q.get("marks", 1)
                    rm_q = qp.add_run(f"   [{marks} {'Mark' if str(marks) == '1' else 'Marks'}]")
                    rm_q.bold = True
                    rm_q.font.size = Pt(9.5)
                    rm_q.font.color.rgb = RGBColor(79, 70, 229)

                    for opt in (q.get("options") or []):
                        op = doc.add_paragraph()
                        op.paragraph_format.left_indent = Inches(0.35)
                        op.paragraph_format.space_after = Pt(2)
                        _add_docx_math_runs(op, format_math_in_text(str(opt)), size_pt=10, color_rgb=RGBColor(51, 65, 85))
                    qnum += 1

        if mode in ("key", "both"):
            if mode == "both":
                doc.add_page_break()
            akp = doc.add_paragraph()
            akp.paragraph_format.space_before = Pt(6)
            akp.paragraph_format.space_after = Pt(8)
            akp._p.get_or_add_pPr().append(
                parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="12" w:space="4" w:color="10B981"/></w:pBdr>')
            )
            rak = akp.add_run(f"Answer Key & Detailed Solutions — {subject} ({set_name})")
            rak.bold = True
            rak.font.size = Pt(14)
            rak.font.color.rgb = RGBColor(6, 95, 70)

            qnum = 1
            for sec in sections:
                for q in (sec.get("questions") or []):
                    ap = doc.add_paragraph()
                    ap.paragraph_format.space_before = Pt(4)
                    ap.paragraph_format.space_after = Pt(2)
                    ra_n = ap.add_run(f"Q{qnum} Answer:  ")
                    ra_n.bold = True
                    ra_n.font.size = Pt(10)
                    ra_n.font.color.rgb = RGBColor(4, 120, 87)
                    _add_docx_math_runs(ap, format_math_in_text(str(q.get("answer") or "")), size_pt=10, color_rgb=RGBColor(15, 23, 42), bold=True)
                    sol = format_math_in_text(str(q.get("solution") or ""))
                    if sol:
                        sp_sol = doc.add_paragraph()
                        sp_sol.paragraph_format.left_indent = Inches(0.25)
                        sp_sol.paragraph_format.space_after = Pt(5)
                        rs_l = sp_sol.add_run("Solution: ")
                        rs_l.italic = True
                        rs_l.bold = True
                        rs_l.font.size = Pt(9.5)
                        rs_l.font.color.rgb = RGBColor(71, 85, 105)
                        _add_docx_math_runs(sp_sol, sol, size_pt=9.5, color_rgb=RGBColor(51, 65, 85))
                    qnum += 1

        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    def _build_qpaper_pdf_bytes(
        *,
        subject: str,
        set_name: str,
        duration: str,
        total_marks: int,
        difficulty: str,
        instructions: str,
        sections: list,
        mode: str,
    ) -> bytes:
        """Build a formal, print-ready university-exam-styled Question Paper PDF."""
        pdf_font, pdf_font_bold = _register_unicode_pdf_font()
        buf = io.BytesIO()
        rl_doc = SimpleDocTemplate(
            buf,
            pagesize=A4,
            leftMargin=42,
            rightMargin=42,
            topMargin=46,
            bottomMargin=44,
        )

        def _rl_safe(txt: str) -> str:
            return unicode_scripts_to_reportlab_xml(html_lib.escape(txt or "")).replace("\n", "<br/>")

        st_kicker = ParagraphStyle("QPKicker", fontName=pdf_font_bold, fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=colors.HexColor("#c7d2fe"))
        st_title = ParagraphStyle("QPTitle", fontName=pdf_font_bold, fontSize=16.5, leading=21, alignment=TA_CENTER, textColor=colors.white)
        st_meta = ParagraphStyle("QPMeta", fontName=pdf_font_bold, fontSize=9.2, leading=13, alignment=TA_CENTER, textColor=colors.HexColor("#1e293b"))
        st_cand = ParagraphStyle("QPCand", fontName=pdf_font, fontSize=9, leading=13, textColor=colors.HexColor("#475569"), spaceBefore=7, spaceAfter=6)
        st_inst = ParagraphStyle("QPInst", fontName=pdf_font, fontSize=9.3, leading=13.5, textColor=colors.HexColor("#334155"))
        st_sec = ParagraphStyle("QPSec", fontName=pdf_font_bold, fontSize=12, leading=16, textColor=colors.HexColor("#1e1b4b"))
        st_sec_inst = ParagraphStyle("QPSecInst", fontName=pdf_font_bold, fontSize=9.3, leading=13, textColor=colors.HexColor("#4338ca"), spaceBefore=3, spaceAfter=6)
        st_q = ParagraphStyle("QPQ", fontName=pdf_font, fontSize=10.3, leading=14.8, textColor=colors.HexColor("#0f172a"))
        st_marks = ParagraphStyle("QPMarks", fontName=pdf_font_bold, fontSize=9.5, leading=14, alignment=TA_RIGHT, textColor=colors.HexColor("#4f46e5"))
        st_opt = ParagraphStyle("QPOpt", fontName=pdf_font, fontSize=9.7, leading=13.5, leftIndent=22, textColor=colors.HexColor("#334155"), spaceAfter=2)
        st_ak_hdr = ParagraphStyle("QPAKHdr", fontName=pdf_font_bold, fontSize=13.5, leading=18, textColor=colors.HexColor("#065f46"), spaceAfter=6)
        st_ans = ParagraphStyle("QPAns", fontName=pdf_font, fontSize=10, leading=14, textColor=colors.HexColor("#0f172a"), spaceBefore=5, spaceAfter=2)
        st_sol = ParagraphStyle("QPSol", fontName=pdf_font, fontSize=9.3, leading=13.2, leftIndent=14, textColor=colors.HexColor("#475569"), spaceAfter=5)

        story = []
        avail_w = A4[0] - 84

        hdr_tbl = Table(
            [
                [Paragraph("PANDAOX  ·  EXAMINATION QUESTION PAPER", st_kicker)],
                [Paragraph(_rl_safe(subject + (" — Answer Key & Solutions" if mode == "key" else "")), st_title)],
                [Paragraph(_rl_safe(f"Set: {set_name}    |    Time Allowed: {duration}    |    Max Marks: {total_marks}    |    Difficulty: {difficulty}"), st_meta)],
            ],
            colWidths=[avail_w],
        )
        hdr_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, 1), colors.HexColor("#1e1b4b")),
                    ("BACKGROUND", (0, 2), (0, 2), colors.HexColor("#eef2ff")),
                    ("BOX", (0, 0), (-1, -1), 1.0, colors.HexColor("#4f46e5")),
                    ("TOPPADDING", (0, 0), (0, 0), 9),
                    ("BOTTOMPADDING", (0, 0), (0, 0), 2),
                    ("TOPPADDING", (0, 1), (0, 1), 2),
                    ("BOTTOMPADDING", (0, 1), (0, 1), 10),
                    ("TOPPADDING", (0, 2), (0, 2), 6),
                    ("BOTTOMPADDING", (0, 2), (0, 2), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 12),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ]
            )
        )
        story.append(hdr_tbl)

        if mode in ("paper", "both"):
            story.append(Paragraph("Candidate Name: ___________________________    Roll No.: ______________    Date: ____________", st_cand))
            inst_tbl = Table(
                [[Paragraph(f'<b><font color="#4338ca">General Instructions:</font></b> <i>{_rl_safe(format_math_in_text(instructions))}</i>', st_inst)]],
                colWidths=[avail_w],
            )
            inst_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                        ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#4f46e5")),
                        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                        ("TOPPADDING", (0, 0), (-1, -1), 7),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                        ("LEFTPADDING", (0, 0), (-1, -1), 10),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ]
                )
            )
            story.append(inst_tbl)
            story.append(Spacer(1, 8))

            qnum = 1
            for sec in sections:
                sec_bar = Table([[Paragraph(_rl_safe(str(sec.get("title") or "Section")), st_sec)]], colWidths=[avail_w])
                sec_bar.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f1f5f9")),
                            ("LINEBELOW", (0, 0), (-1, -1), 1.2, colors.HexColor("#4f46e5")),
                            ("TOPPADDING", (0, 0), (-1, -1), 5),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                            ("LEFTPADDING", (0, 0), (-1, -1), 8),
                        ]
                    )
                )
                story.append(Spacer(1, 6))
                story.append(sec_bar)
                sec_inst = str(sec.get("section_instruction") or "").strip()
                if sec_inst:
                    story.append(Paragraph(f"<i>{_rl_safe(format_math_in_text(sec_inst))}</i>", st_sec_inst))
                else:
                    story.append(Spacer(1, 5))

                for q in (sec.get("questions") or []):
                    qtxt = format_math_in_text(str(q.get("question") or ""))
                    marks = q.get("marks", 1)
                    m_lbl = f"[{marks} {'Mark' if str(marks) == '1' else 'Marks'}]"
                    qrow = Table(
                        [[Paragraph(f"<b>Q{qnum}.</b> {_rl_safe(qtxt)}", st_q), Paragraph(m_lbl, st_marks)]],
                        colWidths=[avail_w - 68, 68],
                    )
                    qrow.setStyle(
                        TableStyle(
                            [
                                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                ("TOPPADDING", (0, 0), (-1, -1), 3),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                            ]
                        )
                    )
                    story.append(qrow)
                    for opt in (q.get("options") or []):
                        story.append(Paragraph(_rl_safe(format_math_in_text(str(opt))), st_opt))
                    story.append(Spacer(1, 3))
                    qnum += 1

        if mode in ("key", "both"):
            if mode == "both":
                story.append(PageBreak())
            story.append(Paragraph(_rl_safe(f"Answer Key & Detailed Solutions — {subject} ({set_name})"), st_ak_hdr))
            story.append(HRFlowable(width="100%", thickness=1.2, color=colors.HexColor("#10b981"), spaceAfter=8))
            qnum = 1
            for sec in sections:
                for q in (sec.get("questions") or []):
                    ans = format_math_in_text(str(q.get("answer") or ""))
                    sol = format_math_in_text(str(q.get("solution") or ""))
                    story.append(Paragraph(f'<b><font color="#047857">Q{qnum} Answer:</font></b> <b>{_rl_safe(ans)}</b>', st_ans))
                    if sol:
                        story.append(Paragraph(f"<i><b>Solution:</b></i> {_rl_safe(sol)}", st_sol))
                    qnum += 1

        def _draw_chrome(canvas_obj, _doc):
            canvas_obj.saveState()
            canvas_obj.setFont(pdf_font, 8.5)
            canvas_obj.setFillColor(colors.HexColor("#64748b"))
            canvas_obj.drawString(42, A4[1] - 28, f"PANDAOX Examination Paper · {set_name}")
            canvas_obj.drawString(42, 24, "Generated by PANDAOX AI")
            canvas_obj.drawRightString(A4[0] - 42, 24, f"{subject[:40]}   |   Page {canvas_obj.getPageNumber()}")
            canvas_obj.restoreState()

        rl_doc.build(story, onFirstPage=_draw_chrome, onLaterPages=_draw_chrome)
        return buf.getvalue()

    @bp.post("/api/studio/qpaper/export")
    @require_auth
    def export_qpaper():
        data = request.get_json(silent=True) or {}
        fmt = (data.get("format") or "pdf").strip().lower()
        mode = (data.get("mode") or "paper").strip().lower()  # paper | key | both
        paper_obj = data.get("paper") or {}
        subject = (data.get("subject") or paper_obj.get("subject") or "Examination Paper").strip()
        duration = (data.get("duration") or paper_obj.get("duration") or "3 Hours").strip()
        total_marks = int(data.get("total_marks") or paper_obj.get("total_marks") or 50)
        difficulty = (data.get("difficulty") or paper_obj.get("difficulty") or "Medium").strip()
        pset = data.get("set") or ((paper_obj.get("sets") or [{}])[int(data.get("set_index") or 0)] if paper_obj.get("sets") else {})
        set_name = str(pset.get("set_name") or "Set A")
        instructions = str(pset.get("instructions") or "Answer all questions clearly.")
        sections = pset.get("sections") or []

        title = f"{subject} ({set_name})" + (" — Answer Key" if mode == "key" else "")
        if fmt == "docx":
            raw = _build_qpaper_docx_bytes(
                subject=subject,
                set_name=set_name,
                duration=duration,
                total_marks=total_marks,
                difficulty=difficulty,
                instructions=instructions,
                sections=sections,
                mode=mode,
            )
            mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        else:
            fmt = "pdf"
            raw = _build_qpaper_pdf_bytes(
                subject=subject,
                set_name=set_name,
                duration=duration,
                total_marks=total_marks,
                difficulty=difficulty,
                instructions=instructions,
                sections=sections,
                mode=mode,
            )
            mime = "application/pdf"
        return send_file(io.BytesIO(raw), mimetype=mime, as_attachment=True, download_name=_safe_filename(title, fmt))

    return bp, {
        "ensure_studio_indexes": ensure_studio_indexes,
        "delete_user_studio_data": delete_user_studio_data,
        "get_doc_convert_status": get_doc_convert_status,
    }
