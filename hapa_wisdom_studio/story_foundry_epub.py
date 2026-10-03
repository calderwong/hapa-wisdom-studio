"""Read-only, self-contained EPUB 3 export of one saved Foundry manuscript.

No subprocess, external resource, provider, or filesystem read. UI/API/CLI use
the same builder. Planning records and correspondence never enter the book.
"""
from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
from xml.etree import ElementTree as ET

from .story_foundry import FoundryError, StoryFoundry, WRITTEN, digest


@dataclass(frozen=True)
class FoundryBook:
    content: bytes
    filename: str
    chapter_count: int
    snapshot_digest: str


def xml_text(value):
    # Fail visibly instead of losing authored characters or making invalid XML.
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value):
        raise FoundryError("A chapter or title contains a character EPUB cannot represent. Remove the control character and retry.",
                           "foundry_epub_invalid_character", 409)
    return escape(value, quote=True)


def inline(value):
    """Small, inert Markdown subset. Links/images become their visible text.

    Raw HTML is displayed literally. Never load a linked file or remote media.
    Unrecognized Markdown remains readable text rather than being discarded.
    """
    pattern = r"`([^`\n]+)`|!?\[([^\]\n]+)\]\(([^)\n]*)\)|\*\*([^*\n]+)\*\*|\*([^*\n]+)\*|\\([\\`*_{}\[\]()#+.!>-])"
    result, position = [], 0
    for match in re.finditer(pattern, value):
        result.append(xml_text(value[position:match.start()]))
        code, label, _url, strong, emphasis, literal = match.groups()
        if code is not None:
            result.append("<code>" + xml_text(code) + "</code>")
        elif label is not None:
            result.append(inline(label))
        elif strong is not None:
            result.append("<strong>" + xml_text(strong) + "</strong>")
        elif emphasis is not None:
            result.append("<em>" + xml_text(emphasis) + "</em>")
        else:
            result.append(xml_text(literal))
        position = match.end()
    result.append(xml_text(value[position:]))
    return "".join(result)


def markdown(value):
    lines = value.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out, para, items, quote, code = [], [], [], [], None
    list_type = None
    list_start = None

    def flush():
        nonlocal list_type, list_start
        if para:
            out.append("<p>" + "<br/>".join(inline(line) for line in para) + "</p>")
            para.clear()
        if items:
            start = f' start="{list_start}"' if list_type == "ol" and list_start else ''
            out.append(f"<{list_type}{start}>" + "".join("<li>" + inline(item) + "</li>" for item in items) + f"</{list_type}>")
            items.clear()
            list_type = None
            list_start = None
        if quote:
            out.append("<blockquote><p>" + "<br/>".join(inline(line) for line in quote) + "</p></blockquote>")
            quote.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.startswith("```"):
            flush()
            if code is None:
                code = []
            else:
                out.append("<pre><code>" + xml_text("\n".join(code)) + "</code></pre>")
                code = None
            continue
        if code is not None:
            code.append(line)
            continue
        if not line.strip():
            flush()
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)$", line)
        if heading:
            flush()
            level = min(6, len(heading[1]) + 1)
            out.append(f"<h{level}>" + inline(heading[2]) + f"</h{level}>")
            continue
        if re.fullmatch(r"\s*(?:-{3,}|\*\s*\*\s*\*|_{3,})\s*", line):
            flush()
            out.append('<p class="scene-break">* * *</p>')
            continue
        if line.startswith("|") and i < len(lines) and re.fullmatch(r"\|?[\s:|\-]+\|\s*", lines[i]):
            flush()
            cells = lambda row: row.strip().strip("|").split("|")
            out.append("<table><thead><tr>" + "".join("<th>" + inline(cell.strip()) + "</th>" for cell in cells(line)) + "</tr></thead><tbody>")
            i += 1
            while i < len(lines) and lines[i].startswith("|"):
                out.append("<tr>" + "".join("<td>" + inline(cell.strip()) + "</td>" for cell in cells(lines[i])) + "</tr>")
                i += 1
            out.append("</tbody></table>")
            continue
        if line.startswith(">"):
            if para or items:
                flush()
            quote.append(line[1:].lstrip())
            continue
        item = re.match(r"^\s*(?:([-*])|([0-9]{1,9})\.)\s+(.+)$", line)
        if item:
            kind = "ul" if item[1] else "ol"
            if para or quote or (items and list_type != kind):
                flush()
            if not items:
                list_start = item[2]
            list_type = kind
            items.append(item[3])
            continue
        if items or quote:
            flush()
        para.append(line)
    flush()
    if code is not None:
        out.append("<pre><code>" + xml_text("\n".join(code)) + "</code></pre>")
    return "\n".join(out)


