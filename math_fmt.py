"""Pure-Python LaTeX math formatter for DOCX, PDF, and TXT exports.

Converts inline ($...$, \\(...\\)) and display ($$...$$, \\[...\\]) LaTeX math
into clean, readable, Unicode-typeset equations without requiring TeX binaries.
"""

import re

# Unicode superscript & subscript maps
SUP_MAP = {
    "0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴",
    "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹",
    "+": "⁺", "-": "⁻", "−": "⁻", "=": "⁼", "(": "⁽", ")": "⁾",
    "a": "ᵃ", "b": "ᵇ", "c": "ᶜ", "d": "ᵈ", "e": "ᵉ", "f": "ᶠ",
    "g": "ᵍ", "h": "ʰ", "i": "ⁱ", "j": "ʲ", "k": "ᵏ", "l": "ˡ",
    "m": "ᵐ", "n": "ⁿ", "o": "ᵒ", "p": "ᵖ", "r": "ʳ", "s": "ˢ",
    "t": "ᵗ", "u": "ᵘ", "v": "ᵛ", "w": "ʷ", "x": "ˣ", "y": "ʸ", "z": "ᶻ",
    "T": "ᵀ", "A": "ᴬ", "B": "ᴮ", "D": "ᴰ", "E": "ᴱ", "G": "ᴳ",
    "H": "ᴴ", "I": "ᴵ", "J": "ᴶ", "K": "ᴷ", "L": "ᴸ", "M": "ᴹ",
    "N": "ᴺ", "O": "ᴼ", "P": "ᴾ", "R": "ᴿ", "U": "ᵁ", "V": "ⱽ", "W": "ᵂ",
}

SUB_MAP = {
    "0": "₀", "1": "₁", "2": "₂", "3": "₃", "4": "₄",
    "5": "₅", "6": "₆", "7": "₇", "8": "₈", "9": "₉",
    "+": "₊", "-": "₋", "−": "₋", "=": "₌", "(": "₍", ")": "₎",
    "a": "ₐ", "e": "ₑ", "h": "ₕ", "i": "ᵢ", "j": "ⱼ", "k": "ₖ",
    "l": "ₗ", "m": "ₘ", "n": "ₙ", "o": "ₒ", "p": "ₚ", "r": "ᵣ",
    "s": "ₛ", "t": "ₜ", "u": "ᵤ", "v": "ᵥ", "x": "ₓ",
}

SIMPLE_FRACTIONS = {
    ("1", "2"): "½", ("1", "3"): "⅓", ("2", "3"): "⅔",
    ("1", "4"): "¼", ("3", "4"): "¾", ("1", "5"): "⅕",
    ("2", "5"): "⅖", ("3", "5"): "⅗", ("4", "5"): "⅘",
    ("1", "6"): "⅙", ("5", "6"): "⅚", ("1", "8"): "⅛",
    ("3", "8"): "⅜", ("5", "8"): "⅝", ("7", "8"): "⅞",
}

