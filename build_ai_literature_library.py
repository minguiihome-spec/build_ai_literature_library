#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Build a clean Markdown literature library from MinerU output folders.

Features
--------
1. Extract the paper ID from "<id>.pdf-<uuid>" folder names.
2. Copy full.md to "<output>/<id>.md".
3. Copy images to a flat "<output>/Images/" directory, prefixing each file
   with the paper ID, and rewrite image links accordingly.
4. Remove common publisher boilerplate, copyright/licence statements,
   download watermarks, standalone page numbers, and repeated lines.
5. Collapse runs of blank lines.
6. Generate 00_Index.md with title + paper ID.
7. Verify every rewritten image link points to an existing file.

Only the Python standard library is required.

Usage
-----
# Interactive (recommended): prompts for source/output paths
python3 build_ai_literature_library.py

# Trial run on two folders, without prompts
python3 build_ai_literature_library.py \
    --source /path/to/MD_REF \
    --output /path/to/AI_Literature_Library_TEST \
    --only 25778676,30632766 \
    --show-samples 2

# Full run, without prompts
python3 build_ai_literature_library.py \
    --source /path/to/MD_REF \
    --output /path/to/AI_Literature_Library

If --output is omitted in interactive mode, the library is created in a new
timestamped folder on the Desktop, for example:
~/Desktop/AI_Literature_Library_20261202_113000
"""

from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import sys
import urllib.parse
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp",
    ".tif", ".tiff", ".svg", ".emf", ".wmf",
}

ARTICLE_TYPE_LINES = {
    "article",
    "review",
    "review article",
    "research",
    "research article",
    "original article",
    "original research",
    "full length article",
    "full-length article",
    "brief report",
    "rapid communication",
    "clinical article",
    "accepted manuscript",
    "author manuscript",
    "manuscript",
}

PAGE_NUMBER_RE = re.compile(
    r"""
    ^\s*
    (?:
        [-–—]?\s*\d{1,4}\s*[-–—]?
        |
        (?:page|p\.)\s*\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?
        |
        第\s*\d{1,4}\s*页(?:\s*[，,/]?\s*共\s*\d{1,4}\s*页)?
    )
    \s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)

LEGAL_START_RE = re.compile(
    r"""
    ^\s*
    (?:\#{1,6}\s*)?
    (?:
        copyright(?:\s*[:©]|\s+of\b|\s*$)
        |
        \(c\)\s*(?:19|20)\d{2}
        |
        ©
        |
        ª
        |
        this\s+(?:article|work|paper|document)\s+
            (?:is|may\s+be)\s+
            (?:protected|subject|licensed|distributed)
        |
        this\s+is\s+an\s+open[\s-]*access\s+article
        |
        all\s+rights\s+reserved
        |
        for\s+personal\s+use\s+only
        |
        terms\s+of\s+use
        |
        downloaded\s+from
        |
        it\s+is\s+not\s+permitted\s+to\s+download
        |
        open[\s-]*access\s+this\s+article
        |
        cc\s+open[\s-]*access
        |
        creative\s+commons
        |
        licensed\s+under
        |
        springer\s+nature\s+remains\s+neutral
        |
        check\s+for\s+updates
        |
        the\s+copyright\s+holder
        |
        the\s+use,\s+distribution\s+or\s+reproduction
        |
        no\s+claim\s+to\s+original
        |
        unauthorized\s+reproduction
        |
        \d{4}-\d{3}[\dXx]/
            .*?(?:all\s+rights\s+reserved|ª|©)
    )
    """,
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)

PREPRINT_WATERMARK_RE = re.compile(
    r"(?i)\s*bioRxiv\s+preprint\b.*$"
)
DOWNLOADED_FROM_RE = re.compile(r"(?i)\s*downloaded\s+from\b")
COPYRIGHT_WITH_YEAR_RE = re.compile(
    r"(?i)\s*(?:copyright\s*)?(?:©|\(c\)|ª|\\?\*)\s*(?:19|20)\d{2}\b.*$"
)
PAREN_COPYRIGHT_RE = re.compile(
    r"(?i)\s*\([^()]{0,240}?(?:copyright|©)\s*"
    r"(?:\\?\*|©|ª|\(c\))?\s*(?:19|20)\d{2}[^()]*\)"
)
COPYRIGHT_YEAR_RE = re.compile(r"(?i)\s*copyright\s+(?:19|20)\d{2}\b.*$")
PROTECTED_NOTICE_RE = re.compile(
    r"(?i)\s*this\s+article\s+is\s+protected\s+by\s+copyright.*$"
)