def chapter_body(chapter):
    # Stored prose often repeats the separately saved, numbered chapter title.
    # Remove only an exactly equivalent first heading; retain any other heading.
    def normalized_title(title):
        return re.sub(r"^(?:chapter\s+)?\d+\s*[.·:—\-]\s*", "", title.strip(), flags=re.I).casefold()
    body = chapter["content"].lstrip("\ufeff\r\n")
    first, separator, rest = body.partition("\n")
    heading = re.match(r"^#{1,6}\s+(.+)$", first)
    if heading and normalized_title(heading[1]) == normalized_title(chapter["title"]):
        body = rest if separator else ""
    return markdown(body)


CSS = """body { margin: 5%; line-height: 1.45; }
h1, h2, h3 { text-align: left; line-height: 1.2; page-break-after: avoid; }
p { margin: 0 0 0.7em; orphans: 2; widows: 2; }
.titlepage { margin-top: 18%; text-align: center; }
.titlepage h1 { text-align: center; }
.part { margin: 0 0 2em; font-size: 0.85em; }
.scene-break { text-align: center; margin: 1.5em 0; }
blockquote { margin: 1em 8%; }
pre { white-space: pre-wrap; overflow-wrap: break-word; }
table { width: 100%; border-collapse: collapse; font-size: 0.9em; }
td, th { padding: 0.3em; border-bottom: 1px solid; }
nav li { margin: 0.5em 0; }
"""


def xhtml(title, body, css="book.css"):
    return ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="en" lang="en">'
            '<head><title>' + xml_text(title) + '</title><link rel="stylesheet" type="text/css" href="' + css + '"/></head>'
            '<body>' + body + '</body></html>')


def book_snapshot(projection):
    chapters = sorted((r for r in projection["records"] if r["type"] == "chapter"), key=lambda r: (r["order"], r["id"]))
    return digest({"format": "hapa.story-foundry-epub.v1", "projectId": projection["projectId"], "title": projection["title"],
                       "chapters": [{k: c[k] for k in ("id", "title", "order", "content")} for c in chapters],
                       "parts": [{"id": r["id"], "title": r["title"]} for r in projection["records"] if r["type"] == "act"],
                       "chapterParts": [c["fields"].get("act") for c in chapters]})