# Longer commands first so prefixes don't collide (e.g. \subseteq before \subset)
SYMBOL_REPLACEMENTS = [
    (r"\Longleftrightarrow", "⟺"),
    (r"\Leftrightarrow", "⟺"),
    (r"\longrightarrow", "⟶"),
    (r"\longleftarrow", "⟵"),
    (r"\leftrightarrow", "↔"),
    (r"\rightarrow", "→"),
    (r"\leftarrow", "←"),
    (r"\Rightarrow", "⇒"),
    (r"\Leftarrow", "⇐"),
    (r"\implies", "⟹"),
    (r"\mapsto", "↦"),
    (r"\setminus", "∖"),
    (r"\langle", "⟨"),
    (r"\rangle", "⟩"),
    (r"\lceil", "⌈"),
    (r"\rceil", "⌉"),
    (r"\lfloor", "⌊"),
    (r"\rfloor", "⌋"),
    (r"\nolimits", ""),
    (r"\limits", ""),
    (r"\dprime", "″"),
    (r"\prime", "′"),
    (r"\uparrow", "↑"),
    (r"\downarrow", "↓"),
    (r"\subseteq", "⊆"),
    (r"\supseteq", "⊇"),
    (r"\emptyset", "∅"),
    (r"\varnothing", "∅"),
    (r"\therefore", "∴"),
    (r"\because", "∵"),
    (r"\triangle", "△"),
    (r"\parallel", "∥"),
    (r"\partial", "∂"),
    (r"\approx", "≈"),
    (r"\propto", "∝"),
    (r"\exists", "∃"),
    (r"\forall", "∀"),
    (r"\subset", "⊂"),
    (r"\supset", "⊃"),
    (r"\notin", "∉"),
    (r"\equiv", "≡"),
    (r"\infty", "∞"),
    (r"\nabla", "∇"),
    (r"\times", "×"),
    (r"\angle", "∠"),
    (r"\cdots", "⋯"),
    (r"\ldots", "…"),
    (r"\dots", "…"),
    (r"\vdots", "⋮"),
    (r"\ddots", "⋱"),
    (r"\iiiint", "⨌"),
    (r"\iiint", "∭"),
    (r"\iint", "∬"),
    (r"\oint", "∮"),
    (r"\cdot", "·"),
    (r"\perp", "⊥"),
    (r"\prod", "∏"),
    (r"\cong", "≅"),
    (r"\simeq", "≃"),
    (r"\oplus", "⊕"),
    (r"\otimes", "⊗"),
    (r"\circ", "°"),
    (r"\deg", "°"),
    (r"\int", "∫"),
    (r"\sum", "∑"),
    (r"\div", "÷"),
    (r"\leq", "≤"),
    (r"\geq", "≥"),
    (r"\neq", "≠"),
    (r"\iff", "⟺"),
    (r"\cap", "∩"),
    (r"\cup", "∪"),
    (r"\neg", "¬"),
    (r"\land", "∧"),
    (r"\lor", "∨"),
    (r"\lim", "lim"),
    (r"\sin", "sin"),
    (r"\cos", "cos"),
    (r"\tan", "tan"),
    (r"\cot", "cot"),
    (r"\sec", "sec"),
    (r"\csc", "csc"),
    (r"\log", "log"),
    (r"\ln", "ln"),
    (r"\exp", "exp"),
    (r"\max", "max"),
    (r"\min", "min"),
    (r"\det", "det"),
    (r"\mod", "mod"),
    (r"\pm", "±"),
    (r"\mp", "∓"),
    (r"\le", "≤"),
    (r"\ge", "≥"),
    (r"\ne", "≠"),
    (r"\in", "∈"),
    (r"\to", "→"),
    (r"\ll", "≪"),
    (r"\gg", "≫"),
    (r"\sim", "∼"),
    (r"\vee", "∨"),
    (r"\wedge", "∧"),
    (r"\|", "‖"),
    (r"\{", "{"),
    (r"\}", "}"),
    # Greek uppercase
    (r"\Epsilon", "Ε"),
    (r"\Omicron", "Ο"),
    (r"\Upsilon", "Υ"),
    (r"\Lambda", "Λ"),
    (r"\Sigma", "Σ"),
    (r"\Gamma", "Γ"),
    (r"\Delta", "Δ"),
    (r"\Theta", "Θ"),
    (r"\Omega", "Ω"),
    (r"\Alpha", "Α"),
    (r"\Beta", "Β"),
    (r"\Zeta", "Ζ"),
    (r"\Kappa", "Κ"),
    (r"\Pi", "Π"),
    (r"\Phi", "Φ"),
    (r"\Psi", "Ψ"),
    (r"\Xi", "Ξ"),
    # Greek lowercase
    (r"\varepsilon", "ε"),
    (r"\vartheta", "θ"),
    (r"\varphi", "φ"),
    (r"\varrho", "ρ"),
    (r"\epsilon", "ε"),
    (r"\upsilon", "υ"),
    (r"\omicron", "ο"),
    (r"\lambda", "λ"),
    (r"\alpha", "α"),
    (r"\gamma", "γ"),
    (r"\delta", "δ"),
    (r"\theta", "θ"),
    (r"\kappa", "κ"),
    (r"\sigma", "σ"),
    (r"\omega", "ω"),
    (r"\beta", "β"),
    (r"\zeta", "ζ"),
    (r"\iota", "ι"),
    (r"\eta", "η"),
    (r"\rho", "ρ"),
    (r"\tau", "τ"),
    (r"\phi", "φ"),
    (r"\chi", "χ"),
    (r"\psi", "ψ"),
    (r"\mu", "μ"),
    (r"\nu", "ν"),
    (r"\xi", "ξ"),
    (r"\pi", "π"),
]