MD_IMAGE_RE = re.compile(
    r"!\[[^\]]*\]\(\s*(?:<([^>\n]+)>|([^)\s]+))"
    r"(?:\s+[\"'][^)]*[\"'])?\s*\)"
)
HTML_IMAGE_RE = re.compile(
    r"<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)

# Lines that are too generic to use as a title.
GENERIC_TITLE_KEYS = {
    "",
    "abstract",
    "summary",
    "introduction",
    "contents",
    "table of contents",
    "keywords",
    "key words",
    "review",
    "review article",
    "research article",
    "original article",
    "original research",
    "article",
    "accepted manuscript",
    "author manuscript",
    "manuscript",
    "journal pre-proof",
    "journal preprint",
    "citation",
    "copyright",
    "open access",
}

FRONT_MATTER_PREFIXES = (
    "published in final edited form",
    "doi:",
    "https://doi.org",
    "pii:",
    "reference:",
    "to appear in:",
    "received date:",
    "accepted date:",
    "available online",
)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class DocResult:
    paper_id: str
    source_dir: Path
    output_md: Path
    title: str
    images_copied: int = 0
    images_skipped: int = 0
    image_links_replaced: int = 0
    removed_lines: int = 0
    deduped_lines: int = 0
    missing_links: list[str] = field(default_factory=list)


@dataclass
class Verification:
    md_count: int
    image_count: int
    image_links: int
    unique_images_referenced: int
    missing: list[str]
    bad_prefix: list[str]
    residual_boilerplate: int


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def natural_key(value: str) -> list[tuple[int, object]]:
    """Natural sort key so 2 comes before 10."""
    parts = re.split(r"(\d+)", value)
    key: list[tuple[int, object]] = []
    for part in parts:
        if part.isdigit():
            key.append((0, int(part)))
        else:
            key.append((1, part.lower()))
    return key


def extract_paper_id(folder_name: str) -> str:
    """'35284691.pdf-d8988...' -> '35284691'."""
    match = re.match(r"^(.*?)\.pdf(?:-|$)", folder_name, re.IGNORECASE)
    raw = match.group(1) if match else folder_name
    raw = raw.strip()
    # Keep Unicode letters/digits, dots, dashes and underscores.
    safe = re.sub(r"[^\w.\-]+", "_", raw, flags=re.UNICODE)
    safe = re.sub(r"_+", "_", safe).strip("._")
    return safe or "UNKNOWN_ID"


def sanitize_image_component(name: str, max_length: int = 120) -> str:
    """Make an image filename safe inside a Markdown link."""
    stem, ext = os.path.splitext(name)
    stem = re.sub(r"[^\w.\-]+", "_", stem, flags=re.UNICODE)
    stem = re.sub(r"_+", "_", stem).strip("._") or "image"
    ext = re.sub(r"[^\w.]+", "", ext)
    if len(stem) > max_length:
        stem = stem[:max_length].rstrip("._") or "image"
    return stem + ext


def read_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    return raw.replace("\r\n", "\n").replace("\r", "\n")


def clean_inline_markdown(value: str) -> str:
    value = html.unescape(value)
    # Drop footnote/affiliation markers, including their visible text.
    value = re.sub(r"<sup\b[^>]*>.*?</sup>", "", value, flags=re.IGNORECASE | re.DOTALL)
    value = re.sub(r"<sub\b[^>]*>.*?</sub>", "", value, flags=re.IGNORECASE | re.DOTALL)
    value = re.sub(r"<[^>]+>", "", value)
    value = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)
    value = value.replace("**", "").replace("__", "")
    value = value.replace("`", "").replace("\\*", "")
    value = re.sub(r"^\s*#{1,6}\s*", "", value)
    value = re.sub(r"^\s*title\s*:\s*", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"[\s*†‡§¶]+$", "", value)
    return value.strip(" -–—\t")


