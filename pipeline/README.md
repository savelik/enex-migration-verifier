# Pipeline

`enex_to_obsidian.py` is a local, deterministic, standard-library-only Python 3 tool. It makes no network calls and sends no note content to an LLM.

## Commands

```bash
# Convert every *.enex in a folder into a separate vault
python3 pipeline/enex_to_obsidian.py convert \
  --input sample/input \
  --output /tmp/EscapeDemo

# Re-verify a converted vault
python3 pipeline/enex_to_obsidian.py verify --vault /tmp/EscapeDemo

# Regression tests
cd pipeline && python3 -m unittest -v test_pipeline.py
```

## Delivery rules

- Never convert directly into a client's existing vault. Deliver a separate vault, retain the original ENEX files, and inspect before merging.
- Record the export method. Evernote whole-notebook export is preferred; manual selection is capped at 100 notes per batch.
- `PASS` / `REVIEW` / `FAIL` describe structural checks only. They do not replace human visual inspection.
- Working copies of client material should be deleted on the agreed schedule; the tool itself stores nothing outside the output folder you choose.

See the [repository README](../README.md) for features, limitations, and the synthetic demo.