def _extract_brace_group(text: str, pos: int):
    """If text[pos] == '{', return (inner_content, end_index_after_closing_brace)."""
    if pos >= len(text) or text[pos] != "{":
        return None, pos
    depth = 0
    start = pos + 1
    i = pos
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i], i + 1
        i += 1
    return text[start:], len(text)


def _to_script(content: str, mapping: dict, fallback_prefix: str) -> str:
    clean = content.strip()
    if clean and all(ch in mapping for ch in clean):
        return "".join(mapping[ch] for ch in clean)
    if len(clean) == 1:
        return fallback_prefix + clean
    return f"{fallback_prefix}({clean})"


def _replace_frac_and_sqrt(s: str) -> str:
    """Recursively replace \\frac{a}{b} (incl. dfrac/tfrac) and \\sqrt[n]{x}."""
    for _ in range(12):
        changed = False
        # \frac / \dfrac / \tfrac
        m = re.search(r"\\[dt]?frac\s*(?=\{)", s)
        if m:
            num_raw, p1 = _extract_brace_group(s, m.end())
            # Skip optional whitespace before denominator
            while p1 < len(s) and s[p1].isspace():
                p1 += 1
            if num_raw is not None and p1 < len(s) and s[p1] == "{":
                den_raw, p2 = _extract_brace_group(s, p1)
                num = _replace_frac_and_sqrt(num_raw).strip()
                den = _replace_frac_and_sqrt(den_raw).strip()
                if (num, den) in SIMPLE_FRACTIONS:
                    rep = SIMPLE_FRACTIONS[(num, den)]
                else:
                    def _is_simple_term(tok: str) -> bool:
                        t = re.sub(r"\\partial\s*", "∂", tok).strip()
                        return bool(re.fullmatch(r"[A-Za-z0-9α-ωΑ-Ωπθλ∂]+(?:\^\{?[A-Za-z0-9]+\}?|_[A-Za-z0-9]+)?[A-Za-z0-9]*", t))

                    n_wrap = num if _is_simple_term(num) else f"({num})"
                    d_wrap = den if _is_simple_term(den) else f"({den})"
                    rep = f"{n_wrap} / {d_wrap}"
                s = s[: m.start()] + rep + s[p2:]
                changed = True
                continue

        # \sqrt[n]{x} or \sqrt{x}
        m2 = re.search(r"\\sqrt\s*(?:\[([^\]]+)\])?\s*(?=\{)", s)
        if m2:
            rad_raw, p_end = _extract_brace_group(s, m2.end())
            if rad_raw is not None:
                rad = _replace_frac_and_sqrt(rad_raw).strip()
                idx_str = m2.group(1)
                root_prefix = (_to_script(idx_str, SUP_MAP, "^") + "√") if idx_str else "√"
                if re.fullmatch(r"[A-Za-z0-9]", rad):
                    rep = f"{root_prefix}{rad}"
                else:
                    rep = f"{root_prefix}({rad})"
                s = s[: m2.start()] + rep + s[p_end:]
                changed = True
                continue

        # \binom{n}{k}
        m3 = re.search(r"\\binom\s*(?=\{)", s)
        if m3:
            a_raw, p1 = _extract_brace_group(s, m3.end())
            while p1 < len(s) and s[p1].isspace():
                p1 += 1
            if a_raw is not None and p1 < len(s) and s[p1] == "{":
                b_raw, p2 = _extract_brace_group(s, p1)
                rep = f"C({a_raw.strip()}, {b_raw.strip()})"
                s = s[: m3.start()] + rep + s[p2:]
                changed = True
                continue

        if not changed:
            break
    return s


