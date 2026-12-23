"""PANDAOX AI HandWrite Studio — Multi-user personal handwriting font generator & document converter."""

import base64
import io
import os
import random
import re
import shutil
import uuid
import zipfile
from datetime import datetime, timezone

import cv2
import fitz  # PyMuPDF
import numpy as np
from bson import ObjectId
from docx import Document as DocxDocument
from flask import Blueprint, g, jsonify, request, send_file
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont
from pymongo import DESCENDING
from pymongo.errors import DuplicateKeyError, PyMongoError
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rl_canvas
from werkzeug.utils import secure_filename

# 73 supported characters arranged in an 8x10 template grid (80 cells)
UPPER_CHARS = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
LOWER_CHARS = list("abcdefghijklmnopqrstuvwxyz")
DIGIT_CHARS = list("0123456789")
PUNCT_CHARS = list(".,?!:;'\"()-")
TEMPLATE_CHARS = UPPER_CHARS + LOWER_CHARS + DIGIT_CHARS + PUNCT_CHARS

GRID_COLS = 8
GRID_ROWS = 10
TMPL_W = 1600
TMPL_H = 2200
GRID_X0 = 100
GRID_Y0 = 260
GRID_W = 1400
GRID_H = 1820

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_DOC_BYTES = 5 * 1024 * 1024

STORAGE_ROOT = os.path.realpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "handwriting_storage")
)
os.makedirs(STORAGE_ROOT, exist_ok=True)


def _utc_now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.isoformat() if isinstance(dt, datetime) else None


def _safe_user_dir(user_id_str: str) -> str:
    clean_uid = re.sub(r"[^a-zA-Z0-9_-]", "", str(user_id_str or ""))
    if not clean_uid:
        raise ValueError("Invalid user identifier.")
    target = os.path.realpath(os.path.join(STORAGE_ROOT, clean_uid))
    if not target.startswith(STORAGE_ROOT + os.sep):
        raise ValueError("Invalid storage path.")
    os.makedirs(target, exist_ok=True)
    return target


def _safe_user_file(user_id_str: str, rel_or_path: str) -> str:
    user_dir = _safe_user_dir(user_id_str)
    target = os.path.realpath(rel_or_path if os.path.isabs(rel_or_path) else os.path.join(user_dir, rel_or_path))
    if not target.startswith(user_dir + os.sep):
        raise ValueError("Access denied: invalid file path.")
    return target


def generate_template_png_bytes() -> bytes:
    """Generate a high-contrast A4 handwriting template with 4 corner fiducials and 8x10 labeled cells."""
    img = Image.new("RGB", (TMPL_W, TMPL_H), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    # 4 corner fiducial alignment markers
    m_size = 44
    m_pad = 36
    for cx, cy in (
        (m_pad, m_pad),
        (TMPL_W - m_pad - m_size, m_pad),
        (m_pad, TMPL_H - m_pad - m_size),
        (TMPL_W - m_pad - m_size, TMPL_H - m_pad - m_size),
    ):
        draw.rectangle([cx, cy, cx + m_size, cy + m_size], fill=(15, 23, 42))

    try:
        font_hdr = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 34)
        font_sub = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 22)
        font_lbl = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 22)
    except Exception:
        font_hdr = ImageFont.load_default()
        font_sub = ImageFont.load_default()
        font_lbl = ImageFont.load_default()

    draw.text((110, 48), "PANDAOX AI HandWrite Studio — Personal Handwriting Template", fill=(15, 23, 42), font=font_hdr)
    draw.text(
        (110, 98),
        "Instructions: Write ONE character clearly inside each box using dark ink (black/blue). Do not touch box borders.",
        fill=(71, 85, 105),
        font=font_sub,
    )
    draw.text(
        (110, 134),
        "Keep all 4 black corner squares visible when taking a photo or scanning. Upload as PNG, JPG, or JPEG (max 5 MB).",
        fill=(100, 116, 139),
        font=font_sub,
    )

    cell_w = GRID_W / GRID_COLS
    cell_h = GRID_H / GRID_ROWS

    # Outer border
    draw.rectangle([GRID_X0, GRID_Y0, GRID_X0 + GRID_W, GRID_Y0 + GRID_H], outline=(30, 41, 59), width=4)

    for idx in range(GRID_COLS * GRID_ROWS):
        r = idx // GRID_COLS
        c = idx % GRID_COLS
        x0 = int(round(GRID_X0 + c * cell_w))
        y0 = int(round(GRID_Y0 + r * cell_h))
        x1 = int(round(GRID_X0 + (c + 1) * cell_w))
        y1 = int(round(GRID_Y0 + (r + 1) * cell_h))
        draw.rectangle([x0, y0, x1, y1], outline=(148, 163, 184), width=2)
        if idx < len(TEMPLATE_CHARS):
            ch = TEMPLATE_CHARS[idx]
            # Small light label in top-left corner
            draw.text((x0 + 10, y0 + 6), ch, fill=(148, 163, 184), font=font_lbl)
            # Subtle dashed baseline guide
            by = y0 + int(cell_h * 0.78)
            for bx in range(x0 + 16, x1 - 16, 14):
                draw.line([(bx, by), (min(bx + 7, x1 - 16), by)], fill=(226, 232, 240), width=2)

    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(200, 200))
    return buf.getvalue()


def _order_quad_points(pts: np.ndarray) -> np.ndarray:
    rect = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]  # top-left
    rect[2] = pts[np.argmax(s)]  # bottom-right
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]  # top-right
    rect[3] = pts[np.argmax(diff)]  # bottom-left
    return rect


