"""Transient, local resume text extraction and rule-based skill evidence."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime, timezone
from pathlib import PurePath
from typing import Any

from docx import Document
from fastapi import UploadFile
from pypdf import PdfReader

from app.catalog import CATALOG_VERSION, SKILLS
from app.errors import ApiError


MAX_RESUME_BYTES = 5 * 1024 * 1024
MAX_EXTRACTED_CHARS = 1_000_000
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt"}
_SECTION_PATTERNS = {
    "education": r"^(education|academic|qualifications?)\b",
    "experience": r"^((work|professional|industrial)\s+)?(experience|internships?|employment|work history|training)\b",
    "projects": r"^(academic\s+|personal\s+|key\s+)?projects?\b",
    "skills": r"^(technical\s+|key\s+|core\s+)?(skills?|competenc\w*|expertise|technologies|tech stack)\b",
    "certifications": r"^(certifications?|certificates?|courses|licenses|achievements|awards)\b",
    "summary": r"^(career\s+)?(summary|objective|profile|about)\b",
}
_CONTACT_PATTERNS = {
    "email": re.compile(r"[\w.+-]+\s*@\s*[\w-]+(?:\s*\.\s*[\w-]+)+", re.I),
    "phone": re.compile(r"(?:\+?\d[\d\s().-]{7,}\d)"),
    "linkedin": re.compile(r"linkedin\.com", re.I),
    "github": re.compile(r"github\.com", re.I),
}


def _filename(upload: UploadFile) -> tuple[str, str]:
    raw_name = (upload.filename or "resume").replace("\\", "/").split("/")[-1].strip()
    extension = PurePath(raw_name).suffix.casefold()
    if extension not in SUPPORTED_EXTENSIONS:
        raise ApiError(415, "unsupported_resume_type", "Upload a PDF, DOCX, or TXT resume.")
    return raw_name[:120] or "resume" + extension, extension


async def _read_limited(upload: UploadFile) -> bytes:
    content = await upload.read(MAX_RESUME_BYTES + 1)
    if len(content) > MAX_RESUME_BYTES:
        raise ApiError(413, "resume_too_large", "Resume files must be 5 MB or smaller.")
    if not content:
        raise ApiError(422, "empty_resume", "The uploaded file is empty.")
    return content


def _extract_text(content: bytes, extension: str) -> str:
    try:
        if extension == ".txt":
            return content.decode("utf-8-sig")
        if extension == ".pdf":
            if not content.startswith(b"%PDF-"):
                raise ApiError(422, "invalid_resume_file", "The file extension does not match a readable PDF.")
            reader = PdfReader(io.BytesIO(content), strict=False)
            if reader.is_encrypted:
                raise ApiError(422, "encrypted_resume", "Remove password protection before uploading this PDF.")
            return "\n".join(page.extract_text() or "" for page in reader.pages)[:MAX_EXTRACTED_CHARS]
        if not zipfile.is_zipfile(io.BytesIO(content)):
            raise ApiError(422, "invalid_resume_file", "The file extension does not match a readable DOCX document.")
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 20 * 1024 * 1024:
                raise ApiError(422, "resume_expansion_limit", "The DOCX expands beyond the supported document size.")
        document = Document(io.BytesIO(content))
        paragraphs = [paragraph.text for paragraph in document.paragraphs]
        paragraphs.extend(cell.text for table in document.tables for row in table.rows for cell in row.cells)
        return "\n".join(paragraphs)[:MAX_EXTRACTED_CHARS]
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(422, "unreadable_resume", "The resume file could not be read. Try exporting it again.") from exc


def _pattern(value: str) -> re.Pattern[str]:
    escaped = re.escape(value)
    return re.compile(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", re.I)


_SKILL_PATTERNS = {
    skill_id: [(_pattern(value), value) for value in sorted({skill["name"], *skill["aliases"]}, key=len, reverse=True)]
    for skill_id, skill in SKILLS.items()
}


def analyze_text(text: str, file_name: str) -> dict[str, Any]:
    text = re.sub(r"\b(?:[A-Za-z] ){3,}[A-Za-z]\b", lambda match: match.group().replace(" ", ""), text)
    if len(text.strip()) < 50:
        raise ApiError(422, "resume_text_not_found", "We couldn’t find readable text. If this is a scanned PDF, export a text-based PDF and retry.")

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    sections: dict[str, bool] = {}
    for key, expression in _SECTION_PATTERNS.items():
        heading = re.compile(expression, re.I)
        sections[key] = any(heading.search(line) for line in lines)
    contact = {key: bool(pattern.search(text)) for key, pattern in _CONTACT_PATTERNS.items()}

    skills: dict[str, list[str]] = {}
    evidence: list[dict[str, Any]] = []
    section_headings = {key: re.compile(expression, re.I) for key, expression in _SECTION_PATTERNS.items()}
    for skill_id, skill in SKILLS.items():
        found_line = next(
            ((line, pattern.search(line)) for line in lines for pattern, _alias in _SKILL_PATTERNS[skill_id] if pattern.search(line)),
            None,
        )
        if not found_line:
            continue
        line, hit = found_line
        snippet = line[max(0, hit.start() - 80): min(len(line), hit.end() + 80)]
        snippet = _CONTACT_PATTERNS["email"].sub("[email removed]", snippet)
        snippet = _CONTACT_PATTERNS["phone"].sub("[phone removed]", snippet)
        in_skills_section = any(section_headings["skills"].search(item) for item in lines[:lines.index(line) + 1][-5:])
        skills.setdefault(skill["category"], []).append(skill["name"])
        evidence.append({
            "skillId": skill_id,
            "name": skill["name"],
            "status": "present",
            "confidence": 0.95 if in_skills_section else 0.78,
            "evidence": snippet[:300],
            "source": "resume",
        })

    return {
        "fileName": file_name,
        "analyzedAt": datetime.now(timezone.utc).isoformat(),
        "skills": skills,
        "evidence": evidence,
        "sections": sections,
        "contact": contact,
        "wordCount": len(re.findall(r"\S+", text)),
        "catalogVersion": CATALOG_VERSION,
    }


async def analyze_upload(upload: UploadFile) -> dict[str, Any]:
    file_name, extension = _filename(upload)
    content = await _read_limited(upload)
    text = _extract_text(content, extension)
    return analyze_text(text, file_name)