def _replace_text_wrappers(s: str) -> str:
    """Unwrap \\text{...}, \\mathrm{...}, \\mathbf{...}, \\mathbb{...}, \\operatorname{...}."""
    wrappers = r"\\(?:text|textbf|textit|mathrm|mathbf|mathit|mathsf|mathtt|mathcal|mathbb|operatorname|boldsymbol)\s*(?=\{)"
    for _ in range(10):
        m = re.search(wrappers, s)
        if not m:
            break
        inner, p_end = _extract_brace_group(s, m.end())
        if inner is None:
            break
        s = s[: m.start()] + inner + s[p_end:]
    return s


def _replace_scripts(s: str) -> str:
    """Convert ^{...}, _{...}, ^x, _x to Unicode superscripts/subscripts."""
    out = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch in ("^", "_") and i + 1 < len(s):
            mapping = SUP_MAP if ch == "^" else SUB_MAP
            if s[i + 1] == "{":
                inner, end_pos = _extract_brace_group(s, i + 1)
                inner_conv = _replace_scripts(inner)
                out.append(_to_script(inner_conv, mapping, ch))
                i = end_pos
                continue
            elif s[i + 1] not in (" ", "\t", "\n"):
                out.append(_to_script(s[i + 1], mapping, ch))
                i += 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def latex_to_unicode(expr: str) -> str:
    """Convert a single LaTeX math expression (without surrounding $ delimiters) to clean Unicode."""
    s = (expr or "").strip()
    if not s:
        return ""

    # Handle \begin{cases}...\end{cases} cleanly as multi-line piecewise cases
    def _fmt_cases(m):
        rows = [r.strip() for r in re.split(r"\\\\", m.group(1).strip()) if r.strip()]
        fmt_rows = []
        for idx, r in enumerate(rows):
            cols = [c.strip().rstrip(",") for c in r.split("&")]
            line_txt = ",  ".join(c for c in cols if c)
            prefix = "⎧ " if idx == 0 else ("⎩ " if idx == len(rows) - 1 else "⎨ ")
            fmt_rows.append(prefix + line_txt)
        return "\n" + "\n".join(fmt_rows) + "\n"

    s = re.sub(r"\\begin\{cases\}([\s\S]*?)\\end\{cases\}", _fmt_cases, s)

    # Handle \begin{aligned|align|align*|gather|split}...\end{...}
    s = re.sub(
        r"\\begin\{(?:aligned|align\*?|gather\*?|split)\}([\s\S]*?)\\end\{(?:aligned|align\*?|gather\*?|split)\}",
        lambda m: "\n".join(
            re.sub(r"\s*&\s*", " ", row.strip())
            for row in re.split(r"\\\\", m.group(1).strip())
            if row.strip()
        ),
        s,
    )

    # Handle \begin{pmatrix}...\end{pmatrix} / matrices cleanly
    s = re.sub(
        r"\\begin\{(?:p|b|v|B)?matrix\}([\s\S]*?)\\end\{(?:p|b|v|B)?matrix\}",
        lambda m: "[ " + " ; ".join(
            ", ".join(cell.strip() for cell in row.split("&"))
            for row in re.split(r"\\\\", m.group(1).strip())
            if row.strip()
        ) + " ]",
        s,
    )

    # Remove sizing / spacing commands (including \left. / \right. invisible delimiters)
    s = re.sub(r"\\(?:left|right)\.", "", s)
    s = re.sub(r"\\(?:left|right|big|Big|bigg|Bigg)\s*", "", s)
    s = re.sub(r"\\(?:quad|qquad)\b", "  ", s)
    s = re.sub(r"\\[,;:! ]", " ", s)

    # Unwrap text & font style commands
    s = _replace_text_wrappers(s)

    # Expand fractions, roots, binomials recursively before replacing symbols
    s = _replace_frac_and_sqrt(s)

    # Replace named math operators & Greek symbols (word-boundary safe for alphabetic commands)
    for cmd, uni in SYMBOL_REPLACEMENTS:
        if cmd[1:].isalpha():
            s = re.sub(re.escape(cmd) + r"(?![A-Za-z])", lambda _m, u=uni: u, s)
        else:
            s = s.replace(cmd, uni)

    # Convert \overline{x} / \bar{x} / \hat{x} / \vec{x} / \dot{x} / \ddot{x} / \tilde{x}
    for _ in range(8):
        m = re.search(r"\\(bar|overline|hat|vec|ddot|dot|tilde)\s*(?=\{)", s)
        if not m:
            break
        inner, p_end = _extract_brace_group(s, m.end())
        mark = {
            "bar": "\u0304",
            "overline": "\u0304",
            "hat": "\u0302",
            "vec": "\u20d7",
            "dot": "\u0307",
            "ddot": "\u0308",
            "tilde": "\u0303",
        }[m.group(1)]
        clean_in = inner.strip()
        rep = "".join(c + mark for c in clean_in) if len(clean_in) == 1 else f"{m.group(1)}({clean_in})"
        s = s[: m.start()] + rep + s[p_end:]

    # Clean up space after ∂ in differential terms like "∂ u" -> "∂u"
    s = re.sub(r"∂\s+([A-Za-z])", r"∂\1", s)

    # Convert superscripts & subscripts
    s = _replace_scripts(s)

    # Strip remaining decorative braces
    s = re.sub(r"[{}]", "", s)

    # Clean horizontal spaces without collapsing intentional newlines from cases/aligned blocks
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = "\n".join(line.strip() for line in s.splitlines()).strip()
    return s