def title_is_meaningful(value: str) -> bool:
    key = re.sub(r"\s+", " ", value).strip().lower().rstrip(":")
    if key in GENERIC_TITLE_KEYS:
        return False
    if len(key) < 4:
        return False
    if any(key.startswith(prefix) for prefix in FRONT_MATTER_PREFIXES):
        return False
    if re.fullmatch(r"[\d\W_]+", key):
        return False
    return True


def is_probable_plain_title(stripped: str) -> bool:
    """Recognize a title that MinerU failed to mark as a heading."""
    if stripped.startswith(("#", "!", "|", "<", "```", "~~~")):
        return False
    if is_article_type_line(stripped) or is_legal_or_watermark_line(stripped):
        return False
    low = re.sub(r"\s+", " ", stripped).strip().lower()
    if any(low.startswith(prefix) for prefix in FRONT_MATTER_PREFIXES):
        return False
    if re.match(
        r"^(?:abstract|summary|background|objectives?|aims?|purpose|methods?|"
        r"results?|conclusions?|discussion|introduction|significance|"
        r"importance|highlights?)\s*:",
        low,
    ):
        return False
    if stripped.endswith((".", "。")):
        return False
    if len(stripped) < 20 or len(stripped.split()) < 4:
        return False
    if "?" in stripped:
        return True
    if ":" in stripped and len(stripped) >= 30:
        return True
    return False


def extract_title(text: str) -> str:
    """
    Prefer the first meaningful heading (H1-H3); fall back to the first
    substantive plain-text line. This handles MinerU files that start with
    'Review Article', 'Accepted Manuscript', or a publication note.
    """
    lines = text.replace("\f", "\n").splitlines()

    # Occasionally the real title is the very first line and is not marked
    # as a heading (e.g. "Trauma and ...: ... ?"). Prefer that clear case.
    first_content = next((line.strip() for line in lines if line.strip()), "")
    if first_content and is_probable_plain_title(first_content):
        return clean_inline_markdown(first_content)

    for line in lines:
        stripped = line.strip()
        match = re.match(r"^(#{1,3})\s+(.+?)\s*#*\s*$", stripped)
        if not match:
            continue
        title = clean_inline_markdown(match.group(2))
        if title_is_meaningful(title):
            return title

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith(("!", "|", "<", "```", "~~~")):
            continue
        if re.match(r"^(?:#{1,6}\s*)?(?:[-*+]\s+|\d+[.)]\s+)", stripped):
            continue
        title = clean_inline_markdown(stripped)
        if title_is_meaningful(title):
            return title

    return "（未识别标题）"


def is_article_type_line(stripped: str) -> bool:
    value = re.sub(r"^#{1,6}\s*", "", stripped).strip().lower().rstrip(":")
    return value in ARTICLE_TYPE_LINES


def is_page_number(stripped: str) -> bool:
    if len(stripped) > 24:
        return False
    return bool(PAGE_NUMBER_RE.fullmatch(stripped))


def strip_embedded_boilerplate(line: str) -> str:
    """
    Remove a watermark/licence fragment embedded in a line while preserving
    any genuine text before it (e.g. a reference followed by a copyright line).
    """
    lower = line.lower()

    if "biorxiv preprint" in lower and "this version posted" in lower:
        line = PREPRINT_WATERMARK_RE.sub("", line).rstrip()

    if "downloaded from" in line.lower():
        match = DOWNLOADED_FROM_RE.search(line)
        if match:
            line = line[: match.start()].rstrip()

    # Remove parenthetical journal/copyright citations embedded in abstracts.
    line = PAREN_COPYRIGHT_RE.sub("", line)

    match = COPYRIGHT_WITH_YEAR_RE.search(line)
    if match and match.start() > 0:
        line = line[: match.start()].rstrip()

    match = COPYRIGHT_YEAR_RE.search(line)
    if match and match.start() > 0:
        line = line[: match.start()].rstrip()

    match = PROTECTED_NOTICE_RE.search(line)
    if match and match.start() > 0:
        line = line[: match.start()].rstrip()

    return line


def is_legal_or_watermark_line(stripped: str) -> bool:
    if not stripped:
        return True
    low = re.sub(r"\s+", " ", stripped).strip().lower()
    if low in {"open access", "check for updates", "copyright"}:
        return True
    if re.fullmatch(r"#+\s*", stripped):
        return True
    return bool(LEGAL_START_RE.match(stripped))


