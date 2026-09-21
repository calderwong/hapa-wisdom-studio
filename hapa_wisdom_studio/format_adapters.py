from __future__ import annotations

import hashlib
import io
import os
import posixpath
import re
import stat
import zipfile
from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Any, Iterable
from xml.etree import ElementTree


MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_ARCHIVE_EXPANDED_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 4096
TEXT_SUFFIXES = {".txt", ".md", ".markdown"}
SUPPORTED_SUFFIXES = TEXT_SUFFIXES | {".docx", ".epub", ".fountain", ".fdx", ".scriv", ".scrivx"}
MEDIA_TYPES = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".epub": "application/epub+zip",
    ".fountain": "text/fountain",
    ".fdx": "application/vnd.finaldraft",
    ".scriv": "application/x-scrivener-project",
    ".scrivx": "application/x-scrivener-project",
}


class FormatAdapterError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class FormatImport:
    source_name: str
    source_format: str
    source_media_type: str
    content: str
    source_sha256: str
    source_byte_count: int
    unsupported_constructs: tuple[dict[str, Any], ...]
    heading_count: int
    source_file_count: int = 1

    def receipt(self) -> dict[str, Any]:
        return {
            "schemaVersion": "hapa.wisdom-manuscript-import.v1",
            "sourceName": self.source_name,
            "sourceFormat": self.source_format,
            "sourceMediaType": self.source_media_type,
            "sourceSha256": self.source_sha256,
            "sourceByteCount": self.source_byte_count,
            "sourceFileCount": self.source_file_count,
            "normalizedMediaType": "text/markdown",
            "normalizedSha256": hashlib.sha256(self.content.encode("utf-8")).hexdigest(),
            "headingCount": self.heading_count,
            "unsupportedConstructs": list(self.unsupported_constructs),
            "sourceRewritten": False,
            "authority": {
                "localOperatorFileRead": True,
                "sourceMutation": False,
                "externalWrite": False,
            },
        }


def _unsupported(counter: Counter[str], *, disposition: str | None = None) -> tuple[dict[str, Any], ...]:
    return tuple(
        {
            "construct": name,
            "count": count,
            "disposition": disposition
            or (
                "omitted-with-count"
                if any(marker in name for marker in ("omitted", "not-inlined", "missing", "empty"))
                else "preserved-as-text"
            ),
        }
        for name, count in sorted(counter.items())
        if count
    )


def _bounded_regular_bytes(path: Path) -> bytes:
    descriptor: int | None = None
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_SOURCE_BYTES:
            raise FormatAdapterError(
                "format_source_invalid",
                "local manuscript input must be one bounded regular file",
            )
        with os.fdopen(descriptor, "rb", closefd=True) as handle:
            descriptor = None
            content = handle.read(MAX_SOURCE_BYTES + 1)
        if len(content) > MAX_SOURCE_BYTES:
            raise FormatAdapterError("format_source_too_large", "local manuscript input exceeds the bounded source limit")
        return content
    except OSError as error:
        raise FormatAdapterError(
            "format_source_invalid",
            "local manuscript input must be a readable regular non-symlink source",
        ) from error
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _decode_utf8(content: bytes) -> str:
    try:
        return content.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise FormatAdapterError("format_encoding_invalid", "text manuscript input must be valid UTF-8") from error


def _safe_xml(content: bytes, label: str) -> ElementTree.Element:
    lowered = content.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        raise FormatAdapterError("format_xml_unsafe", f"{label} contains a forbidden XML declaration")
    try:
        return ElementTree.fromstring(content)
    except ElementTree.ParseError as error:
        raise FormatAdapterError("format_xml_invalid", f"{label} is not valid XML") from error


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _clean_lines(lines: Iterable[str]) -> str:
    content = "\n\n".join(line.strip() for line in lines if line.strip()).strip()
    if not content:
        raise FormatAdapterError("format_content_empty", "the source did not contain importable writing")
    encoded = content.encode("utf-8")
    if len(encoded) > MAX_SOURCE_BYTES:
        raise FormatAdapterError("format_normalized_too_large", "normalized manuscript exceeds the bounded ingest limit")
    return content + "\n"


