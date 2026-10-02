"""Public synthetic EPUB proofs. No network, subprocess or background work."""
import copy
import io
import json
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.story_foundry import FoundryError, StoryFoundry, HUMAN, command
from hapa_wisdom_studio.story_foundry_epub import export_epub, build_epub, markdown
from hapa_wisdom_studio.story_foundry_cli import main
import test_story_foundry as fixture

NS = {"o": "http://www.idpf.org/2007/opf", "h": "http://www.w3.org/1999/xhtml", "n": "http://www.daisy.org/z3986/2005/ncx/"}


class FoundryEpubTests(unittest.TestCase):
    setUp = fixture.FoundryTests.setUp
    tearDown = fixture.FoundryTests.tearDown

    def complete_book(self):
        self.store.append(self.project, [fixture.package_request(records=[
            {"id": "act-1", "type": "act", "title": "Part One & Two", "content": "PRIVATE PLOT SPOILER"},
            {"id": "ch-2", "type": "chapter", "title": "02 · Return", "order": 2, "status": "reviewed", "content": "## 2. Return\n\nThe END — lumière.\n", "fields": {"act": "act-1"}},
            {"id": "ch-1", "type": "chapter", "title": "01 · Arrival", "order": 1, "status": "drafted", "content": "# 1. Arrival\n\nFIRST café & <rain>.\n\n*Dear Papa—*\nNext lyric line.\n\n***\n\n**Stay.**\n\n> A promise\n> kept.\n\nLAST first chapter.", "fields": {"act": "act-1"}},
            {"id": "secret", "type": "character", "title": "Private dossier", "content": "PRIVATE CHARACTER HISTORY"},
        ])])
        self.store.append(self.project, [command("note-added", "private-note", {"recordId": None, "body": "PRIVATE PERSONAL NOTE", "supersedesEventId": None})])

    def test_book_structure_reading_order_text_and_privacy(self):
        self.complete_book()
        before = self.store.events(self.project)
        changes = self.db.connection.total_changes
        book = export_epub(self.db, self.project)
        self.assertEqual(changes, self.db.connection.total_changes)
        self.assertEqual(before, self.store.events(self.project))
        self.assertEqual(book.content, export_epub(self.db, self.project).content)
        self.assertEqual(2, book.chapter_count)
        with zipfile.ZipFile(io.BytesIO(book.content)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual("mimetype", z.infolist()[0].filename)
            self.assertEqual(zipfile.ZIP_STORED, z.infolist()[0].compress_type)
            self.assertEqual(b"", z.infolist()[0].extra)
            self.assertEqual(b"application/epub+zip", z.read("mimetype"))
            all_text = "\n".join(z.read(n).decode() for n in z.namelist())
            self.assertNotIn("PRIVATE", all_text)
            self.assertNotIn("story_foundry_events", all_text)
            for name in z.namelist():
                if name.endswith((".xhtml", ".opf", ".xml", ".ncx")):
                    ET.fromstring(z.read(name))
            opf = ET.fromstring(z.read("EPUB/package.opf"))
            items = {i.attrib["id"]: i.attrib["href"] for i in opf.findall("o:manifest/o:item", NS)}
            self.assertEqual(set(z.namelist()) - {"mimetype", "META-INF/container.xml", "EPUB/package.opf"}, {"EPUB/" + href for href in items.values()})
            spine = [items[i.attrib["idref"]] for i in opf.findall("o:spine/o:itemref", NS)]
            self.assertEqual(["title.xhtml", "nav.xhtml", "chapters/0001.xhtml", "chapters/0002.xhtml"], spine)
            nav = ET.fromstring(z.read("EPUB/nav.xhtml"))
            self.assertEqual(["chapters/0001.xhtml", "chapters/0002.xhtml"], [a.attrib["href"] for a in nav.findall("h:body/h:nav", NS)[0].findall(".//h:a", NS)])
            ncx = ET.fromstring(z.read("EPUB/toc.ncx"))
            self.assertEqual(["chapters/0001.xhtml", "chapters/0002.xhtml"], [c.attrib["src"] for c in ncx.findall(".//n:content", NS)])
            first = ET.fromstring(z.read("EPUB/chapters/0001.xhtml"))
            visible = "".join(first.itertext())
            self.assertIn("FIRST café & <rain>.", visible)
            self.assertIn("LAST first chapter.", visible)
            self.assertIn("Dear Papa—", visible)
            self.assertEqual(1, len(first.findall(".//h:em", NS)))
            self.assertEqual(1, len(first.findall(".//h:strong", NS)))
            self.assertEqual(0, len(first.findall(".//h:h2", NS)))  # no repeated source title
            self.assertIn("The END — lumière.", "".join(ET.fromstring(z.read("EPUB/chapters/0002.xhtml")).itertext()))

    def revision(self, body):
        current = self.store.detail(self.project, "ch-1")["record"]
        record = {k: current[k] for k in ("id", "type", "title", "content", "status", "order", "fields", "links")}
        record["content"] = body
        return command("record-revised", "human-latest", {"record": record, "expectedRecordDigest": current["recordDigest"], "reason": "Synthetic latest edit"})

    def test_consistent_snapshot_and_latest_human_edit(self):
        self.complete_book()
        request = self.revision("THE NEWEST SAVED TEXT")
        original_replay = StoryFoundry.replay
        def concurrent_save(store, project):
            audit = original_replay(store, project)
            with Database(self.db_path) as other_db:
                StoryFoundry(other_db).append(project, [request], actor=HUMAN)
            return audit
        with patch.object(StoryFoundry, "replay", concurrent_save):
            old = export_epub(self.db, self.project)
        new = export_epub(self.db, self.project)
        self.assertNotEqual(old.snapshot_digest, new.snapshot_digest)
        with zipfile.ZipFile(io.BytesIO(old.content)) as z:
            self.assertIn(b"FIRST", z.read("EPUB/chapters/0001.xhtml"))
            self.assertNotIn(b"THE NEWEST", z.read("EPUB/chapters/0001.xhtml"))
        with zipfile.ZipFile(io.BytesIO(new.content)) as z:
            self.assertIn(b"THE NEWEST SAVED TEXT", z.read("EPUB/chapters/0001.xhtml"))
            self.assertNotIn(b"FIRST", z.read("EPUB/chapters/0001.xhtml"))

    def test_empty_unfinished_invalid_characters_and_integrity_fail_visibly(self):
        with self.assertRaises(FoundryError) as error:
            export_epub(self.db, self.other)
        self.assertEqual("foundry_epub_empty", error.exception.code)
        self.store.append(self.project, [fixture.package_request()])
        with self.assertRaises(FoundryError) as error:
            export_epub(self.db, self.project)
        self.assertEqual("foundry_epub_incomplete", error.exception.code)
        with patch.object(StoryFoundry, "replay", return_value={"ok": False}):
            with self.assertRaises(FoundryError) as error:
                export_epub(self.db, self.project)
            self.assertEqual("foundry_integrity_failed", error.exception.code)
        self.assertFalse(self.db.connection.in_transaction)
        projection = self.store.projection(self.project, full=True)
        projection["records"] = [r for r in projection["records"] if r["id"] == "ch-1"]
        projection["records"][0]["content"] += "\x00"
        with self.assertRaises(FoundryError) as error:
            build_epub(projection)
        self.assertEqual("foundry_epub_invalid_character", error.exception.code)

    def test_inert_markdown_and_unrecognized_text_preserved(self):
        body = markdown('<script>danger & "quote"</script>\n\n[visible](javascript:bad) ![alt](file:///private/source)\n\n```\n<raw> & text\n```\n\n- one\n- two\n\n| a | b |\n|---|---|\n| c | d |\n\nUnmatched * literal.')
        root = ET.fromstring('<div>' + body + '</div>')
        self.assertIsNone(root.find('.//script'))
        self.assertNotIn('href=', body)
        self.assertNotIn('file://', body)
        self.assertIn('<script>danger & "quote"</script>', ''.join(root.itertext()))
        self.assertIn('Unmatched * literal.', ''.join(root.itertext()))
        self.assertEqual(2, len(root.findall('.//li')))
        self.assertEqual(2, len(root.findall('.//td')))
        numbered = ET.fromstring('<div>' + markdown('3. third\n4. [**fourth**](https://example.invalid)') + '</div>')
        self.assertEqual('3', numbered.find('ol').attrib['start'])
        self.assertEqual('fourth', numbered.find('.//strong').text)

    def test_cli_dry_run_export_and_existing_file_preserved(self):
        self.complete_book()
        path = Path(self.temp.name) / "book.epub"
        args = ["--db", str(self.db_path), "epub", "--project", self.project, "--output", str(path)]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(0, main(["--dry-run"] + args))
        self.assertFalse(path.exists())
        self.assertFalse(json.loads(output.getvalue())["written"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(0, main(args))
        before = path.read_bytes()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(1, main(args))
        self.assertEqual(before, path.read_bytes())
        self.assertTrue(zipfile.is_zipfile(path))


if __name__ == "__main__":
    unittest.main()