def build_epub(projection):
    chapters = sorted((r for r in projection["records"] if r["type"] == "chapter"), key=lambda r: (r["order"], r["id"]))
    if not chapters:
        raise FoundryError("There are no saved chapters to export yet.", "foundry_epub_empty", 409)
    unfinished = [r for r in chapters if r["status"] not in WRITTEN or not r["content"].strip()]
    if unfinished:
        raise FoundryError(f"{len(unfinished)} of {len(chapters)} chapters are not drafted yet. Save their prose and mark them drafted before exporting the book.",
                           "foundry_epub_incomplete", 409)
    title = projection["title"]
    snapshot = book_snapshot(projection)
    identifier = "urn:sha256:" + snapshot
    dates = [r["recordedAt"] for r in projection["records"] if r["type"] in {"chapter", "act"}]
    modified = datetime.fromisoformat(max(dates).replace("Z", "+00:00")).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    acts = {r["id"]: r["title"] for r in projection["records"] if r["type"] == "act"}
    files = {"EPUB/book.css": CSS, "EPUB/title.xhtml": xhtml(title, '<section class="titlepage" epub:type="titlepage"><h1>' + xml_text(title) + '</h1><p>A working fiction draft</p><p>' + str(len(chapters)) + ' chapters</p></section>')}
    manifest = ['<item id="title" href="title.xhtml" media-type="application/xhtml+xml"/>',
                '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
                '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
                '<item id="css" href="book.css" media-type="text/css"/>']
    spine = ['<itemref idref="title"/>', '<itemref idref="nav"/>']
    navigation, ncx, last_act = [], [], None
    for index, chapter in enumerate(chapters, 1):
        href, item_id = f"chapters/{index:04d}.xhtml", f"chapter-{index}"
        label = chapter["title"]
        if not re.match(r"^(?:chapter\s+)?\d+\s*[.·:—\-]", label, re.I):
            label = f'{chapter["order"]}. {label}'
        act = chapter["fields"].get("act")
        part = acts.get(act, act if isinstance(act, str) and act in acts.values() else None) if isinstance(act, str) else None
        part_heading = '<p class="part">' + xml_text(part) + '</p>' if part and part != last_act else ''
        last_act = part
        files["EPUB/" + href] = xhtml(label, '<section epub:type="chapter">' + part_heading + '<h1>' + xml_text(label) + '</h1>' + chapter_body(chapter) + '</section>', "../book.css")
        manifest.append(f'<item id="{item_id}" href="{href}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="{item_id}"/>')
        navigation.append('<li><a href="' + href + '">' + xml_text(label) + '</a></li>')
        ncx.append(f'<navPoint id="{item_id}" playOrder="{index}"><navLabel><text>' + xml_text(label) + f'</text></navLabel><content src="{href}"/></navPoint>')
    files["EPUB/nav.xhtml"] = xhtml("Contents", '<nav epub:type="toc" id="toc"><h1>Contents</h1><ol>' + ''.join(navigation) + '</ol></nav><nav epub:type="landmarks" hidden="hidden"><h2>Reading landmarks</h2><ol><li><a epub:type="bodymatter" href="chapters/0001.xhtml">Begin reading</a></li></ol></nav>')
    files["EPUB/toc.ncx"] = '<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head><meta name="dtb:uid" content="' + identifier + '"/><meta name="dtb:depth" content="1"/><meta name="dtb:totalPageCount" content="0"/><meta name="dtb:maxPageNumber" content="0"/></head><docTitle><text>' + xml_text(title) + '</text></docTitle><navMap>' + ''.join(ncx) + '</navMap></ncx>'
    files["EPUB/package.opf"] = '<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book-id" xml:lang="en"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="book-id">' + identifier + '</dc:identifier><dc:title>' + xml_text(title) + '</dc:title><dc:language>en</dc:language><meta property="dcterms:modified">' + modified + '</meta></metadata><manifest>' + ''.join(manifest) + '</manifest><spine toc="ncx">' + ''.join(spine) + '</spine></package>'
    files["META-INF/container.xml"] = '<?xml version="1.0" encoding="utf-8"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="EPUB/package.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'
    for name, body in files.items():
        if name.endswith((".xhtml", ".xml", ".opf", ".ncx")):
            ET.fromstring(body)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        # EPUB requires mimetype first, uncompressed, with no extra field.
        archive.writestr(zipfile.ZipInfo("mimetype"), b"application/epub+zip")
        for name, body in files.items():
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, body.encode("utf-8"))
    slug = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()).strip("-")[:100].rstrip("-") or "story-foundry"
    return FoundryBook(output.getvalue(), f"{slug}-{snapshot[:8]}.epub", len(chapters), snapshot)


def export_epub(db, project_id):
    store = StoryFoundry(db)
    # One read snapshot covers integrity, current chapters and their metadata;
    # concurrent saves cannot produce a mixed-edition book. No write lock.
    db.connection.execute("SAVEPOINT foundry_epub_snapshot")
    try:
        audit = store.replay(project_id)
        if not audit["ok"]:
            raise FoundryError("Saved history did not pass verification. Inspect Progress before exporting.", "foundry_integrity_failed", 409)
        projection = store.projection(project_id, full=True)
    finally:
        db.connection.execute("RELEASE foundry_epub_snapshot")
    return build_epub(projection)
