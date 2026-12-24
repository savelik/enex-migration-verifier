# ENEX Migration Verifier

Local, deterministic Evernote `.enex` → Obsidian/Markdown conversion with a **verification report**, not just an "import complete" message.

Free importers convert notes. This tool also reconciles what came out: note counts, attachments, checkbox states, empty notes, Evernote internal links, and possible duplicate note bodies. It produces `manifest.json` and `verification.json` with a `PASS` / `REVIEW` / `FAIL` status and an exception list.

- **Local only:** standard-library Python, no network calls, no note content sent to an LLM.
- **Non-destructive:** delivery is a separate vault; your original ENEX exports stay untouched.
- **Honest scope:** complex tables, encrypted content, and Evernote internal note links are flagged, not silently mangled.

## Quick start

Requires Python 3.10+.

```bash
git clone https://github.com/savelik/enex-migration-verifier.git
cd enex-migration-verifier

# Convert the included synthetic sample
python3 pipeline/enex_to_obsidian.py convert \
  --input sample/input \
  --output /tmp/EscapeDemo

# Verify it
python3 pipeline/enex_to_obsidian.py verify --vault /tmp/EscapeDemo

# Run the tests
cd pipeline && python3 -m unittest -v test_pipeline.py
```

The included `sample/input/` files are **synthetic** ENEX exports. `sample/output/EscapeDemo/` is the verified synthetic output, including `manifest.json` and `verification.json` (structural `PASS`: 3 notes, 2 attachments, 3/3 checkboxes, both checked states).

Use your own export by pointing `--input` at a folder of `.enex` files. Notebook-stack filenames such as `Clients@@@Acme.enex` become `Clients/Acme/`.

## What it does

- Converts EN-note XHTML to Markdown: formatting, links, lists, and checkboxes.
- Extracts embedded resources and maps `en-media` hashes to local files.
- Preserves supported tags, created/updated timestamps, source notebook, and title in YAML frontmatter.
- Reconciles note counts, attachment links, checkbox totals/states, empty notes, internal links, and duplicate bodies.
- Logs unresolved media, unsupported tags, and table flattening as exceptions instead of hiding them.
- Avoids overwriting duplicate note titles and sanitizes output path segments.

`PASS` means structural checks passed and no review items remain. `REVIEW` means the vault converted but exceptions need a human before cutover. `FAIL` means structural errors such as missing notes, broken attachments, or checkbox-state mismatches. **None of these replaces visual spot-checking against the original notes.**

## What it does not promise

- Perfect fidelity for complex tables, nested styles, drawings, or encrypted content.
- Rewriting Evernote internal note-to-note links; they are flagged for manual repair.
- OCR, transcription, deduplication, tag-taxonomy redesign, or attachment virus scanning.
- Import into an existing vault. Convert into a separate folder, inspect, then merge deliberately.

## Hosted demo and done-for-you migration

- Synthetic demo vault + checksum: https://escape.fitolio.com
- Free Evernote export/checklist guide: https://escape.fitolio.com/checklist
- If you would rather have one bounded migration converted, verified, and delivered: **Single Notebook Rescue ($99)** or **Full Escape ($249)** at https://escape.fitolio.com

Independent project; not affiliated with or endorsed by Evernote or Obsidian. Evernote and Obsidian are trademarks of their respective owners.

## License

MIT — see [LICENSE](LICENSE). The synthetic sample files are included under the same license; no real personal notes are included.