def _archive(encoded: bytes) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(io.BytesIO(encoded))
    except (OSError, zipfile.BadZipFile) as error:
        raise FormatAdapterError("format_archive_invalid", "manuscript archive is invalid") from error
    infos = archive.infolist()
    if len(infos) > MAX_ARCHIVE_ENTRIES or sum(info.file_size for info in infos) > MAX_ARCHIVE_EXPANDED_BYTES:
        archive.close()
        raise FormatAdapterError("format_archive_expansion_invalid", "manuscript archive exceeds bounded expansion limits")
    for info in infos:
        member = PurePosixPath(info.filename)
        mode = info.external_attr >> 16
        if (
            info.flag_bits & 0x1
            or member.is_absolute()
            or any(part in {"", ".", ".."} for part in member.parts)
            or stat.S_ISLNK(mode)
        ):
            archive.close()
            raise FormatAdapterError("format_archive_member_invalid", "manuscript archive contains an unsafe member")
    return archive


def _read_member(archive: zipfile.ZipFile, name: str, label: str) -> bytes:
    try:
        info = archive.getinfo(name)
    except KeyError as error:
        raise FormatAdapterError("format_archive_incomplete", f"{label} is missing") from error
    if info.file_size > MAX_SOURCE_BYTES:
        raise FormatAdapterError("format_archive_member_too_large", f"{label} exceeds the bounded member limit")
    return archive.read(info)


def _docx(path: Path, encoded: bytes) -> FormatImport:
    unsupported: Counter[str] = Counter()
    lines: list[str] = []
    heading_count = 0
    with _archive(encoded) as archive:
        names = set(archive.namelist())
        document = _safe_xml(_read_member(archive, "word/document.xml", "DOCX document.xml"), "DOCX document.xml")
        style_names: dict[str, str] = {}
        if "word/styles.xml" in names:
            styles = _safe_xml(_read_member(archive, "word/styles.xml", "DOCX styles.xml"), "DOCX styles.xml")
            for style in styles.iter():
                if _local_name(style.tag) != "style":
                    continue
                style_id = next((value for key, value in style.attrib.items() if _local_name(key) == "styleid"), None)
                name_node = next((child for child in style if _local_name(child.tag) == "name"), None)
                style_name = next((value for key, value in (name_node.attrib if name_node is not None else {}).items() if _local_name(key) == "val"), None)
                if style_id and style_name:
                    style_names[style_id] = style_name
        if any(name.startswith("word/media/") for name in names):
            unsupported["embedded-media-omitted"] = sum(name.startswith("word/media/") for name in names)
        for name, label in (("word/comments.xml", "comments-not-inlined"), ("word/footnotes.xml", "footnotes-not-inlined"), ("word/endnotes.xml", "endnotes-not-inlined")):
            if name in names:
                unsupported[label] += 1

        body = next((node for node in document.iter() if _local_name(node.tag) == "body"), document)
        for child in body:
            local = _local_name(child.tag)
            if local == "p":
                text = "".join("\t" if _local_name(node.tag) == "tab" else "\n" if _local_name(node.tag) == "br" else node.text or "" for node in child.iter() if _local_name(node.tag) in {"t", "tab", "br"}).strip()
                if not text:
                    continue
                style_id = None
                for node in child.iter():
                    if _local_name(node.tag) == "pstyle":
                        style_id = next((value for key, value in node.attrib.items() if _local_name(key) == "val"), None)
                        break
                style = style_names.get(style_id or "", style_id or "")
                match = re.search(r"heading\s*([1-6])", style, re.IGNORECASE)
                if match:
                    level = int(match.group(1))
                    lines.append(f"{'#' * level} {text}")
                    heading_count += 1
                elif style.lower() in {"title", "subtitle"}:
                    lines.append(f"# {text}")
                    heading_count += 1
                else:
                    lines.append(text)
                if any(_local_name(node.tag) in {"ins", "del", "movefrom", "moveto"} for node in child.iter()):
                    unsupported["tracked-changes-flattened"] += 1
            elif local == "tbl":
                rows: list[str] = []
                for row in (node for node in child.iter() if _local_name(node.tag) == "tr"):
                    cells = []
                    for cell in (node for node in row if _local_name(node.tag) == "tc"):
                        cell_text = " ".join((node.text or "").strip() for node in cell.iter() if _local_name(node.tag) == "t" and (node.text or "").strip())
                        cells.append(cell_text.replace("|", "\\|"))
                    if cells:
                        rows.append("| " + " | ".join(cells) + " |")
                lines.extend(rows)
                unsupported["table-layout-flattened"] += 1
    return FormatImport(path.name, "docx", MEDIA_TYPES[".docx"], _clean_lines(lines), hashlib.sha256(encoded).hexdigest(), len(encoded), _unsupported(unsupported), heading_count)