def is_repeat_candidate(line: str) -> bool:
    """Conservative filter for lines that may be running headers/footnotes."""
    stripped = line.strip()
    if len(stripped) < 20 or len(stripped) > 180:
        return False
    if stripped.startswith(("#", "|", "!", ">", "```", "~~~", "<", "Fig.", "Figure", "Table", "Scheme")):
        return False
    if re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)", stripped):
        return False
    if len(stripped.split()) < 4:
        return False
    return True


def dedupe_repeated_lines(lines: list[str]) -> tuple[list[str], int]:
    """
    Keep the first occurrence of a repeated long line and drop later copies.
    This removes repeated running heads/footnotes without deleting figure
    labels such as 'A', 'B', or short table cells.
    """
    counts = Counter(
        " ".join(line.split())
        for line in lines
        if line and is_repeat_candidate(line)
    )
    seen: set[str] = set()
    output: list[str] = []
    removed = 0

    for line in lines:
        key = " ".join(line.split())
        if counts.get(key, 0) >= 4 and is_repeat_candidate(line):
            if key in seen:
                removed += 1
                continue
            seen.add(key)
        output.append(line)

    return output, removed


def clean_markdown(text: str) -> tuple[str, int, int]:
    """
    Clean MinerU Markdown. Returns (cleaned_text, removed_lines, deduped_lines).
    """
    text = (
        text.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\f", "\n")
        .replace("\ufeff", "")
        .replace("\u200b", "")
    )

    output: list[str] = []
    in_fence = False
    removed = 0
    nonempty_seen = 0

    for original_line in text.split("\n"):
        stripped = original_line.strip()

        # Preserve fenced code blocks verbatim.
        if stripped.startswith(("```", "~~~")):
            output.append(original_line.rstrip())
            in_fence = not in_fence
            nonempty_seen += 1
            continue
        if in_fence:
            output.append(original_line.rstrip())
            if stripped:
                nonempty_seen += 1
            continue

        if not stripped:
            if output and output[-1] != "":
                output.append("")
            continue

        # Publisher/article-type label near the top.
        if nonempty_seen < 20 and is_article_type_line(stripped):
            removed += 1
            continue

        if is_page_number(stripped):
            removed += 1
            continue

        cleaned_line = strip_embedded_boilerplate(original_line)
        cleaned_stripped = cleaned_line.strip()

        if not cleaned_stripped:
            removed += 1
            continue

        if is_legal_or_watermark_line(cleaned_stripped):
            removed += 1
            continue

        output.append(cleaned_line.rstrip())
        nonempty_seen += 1

    # Remove leading/trailing blank lines.
    while output and output[0] == "":
        output.pop(0)
    while output and output[-1] == "":
        output.pop()

    output, deduped = dedupe_repeated_lines(output)

    # Safety net for any blank-line run produced by the operations above.
    final: list[str] = []
    for line in output:
        if line == "" and final and final[-1] == "":
            continue
        final.append(line)

    cleaned = "\n".join(final).strip("\n") + "\n"
    return cleaned, removed, deduped


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------

def copy_images(
    source_dir: Path,
    output_images: Path,
    paper_id: str,
) -> tuple[dict[str, str], int, int]:
    """
    Copy all images to a flat directory, prefixing names with the paper ID.
    Returns (relative_source_path -> new_filename, copied, skipped).
    """
    source_images = source_dir / "images"
    if not source_images.is_dir():
        return {}, 0, 0

    mapping: dict[str, str] = {}
    used_names: set[str] = set()
    copied = 0
    skipped = 0

    files = sorted(
        (p for p in source_images.rglob("*") if p.is_file()),
        key=lambda p: p.relative_to(source_images).as_posix().lower(),
    )

    for source_path in files:
        if source_path.name.startswith("."):
            skipped += 1
            continue
        if source_path.suffix.lower() not in IMAGE_EXTENSIONS:
            skipped += 1
            continue

        rel_path = source_path.relative_to(source_images).as_posix()
        component = sanitize_image_component(source_path.name)
        new_name = sanitize_image_component(f"{paper_id}_{component}", max_length=160)

        if new_name.lower() in used_names:
            stem, ext = os.path.splitext(new_name)
            counter = 2
            while f"{stem}_{counter}{ext}".lower() in used_names:
                counter += 1
            new_name = f"{stem}_{counter}{ext}"

        used_names.add(new_name.lower())
        target = output_images / new_name
        shutil.copy2(source_path, target)
        mapping[rel_path] = new_name
        copied += 1

    return mapping, copied, skipped


