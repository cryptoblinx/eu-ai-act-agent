"""Turn a downloaded source into sections that can be cited: HTML and PDF to text, then one section per article,
recital, annex, guideline heading or FAQ question."""
from __future__ import annotations

import html as html_mod
import io
import re
import unicodedata
from collections import Counter

MAX_SLUG = 80
MAX_CHUNK = 3000                    # characters, about 750 tokens
MAX_SUBTITLE = 200
MAX_POINT_TITLE = 90
MAX_FAQ_QUESTION = 250
MAX_PDF_TITLE = 70
REPEATED_HEADER = 3                 # a short line that appears 3 times or more in a PDF is a page header or footer
MAX_PREAMBLE = 400                  # text before the first heading shorter than this is the site's banner: dropped

TAG = re.compile(r"<[^>]+>")
OUTSIDE_BLOCK = re.compile(r"<(script|style|noscript|nav|header|footer)\b.*?</\1\s*>", re.DOTALL | re.IGNORECASE)
LINE_BREAK = re.compile(r"</?(p|div|li|br|tr|section|article|dd|dt|blockquote|pre|table)\b[^>]*>", re.IGNORECASE)
BULLET = re.compile(r"<li\b[^>]*>", re.IGNORECASE)
MAIN = re.compile(r"<main\b[^>]*>(.*)</main\s*>", re.DOTALL | re.IGNORECASE)
HTML_HEADING = re.compile(r"<h([1-4])\b[^>]*>(.*?)</h\1\s*>", re.DOTALL | re.IGNORECASE)
MD_HEADING = re.compile(r"^(#{1,4}) +(.+?)\s*$")
KERNING_T = re.compile(r"\bT (?=[a-z])")
UPPERCASE_TITLE = re.compile(r"^[A-Z0-9][A-Z0-9 ,.:;§()'\-/&]{3,79}$")

# --- the shape of a EUR-Lex text (Official Journal or consolidated, Spanish or English) -----------------------------
ARTICLE = re.compile(r"^(Artículo|Article)\s+(\d{1,3}(?:\s(?:bis|ter|quater|quinquies)|[a-z])?)\s*$")   # "4 bis", "4a"
ANNEX = re.compile(r"^(ANEXO|ANNEX)\s+([IVXLC]+[a-z]?)\s*$")
DIVISION = re.compile(r"^(CAPÍTULO|CHAPTER|SECCIÓN|SECTION|TÍTULO|TITLE)\s+[IVXLC\d]+\s*$")
RECITAL = re.compile(r"^\((\d{1,3})\)\s*(.*)$")           # "(12) The notion of...", or "(12)" alone when the text is in another cell
POINT = re.compile(r"^\(?(\d{1,3})\)\s*(.*)$")            # Art. 3 "(1) 'AI system' means..." / "1) «sistema de IA»..."
ANNEX_POINT = re.compile(r"^(\d{1,2})\.\s+(.+)$")         # Annex III "4. Employment, workers' management..."
CONSOLIDATED_MARK = re.compile(r"[▼►◄]\s?(?:[A-Z]\d{0,3})?")   # consolidated EUR-Lex: ▼B, ▼M1, ►M1 ... ◄
SIGNATURE = re.compile(r"^(Hecho en|Done at) ")           # after the signature come the footnotes: "(1) OJ C..." is not a point
POINT_NAME = {"es": "punto", "en": "point"}
RECITAL_NAME = {"es": "Considerando", "en": "Recital"}
ANNEX_NAME = {"es": "Anexo", "en": "Annex"}
# --- guidelines: "2.1. Elements of the AI system definition" or "3 Prohibited practices" as a heading ------------------
GUIDE_SECTION = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+([A-ZÁÉÍÓÚÑ¿‘'\"(].{2,110})$")
CONTENTS_LINE = re.compile(r"\.{4,}|…{2,}")               # a table-of-contents line: "2.1 Prohibitions ........... 3"
FRONTMATTER = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.DOTALL)


def slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:MAX_SLUG]


# --- HTML and PDF to text ------------------------------------------------------------------------------------------