def _detect_and_warp_template(bgr: np.ndarray) -> tuple:
    """Detect template fiducials or outer grid border and warp to canonical TMPL_W x TMPL_H."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape[:2]
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())

    # 1. Try detecting the 4 black corner fiducial squares
    thr = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 12)
    cnts, _ = cv2.findContours(thr, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    fiducials = []
    min_area = (w * h) * 0.00025
    max_area = (w * h) * 0.02
    for c in cnts:
        area = cv2.contourArea(c)
        if not (min_area <= area <= max_area):
            continue
        peri = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.04 * peri, True)
        if len(approx) == 4:
            x, y, bw, bh = cv2.boundingRect(approx)
            aspect = bw / float(max(bh, 1))
            if 0.7 <= aspect <= 1.35 and area / float(max(bw * bh, 1)) > 0.65:
                fiducials.append((x + bw / 2.0, y + bh / 2.0))

    if len(fiducials) >= 4:
        # Pick the 4 points closest to the 4 image corners
        corners = [(0, 0), (w, 0), (w, h), (0, h)]
        chosen = []
        for cx, cy in corners:
            best = min(fiducials, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
            chosen.append(best)
        if len({(round(p[0]), round(p[1])) for p in chosen}) == 4:
            src = _order_quad_points(np.array(chosen, dtype="float32"))
            m_center = 36 + 22
            dst = np.array(
                [
                    [m_center, m_center],
                    [TMPL_W - m_center, m_center],
                    [TMPL_W - m_center, TMPL_H - m_center],
                    [m_center, TMPL_H - m_center],
                ],
                dtype="float32",
            )
            M = cv2.getPerspectiveTransform(src, dst)
            warped = cv2.warpPerspective(bgr, M, (TMPL_W, TMPL_H), borderValue=(255, 255, 255))
            return warped, blur_score, "fiducial_warp"

    # 2. Try detecting the outer grid rectangle
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 40, 140)
    ecnts, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    ecnts = sorted(ecnts, key=cv2.contourArea, reverse=True)[:5]
    for c in ecnts:
        if cv2.contourArea(c) < (w * h) * 0.25:
            continue
        peri = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.02 * peri, True)
        if len(approx) == 4:
            src = _order_quad_points(approx.reshape(4, 2).astype("float32"))
            dst = np.array(
                [
                    [GRID_X0, GRID_Y0],
                    [GRID_X0 + GRID_W, GRID_Y0],
                    [GRID_X0 + GRID_W, GRID_Y0 + GRID_H],
                    [GRID_X0, GRID_Y0 + GRID_H],
                ],
                dtype="float32",
            )
            M = cv2.getPerspectiveTransform(src, dst)
            warped = cv2.warpPerspective(bgr, M, (TMPL_W, TMPL_H), borderValue=(255, 255, 255))
            return warped, blur_score, "grid_warp"

    # 3. Direct proportional resize fallback (for clean digital templates / cropped grids)
    resized = cv2.resize(bgr, (TMPL_W, TMPL_H), interpolation=cv2.INTER_AREA)
    return resized, blur_score, "direct_resize"


def _extract_cell_glyph(cell_bgr: np.ndarray) -> tuple:
    """Clean, denoise, and normalize a single character cell into a 128x128 binary glyph (255=ink, 0=bg)."""
    gray = cv2.cvtColor(cell_bgr, cv2.COLOR_BGR2GRAY)
    ch, cw = gray.shape[:2]

    # Adaptive binarization (dark ink on light background -> 255 ink)
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    bw = cv2.adaptiveThreshold(blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 14)

    # Mask out outer cell borders (8%) and top-left printed label corner (0:24% height, 0:26% width)
    px_x = max(6, int(cw * 0.08))
    px_y = max(6, int(ch * 0.08))
    bw[:px_y, :] = 0
    bw[-px_y:, :] = 0
    bw[:, :px_x] = 0
    bw[:, -px_x:] = 0
    bw[: int(ch * 0.25), : int(cw * 0.28)] = 0

    # Remove tiny noise speckles
    kernel = np.ones((2, 2), np.uint8)
    bw = cv2.morphologyEx(bw, cv2.MORPH_OPEN, kernel)

    ink_pixels = int(np.count_nonzero(bw))
    ink_ratio = ink_pixels / float(max(bw.size, 1))
    if ink_pixels < 18 or ink_ratio < 0.002:
        return None, "missing", ink_ratio

    # Find bounding box of ink
    ys, xs = np.where(bw > 0)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    crop = bw[y0:y1, x0:x1]

    # Fit inside 96x96 centered in 128x128 canvas
    gh, gw = crop.shape[:2]
    scale = min(96.0 / max(gw, 1), 96.0 / max(gh, 1))
    nw = max(1, int(round(gw * scale)))
    nh = max(1, int(round(gh * scale)))
    resized = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_AREA)
    _, resized = cv2.threshold(resized, 100, 255, cv2.THRESH_BINARY)

    canvas = np.zeros((128, 128), dtype=np.uint8)
    ox = (128 - nw) // 2
    oy = (128 - nh) // 2
    canvas[oy : oy + nh, ox : ox + nw] = resized

    status = "unclear" if ink_ratio > 0.55 else "ok"
    return canvas, status, ink_ratio


def analyze_handwriting_image(image_bytes: bytes, user_dir: str, profile_id: str) -> dict:
    """Validate, warp, segment 73 characters, and save normalized glyph PNGs for user review."""
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("Invalid or corrupted image file. Upload a clear PNG, JPG, or JPEG.")

    warped, blur_score, align_mode = _detect_and_warp_template(bgr)
    glyph_dir = os.path.join(user_dir, f"glyphs_{profile_id}")
    if os.path.exists(glyph_dir):
        shutil.rmtree(glyph_dir, ignore_errors=True)
    os.makedirs(glyph_dir, exist_ok=True)

    cell_w = GRID_W / GRID_COLS
    cell_h = GRID_H / GRID_ROWS

    cells = []
    ok_count = 0
    missing_chars = []
    unclear_chars = []

    for idx, ch in enumerate(TEMPLATE_CHARS):
        r = idx // GRID_COLS
        c = idx % GRID_COLS
        x0 = int(round(GRID_X0 + c * cell_w))
        y0 = int(round(GRID_Y0 + r * cell_h))
        x1 = int(round(GRID_X0 + (c + 1) * cell_w))
        y1 = int(round(GRID_Y0 + (r + 1) * cell_h))
        cell_bgr = warped[y0:y1, x0:x1]
        glyph, status, ratio = _extract_cell_glyph(cell_bgr)

        preview_b64 = ""
        glyph_file = ""
        if glyph is not None:
            glyph_file = f"cell_{idx:02d}.png"
            gpath = os.path.join(glyph_dir, glyph_file)
            # Save white-on-black mask for contour tracing
            cv2.imwrite(gpath, glyph)
            # Render dark-on-white thumbnail for UI verification
            thumb = 255 - glyph
            ok_enc, png_buf = cv2.imencode(".png", thumb)
            if ok_enc:
                preview_b64 = "data:image/png;base64," + base64.b64encode(png_buf.tobytes()).decode("ascii")
            if status == "ok":
                ok_count += 1
            else:
                unclear_chars.append(ch)
        else:
            missing_chars.append(ch)

        cells.append(
            {
                "index": idx,
                "expected_char": ch,
                "assigned_char": ch,
                "status": status,
                "ink_ratio": round(ratio, 4),
                "glyph_file": glyph_file,
                "preview": preview_b64,
            }
        )

    warnings = []
    if blur_score < 35.0:
        warnings.append("Image appears slightly blurry. You can still review characters or upload a sharper photo.")
    if len(missing_chars) > 0:
        warnings.append(f"{len(missing_chars)} character(s) were not detected: {' '.join(missing_chars[:16])}")
    if len(unclear_chars) > 0:
        warnings.append(f"{len(unclear_chars)} character(s) look noisy/heavy: {' '.join(unclear_chars[:12])}")

    return {
        "align_mode": align_mode,
        "blur_score": round(blur_score, 1),
        "total_expected": len(TEMPLATE_CHARS),
        "detected_count": ok_count + len(unclear_chars),
        "ok_count": ok_count,
        "missing_chars": missing_chars,
        "unclear_chars": unclear_chars,
        "warnings": warnings,
        "cells": cells,
    }


def _glyph_png_to_ttglyph(glyph_mask: np.ndarray, char: str):
    """Trace OpenCV contours of a 128x128 glyph mask (255=ink) and build a TrueType glyph."""
    pen = TTGlyphPen(None)
    ys, xs = np.where(glyph_mask > 0)
    if len(xs) == 0:
        pen.moveTo((0, 0))
        pen.lineTo((1, 0))
        pen.lineTo((1, 1))
        pen.closePath()
        return pen.glyph(), 380

    x0, x1 = int(xs.min()), int(xs.max()) + 1
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    crop = glyph_mask[y0:y1, x0:x1]
    ch, cw = crop.shape[:2]

    # Target height in font units (EM = 1000, Ascent = 800, Descent = -200)
    if char.isupper() or char.isdigit() or char in "?!()":
        target_h = 680.0
        y_base = 0.0
    elif char in "bdfhklt":
        target_h = 680.0
        y_base = 0.0
    elif char in "gjpqy":
        target_h = 620.0
        y_base = -170.0
    elif char in ".,;:'\"":
        target_h = 190.0 if char in ".,':" else 360.0
        y_base = 510.0 if char in "'\"" else (-40.0 if char in ",;" else 0.0)
    elif char == "-":
        target_h = 90.0
        y_base = 240.0
    else:
        target_h = 460.0
        y_base = 0.0

    scale = target_h / float(max(ch, 1))
    # Cap width so very narrow glyphs like 'i'/'l'/'1' stay natural
    adv_w = max(240, min(920, int(round(cw * scale)) + 130))
    x_offset = 65

    padded = cv2.copyMakeBorder(crop, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=0)
    contours, hierarchy = cv2.findContours(padded, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None or len(contours) == 0:
        return pen.glyph(), adv_w

    hier = hierarchy[0]
    for i, cnt in enumerate(contours):
        if cv2.contourArea(cnt) < 4:
            continue
        approx = cv2.approxPolyDP(cnt, 0.85, True)
        pts_2d = approx.reshape(-1, 2)
        if len(pts_2d) < 3:
            continue

        # Convert image coords (y down) to font coords (y up)
        fpts = []
        for px, py in pts_2d:
            fx = int(round((px - 2) * scale + x_offset))
            fy = int(round((ch - (py - 2)) * scale + y_base))
            fpts.append((fx, fy))

        # TrueType winding: outer contours (parent == -1) clockwise, holes (parent != -1) counter-clockwise
        area2 = sum((fpts[j][0] * fpts[(j + 1) % len(fpts)][1] - fpts[(j + 1) % len(fpts)][0] * fpts[j][1]) for j in range(len(fpts)))
        is_hole = hier[i][3] != -1
        # In font coords, positive shoelace area = CCW; negative = CW
        if not is_hole and area2 > 0:
            fpts.reverse()
        elif is_hole and area2 < 0:
            fpts.reverse()

        pen.moveTo(fpts[0])
        for pt in fpts[1:]:
            pen.lineTo(pt)
        pen.closePath()

    return pen.glyph(), adv_w


def build_personal_ttf_font(
    *,
    user_id_str: str,
    profile_id: str,
    user_dir: str,
    char_map: dict,
) -> tuple:
    """Build and validate a TrueType (.TTF) font from the user's verified character glyphs."""
    glyph_dir = os.path.join(user_dir, f"glyphs_{profile_id}")
    font_filename = f"{user_id_str}_handwriting.ttf"
    font_path = _safe_user_file(user_id_str, font_filename)

    glyph_order = [".notdef", "space"]
    cmap = {32: "space"}
    glyphs = {}
    metrics = {}

    # .notdef
    notdef_pen = TTGlyphPen(None)
    notdef_pen.moveTo((60, 0))
    notdef_pen.lineTo((60, 680))
    notdef_pen.lineTo((440, 680))
    notdef_pen.lineTo((440, 0))
    notdef_pen.closePath()
    glyphs[".notdef"] = notdef_pen.glyph()
    metrics[".notdef"] = (500, 60)

    # space
    glyphs["space"] = TTGlyphPen(None).glyph()
    metrics["space"] = (320, 0)

    used_chars = set()
    for ch, gfile in char_map.items():
        if not ch or len(ch) != 1 or not gfile or ch in used_chars:
            continue
        gpath = os.path.join(glyph_dir, os.path.basename(gfile))
        if not os.path.exists(gpath):
            continue
        mask = cv2.imread(gpath, cv2.IMREAD_GRAYSCALE)
        if mask is None:
            continue
        gname = f"u{ord(ch):04X}"
        tt_glyph, adv_w = _glyph_png_to_ttglyph(mask, ch)
        glyph_order.append(gname)
        cmap[ord(ch)] = gname
        glyphs[gname] = tt_glyph
        metrics[gname] = (adv_w, 40)
        used_chars.add(ch)

    if len(used_chars) < 5:
        raise ValueError("At least 5 valid handwritten characters are required to build your font.")

    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(glyph_order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=820, descent=-200)
    fb.setupNameTable(
        {
            "familyName": f"PANDAOX HandWrite {profile_id[:8]}",
            "styleName": "Regular",
            "uniqueFontIdentifier": f"PANDAOX-{user_id_str}-{profile_id}",
            "fullName": f"PANDAOX Personal Handwriting ({profile_id[:8]})",
            "version": "Version 1.0",
        }
    )
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-200, sCapHeight=680, sxHeight=460)
    fb.setupPost()
    fb.save(font_path)

    # Validate generated TTF with fontTools + Pillow
    tt = TTFont(font_path)
    tt.close()
    pil_font = ImageFont.truetype(font_path, 34)

    # Render sample sentence preview PNG
    prev_img = Image.new("RGB", (920, 210), (253, 252, 248))
    pdraw = ImageDraw.Draw(prev_img)
    for y_line in (66, 122, 178):
        pdraw.line([(24, y_line), (896, y_line)], fill=(203, 213, 225), width=1)
    pdraw.text((34, 24), "The quick brown fox jumps over 123 lazy dogs!", fill=(30, 64, 175), font=pil_font)
    pdraw.text((34, 80), "ABCDEFGHIJKLMNOPQRSTUVWXYZ  0123456789", fill=(30, 41, 59), font=pil_font)
    pdraw.text((34, 136), "abcdefghijklmnopqrstuvwxyz  .,?!:;'\"()-", fill=(30, 41, 59), font=pil_font)
    pbuf = io.BytesIO()
    prev_img.save(pbuf, format="PNG")
    preview_b64 = "data:image/png;base64," + base64.b64encode(pbuf.getvalue()).decode("ascii")

    return font_path, len(used_chars), preview_b64