class _EPUBText(HTMLParser):
    BLOCKS = {"p", "div", "section", "article", "aside", "blockquote", "pre", "li"}
    UNSUPPORTED = {"img", "audio", "video", "svg", "math", "object", "form", "iframe", "canvas"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.buffer: list[str] = []
        self.prefix = ""
        self.heading_count = 0
        self.unsupported: Counter[str] = Counter()
        self.ignored_depth = 0

    def _flush(self) -> None:
        text = " ".join("".join(self.buffer).split())
        if text:
            self.lines.append(self.prefix + text)
        self.buffer = []
        self.prefix = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "nav"}:
            self.ignored_depth += 1
            return
        if self.ignored_depth:
            return
        if tag in self.UNSUPPORTED:
            self.unsupported[f"{tag}-omitted"] += 1
        if re.fullmatch(r"h[1-6]", tag):
            self._flush()
            self.prefix = "#" * int(tag[1]) + " "
            self.heading_count += 1
        elif tag == "li":
            self._flush()
            self.prefix = "- "
        elif tag in self.BLOCKS:
            self._flush()
        elif tag == "br":
            self.buffer.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "nav"}:
            self.ignored_depth = max(0, self.ignored_depth - 1)
            return
        if self.ignored_depth:
            return
        if tag in self.BLOCKS or re.fullmatch(r"h[1-6]", tag):
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self.ignored_depth:
            self.buffer.append(data)


def _safe_archive_name(base: str, reference: str) -> str:
    combined = posixpath.normpath(posixpath.join(posixpath.dirname(base), reference.split("#", 1)[0]))
    path = PurePosixPath(combined)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise FormatAdapterError("format_archive_reference_invalid", "archive manifest contains an unsafe content reference")
    return path.as_posix()