def rewrite_image_links(text: str, mapping: dict[str, str]) -> tuple[str, int]:
    """
    Rewrite links pointing at images/<relative path>. Supports Markdown and
    HTML images, './images/...', URL-encoded names, and literal spaces.
    """
    total = 0

    # Longest aliases first, so './images/x' is handled before 'images/x'.
    for rel_path in sorted(mapping, key=len, reverse=True):
        new_path = f"Images/{mapping[rel_path]}"
        encoded = urllib.parse.quote(rel_path)

        aliases = set()
        for prefix in ("images/", "./images/", "Images/", "./Images/"):
            aliases.add(prefix + rel_path)
            aliases.add(prefix + encoded)

        for alias in sorted(aliases, key=len, reverse=True):
            count = text.count(alias)
            if count:
                text = text.replace(alias, new_path)
                total += count

    return text, total


# ---------------------------------------------------------------------------
# Index and verification
# ---------------------------------------------------------------------------

def build_index(output_dir: Path, limit_ids: Iterable[str] | None = None) -> int:
    keep = set(limit_ids) if limit_ids else None
    entries: list[tuple[str, str]] = []

    for path in output_dir.glob("*.md"):
        if path.name == "00_Index.md":
            continue
        paper_id = path.stem
        if keep is not None and paper_id not in keep:
            continue
        title = extract_title(read_text(path))
        entries.append((paper_id, title))

    entries.sort(key=lambda item: natural_key(item[0]))

    lines = [
        "# AI 文献库索引",
        "",
        f"> 共 {len(entries)} 篇文献。图片统一存放于 `Images/`，图片名为 `论文ID_原文件名`。",
        "",
        "| 论文ID | 论文标题 |",
        "| --- | --- |",
    ]

    for paper_id, title in entries:
        safe_title = title.replace("|", "\\|").replace("\n", " ").strip() or "（未识别标题）"
        lines.append(f"| [{paper_id}]({paper_id}.md) | {safe_title} |")

    lines.append("")
    (output_dir / "00_Index.md").write_text("\n".join(lines), encoding="utf-8")
    return len(entries)


def collect_image_links(text: str) -> list[str]:
    links: list[str] = []
    for match in MD_IMAGE_RE.finditer(text):
        links.append(match.group(1) or match.group(2))
    links.extend(match.group(1) for match in HTML_IMAGE_RE.finditer(text))
    return links


def verify_output(output_dir: Path) -> Verification:
    md_files = sorted(
        p for p in output_dir.glob("*.md") if p.name != "00_Index.md"
    )
    image_files = [
        p for p in (output_dir / "Images").glob("*")
        if p.is_file()
    ] if (output_dir / "Images").is_dir() else []

    missing: list[str] = []
    bad_prefix: list[str] = []
    referenced: set[str] = set()
    total_links = 0
    residual = 0

    for md_path in md_files:
        text = read_text(md_path)
        residual += len(
            re.findall(
                r"(?im)^\s*(?:#{1,6}\s*)?(?:copyright\b|©|downloaded\s+from\b|"
                r"this\s+article\s+is\s+protected\b|all\s+rights\s+reserved\b)",
                text,
            )
        )

        for raw_link in collect_image_links(text):
            total_links += 1
            link = urllib.parse.unquote(raw_link).strip()
            if link.startswith("./"):
                link = link[2:]
            if re.match(r"^(?:https?:|data:)", link, re.IGNORECASE):
                continue
            if not link.startswith("Images/"):
                bad_prefix.append(f"{md_path.name}: {raw_link}")
                continue

            target = (output_dir / link).resolve()
            try:
                target.relative_to(output_dir.resolve())
            except ValueError:
                missing.append(f"{md_path.name}: {raw_link} (路径越界)")
                continue

            if target.is_file():
                referenced.add(target.name)
            else:
                missing.append(f"{md_path.name}: {raw_link}")

    return Verification(
        md_count=len(md_files),
        image_count=len(image_files),
        image_links=total_links,
        unique_images_referenced=len(referenced),
        missing=missing,
        bad_prefix=bad_prefix,
        residual_boilerplate=residual,
    )