def extract_document_blocks(filename: str, raw_bytes: bytes, extract_image_text_fn=None) -> list:
    """Extract structured blocks [('heading'|'para', text), ...] from PDF (PyMuPDF + OCR), DOCX, or TXT."""
    ext = (filename.rsplit(".", 1)[-1] if "." in (filename or "") else "").lower()
    blocks = []

    if ext == "pdf":
        try:
            doc = fitz.open(stream=raw_bytes, filetype="pdf")
        except Exception as exc:
            raise ValueError(f"Could not open PDF: {exc}")
        if doc.is_encrypted:
            raise ValueError("This PDF is password-protected. Please unlock it before uploading.")
        if doc.page_count == 0:
            raise ValueError("The uploaded PDF has no pages.")

        for page_idx in range(min(doc.page_count, 35)):
            page = doc[page_idx]
            txt = (page.get_text("text") or "").strip()
            if not txt:
                # Scanned PDF page -> render to PNG and run Vision OCR
                pix = page.get_pixmap(dpi=150)
                png_bytes = pix.tobytes("png")
                if extract_image_text_fn:
                    try:
                        txt = (extract_image_text_fn("image/png", base64.b64encode(png_bytes).decode("ascii")) or "").strip()
                    except Exception:
                        txt = ""
                if not txt:
                    try:
                        import pytesseract
                        pil_im = Image.open(io.BytesIO(png_bytes))
                        txt = (pytesseract.image_to_string(pil_im) or "").strip()
                    except Exception:
                        pass
            if txt:
                for para in re.split(r"\n{2,}", txt):
                    clean = re.sub(r"\s+", " ", para).strip()
                    if clean:
                        is_hdr = len(clean) <= 65 and not clean.endswith((".", ",", ";")) and clean == clean.title()
                        blocks.append(("heading" if is_hdr else "para", clean))
        doc.close()

    elif ext == "docx":
        try:
            doc = DocxDocument(io.BytesIO(raw_bytes))
        except Exception as exc:
            raise ValueError(f"Could not open DOCX: {exc}")
        for p in doc.paragraphs:
            t = p.text.strip()
            if not t:
                continue
            sname = (p.style.name or "").lower() if p.style else ""
            blocks.append(("heading" if "heading" in sname or "title" in sname else "para", t))
        for tbl in doc.tables:
            for row in tbl.rows:
                vals = [c.text.strip() for c in row.cells if c.text.strip()]
                if vals:
                    blocks.append(("para", "  |  ".join(vals)))

    elif ext == "txt":
        try:
            raw_txt = raw_bytes.decode("utf-8", errors="replace").strip()
        except Exception as exc:
            raise ValueError(f"Could not read TXT file: {exc}")
        for line in raw_txt.splitlines():
            clean = line.strip()
            if clean:
                blocks.append(("para", clean))
    else:
        raise ValueError("Unsupported document format. Upload PDF, DOCX, or TXT.")

    if not blocks:
        raise ValueError("No readable text found in the uploaded document (scanned PDFs require Vision OCR).")
    return blocks