def _epub(path: Path, encoded: bytes) -> FormatImport:
    unsupported: Counter[str] = Counter()
    lines: list[str] = []
    heading_count = 0
    with _archive(encoded) as archive:
        container = _safe_xml(_read_member(archive, "META-INF/container.xml", "EPUB container.xml"), "EPUB container.xml")
        rootfile = next((node for node in container.iter() if _local_name(node.tag) == "rootfile"), None)
        opf_name = rootfile.attrib.get("full-path") if rootfile is not None else None
        if not opf_name:
            raise FormatAdapterError("format_epub_manifest_missing", "EPUB package manifest is missing")
        opf_name = _safe_archive_name("root", opf_name)
        package = _safe_xml(_read_member(archive, opf_name, "EPUB package document"), "EPUB package document")
        manifest: dict[str, str] = {}
        for node in package.iter():
            if _local_name(node.tag) == "item" and node.attrib.get("id") and node.attrib.get("href"):
                manifest[node.attrib["id"]] = _safe_archive_name(opf_name, node.attrib["href"])
        spine_ids = [node.attrib.get("idref", "") for node in package.iter() if _local_name(node.tag) == "itemref"]
        for item_id in spine_ids:
            member = manifest.get(item_id)
            if not member:
                unsupported["missing-spine-item"] += 1
                continue
            source = _read_member(archive, member, f"EPUB spine item {item_id}")
            lowered = source.lower()
            unsafe_doctype = re.search(br"<!doctype[^>]*(?:\[|\bsystem\b|\bpublic\b)", lowered)
            if b"<!entity" in lowered or unsafe_doctype:
                raise FormatAdapterError("format_xml_unsafe", "EPUB content contains a forbidden XML declaration")
            try:
                markup = source.decode("utf-8-sig")
            except UnicodeDecodeError as error:
                raise FormatAdapterError("format_encoding_invalid", "EPUB content must be UTF-8") from error
            parser = _EPUBText()
            parser.feed(markup)
            parser.close()
            parser._flush()
            lines.extend(parser.lines)
            heading_count += parser.heading_count
            unsupported.update(parser.unsupported)
    return FormatImport(path.name, "epub", MEDIA_TYPES[".epub"], _clean_lines(lines), hashlib.sha256(encoded).hexdigest(), len(encoded), _unsupported(unsupported, disposition="omitted-with-count"), heading_count)


def _fountain(path: Path, encoded: bytes) -> FormatImport:
    source = _decode_utf8(encoded).replace("\r\n", "\n").replace("\r", "\n")
    unsupported: Counter[str] = Counter()
    output: list[str] = []
    heading_count = 0
    scene = re.compile(r"^(?:\.|(?:INT|EXT|EST|INT/EXT|I/E)\.?\s)", re.IGNORECASE)
    for raw in source.split("\n"):
        stripped = raw.strip()
        if not stripped:
            output.append("")
            continue
        if stripped.startswith("[[") and stripped.endswith("]]" ):
            unsupported["fountain-note-preserved"] += 1
        if stripped.startswith("/*") or stripped.endswith("*/"):
            unsupported["fountain-boneyard-preserved"] += 1
        if stripped.startswith("="):
            unsupported["fountain-synopsis-preserved"] += 1
        if stripped.endswith("^"):
            unsupported["dual-dialogue-marker-preserved"] += 1
        title_match = re.match(r"^Title:\s*(.+)$", stripped, re.IGNORECASE)
        if title_match:
            output.append(f"# {title_match.group(1)}")
            heading_count += 1
        elif scene.match(stripped):
            output.append(f"## {stripped.lstrip('.')}")
            heading_count += 1
        else:
            output.append(raw.rstrip())
            if re.match(r"^#{1,6}\s", stripped):
                heading_count += 1
    content = "\n".join(output).strip() + "\n"
    if not content.strip():
        raise FormatAdapterError("format_content_empty", "the Fountain source did not contain importable writing")
    return FormatImport(path.name, "fountain", MEDIA_TYPES[".fountain"], content, hashlib.sha256(encoded).hexdigest(), len(encoded), _unsupported(unsupported), heading_count)


def _fdx(path: Path, encoded: bytes) -> FormatImport:
    root = _safe_xml(encoded, "Final Draft document")
    unsupported: Counter[str] = Counter()
    lines: list[str] = []
    heading_count = 0
    content_root = next((node for node in root.iter() if _local_name(node.tag) == "content"), root)
    for node in content_root.iter():
        local = _local_name(node.tag)
        if local in {"scriptnote", "beatboard", "headerandfooter"}:
            unsupported[f"{local}-omitted"] += 1
        if local != "paragraph":
            continue
        paragraph_type = node.attrib.get("Type", node.attrib.get("type", "Action"))
        text = "".join(child.text or "" for child in node.iter() if _local_name(child.tag) == "text").strip()
        if not text:
            continue
        lowered = paragraph_type.lower()
        if lowered in {"scene heading", "sceneheading"}:
            lines.append(f"## {text}")
            heading_count += 1
        elif lowered in {"act", "section"}:
            lines.append(f"# {text}")
            heading_count += 1
        elif lowered == "shot":
            lines.append(f"### {text}")
            heading_count += 1
        elif lowered == "character":
            lines.append(f"**{text}**")
        elif lowered == "transition":
            lines.append(f"> {text}")
        else:
            lines.append(text)
        if lowered not in {"scene heading", "sceneheading", "act", "section", "shot", "character", "transition", "dialogue", "parenthetical", "action", "general"}:
            unsupported[f"paragraph-type-{lowered or 'unknown'}"] += 1
    return FormatImport(path.name, "fdx", MEDIA_TYPES[".fdx"], _clean_lines(lines), hashlib.sha256(encoded).hexdigest(), len(encoded), _unsupported(unsupported), heading_count)