def extract_html(html: str) -> str:
    """HTML to text with markdown headings: script, style and navigation out, h1-h4 to #, p/li/br to lines.
    If the page has a <main>, only its inside counts: site menus live outside it."""
    main = MAIN.search(html)
    text = OUTSIDE_BLOCK.sub("\n", main.group(1) if main else html)
    text = HTML_HEADING.sub(lambda m: f"\n\n{'#' * int(m.group(1))} {TAG.sub('', m.group(2)).strip()}\n\n", text)
    text = BULLET.sub("\n- ", text)
    text = LINE_BREAK.sub("\n", text)
    text = html_mod.unescape(TAG.sub("", text))
    lines = [re.sub(r"[ \t\xa0   ]+", " ", line).strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _is_pdf_title(line: str, previous: str) -> bool:
    """A subtitle in a PDF: a short line in capitals, or a short line in title case right after a finished sentence or
    an empty line. PDF extraction loses the bold type; this stands in for it."""
    if UPPERCASE_TITLE.match(line) and any(c.isalpha() for c in line):
        return True
    words = line.split()
    long_words = [w for w in words if len(w) > 3]
    return (2 <= len(words) <= 9 and len(line) <= MAX_PDF_TITLE and line[0].isupper() and line[-1] not in ".,;:-"
            and not any(c.isdigit() for c in line) and bool(long_words) and all(w[0].isupper() for w in long_words)
            and (not previous or previous.endswith((".", ":", "?"))))


def pdf_lines_to_text(raw: list[str]) -> str:
    """PDF lines to text. A header repeated on every page is removed: it would split sections with a title that is not theirs."""
    clean = [KERNING_T.sub("T", line.strip()) for line in raw]   # extraction splits the T from its letter: "T o register"
    count = Counter(line for line in clean if line and len(line) <= MAX_PDF_TITLE)
    lines: list[str] = []
    previous = ""
    for line in clean:
        if count.get(line, 0) >= REPEATED_HEADER:
            continue
        lines += ["", f"## {line}", ""] if line and _is_pdf_title(line, previous) else [line]
        previous = line
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def extract_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    return pdf_lines_to_text([line for page in PdfReader(io.BytesIO(data)).pages for line in (page.extract_text() or "").splitlines()])


def strip_frontmatter(text: str) -> str:
    return FRONTMATTER.sub("", text).strip()


# --- structure -----------------------------------------------------------------------------------------------------

def _next_line(lines: list[str], i: int) -> int | None:
    for j in range(i + 1, len(lines)):
        if lines[j]:
            return j
    return None


def _is_subtitle(line: str) -> bool:
    """The title of an article or annex is on the line after it: "Prohibited AI practices". It does not start with a
    number or a bracket and does not end in a full stop, so it never swallows the first paragraph of an untitled article."""
    return (0 < len(line) <= MAX_SUBTITLE and not line[0].isdigit() and not line.startswith("(")
            and not line.endswith((".", ":", ";")) and not ARTICLE.match(line) and not ANNEX.match(line))


def _short(text: str) -> str:
    text = text.strip()
    return text if len(text) <= MAX_POINT_TITLE else text[:MAX_POINT_TITLE].rsplit(" ", 1)[0] + "…"


def structure_law(text: str, lang: str) -> str:
    """EUR-Lex text to markdown: "## Recital (12)", "## Article 50. Transparency obligations...", "### point 3: 'deployer'..."
    inside an article, and "## Annex III. ..." with "### point 4: Employment...".

    Each chunk can then be cited by its article, recital or annex. The marks of the consolidated version (▼M1) are
    removed, and so are chapter and section lines ("CHAPTER III"): they are not rules and would split an article.
    """
    lines = [CONSOLIDATED_MARK.sub("", line).strip() for line in text.splitlines()]
    out: list[str] = []
    zone = "preamble"       # preamble → article → (signature) → annex
    skip: set[int] = set()
    for i, line in enumerate(lines):
        if i in skip:
            continue
        article, annex = ARTICLE.match(line), ANNEX.match(line)
        if article or annex:
            zone = "article" if article else "annex"
            title = (f"{article.group(1)} {' '.join(article.group(2).split())}" if article
                     else f"{ANNEX_NAME[lang]} {annex.group(2)}")
            j = _next_line(lines, i)
            if j is not None and _is_subtitle(lines[j]):
                title += f". {lines[j]}"
                skip.add(j)
            out += ["", f"## {title}", ""]
            continue
        if SIGNATURE.match(line):
            zone = "signature"
        if DIVISION.match(line):
            j = _next_line(lines, i)
            if j is not None and lines[j].isupper():   # "HIGH-RISK AI SYSTEMS", the name of the chapter
                skip.add(j)
            continue
        if zone == "preamble":
            recital = RECITAL.match(line)
            if recital:
                out += ["", f"## {RECITAL_NAME[lang]} ({recital.group(1)})", ""]
        elif zone in ("article", "annex"):
            point = POINT.match(line) if zone == "article" else ANNEX_POINT.match(line)
            if point:
                j = _next_line(lines, i)
                rest = point.group(2) or (lines[j] if j is not None else "")
                out += ["", f"### {POINT_NAME[lang]} {point.group(1)}: {_short(rest)}", ""]
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def structure_guide(text: str, title_may_end_in_stop: bool = False) -> str:
    """In a guideline, "6.1.2. The disclosure obligation..." or "3 Prohibited practices" opens a ## section. Lines of the
    table of contents do not. In a PDF a line that ends in a full stop is the start of a numbered paragraph ("15. This...",
    cut by the extraction) and not a title; in HTML each paragraph is one long line, so a title can end in a full stop."""
    endings = (",", ";", ":") if title_may_end_in_stop else (".", ",", ";", ":")
    lines = []
    for line in text.splitlines():
        clean = line.strip()
        section = GUIDE_SECTION.match(clean)
        if section and not clean.endswith(endings) and not line.startswith("#") and not CONTENTS_LINE.search(clean):
            lines += ["", f"## {section.group(1)} {section.group(2).rstrip('.')}", ""]
        elif line.startswith("#") and CONTENTS_LINE.search(clean):
            lines.append(clean.lstrip("# "))      # a contents title that the PDF step marked: it goes back to plain text
        else:
            lines.append(line)
    return "\n".join(lines)


def structure_questions(text: str) -> str:
    """On a questions-and-answers page, each question (a short line that ends in "?") opens its own ## section."""
    lines = []
    for line in text.splitlines():
        clean = line.strip()
        if clean.endswith("?") and len(clean) <= MAX_FAQ_QUESTION and not clean.startswith(("#", "-")):
            lines += ["", f"## {clean}", ""]
        else:
            lines.append(line)
    return "\n".join(lines)


def sections(text: str, name: str) -> list[tuple[str, str]]:
    """(section, text) for each # to #### heading. A section carries its parent headings of level ## or deeper in front.

    Text before the first heading is named after the source; if it is short and there are headings, it is the site's
    banner and is dropped.
    """
    blocks: list[tuple[str | None, list[str]]] = [(None, [])]
    open_headings: dict[int, str] = {}
    for line in text.splitlines():
        heading = MD_HEADING.match(line)
        if not heading:
            blocks[-1][1].append(line)
            continue
        level, title = len(heading.group(1)), heading.group(2).strip()
        open_headings = {n: t for n, t in open_headings.items() if n < level} | {level: title}
        trail = [t for n, t in sorted(open_headings.items()) if n >= 2] or [title]
        blocks.append((" / ".join(trail), []))
    out = [(title, "\n".join(body).strip()) for title, body in blocks]
    if len(out) > 1 and len(out[0][1]) < MAX_PREAMBLE:
        out = out[1:]
    return [(title or name, content) for title, content in out if content]


def cut(text: str, limit: int = MAX_CHUNK) -> list[str]:
    """Pieces of at most `limit` characters, cut by paragraph, then by line and, as a last resort, by force."""
    if len(text) <= limit:
        return [text]
    pieces: list[str] = []
    current = ""
    for paragraph in re.split(r"\n{2,}", text):
        long_paragraph = len(paragraph) > limit
        for line in paragraph.split("\n") if long_paragraph else [paragraph]:
            for start in range(0, len(line), limit):
                block = line[start:start + limit]
                joiner = "\n" if long_paragraph else "\n\n"
                if current and len(current) + len(joiner) + len(block) > limit:
                    pieces.append(current)
                    current = block
                else:
                    current = f"{current}{joiner}{block}" if current else block
    if current:
        pieces.append(current)
    return pieces
