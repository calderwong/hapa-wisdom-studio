from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.format_adapters import FormatAdapterError, load_manuscript_source
from hapa_wisdom_studio.story import StoryStudio


class FormatAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write_docx(self) -> Path:
        path = self.root / "novel.docx"
        document = """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Chapter One</w:t></w:r></w:p>
<w:p><w:r><w:t>Mara crosses the harbor.</w:t></w:r></w:p>
<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Promise</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Open</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
</w:body></w:document>"""
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", document)
            archive.writestr("word/media/cover.png", b"not-rendered")
        return path

    def write_epub(self) -> Path:
        path = self.root / "novel.epub"
        container = """<container><rootfiles><rootfile full-path="OPS/package.opf"/></rootfiles></container>"""
        package = """<package><manifest><item id="c1" href="chapter.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="c1"/></spine></package>"""
        chapter = """<!doctype html><html><body><h1>Chapter Two</h1><p>Ivo finds the compass.</p><img src="cover.png" alt="cover"></body></html>"""
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("META-INF/container.xml", container)
            archive.writestr("OPS/package.opf", package)
            archive.writestr("OPS/chapter.xhtml", chapter)
        return path

    def write_fdx(self) -> Path:
        path = self.root / "script.fdx"
        path.write_text(
            """<FinalDraft><Content><Paragraph Type="Scene Heading"><Text>INT. LIGHTHOUSE - NIGHT</Text></Paragraph><Paragraph Type="Action"><Text>The lamp fails.</Text></Paragraph><Paragraph Type="Character"><Text>MARA</Text></Paragraph><Paragraph Type="Dialogue"><Text>Not tonight.</Text></Paragraph><Paragraph Type="Lyrics"><Text>Signal in the dark.</Text></Paragraph></Content></FinalDraft>""",
            encoding="utf-8",
        )
        return path

    def write_scrivener(self) -> Path:
        root = self.root / "book.scriv"
        content_root = root / "Files" / "Data" / "chapter-uuid"
        content_root.mkdir(parents=True)
        (root / "book.scrivx").write_text(
            """<ScrivenerProject><Binder><BinderItem Type="DraftFolder" UUID="draft"><Title>Draft</Title><Children><BinderItem Type="Text" UUID="chapter-uuid"><Title>Chapter Three</Title></BinderItem></Children></BinderItem></Binder></ScrivenerProject>""",
            encoding="utf-8",
        )
        (content_root / "content.rtf").write_bytes(b"{\\rtf1\\ansi Mara returns.\\par The gate is closed.{\\pict omitted}}")
        return root

    def test_all_five_adapters_preserve_headings_identity_and_report_limits(self) -> None:
        fountain = self.root / "pilot.fountain"
        fountain.write_text("Title: Harbor Light\n\nINT. HARBOR - DAWN\n\nMara waits.\n\n[[check tide]]\n", encoding="utf-8")
        sources = [self.write_docx(), self.write_epub(), fountain, self.write_fdx(), self.write_scrivener()]
        expected = [
            ("docx", "# Chapter One", "embedded-media-omitted"),
            ("epub", "# Chapter Two", "img-omitted"),
            ("fountain", "## INT. HARBOR - DAWN", "fountain-note-preserved"),
            ("fdx", "## INT. LIGHTHOUSE - NIGHT", "paragraph-type-lyrics"),
            ("scrivener", "## Chapter Three", "rtf-pict-omitted"),
        ]
        for source, (source_format, heading, unsupported) in zip(sources, expected):
            with self.subTest(source=source.name):
                imported = load_manuscript_source(source)
                receipt = imported.receipt()
                self.assertEqual(source_format, receipt["sourceFormat"])
                self.assertIn(heading, imported.content)
                self.assertGreater(receipt["headingCount"], 0)
                self.assertFalse(receipt["sourceRewritten"])
                dispositions = {item["construct"]: item["disposition"] for item in receipt["unsupportedConstructs"]}
                self.assertIn(unsupported, dispositions)
                if "omitted" in unsupported:
                    self.assertEqual("omitted-with-count", dispositions[unsupported])
                else:
                    self.assertEqual("preserved-as-text", dispositions[unsupported])
                self.assertNotIn(str(self.root), json.dumps(receipt))

    def test_story_import_records_receipt_and_never_rewrites_the_source(self) -> None:
        source = self.write_docx()
        before = source.read_bytes()
        with Database(self.root / "studio.sqlite3") as db:
            studio = StoryStudio(db)
            project = studio.create_project("Adapter project")
            result = studio.ingest_file(project["id"], source)
            version = db.one("SELECT content FROM manuscript_versions WHERE id=?", (result["manuscriptVersionId"],))
            event = db.one("SELECT payload_json FROM events WHERE event_type='manuscript.imported' ORDER BY created_at DESC LIMIT 1")
        self.assertEqual(before, source.read_bytes())
        self.assertIn("# Chapter One", version["content"])
        self.assertEqual(hashlib.sha256(before).hexdigest(), result["sourceImport"]["sourceSha256"])
        self.assertEqual(result["sourceImport"], json.loads(event["payload_json"])["sourceImport"])

    def test_archives_and_scrivener_members_fail_closed(self) -> None:
        traversal = self.root / "unsafe.docx"
        with zipfile.ZipFile(traversal, "w") as archive:
            archive.writestr("../word/document.xml", "unsafe")
        with self.assertRaises(FormatAdapterError) as archive_error:
            load_manuscript_source(traversal)
        self.assertEqual("format_archive_member_invalid", archive_error.exception.code)

        project = self.write_scrivener()
        content = project / "Files" / "Data" / "chapter-uuid" / "content.rtf"
        target = self.root / "outside.rtf"
        target.write_text("outside", encoding="utf-8")
        content.unlink()
        content.symlink_to(target)
        with self.assertRaises(FormatAdapterError) as scrivener_error:
            load_manuscript_source(project)
        self.assertEqual("format_scrivener_member_invalid", scrivener_error.exception.code)


if __name__ == "__main__":
    unittest.main()