_RTF_DESTINATIONS = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header", "footer"}


def _rtf_text(encoded: bytes, unsupported: Counter[str]) -> str:
    source = encoded.decode("latin-1")
    output: list[str] = []
    stack: list[bool] = [False]
    index = 0
    while index < len(source):
        character = source[index]
        if character == "{":
            stack.append(stack[-1])
            index += 1
        elif character == "}":
            if len(stack) > 1:
                stack.pop()
            index += 1
        elif character == "\\":
            index += 1
            if index >= len(source):
                break
            if source[index] in "{}\\":
                if not stack[-1]:
                    output.append(source[index])
                index += 1
                continue
            if source[index] == "'" and index + 2 < len(source):
                if not stack[-1]:
                    try:
                        output.append(bytes([int(source[index + 1:index + 3], 16)]).decode("cp1252"))
                    except (ValueError, UnicodeDecodeError):
                        unsupported["rtf-invalid-escape"] += 1
                index += 3
                continue
            match = re.match(r"([a-zA-Z]+)(-?\d+)? ?", source[index:])
            if not match:
                index += 1
                continue
            word = match.group(1).lower()
            number = match.group(2)
            index += len(match.group(0))
            if word in _RTF_DESTINATIONS:
                stack[-1] = True
                unsupported[f"rtf-{word}-omitted"] += 1
            elif not stack[-1] and word in {"par", "line"}:
                output.append("\n")
            elif not stack[-1] and word == "tab":
                output.append("\t")
            elif not stack[-1] and word == "u" and number is not None:
                value = int(number)
                if value < 0:
                    value += 65536
                output.append(chr(value))
        else:
            if not stack[-1] and character not in "\r\n":
                output.append(character)
            index += 1
    return "".join(output).strip()


def _bounded_project_file(root: Path, relative: Path) -> bytes:
    candidate = root / relative
    try:
        resolved_root = root.resolve(strict=True)
        resolved = candidate.resolve(strict=True)
    except OSError as error:
        raise FormatAdapterError("format_scrivener_member_missing", "Scrivener binder content is missing") from error
    if resolved_root not in resolved.parents or candidate.is_symlink():
        raise FormatAdapterError("format_scrivener_member_invalid", "Scrivener binder references an unsafe member")
    return _bounded_regular_bytes(candidate)


