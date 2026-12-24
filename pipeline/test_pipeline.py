#!/usr/bin/env python3
"""Regression tests for the SwitchSniper delivery pipeline."""

import json
import tempfile
import unittest
from pathlib import Path

from enex_to_obsidian import ENNoteMarkdown, MediaRef, convert, safe_segment, verify

PROJECT = Path(__file__).resolve().parents[1]
SAMPLE_INPUT = PROJECT / "sample" / "input"
SAMPLE_OUTPUT = PROJECT / "sample" / "output" / "EscapeDemo"


class PipelineTests(unittest.TestCase):
    def test_sample_conversion_and_verification(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "vault"
            manifest = convert(SAMPLE_INPUT, output)
            report = verify(output)
            self.assertEqual(manifest["note_count"], 3)
            self.assertEqual(manifest["attachment_count"], 2)
            self.assertEqual(manifest["warning_count"], 0)
            self.assertEqual(manifest["checkbox_count"], 3)
            self.assertEqual(manifest["checked_checkbox_count"], 2)
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["notes_found"], 3)
            self.assertEqual(report["asset_files_found"], 2)
            self.assertEqual(report["checkboxes_found"], 3)
            self.assertEqual(report["checked_found"], 2)

    def test_checked_notebook_sample_is_current(self) -> None:
        manifest = json.loads((SAMPLE_OUTPUT / "manifest.json").read_text())
        report = json.loads((SAMPLE_OUTPUT / "verification.json").read_text())
        self.assertEqual(manifest["note_count"], 3)
        self.assertEqual(manifest["attachment_count"], 2)
        self.assertEqual(manifest["warning_count"], 0)
        self.assertEqual(manifest["checkbox_count"], 3)
        self.assertEqual(manifest["checked_checkbox_count"], 2)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["checkboxes_found"], 3)
        self.assertEqual(report["checked_found"], 2)
        self.assertEqual(verify(SAMPLE_OUTPUT)["status"], "PASS")

    def test_markdown_conversion_and_media(self) -> None:
        ref = MediaRef("assets/test.png", "image/png", True)
        parser = ENNoteMarkdown({"abc": ref})
        parser.feed(
            '<en-note><div><strong>Bold</strong> and <i>italic</i></div>'
            '<div><en-todo checked="true"/>Done</div>'
            '<div><en-todo/>Next</div>'
            '<en-media hash="abc" type="image/png"/></en-note>'
        )
        parser.close()
        markdown = parser.markdown()
        self.assertIn("**Bold** and *italic*", markdown)
        self.assertIn("- [x] Done\n- [ ] Next", markdown)
        self.assertIn("![[assets/test.png]]", markdown)
        self.assertEqual(parser.warnings, [])

    def test_unresolved_media_is_an_exception_not_a_silent_loss(self) -> None:
        parser = ENNoteMarkdown({})
        parser.feed('<en-note><en-media hash="missing" type="image/png"/></en-note>')
        parser.close()
        self.assertIn("missing attachment", parser.markdown())
        self.assertTrue(any("Unresolved" in warning for warning in parser.warnings))

    def test_internal_links_trigger_review(self) -> None:
        source = '''<?xml version="1.0" encoding="UTF-8"?>
<en-export><note><title>Linked note</title>
<content><![CDATA[<en-note><div><a href="evernote:///view/123/abc/def/">Old internal link</a></div></en-note>]]></content>
</note></en-export>'''
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "Review.enex").write_text(source)
            manifest = convert(root, root / "vault")
            report = verify(root / "vault")
            self.assertEqual(manifest["evernote_internal_link_count"], 1)
            self.assertEqual(report["status"], "REVIEW")
            self.assertTrue(
                any("internal link" in item.lower() for item in report["review_items"])
            )

    def test_safe_segment_blocks_path_separators(self) -> None:
        self.assertEqual(safe_segment("../../Clients/Acme"), "Clients-Acme")
        self.assertEqual(safe_segment("   "), "Untitled")


if __name__ == "__main__":
    unittest.main(verbosity=2)