def render_handwritten_document(
    *,
    font_path: str,
    blocks: list,
    user_dir: str,
    conversion_id: str,
    paper_style: str = "ruled",
    ink_colour: str = "blue",
    font_size: int = 28,
    line_spacing: float = 1.45,
    margin_mode: str = "normal",
) -> tuple:
    """Render handwritten-style pages onto realistic paper backgrounds and export PDF + PNG pages."""
    page_w, page_h = 1240, 1754  # A4 at 150 DPI
    margin_px = {"narrow": 70, "normal": 110, "wide": 155}.get(margin_mode, 110)
    top_y = 120 if paper_style == "ruled" else margin_px
    bot_y = page_h - margin_px

    ink_rgb = {
        "blue": (26, 68, 178),
        "black": (24, 31, 44),
        "red": (175, 29, 36),
    }.get(ink_colour, (26, 68, 178))

    font_size = max(18, min(42, int(font_size)))
    line_spacing = max(1.15, min(2.1, float(line_spacing)))
    body_font = ImageFont.truetype(font_path, font_size)
    hdr_font = ImageFont.truetype(font_path, min(48, int(font_size * 1.25)))

    line_step = int(round(font_size * line_spacing))
    if paper_style == "ruled":
        line_step = max(38, line_step)

    def _new_paper_page() -> Image.Image:
        bg_col = (253, 252, 247) if paper_style != "plain" else (255, 255, 255)
        img = Image.new("RGB", (page_w, page_h), bg_col)
        d = ImageDraw.Draw(img)
        if paper_style == "ruled":
            # Subtle red top header line + vertical margin line + horizontal notebook rules
            d.line([(0, 108), (page_w, 108)], fill=(239, 148, 148), width=2)
            d.line([(margin_px - 18, 0), (margin_px - 18, page_h)], fill=(239, 148, 148), width=2)
            ry = top_y + line_step - 4
            while ry < bot_y + 20:
                d.line([(28, ry), (page_w - 28, ry)], fill=(199, 214, 236), width=1)
                ry += line_step
        elif paper_style == "grid":
            gstep = max(28, line_step)
            for gx in range(margin_px - 20, page_w - 20, gstep):
                d.line([(gx, 30), (gx, page_h - 30)], fill=(214, 228, 245), width=1)
            for gy in range(top_y, bot_y + 20, gstep):
                d.line([(30, gy), (page_w - 30, gy)], fill=(214, 228, 245), width=1)
        return img

    def _wrap_text(draw_obj, text: str, fnt, max_w: int) -> list:
        words = text.split()
        if not words:
            return []
        lines = []
        cur = words[0]
        for w in words[1:]:
            test = cur + " " + w
            bbox = draw_obj.textbbox((0, 0), test, font=fnt)
            if (bbox[2] - bbox[0]) <= max_w:
                cur = test
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        return lines

    pages = []
    cur_img = _new_paper_page()
    cur_draw = ImageDraw.Draw(cur_img)
    y = top_y
    max_text_w = page_w - 2 * margin_px - 10
    rng = random.Random(42)

    for btype, btext in blocks:
        fnt = hdr_font if btype == "heading" else body_font
        step = int(line_step * 1.15) if btype == "heading" else line_step
        wrapped = _wrap_text(cur_draw, btext, fnt, max_text_w)
        if btype == "heading" and y > top_y + 10:
            y += int(step * 0.35)
        for line in wrapped:
            if y + step > bot_y:
                pages.append(cur_img)
                cur_img = _new_paper_page()
                cur_draw = ImageDraw.Draw(cur_img)
                y = top_y
            jx = rng.randint(-2, 3)
            jy = rng.randint(-1, 2)
            cur_draw.text((margin_px + jx, y + jy), line, fill=ink_rgb, font=fnt)
            if btype == "heading":
                # Gentle underline for headings
                bbox = cur_draw.textbbox((margin_px + jx, y + jy), line, font=fnt)
                cur_draw.line([(bbox[0], bbox[3] + 2), (bbox[2], bbox[3] + 2)], fill=ink_rgb, width=2)
            y += step
        y += int(line_step * 0.35)

    pages.append(cur_img)

    out_dir = os.path.join(user_dir, f"conv_{conversion_id}")
    os.makedirs(out_dir, exist_ok=True)

    page_paths = []
    page_previews = []
    pdf_path = os.path.join(out_dir, f"handwritten_{conversion_id}.pdf")
    c = rl_canvas.Canvas(pdf_path, pagesize=A4)
    a4_w, a4_h = A4

    for idx, pimg in enumerate(pages, start=1):
        ppath = os.path.join(out_dir, f"page_{idx:03d}.png")
        pimg.save(ppath, format="PNG", optimize=True)
        page_paths.append(ppath)
        c.drawImage(ImageReader(ppath), 0, 0, width=a4_w, height=a4_h)
        c.showPage()
        if idx <= 6:
            thumb = pimg.copy()
            thumb.thumbnail((560, 800))
            tbuf = io.BytesIO()
            thumb.save(tbuf, format="PNG")
            page_previews.append("data:image/png;base64," + base64.b64encode(tbuf.getvalue()).decode("ascii"))
    c.save()

    return pdf_path, page_paths, page_previews