def _scrivener(path: Path) -> FormatImport:
    root = path if path.suffix.lower() == ".scriv" else path.parent
    if not root.is_dir() or root.is_symlink():
        raise FormatAdapterError("format_scrivener_project_invalid", "Scrivener input must be one regular project directory")
    if path.suffix.lower() == ".scrivx":
        scrivx = path
        source_name = path.name
    else:
        candidates = sorted(item for item in root.glob("*.scrivx") if item.is_file() and not item.is_symlink())
        if len(candidates) != 1:
            raise FormatAdapterError("format_scrivener_manifest_invalid", "Scrivener project must contain exactly one top-level .scrivx manifest")
        scrivx = candidates[0]
        source_name = path.name
    manifest_bytes = _bounded_regular_bytes(scrivx)
    manifest = _safe_xml(manifest_bytes, "Scrivener binder manifest")
    binder = next((node for node in manifest.iter() if _local_name(node.tag) == "binder"), None)
    if binder is None:
        raise FormatAdapterError("format_scrivener_manifest_invalid", "Scrivener binder manifest is missing Binder")
    unsupported: Counter[str] = Counter()
    lines: list[str] = []
    digest_parts: list[bytes] = [scrivx.name.encode("utf-8"), manifest_bytes]
    total_bytes = len(manifest_bytes)
    source_file_count = 1
    heading_count = 0

    def visit(node: ElementTree.Element, depth: int) -> None:
        nonlocal total_bytes, source_file_count, heading_count
        if _local_name(node.tag) != "binderitem":
            for child in node:
                visit(child, depth)
            return
        title_node = next((child for child in node if _local_name(child.tag) == "title"), None)
        title = (title_node.text or "Untitled").strip() if title_node is not None else "Untitled"
        item_type = node.attrib.get("Type", node.attrib.get("type", "Text"))
        item_uuid = node.attrib.get("UUID", node.attrib.get("uuid", ""))
        if item_type.lower() not in {"research", "trashfolder"}:
            lines.append(f"{'#' * min(max(depth, 1), 6)} {title}")
            heading_count += 1
        if item_uuid and item_type.lower() == "text":
            base = Path("Files") / "Data" / item_uuid
            selected: tuple[Path, bytes] | None = None
            for filename in ("content.rtf", "content.txt"):
                relative = base / filename
                if (root / relative).exists():
                    selected = (relative, _bounded_project_file(root, relative))
                    break
            if selected is not None:
                relative, content_bytes = selected
                total_bytes += len(content_bytes)
                if total_bytes > MAX_ARCHIVE_EXPANDED_BYTES:
                    raise FormatAdapterError("format_source_too_large", "Scrivener project exceeds the bounded aggregate source limit")
                source_file_count += 1
                digest_parts.extend((relative.as_posix().encode("utf-8"), content_bytes))
                text = _rtf_text(content_bytes, unsupported) if relative.suffix.lower() == ".rtf" else _decode_utf8(content_bytes).strip()
                if text:
                    lines.append(text)
            else:
                unsupported["scrivener-empty-binder-item"] += 1
        for child in node:
            if _local_name(child.tag) == "children":
                for grandchild in child:
                    visit(grandchild, depth + 1)

    draft = next((node for node in binder if _local_name(node.tag) == "binderitem" and node.attrib.get("Type", "").lower() == "draftfolder"), None)
    visit(draft if draft is not None else binder, 1)
    source_digest = hashlib.sha256(b"\x00".join(digest_parts)).hexdigest()
    return FormatImport(source_name, "scrivener", MEDIA_TYPES[".scriv"], _clean_lines(lines), source_digest, total_bytes, _unsupported(unsupported), heading_count, source_file_count)


def load_manuscript_source(path: str | Path) -> FormatImport:
    source = Path(path).expanduser()
    suffix = source.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise FormatAdapterError(
            "format_unsupported",
            "supported manuscript formats are TXT, Markdown, DOCX, EPUB, Fountain, FDX, and Scrivener",
        )
    if suffix in {".scriv", ".scrivx"}:
        return _scrivener(source)
    encoded = _bounded_regular_bytes(source)
    if suffix in TEXT_SUFFIXES:
        content = _decode_utf8(encoded)
        if not content.strip():
            raise FormatAdapterError("format_content_empty", "writing content is empty")
        return FormatImport(source.name, suffix.lstrip("."), MEDIA_TYPES[suffix], content, hashlib.sha256(encoded).hexdigest(), len(encoded), (), len(re.findall(r"(?m)^#{1,6}\s", content)))
    if suffix == ".docx":
        return _docx(source, encoded)
    if suffix == ".epub":
        return _epub(source, encoded)
    if suffix == ".fountain":
        return _fountain(source, encoded)
    return _fdx(source, encoded)
