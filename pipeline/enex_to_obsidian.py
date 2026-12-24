#!/usr/bin/env python3
"""SwitchSniper: local, deterministic Evernote ENEX -> Obsidian migration.

No third-party packages, no network calls, and no note content sent to an LLM.
The converter deliberately produces an exception log instead of promising a
perfect migration.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import mimetypes
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional

MIME_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "text/csv": ".csv",
    "application/json": ".json",
    "application/zip": ".zip",
}


def safe_segment(value: str, fallback: str = "Untitled") -> str:
    value = re.sub(r"[\x00-\x1f<>:\"/\\|?*]+", "-", value)
    value = re.sub(r"\s+", " ", value).strip(" .-")
    return (value or fallback)[:120]


def iso_evernote_date(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        parsed = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(
            tzinfo=timezone.utc
        )
        return parsed.isoformat().replace("+00:00", "Z")
    except ValueError:
        return value


def resource_extension(mime: str) -> str:
    if mime in MIME_EXTENSIONS:
        return MIME_EXTENSIONS[mime]
    guessed = mimetypes.guess_extension(mime, strict=False)
    if guessed == ".jpe":
        return ".jpg"
    return guessed or ".bin"


@dataclass
class MediaRef:
    target: str
    mime: str
    is_image: bool


class ENNoteMarkdown(HTMLParser):
    """Small, intentionally conservative EN-note XHTML to Markdown converter."""

    def __init__(self, media: dict[str, MediaRef]):
        super().__init__(convert_charrefs=True)
        self.media = media
        self.parts: list[str] = []
        self.links: list[str] = []
        self.list_stack: list[str] = []
        self.in_pre = False
        self.warnings: list[str] = []

    def _newline(self, count: int = 1) -> None:
        text = "".join(self.parts)
        existing = len(text) - len(text.rstrip("\n"))
        if existing < count:
            self.parts.append("\n" * (count - existing))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        tag = tag.lower()
        attrs_dict = {key.lower(): value or "" for key, value in attrs}
        if tag in {"p", "div", "section", "article", "tr"}:
            self._newline(2)
        elif tag == "br":
            self._newline(1)
        elif tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._newline(2)
            self.parts.append("#" * int(tag[1]) + " ")
        elif tag in {"strong", "b"}:
            self.parts.append("**")
        elif tag in {"em", "i"}:
            self.parts.append("*")
        elif tag == "code" and not self.in_pre:
            self.parts.append("`")
        elif tag == "pre":
            self._newline(2)
            self.parts.append("```\n")
            self.in_pre = True
        elif tag in {"ul", "ol"}:
            self._newline(1)
            self.list_stack.append(tag)
        elif tag == "li":
            self._newline(1)
            depth = max(0, len(self.list_stack) - 1)
            marker = "1." if self.list_stack and self.list_stack[-1] == "ol" else "-"
            self.parts.append("  " * depth + marker + " ")
        elif tag == "a":
            self.links.append(attrs_dict.get("href", ""))
            self.parts.append("[")
        elif tag == "en-todo":
            checked = attrs_dict.get("checked", "false").lower() == "true"
            self.parts.append("- [x] " if checked else "- [ ] ")
        elif tag == "en-media":
            media_hash = attrs_dict.get("hash", "").lower()
            ref = self.media.get(media_hash)
            if ref:
                self._newline(1)
                self.parts.append(
                    f"![[{ref.target}]]" if ref.is_image else f"[[{ref.target}]]"
                )
            else:
                self.warnings.append(f"Unresolved en-media hash: {media_hash or '(empty)'}")
                self.parts.append(f"[missing attachment: {media_hash or 'unknown'}]")
        elif tag == "hr":
            self._newline(2)
            self.parts.append("---")
            self._newline(2)
        elif tag == "table":
            self.warnings.append("Table flattened to text; inspect formatting")
        elif tag not in {
            "span", "font", "tbody", "thead", "td", "th", "html", "body", "en-note"
        }:
            self.warnings.append(f"Unsupported EN-note tag flattened: <{tag}>")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"p", "div", "section", "article", "tr", "table"}:
            self._newline(2)
        elif tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._newline(2)
        elif tag in {"strong", "b"}:
            self.parts.append("**")
        elif tag in {"em", "i"}:
            self.parts.append("*")
        elif tag == "code" and not self.in_pre:
            self.parts.append("`")
        elif tag == "pre":
            self._newline(1)
            self.parts.append("```")
            self._newline(2)
            self.in_pre = False
        elif tag in {"ul", "ol"}:
            if self.list_stack:
                self.list_stack.pop()
            self._newline(1)
        elif tag == "a":
            href = self.links.pop() if self.links else ""
            self.parts.append(f"]({href})" if href else "]")
        elif tag in {"span", "font", "li", "td", "th", "tbody", "thead", "html", "body"}:
            pass

    def handle_data(self, data: str) -> None:
        if not data:
            return
        if self.in_pre:
            self.parts.append(data)
        else:
            self.parts.append(re.sub(r"\s+", " ", data))

    def markdown(self) -> str:
        text = "".join(self.parts).replace("\u00a0", " ")
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"(?m)^- \[([ x])\] {2,}", r"- [\1] ", text)
        text = re.sub(
            r"(?m)(^- \[[ x]\][^\n]*)\n\n(?=- \[[ x]\])",
            r"\1\n",
            text,
        )
        return text.strip() + "\n"


@dataclass
class NoteResult:
    title: str
    output: str
    tags: list[str]
    attachments: int
    warnings: list[str] = field(default_factory=list)
    checkboxes: int = 0
    checked_checkboxes: int = 0
    empty: bool = False
    evernote_internal_links: int = 0
    source_sha256: str = ""
    output_sha256: str = ""


def parse_enex(path: Path) -> list[ET.Element]:
    raw = path.read_text(encoding="utf-8-sig")
    raw = re.sub(r"<!DOCTYPE\s+en-export[^>]*>", "", raw, count=1, flags=re.I)
    root = ET.fromstring(raw)
    if root.tag != "en-export":
        raise ValueError(f"{path.name}: expected <en-export>, got <{root.tag}>")
    return root.findall("note")


def write_resources(
    note: ET.Element, assets_dir: Path, relative_assets_dir: str
) -> tuple[dict[str, MediaRef], list[str], int]:
    media: dict[str, MediaRef] = {}
    warnings: list[str] = []
    count = 0
    for resource in note.findall("resource"):
        encoded = resource.findtext("data")
        if not encoded:
            warnings.append("Resource skipped: empty data")
            continue
        try:
            payload = base64.b64decode("".join(encoded.split()), validate=False)
        except (ValueError, base64.binascii.Error) as exc:
            warnings.append(f"Resource skipped: invalid base64 ({exc})")
            continue
        mime = (resource.findtext("mime") or "application/octet-stream").lower()
        ext = resource_extension(mime)
        digest = hashlib.md5(payload).hexdigest()
        filename = digest + ext
        assets_dir.mkdir(parents=True, exist_ok=True)
        destination = assets_dir / filename
        if not destination.exists():
            destination.write_bytes(payload)
        relative_target = f"{relative_assets_dir}/{filename}"
        media[digest] = MediaRef(
            target=relative_target,
            mime=mime,
            is_image=mime.startswith("image/"),
        )
        count += 1
    return media, warnings, count


def yaml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def unique_note_path(directory: Path, title: str, identity: str) -> Path:
    base = safe_segment(title)
    candidate = directory / f"{base}.md"
    if not candidate.exists():
        return candidate
    suffix = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:8]
    return directory / f"{base}-{suffix}.md"


def convert_file(source: Path, output_root: Path) -> tuple[list[NoteResult], dict]:
    notebook_parts = [safe_segment(part) for part in source.stem.split("@@@")]
    notebook_relative = Path(*notebook_parts)
    notebook_dir = output_root / notebook_relative
    notebook_dir.mkdir(parents=True, exist_ok=True)
    results: list[NoteResult] = []

    for index, note in enumerate(parse_enex(source), start=1):
        title = (note.findtext("title") or f"Untitled note {index}").strip()
        tags = [
            tag.text.strip()
            for tag in note.findall("tag")
            if tag.text and tag.text.strip()
        ]
        identity = f"{source.name}:{index}:{title}"
        note_path = unique_note_path(notebook_dir, title, identity)
        assets_relative = f"assets/{notebook_relative.as_posix()}"
        media, resource_warnings, attachment_count = write_resources(
            note, output_root / "assets" / notebook_relative, assets_relative
        )
        source_content = note.findtext("content") or ""
        converter = ENNoteMarkdown(media)
        try:
            converter.feed(source_content)
            converter.close()
            body = converter.markdown()
        except Exception as exc:  # Keep one malformed note from sinking the archive.
            body = "[Conversion failed; source ENEX retained by client.]\n"
            converter.warnings.append(f"HTML conversion exception: {exc}")

        source_checkboxes = len(re.findall(r"<en-todo\b", source_content, re.I))
        source_checked = len(
            re.findall(
                r"<en-todo\b[^>]*\bchecked\s*=\s*['\"]true['\"]",
                source_content,
                re.I,
            )
        )
        output_checkboxes = len(re.findall(r"(?m)^- \[[ x]\] ", body))
        output_checked = len(re.findall(r"(?m)^- \[x\] ", body))
        if (source_checkboxes, source_checked) != (
            output_checkboxes,
            output_checked,
        ):
            converter.warnings.append(
                "Checkbox state mismatch: "
                f"source {source_checked}/{source_checkboxes} checked, "
                f"output {output_checked}/{output_checkboxes} checked"
            )

        internal_links = len(
            re.findall(r"href\s*=\s*['\"]evernote:", source_content, re.I)
        )
        if internal_links:
            converter.warnings.append(
                f"{internal_links} Evernote internal link(s) need manual repair"
            )
        is_empty = not body.strip()
        if is_empty:
            converter.warnings.append("Empty note body; inspect source")

        frontmatter = [
            "---",
            f"title: {yaml_string(title)}",
            "source: evernote",
            f"source_notebook: {yaml_string(source.stem)}",
        ]
        created = iso_evernote_date(note.findtext("created"))
        updated = iso_evernote_date(note.findtext("updated"))
        if created:
            frontmatter.append(f"created: {yaml_string(created)}")
        if updated:
            frontmatter.append(f"updated: {yaml_string(updated)}")
        if tags:
            frontmatter.append("tags:")
            frontmatter.extend(f"  - {yaml_string(tag)}" for tag in tags)
        frontmatter.append("---")
        note_path.write_text(
            "\n".join(frontmatter) + "\n\n" + body,
            encoding="utf-8",
        )
        warnings = resource_warnings + converter.warnings
        results.append(
            NoteResult(
                title=title,
                output=note_path.relative_to(output_root).as_posix(),
                tags=tags,
                attachments=attachment_count,
                warnings=warnings,
                checkboxes=output_checkboxes,
                checked_checkboxes=output_checked,
                empty=is_empty,
                evernote_internal_links=internal_links,
                source_sha256=hashlib.sha256(
                    source_content.encode("utf-8")
                ).hexdigest(),
                output_sha256=hashlib.sha256(body.encode("utf-8")).hexdigest(),
            )
        )

    return results, {
        "source": source.name,
        "notebook": notebook_relative.as_posix(),
        "notes": len(results),
        "attachments": sum(item.attachments for item in results),
        "warnings": sum(len(item.warnings) for item in results),
    }


def convert(input_dir: Path, output_root: Path) -> dict:
    sources = sorted(input_dir.glob("*.enex"))
    if not sources:
        raise ValueError(f"No .enex files found in {input_dir}")
    output_root.mkdir(parents=True, exist_ok=True)
    all_results: list[NoteResult] = []
    source_summaries = []
    for source in sources:
        results, summary = convert_file(source, output_root)
        all_results.extend(results)
        source_summaries.append(summary)

    manifest = {
        "tool": "SwitchSniper ENEX to Obsidian",
        "version": 1,
        "note_count": len(all_results),
        "attachment_count": sum(item.attachments for item in all_results),
        "warning_count": sum(len(item.warnings) for item in all_results),
        "checkbox_count": sum(item.checkboxes for item in all_results),
        "checked_checkbox_count": sum(
            item.checked_checkboxes for item in all_results
        ),
        "empty_note_count": sum(1 for item in all_results if item.empty),
        "evernote_internal_link_count": sum(
            item.evernote_internal_links for item in all_results
        ),
        "sources": source_summaries,
        "notes": [
            {
                "title": item.title,
                "output": item.output,
                "tags": item.tags,
                "attachments": item.attachments,
                "warnings": item.warnings,
                "checkboxes": item.checkboxes,
                "checked_checkboxes": item.checked_checkboxes,
                "empty": item.empty,
                "evernote_internal_links": item.evernote_internal_links,
                "source_sha256": item.source_sha256,
                "output_sha256": item.output_sha256,
            }
            for item in all_results
        ],
    }
    (output_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return manifest


def verify(output_root: Path) -> dict:
    manifest_path = output_root / "manifest.json"
    if not manifest_path.exists():
        raise ValueError(f"Missing {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    review_items: list[str] = []
    markdown_files = [p for p in output_root.rglob("*.md") if p.is_file()]
    if len(markdown_files) != manifest["note_count"]:
        errors.append(
            f"Markdown count {len(markdown_files)} != manifest count {manifest['note_count']}"
        )

    referenced_assets: set[Path] = set()
    output_bodies: dict[str, list[str]] = {}
    checkboxes_found = 0
    checked_found = 0
    link_pattern = re.compile(r"!?\[\[([^\]]+)\]\]")
    frontmatter_pattern = re.compile(r"\A---\n.*?\n---\n", re.S)
    for note in manifest["notes"]:
        note_path = output_root / note["output"]
        if not note_path.exists():
            errors.append(f"Missing note: {note['output']}")
            continue
        text = note_path.read_text(encoding="utf-8")
        if not text.endswith("\n"):
            errors.append(f"Note lacks terminal newline: {note['output']}")

        checkboxes_found += len(re.findall(r"(?m)^- \[[ x]\] ", text))
        checked_found += len(re.findall(r"(?m)^- \[x\] ", text))

        body_without_frontmatter = frontmatter_pattern.sub("", text, count=1)
        body_hash = hashlib.sha256(
            body_without_frontmatter.strip().encode("utf-8")
        ).hexdigest()
        output_bodies.setdefault(body_hash, []).append(note["output"])

        for target in link_pattern.findall(text):
            asset = output_root / target
            referenced_assets.add(asset)
            if not asset.exists():
                errors.append(f"Broken attachment link in {note['output']}: {target}")

        if note.get("empty"):
            review_items.append(f"Empty note body: {note['output']}")
        if note.get("evernote_internal_links"):
            review_items.append(
                f"Evernote internal links need repair: {note['output']} "
                f"({note['evernote_internal_links']})"
            )
        for warning in note.get("warnings", []):
            review_items.append(f"{note['output']}: {warning}")

    expected_checkboxes = manifest.get("checkbox_count", 0)
    expected_checked = manifest.get("checked_checkbox_count", 0)
    if (checkboxes_found, checked_found) != (
        expected_checkboxes,
        expected_checked,
    ):
        errors.append(
            "Checkbox preservation mismatch: "
            f"expected {expected_checked}/{expected_checkboxes} checked, "
            f"found {checked_found}/{checkboxes_found}"
        )

    duplicate_groups = [
        paths for paths in output_bodies.values() if len(paths) > 1
    ]
    for group in duplicate_groups:
        review_items.append("Possible duplicate note bodies: " + ", ".join(group))

    actual_assets = {
        path for path in (output_root / "assets").rglob("*") if path.is_file()
    } if (output_root / "assets").exists() else set()
    for orphan in sorted(actual_assets - referenced_assets):
        errors.append(f"Orphaned extracted asset: {orphan.relative_to(output_root)}")

    status = "FAIL" if errors else "REVIEW" if review_items else "PASS"
    report = {
        "status": status,
        "notes_expected": manifest["note_count"],
        "notes_found": len(markdown_files),
        "attachments_expected": manifest["attachment_count"],
        "asset_files_found": len(actual_assets),
        "checkboxes_expected": expected_checkboxes,
        "checkboxes_found": checkboxes_found,
        "checked_expected": expected_checked,
        "checked_found": checked_found,
        "empty_notes": manifest.get("empty_note_count", 0),
        "evernote_internal_links": manifest.get(
            "evernote_internal_link_count", 0
        ),
        "possible_duplicate_groups": len(duplicate_groups),
        "warnings": manifest["warning_count"],
        "errors": errors,
        "review_items": review_items,
    }
    (output_root / "verification.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    convert_parser = subparsers.add_parser("convert")
    convert_parser.add_argument("--input", type=Path, required=True)
    convert_parser.add_argument("--output", type=Path, required=True)

    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("--vault", type=Path, required=True)

    args = parser.parse_args()
    try:
        if args.command == "convert":
            manifest = convert(args.input, args.output)
            report = verify(args.output)
            print(json.dumps({"manifest": {
                "notes": manifest["note_count"],
                "attachments": manifest["attachment_count"],
                "warnings": manifest["warning_count"],
            }, "verification": report}, indent=2))
            return 0 if report["status"] in {"PASS", "REVIEW"} else 1
        report = verify(args.vault)
        print(json.dumps(report, indent=2))
        return 0 if report["status"] in {"PASS", "REVIEW"} else 1
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())