def create_handwrite_blueprint(
    *,
    db,
    require_auth,
    get_settings,
    get_plan_map,
    extract_image_text_fn=None,
):
    bp = Blueprint("handwrite_studio", __name__)
    profiles_col = db["handwriting_profiles"]
    conv_col = db["handwriting_conversions"]
    studio_usage_col = db["pilot_studio_usage"]

    def _today_key():
        from admin_features import _today_key as _tk
        return _tk()

    def get_handwrite_quota(user: dict, settings=None) -> dict:
        if settings is None:
            settings = get_settings()
        if not bool(settings.get("handwrite_enabled", True)):
            return {
                "enabled": False,
                "can_use": False,
                "locked": True,
                "requires_plan": False,
                "daily": True,
                "is_unlimited": False,
                "limit": 0,
                "used": 0,
                "remaining": 0,
                "source": "disabled",
                "reason": "AI HandWrite Studio is currently disabled by the administrator.",
            }
        u_doc = studio_usage_col.find_one({"user_id": user["_id"]}) or {}
        used = int(((u_doc.get("daily") or {}).get(_today_key()) or {}).get("handwrite_used", 0))
        ov = user.get("handwrite_limit_override")
        if isinstance(ov, (int, float)):
            limit = int(ov)
            source = "custom"
        elif bool(user.get("is_unlimited")):
            limit = -1
            source = "unlimited"
        else:
            pslug = user.get("plan_slug") or "free"
            pdoc = get_plan_map().get(pslug) or {}
            if int(pdoc.get("daily_limit", 0) or 0) < 0:
                limit = -1
                source = "unlimited"
            else:
                raw_pl = pdoc.get("handwrite_limit")
                limit = int(raw_pl) if isinstance(raw_pl, (int, float)) else (-1 if pslug == "enterprise" else (10 if pslug == "pro" else 0))
                source = "plan"

        if limit == 0:
            return {
                "enabled": False,
                "can_use": False,
                "locked": True,
                "requires_plan": True,
                "daily": True,
                "is_unlimited": False,
                "limit": 0,
                "used": used,
                "remaining": 0,
                "source": source,
                "reason": "AI HandWrite Studio is locked on your current plan. Upgrade to a paid plan or contact admin to unlock it.",
            }
        if limit < 0:
            return {
                "enabled": True,
                "can_use": True,
                "locked": False,
                "requires_plan": False,
                "daily": True,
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
            "requires_plan": rem <= 0,
            "daily": True,
            "is_unlimited": False,
            "limit": limit,
            "used": used,
            "remaining": rem,
            "source": source,
            "reason": "" if rem > 0 else f"You have used all {limit} daily AI HandWrite Studio conversion(s). Upgrade to a paid plan or contact admin.",
        }

    def increment_handwrite_usage(uid):
        studio_usage_col.update_one(
            {"user_id": uid},
            {"$inc": {"handwrite_used": 1, f"daily.{_today_key()}.handwrite_used": 1}, "$set": {"updated_at": _utc_now()}},
            upsert=True,
        )

    def ensure_handwrite_indexes():
        try:
            profiles_col.create_index("user_id", unique=True)
            profiles_col.create_index("profile_id", unique=True)
            conv_col.create_index([("user_id", 1), ("created_at", DESCENDING)])
            conv_col.create_index("conversion_id", unique=True)
        except PyMongoError as exc:
            print(f"[handwrite] Index warning: {exc}")

    def delete_user_handwrite_data(uid):
        profiles_col.delete_many({"user_id": uid})
        conv_col.delete_many({"user_id": uid})
        try:
            udir = _safe_user_dir(str(uid))
            if os.path.exists(udir):
                shutil.rmtree(udir, ignore_errors=True)
        except Exception:
            pass

    def _serialize_profile(doc: dict) -> dict:
        if not doc:
            return {
                "profile_id": None,
                "profile_status": "Not Created",
                "has_font": False,
                "char_count": 0,
                "sample_preview": "",
                "created_at": None,
                "updated_at": None,
            }
        return {
            "profile_id": doc.get("profile_id"),
            "profile_status": doc.get("profile_status", "Not Created"),
            "has_font": bool(doc.get("generated_font_path") and os.path.exists(doc.get("generated_font_path", ""))),
            "char_count": len(doc.get("character_mapping") or {}),
            "sample_preview": doc.get("sample_preview", ""),
            "created_at": _iso(doc.get("created_at")),
            "updated_at": _iso(doc.get("updated_at")),
        }

    def _serialize_conv(doc: dict) -> dict:
        return {
            "conversion_id": doc.get("conversion_id"),
            "original_filename": doc.get("original_filename", ""),
            "document_type": doc.get("document_type", ""),
            "paper_style": doc.get("paper_style", "ruled"),
            "ink_colour": doc.get("ink_colour", "blue"),
            "page_count": int(doc.get("page_count", 0)),
            "conversion_status": doc.get("conversion_status", "Completed"),
            "created_at": _iso(doc.get("created_at")),
        }

    @bp.get("/api/handwriting/template")
    @require_auth
    def download_template():
        png = generate_template_png_bytes()
        return send_file(
            io.BytesIO(png),
            mimetype="image/png",
            as_attachment=True,
            download_name="PANDAOX_Handwriting_Template.png",
        )

    @bp.get("/api/handwriting/quota")
    @require_auth
    def handwrite_quota():
        return jsonify(get_handwrite_quota(g.user))

    @bp.get("/api/handwriting/profile")
    @require_auth
    def get_profile():
        doc = profiles_col.find_one({"user_id": g.user["_id"]})
        return jsonify({"profile": _serialize_profile(doc), "quota": get_handwrite_quota(g.user)})

    @bp.post("/api/handwriting/upload-sample")
    @require_auth
    def upload_sample():
        q = get_handwrite_quota(g.user)
        if not q["can_use"]:
            return jsonify({"error": q["reason"], "quota": q}), 403 if q["limit"] == 0 else 429

        uid_str = str(g.user["_id"])
        raw = b""
        fname = ""
        if request.files and "file" in request.files:
            f = request.files["file"]
            fname = f.filename or "sample.png"
            raw = f.read()
        else:
            data = request.get_json(silent=True) or {}
            fname = (data.get("file_name") or "sample.png").strip()
            b64 = (data.get("file_data") or "").strip()
            if "," in b64 and b64.startswith("data:"):
                b64 = b64.split(",", 1)[1]
            if b64:
                raw = base64.b64decode(b64)

        if not raw:
            return jsonify({"error": "Please select a PNG, JPG, or JPEG handwriting image."}), 400
        if len(raw) > MAX_IMAGE_BYTES:
            return jsonify({"error": "Handwriting image must be 5 MB or smaller."}), 400
        ext = (fname.rsplit(".", 1)[-1] if "." in fname else "").lower()
        if ext not in ("png", "jpg", "jpeg"):
            return jsonify({"error": "Invalid image format. Only PNG, JPG, and JPEG are supported."}), 400

        existing = profiles_col.find_one({"user_id": g.user["_id"]})
        profile_id = existing["profile_id"] if existing and existing.get("profile_id") else uuid.uuid4().hex[:12].upper()
        user_dir = _safe_user_dir(uid_str)
        img_path = _safe_user_file(uid_str, f"sample_{profile_id}.{ext}")
        with open(img_path, "wb") as fp:
            fp.write(raw)

        now = _utc_now()
        profiles_col.update_one(
            {"user_id": g.user["_id"]},
            {
                "$set": {
                    "profile_id": profile_id,
                    "original_image_path": img_path,
                    "profile_status": "Processing",
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now, "character_mapping": {}},
            },
            upsert=True,
        )
        return jsonify({"ok": True, "profile_id": profile_id, "profile_status": "Processing"})

    @bp.post("/api/handwriting/analyze")
    @require_auth
    def analyze_sample():
        q = get_handwrite_quota(g.user)
        if not q["can_use"]:
            return jsonify({"error": q["reason"], "quota": q}), 403 if q["limit"] == 0 else 429

        uid_str = str(g.user["_id"])
        prof = profiles_col.find_one({"user_id": g.user["_id"]})
        if not prof or not prof.get("original_image_path") or not os.path.exists(prof["original_image_path"]):
            return jsonify({"error": "No uploaded handwriting sample found. Upload your template image first."}), 400

        user_dir = _safe_user_dir(uid_str)
        with open(prof["original_image_path"], "rb") as fp:
            raw = fp.read()

        try:
            analysis = analyze_handwriting_image(raw, user_dir, prof["profile_id"])
        except Exception as exc:
            profiles_col.update_one({"user_id": g.user["_id"]}, {"$set": {"profile_status": "Failed", "updated_at": _utc_now()}})
            return jsonify({"error": str(exc)}), 400

        return jsonify({"ok": True, "profile_id": prof["profile_id"], "analysis": analysis})

    @bp.post("/api/handwriting/generate-font")
    @require_auth
    def generate_font():
        q = get_handwrite_quota(g.user)
        if not q["can_use"]:
            return jsonify({"error": q["reason"], "quota": q}), 403 if q["limit"] == 0 else 429

        uid_str = str(g.user["_id"])
        prof = profiles_col.find_one({"user_id": g.user["_id"]})
        if not prof:
            return jsonify({"error": "Upload and analyze your handwriting sample first."}), 400

        data = request.get_json(silent=True) or {}
        mappings = data.get("mappings") or []
        char_map = {}
        for item in mappings:
            ch = str(item.get("assigned_char") or "").strip()
            gf = os.path.basename(str(item.get("glyph_file") or "").strip())
            if len(ch) == 1 and gf:
                char_map[ch] = gf

        user_dir = _safe_user_dir(uid_str)
        try:
            font_path, char_count, preview_b64 = build_personal_ttf_font(
                user_id_str=uid_str,
                profile_id=prof["profile_id"],
                user_dir=user_dir,
                char_map=char_map,
            )
        except Exception as exc:
            profiles_col.update_one({"user_id": g.user["_id"]}, {"$set": {"profile_status": "Failed", "updated_at": _utc_now()}})
            return jsonify({"error": f"Font generation failed: {exc}"}), 400

        now = _utc_now()
        profiles_col.update_one(
            {"user_id": g.user["_id"]},
            {
                "$set": {
                    "generated_font_path": font_path,
                    "character_mapping": char_map,
                    "sample_preview": preview_b64,
                    "profile_status": "Completed",
                    "updated_at": now,
                }
            },
        )
        updated = profiles_col.find_one({"user_id": g.user["_id"]})
        return jsonify({"ok": True, "char_count": char_count, "profile": _serialize_profile(updated)})

    @bp.put("/api/handwriting/profile")
    @require_auth
    def update_profile():
        prof = profiles_col.find_one({"user_id": g.user["_id"]})
        if not prof:
            return jsonify({"error": "Handwriting profile not found."}), 404
        data = request.get_json(silent=True) or {}
        if isinstance(data.get("mappings"), list):
            char_map = {}
            for item in data["mappings"]:
                ch = str(item.get("assigned_char") or "").strip()
                gf = os.path.basename(str(item.get("glyph_file") or "").strip())
                if len(ch) == 1 and gf:
                    char_map[ch] = gf
            uid_str = str(g.user["_id"])
            font_path, _, preview_b64 = build_personal_ttf_font(
                user_id_str=uid_str,
                profile_id=prof["profile_id"],
                user_dir=_safe_user_dir(uid_str),
                char_map=char_map,
            )
            profiles_col.update_one(
                {"user_id": g.user["_id"]},
                {"$set": {"character_mapping": char_map, "generated_font_path": font_path, "sample_preview": preview_b64, "profile_status": "Completed", "updated_at": _utc_now()}},
            )
        return jsonify({"profile": _serialize_profile(profiles_col.find_one({"user_id": g.user["_id"]}))})

    @bp.delete("/api/handwriting/profile")
    @require_auth
    def delete_profile():
        prof = profiles_col.find_one({"user_id": g.user["_id"]})
        if not prof:
            return jsonify({"ok": True})
        profiles_col.delete_one({"user_id": g.user["_id"]})
        uid_str = str(g.user["_id"])
        udir = _safe_user_dir(uid_str)
        for p in (prof.get("original_image_path"), prof.get("generated_font_path")):
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        gdir = os.path.join(udir, f"glyphs_{prof.get('profile_id', '')}")
        if os.path.exists(gdir):
            shutil.rmtree(gdir, ignore_errors=True)
        return jsonify({"ok": True})

    @bp.post("/api/handwriting/convert")
    @require_auth
    def convert_document():
        q = get_handwrite_quota(g.user)
        if not q["enabled"]:
            return jsonify({"error": q["reason"], "quota": q}), 403
        if not q["can_use"]:
            return jsonify({"error": q["reason"], "quota": q}), 429

        prof = profiles_col.find_one({"user_id": g.user["_id"]})
        if not prof or prof.get("profile_status") != "Completed" or not prof.get("generated_font_path") or not os.path.exists(prof["generated_font_path"]):
            return jsonify({"error": "Create and complete your personal handwriting profile first."}), 400

        uid_str = str(g.user["_id"])
        raw = b""
        fname = ""
        if request.files and "file" in request.files:
            f = request.files["file"]
            fname = secure_filename(f.filename or "document.pdf") or "document.pdf"
            raw = f.read()
            paper_style = (request.form.get("paper_style") or "ruled").strip().lower()
            ink_colour = (request.form.get("ink_colour") or "blue").strip().lower()
            font_size = int(request.form.get("font_size") or 28)
            line_spacing = float(request.form.get("line_spacing") or 1.45)
            margin_mode = (request.form.get("margin") or "normal").strip().lower()
        else:
            data = request.get_json(silent=True) or {}
            fname = secure_filename(data.get("file_name") or "document.pdf") or "document.pdf"
            b64 = (data.get("file_data") or "").strip()
            if "," in b64 and b64.startswith("data:"):
                b64 = b64.split(",", 1)[1]
            if b64:
                raw = base64.b64decode(b64)
            paper_style = (data.get("paper_style") or "ruled").strip().lower()
            ink_colour = (data.get("ink_colour") or "blue").strip().lower()
            font_size = int(data.get("font_size") or 28)
            line_spacing = float(data.get("line_spacing") or 1.45)
            margin_mode = (data.get("margin") or "normal").strip().lower()

        if not raw:
            return jsonify({"error": "Please upload a PDF, DOCX, or TXT document."}), 400
        if len(raw) > MAX_DOC_BYTES:
            return jsonify({"error": "Document must be 5 MB or smaller."}), 400

        try:
            blocks = extract_document_blocks(fname, raw, extract_image_text_fn=extract_image_text_fn)
            conversion_id = uuid.uuid4().hex[:12].upper()
            user_dir = _safe_user_dir(uid_str)
            pdf_path, page_paths, page_previews = render_handwritten_document(
                font_path=prof["generated_font_path"],
                blocks=blocks,
                user_dir=user_dir,
                conversion_id=conversion_id,
                paper_style=paper_style,
                ink_colour=ink_colour,
                font_size=font_size,
                line_spacing=line_spacing,
                margin_mode=margin_mode,
            )
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

        ext = (fname.rsplit(".", 1)[-1] if "." in fname else "txt").lower()
        doc_rec = {
            "conversion_id": conversion_id,
            "user_id": g.user["_id"],
            "original_filename": fname,
            "output_file_path": pdf_path,
            "page_image_paths": page_paths,
            "document_type": ext,
            "paper_style": paper_style,
            "ink_colour": ink_colour,
            "page_count": len(page_paths),
            "conversion_status": "Completed",
            "created_at": _utc_now(),
        }
        conv_col.insert_one(doc_rec)
        increment_handwrite_usage(g.user["_id"])

        return jsonify(
            {
                "conversion": _serialize_conv(doc_rec),
                "page_previews": page_previews,
                "quota": get_handwrite_quota(g.user),
            }
        ), 201

    @bp.get("/api/handwriting/history")
    @require_auth
    def conversion_history():
        docs = conv_col.find({"user_id": g.user["_id"]}).sort("created_at", DESCENDING).limit(40)
        return jsonify({"history": [_serialize_conv(d) for d in docs]})

    @bp.get("/api/handwriting/download/<conversion_id>")
    @require_auth
    def download_conversion(conversion_id):
        doc = conv_col.find_one({"conversion_id": conversion_id, "user_id": g.user["_id"]})
        if not doc:
            return jsonify({"error": "Converted document not found or unauthorized."}), 404
        fmt = (request.args.get("format") or "pdf").strip().lower()
        uid_str = str(g.user["_id"])
        if fmt == "pngs":
            page_paths = doc.get("page_image_paths") or []
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
                for p in page_paths:
                    safe_p = _safe_user_file(uid_str, p)
                    if os.path.exists(safe_p):
                        zf.write(safe_p, os.path.basename(safe_p))
            zbuf.seek(0)
            return send_file(
                zbuf,
                mimetype="application/zip",
                as_attachment=True,
                download_name=f"handwritten_{conversion_id}_pages.zip",
            )

        pdf_path = _safe_user_file(uid_str, doc.get("output_file_path", ""))
        if not os.path.exists(pdf_path):
            return jsonify({"error": "Converted PDF file is no longer available."}), 404
        return send_file(
            pdf_path,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"handwritten_{conversion_id}.pdf",
        )

    @bp.get("/api/handwriting/page/<conversion_id>/<int:page_num>")
    @require_auth
    def view_conversion_page(conversion_id, page_num):
        doc = conv_col.find_one({"conversion_id": conversion_id, "user_id": g.user["_id"]})
        if not doc:
            return jsonify({"error": "Not found or unauthorized."}), 404
        pages = doc.get("page_image_paths") or []
        if page_num < 1 or page_num > len(pages):
            return jsonify({"error": "Page not found."}), 404
        safe_p = _safe_user_file(str(g.user["_id"]), pages[page_num - 1])
        if not os.path.exists(safe_p):
            return jsonify({"error": "Page image not found."}), 404
        return send_file(safe_p, mimetype="image/png")

    return bp, {
        "ensure_handwrite_indexes": ensure_handwrite_indexes,
        "delete_user_handwrite_data": delete_user_handwrite_data,
        "get_handwrite_quota": get_handwrite_quota,
    }