# Patterns to avoid treating prices like "$100 and $200" as inline math:
# Inline math requires non-whitespace immediately after opening $ and before closing $,
# and never spans multiple lines.
_DISPLAY_RE = re.compile(r"\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]")
_INLINE_PAREN_RE = re.compile(r"\\\((.+?)\\\)")
_INLINE_DOLLAR_RE = re.compile(r"(?<!\\)(?<!\$)\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\$)")


def format_math_in_text(text: str) -> str:
    """Replace all LaTeX display and inline math delimiters inside plain text with Unicode math."""
    if not text:
        return ""
    s = _DISPLAY_RE.sub(lambda m: latex_to_unicode(m.group(1) or m.group(2)), text)
    s = _INLINE_PAREN_RE.sub(lambda m: latex_to_unicode(m.group(1)), s)

    def _inline_dollar(m):
        inner = m.group(1).strip()
        # Keep obvious currency strings untouched like "$50 to $100"
        if re.match(r"^\d[\d,.]*\s+(?:and|or|to|per|a|for|in|is|was|are)\b", inner, flags=re.IGNORECASE):
            return m.group(0)
        return latex_to_unicode(inner)

    s = _INLINE_DOLLAR_RE.sub(_inline_dollar, s)
    return s


def split_math_segments(text: str) -> list:
    """Split a paragraph/markdown string into [('text', ...), ('display_math', ...)] segments."""
    if not text:
        return []
    segments = []
    pos = 0
    for m in _DISPLAY_RE.finditer(text):
        if m.start() > pos:
            before = format_math_in_text(text[pos : m.start()])
            if before:
                segments.append(("text", before))
        expr = m.group(1) or m.group(2)
        segments.append(("display_math", latex_to_unicode(expr)))
        pos = m.end()
    if pos < len(text):
        tail = format_math_in_text(text[pos:])
        if tail:
            segments.append(("text", tail))
    return segments


# Reverse maps so ReportLab PDF paragraphs can use native <super>/<sub> tags
# instead of fragile Unicode subscript/superscript glyphs (like ᵢ or ₐ missing from some fonts).
REV_SUP_MAP = {v: k for k, v in SUP_MAP.items()}
REV_SUB_MAP = {v: k for k, v in SUB_MAP.items()}