# ---------------------------------------------------------------------------
# Interactive helpers
# ---------------------------------------------------------------------------

def normalize_user_path(raw: str) -> Path:
    """Accept Finder-dragged paths, quoted paths, ~ and file:// URLs."""
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]
    # Terminal drag-and-drop on macOS escapes spaces as "\ ".
    text = text.replace("\\ ", " ")
    if text.startswith("file://"):
        parsed = urllib.parse.urlparse(text)
        text = urllib.parse.unquote(parsed.path)
    text = os.path.expandvars(os.path.expanduser(text))
    return Path(text).resolve()


def discover_source(source_dir: Path) -> tuple[list[Path], list[Path], bool]:
    """
    Return (all_folders, folders_with_full_md, is_single_paper).

    Supports both:
    - a parent directory containing many MinerU folders;
    - one MinerU folder that itself contains full.md.
    """
    if (source_dir / "full.md").is_file():
        return [source_dir], [source_dir], True

    all_folders = sorted(
        (p for p in source_dir.iterdir() if p.is_dir()),
        key=lambda p: natural_key(extract_paper_id(p.name)),
    )
    eligible = [p for p in all_folders if (p / "full.md").is_file()]
    return all_folders, eligible, False


def make_default_output_dir() -> Path:
    """~/Desktop/AI_Literature_Library_YYYYMMDD_HHMMSS, guaranteed unique."""
    desktop = Path.home() / "Desktop"
    if not desktop.is_dir():
        desktop = Path.home()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = desktop / f"AI_Literature_Library_{stamp}"
    counter = 2
    while candidate.exists():
        candidate = desktop / f"AI_Literature_Library_{stamp}_{counter}"
        counter += 1
    return candidate


def ask(message: str) -> str:
    try:
        return input(message)
    except EOFError:
        print("\n错误：没有可读取的终端输入，已退出。", file=sys.stderr)
        raise SystemExit(2)


def prompt_source() -> Path:
    print("=" * 72)
    print("AI 文献库生成器")
    print("=" * 72)
    print("请选择 MinerU 输出目录：可以选择包含多个论文文件夹的父目录，")
    print("也可以直接选择单独一篇论文的文件夹。")

    while True:
        raw = ask("\n源文件夹路径（可直接拖入文件夹）：")
        if not raw.strip():
            print("  路径不能为空，请重新输入。")
            continue

        source_dir = normalize_user_path(raw)
        if source_dir.is_file() and source_dir.name.lower() == "full.md":
            source_dir = source_dir.parent
        if not source_dir.is_dir():
            print(f"  这不是一个有效文件夹：{source_dir}")
            continue

        _, eligible, single = discover_source(source_dir)
        if not eligible:
            print("  该目录下没有找到 full.md。")
            print("  请选择 MD_REF 父目录，或某个包含 full.md 的论文文件夹。")
            continue

        if single:
            paper_id = extract_paper_id(source_dir.name)
            print(f"  ✓ 识别为单篇文献：{paper_id}")
        else:
            print(f"  ✓ 找到 {len(eligible)} 个含 full.md 的文献文件夹。")
        return source_dir


def prompt_output(default_output: Path) -> Path:
    print("\n输出目录可以留空：")
    print(f"  留空 = 在桌面新建 {default_output.name}")
    raw = ask("输出目录（直接回车使用默认值）：")
    if not raw.strip():
        return default_output
    return normalize_user_path(raw)


def nonempty_children(directory: Path) -> list[Path]:
    return [p for p in directory.iterdir() if p.name != ".DS_Store"]