def _unscript_unicode(s: str) -> str:
    """Convert Unicode superscript/subscript glyphs back to normal ASCII chars inside a script group."""
    return "".join(REV_SUP_MAP.get(c, REV_SUB_MAP.get(c, c)) for c in s)


def unicode_scripts_to_reportlab_xml(escaped_text: str) -> str:
    """Convert Unicode & ASCII superscripts/subscripts in HTML-escaped text into ReportLab <super>/<sub> tags."""
    if not escaped_text:
        return ""

    # Step 1: Convert explicit ASCII scripts first so nested scripts like e^(-x²) flatten cleanly.
    # Handle parenthesized groups _(x → 0), ^(-x²) AND single-char scripts ^∞, _D, _S, ^n
    text = re.sub(
        r"_\(([^)]+)\)",
        lambda m: f'<sub rise="-2" size="70%">{_unscript_unicode(m.group(1))}</sub>',
        escaped_text,
    )
    text = re.sub(
        r"\^\(([^)]+)\)",
        lambda m: f'<super rise="3" size="70%">{_unscript_unicode(m.group(1))}</super>',
        text,
    )
    text = re.sub(
        r"_([A-Za-z0-9α-ωΑ-Ω∞±+\-−])",
        lambda m: f'<sub rise="-2" size="70%">{m.group(1)}</sub>',
        text,
    )
    text = re.sub(
        r"\^([A-Za-z0-9α-ωΑ-Ω∞±+\-−])",
        lambda m: f'<super rise="3" size="70%">{m.group(1)}</super>',
        text,
    )

    # Step 2: Convert remaining standalone Unicode superscripts/subscripts OUTSIDE existing XML tags
    parts = re.split(r"(<[^>]+>)", text)
    out = []
    in_tag_depth = 0
    for part in parts:
        if part.startswith("<") and part.endswith(">"):
            if part.startswith("<sub") or part.startswith("<super"):
                in_tag_depth += 1
            elif part.startswith("</sub") or part.startswith("</super"):
                in_tag_depth = max(0, in_tag_depth - 1)
            out.append(part)
            continue
        if in_tag_depth > 0:
            out.append(part)
            continue

        buf_out = []
        i = 0
        n = len(part)
        while i < n:
            ch = part[i]
            if ch in REV_SUP_MAP:
                buf = []
                while i < n and part[i] in REV_SUP_MAP:
                    buf.append(REV_SUP_MAP[part[i]])
                    i += 1
                buf_out.append(f'<super rise="3" size="70%">{"".join(buf)}</super>')
                continue
            if ch in REV_SUB_MAP:
                buf = []
                while i < n and part[i] in REV_SUB_MAP:
                    buf.append(REV_SUB_MAP[part[i]])
                    i += 1
                buf_out.append(f'<sub rise="-2" size="70%">{"".join(buf)}</sub>')
                continue
            buf_out.append(ch)
            i += 1
        out.append("".join(buf_out))
    return "".join(out)


_DOCX_SCRIPT_RE = re.compile(
    r"_\(([^)]+)\)|\^\(([^)]+)\)|_([A-Za-z0-9α-ωΑ-Ω∞±+\-−])|\^([A-Za-z0-9α-ωΑ-Ω∞±+\-−])"
)


def split_docx_math_runs(text: str) -> list:
    """Split text into [('normal'|'sub'|'sup', chunk), ...] so DOCX can render native Word scripts."""
    if not text:
        return []
    runs = []
    pos = 0
    for m in _DOCX_SCRIPT_RE.finditer(text):
        if m.start() > pos:
            runs.append(("normal", text[pos : m.start()]))
        if m.group(1) is not None:
            runs.append(("sub", _unscript_unicode(m.group(1))))
        elif m.group(2) is not None:
            runs.append(("sup", _unscript_unicode(m.group(2))))
        elif m.group(3) is not None:
            runs.append(("sub", m.group(3)))
        elif m.group(4) is not None:
            runs.append(("sup", m.group(4)))
        pos = m.end()
    if pos < len(text):
        runs.append(("normal", text[pos:]))
    return runs