def paths_overlap(first: Path, second: Path) -> bool:
    first = first.resolve()
    second = second.resolve()
    return first == second or first in second.parents or second in first.parents


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a clean Markdown literature library from MinerU folders."
    )
    parser.add_argument(
        "--source",
        help="MD_REF directory; omitted -> interactive prompt",
    )
    parser.add_argument(
        "--output",
        help="New AI_Literature_Library directory; omitted -> interactive prompt",
    )
    parser.add_argument(
        "--only",
        default="",
        help="Comma-separated paper IDs to process (for a trial run)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Process at most N folders after filtering",
    )
    parser.add_argument(
        "--show-samples",
        type=int,
        default=0,
        help="Print cleaned Markdown around image links for N documents",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow writing into a non-empty output directory",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    prompted = False

    if args.source:
        source_dir = normalize_user_path(args.source)
        if source_dir.is_file() and source_dir.name.lower() == "full.md":
            source_dir = source_dir.parent
        if not source_dir.is_dir():
            print(f"错误：源目录不存在：{source_dir}", file=sys.stderr)
            return 2
    else:
        source_dir = prompt_source()
        prompted = True

    all_folders, eligible, single_source = discover_source(source_dir)
    skipped_folders = [p for p in all_folders if p not in eligible]
    if not eligible:
        print(
            "错误：源目录下没有找到 full.md。\n"
            "请选择 MD_REF 父目录，或某个包含 full.md 的论文文件夹。",
            file=sys.stderr,
        )
        return 2

    allow_overwrite = args.overwrite
    if args.output:
        output_dir = normalize_user_path(args.output)
    else:
        prompted = True
        default_output = make_default_output_dir()
        output_dir = default_output

        while True:
            candidate = prompt_output(default_output)

            if paths_overlap(candidate, source_dir):
                print("  输出目录不能与源目录相同，也不能互相包含，请重新选择。")
                continue
            if candidate.exists() and not candidate.is_dir():
                print(f"  该路径已存在且不是文件夹：{candidate}")
                continue
            if (
                candidate.exists()
                and nonempty_children(candidate)
                and not allow_overwrite
            ):
                print(f"  目录非空：{candidate}")
                print("  请换一个空目录；如需覆盖，请退出后用 --overwrite 重新运行。")
                continue

            output_dir = candidate
            break

    if paths_overlap(output_dir, source_dir):
        print(
            "错误：输出目录不能与源目录相同，也不能互相包含。",
            file=sys.stderr,
        )
        return 2
    if output_dir.exists() and not output_dir.is_dir():
        print(f"错误：输出路径不是文件夹：{output_dir}", file=sys.stderr)
        return 2

    existing = nonempty_children(output_dir) if output_dir.exists() else []
    if existing and not allow_overwrite:
        print(
            f"错误：输出目录非空：{output_dir}\n"
            "请换一个新目录，或加 --overwrite（覆盖同名文件，但不会清理旧文件）。",
            file=sys.stderr,
        )
        return 2

    only_ids = {
        item.strip()
        for item in args.only.split(",")
        if item.strip()
    }

    used_ids: set[str] = set()
    folder_ids: list[tuple[Path, str]] = []

    for folder in eligible:
        paper_id = extract_paper_id(folder.name)
        if only_ids and paper_id not in only_ids:
            continue
        unique_id = paper_id
        counter = 2
        while unique_id in used_ids:
            unique_id = f"{paper_id}_{counter}"
            counter += 1
        used_ids.add(unique_id)
        folder_ids.append((folder, unique_id))

    if only_ids:
        found = {extract_paper_id(p.name) for p in eligible}
        not_found = sorted(only_ids - found)
        if not_found:
            print(f"警告：以下 ID 没有找到 full.md：{', '.join(not_found)}", file=sys.stderr)

    if args.limit and args.limit > 0:
        folder_ids = folder_ids[: args.limit]

    if not folder_ids:
        print("错误：没有可处理的文件夹。", file=sys.stderr)
        return 2

    print(f"源目录：{source_dir}")
    print(f"输出目录：{output_dir}")
    if single_source:
        print("发现 1 个单篇文献文件夹。")
    else:
        print(f"发现 {len(all_folders)} 个子文件夹，其中 {len(eligible)} 个含 full.md。")
        if skipped_folders:
            print(f"跳过 {len(skipped_folders)} 个不含 full.md 的文件夹。")
    print(f"本次处理 {len(folder_ids)} 篇。")

    if prompted:
        answer = ask("\n确认开始处理？[Y/n] ").strip().lower()
        if answer in {"n", "no"}:
            print("已取消。")
            return 0

    print("-" * 72)
    output_dir.mkdir(parents=True, exist_ok=True)
    images_dir = output_dir / "Images"
    images_dir.mkdir(exist_ok=True)

    results: list[DocResult] = []

    for index, (folder, paper_id) in enumerate(folder_ids, 1):
        print(f"[{index:>2}/{len(folder_ids)}] {paper_id}", end="", flush=True)
        raw_text = read_text(folder / "full.md")
        title = extract_title(raw_text)

        mapping, copied, images_skipped = copy_images(
            folder, images_dir, paper_id
        )
        rewritten, replaced = rewrite_image_links(raw_text, mapping)
        cleaned, removed, deduped = clean_markdown(rewritten)

        target_md = output_dir / f"{paper_id}.md"
        target_md.write_text(cleaned, encoding="utf-8")

        result = DocResult(
            paper_id=paper_id,
            source_dir=folder,
            output_md=target_md,
            title=title,
            images_copied=copied,
            images_skipped=images_skipped,
            image_links_replaced=replaced,
            removed_lines=removed,
            deduped_lines=deduped,
        )

        # Check for any image link that still points at the old directory.
        for link in collect_image_links(cleaned):
            link = urllib.parse.unquote(link).strip()
            if link.startswith("./"):
                link = link[2:]
            if re.match(r"^(?:https?:|data:)", link, re.IGNORECASE):
                continue
            if not link.startswith("Images/"):
                result.missing_links.append(link)

        results.append(result)
        print(
            f"  | 图片 {copied:>3} | 替换 {replaced:>3} | "
            f"删行 {removed:>3} | 去重 {deduped:>3}"
        )

    indexed = build_index(output_dir)
    verification = verify_output(output_dir)

    total_images = sum(r.images_copied for r in results)
    total_replaced = sum(r.image_links_replaced for r in results)
    total_removed = sum(r.removed_lines for r in results)
    total_deduped = sum(r.deduped_lines for r in results)
    total_missing = sum(len(r.missing_links) for r in results)

    print("-" * 72)
    print(
        f"完成：{len(results)} 篇 Markdown，复制图片 {total_images} 张，"
        f"替换图片链接 {total_replaced} 处。"
    )
    print(
        f"清洗：删除 {total_removed} 行，去重 {total_deduped} 行；"
        f"残留版权/水印起始行 {verification.residual_boilerplate} 行。"
    )
    print(
        f"索引：00_Index.md，共 {indexed} 条。"
    )
    print(
        f"校验：{verification.image_links} 个图片链接，"
        f"{verification.unique_images_referenced}/{verification.image_count} 张图片被引用，"
        f"断链 {len(verification.missing)}，旧路径 {len(verification.bad_prefix)}。"
    )
    if total_missing:
        print(f"警告：重写后仍有 {total_missing} 个旧格式图片链接。")
        for item in results:
            for link in item.missing_links[:3]:
                print(f"  - {item.paper_id}: {link}")

    if verification.missing:
        print("缺失文件：")
        for item in verification.missing[:10]:
            print(f"  - {item}")

    if verification.bad_prefix:
        print("仍未改为 Images/ 的链接：")
        for item in verification.bad_prefix[:10]:
            print(f"  - {item}")

    if args.show_samples > 0:
        print("\n" + "=" * 72)
        print("清洗后的图片引用抽样")
        print("=" * 72)

        shown = 0
        for result in results:
            if shown >= args.show_samples:
                break
            lines = read_text(result.output_md).splitlines()
            for line_number, line in enumerate(lines, 1):
                if not (MD_IMAGE_RE.search(line) or HTML_IMAGE_RE.search(line)):
                    continue

                print(f"\n--- {result.paper_id}.md（第 {line_number} 行附近）---")
                start = max(0, line_number - 2)
                end = min(len(lines), line_number + 3)
                for sample_line in lines[start:end]:
                    print(sample_line)

                links = collect_image_links(line)
                if links:
                    link = links[0]
                    target = output_dir / urllib.parse.unquote(link)
                    status = "存在" if target.is_file() else "缺失"
                    print(f"[链接校验] {link} -> {status}")
                shown += 1
                break

    print(f"\n输出完成：{output_dir}")
    if verification.missing or verification.bad_prefix:
        return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        raise SystemExit(130)
