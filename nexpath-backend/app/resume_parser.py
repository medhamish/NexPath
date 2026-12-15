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
    "linkedin": re.compile(r"linkedin\s*\.\s*com\b", re.I),
    "github": re.compile(r"github\s*\.\s*com\b", re.I),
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


def _pdf_external_links(reader: PdfReader) -> list[str]:
    links: list[str] = []
    seen: set[str] = set()
    for page in reader.pages:
        annotations = page.get("/Annots")
        if not annotations:
            continue
        for annotation in annotations:
            try:
                item = annotation.get_object()
                action = item.get("/A")
                if action is not None and hasattr(action, "get_object"):
                    action = action.get_object()
                uri = action.get("/URI") if action is not None else None
                if uri is not None and hasattr(uri, "get_object"):
                    uri = uri.get_object()
                if isinstance(uri, bytes):
                    value = uri.decode("utf-8", "ignore")
                elif uri is not None:
                    value = str(uri)
                else:
                    value = ""
                if value and value not in seen:
                    seen.add(value)
                    links.append(value[:500])
            except Exception:
                continue
    return links[:50]


def _docx_external_links(document: Document) -> list[str]:
    links: list[str] = []
    seen: set[str] = set()
    for part in document.part.package.parts:
        for relationship in part.rels.values():
            target = getattr(relationship, "target_ref", "")
            if getattr(relationship, "is_external", False) and isinstance(target, str) and target not in seen:
                seen.add(target)
                links.append(target[:500])
    return links[:50]


def _docx_paragraph_texts(document: Document) -> list[str]:
    texts = [paragraph.text for paragraph in document.paragraphs]
    texts.extend(cell.text for table in document.tables for row in table.rows for cell in row.cells)
    for section in document.sections:
        for container in (section.header, section.footer):
            try:
                texts.extend(paragraph.text for paragraph in container.paragraphs)
                texts.extend(cell.text for table in container.tables for row in table.rows for cell in row.cells)
            except Exception:
                continue
    return texts


def _extract_text(content: bytes, extension: str) -> tuple[str, list[str]]:
    try:
        if extension == ".txt":
            return content.decode("utf-8-sig"), []
        if extension == ".pdf":
            if not content.startswith(b"%PDF-"):
                raise ApiError(422, "invalid_resume_file", "The file extension does not match a readable PDF.")
            reader = PdfReader(io.BytesIO(content), strict=False)
            if reader.is_encrypted:
                raise ApiError(422, "encrypted_resume", "Remove password protection before uploading this PDF.")
            text = "\n".join(page.extract_text() or "" for page in reader.pages)[:MAX_EXTRACTED_CHARS]
            return text, _pdf_external_links(reader)
        if not zipfile.is_zipfile(io.BytesIO(content)):
            raise ApiError(422, "invalid_resume_file", "The file extension does not match a readable DOCX document.")
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 20 * 1024 * 1024:
                raise ApiError(422, "resume_expansion_limit", "The DOCX expands beyond the supported document size.")
        document = Document(io.BytesIO(content))
        return "\n".join(_docx_paragraph_texts(document))[:MAX_EXTRACTED_CHARS], _docx_external_links(document)
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(422, "unreadable_resume", "The resume file could not be read. Try exporting it again.") from exc


def _pattern(value: str) -> re.Pattern[str]:
    escaped = r"\s+".join(re.escape(part) for part in value.split())
    escaped = escaped.replace(r"\.", r"\s*\.\s*").replace(r"\+", r"\s*\+\s*")
    return re.compile(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", re.I)


_SKILL_PATTERNS = {
    skill_id: [(_pattern(value), value) for value in sorted({skill["name"], *skill["aliases"]}, key=len, reverse=True)]
    for skill_id, skill in SKILLS.items()
}


def _contact_scan_text(text: str, links: list[str]) -> str:
    combined = "\n".join([text, *links])
    combined = re.sub(r"[\u200b-\u200d\u2060\ufeff]", "", combined)
    return re.sub(r"\s*([./@])\s*", r"\1", combined)


_METRIC_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9])\d+(?:\.\d+)?\s?%"),
    re.compile(r"[$\u20ac\u00a3\u20b9]\s?\d[\d,.]*(?:\s?(?:k|m|b|million|billion|thousand))?", re.I),
    re.compile(r"\b\d[\d,.]*\s?(?:x|times)\b", re.I),
    re.compile(
        r"\b(?:increased|improved|reduced|decreased|boosted|grew|saved|cut|raised|accelerated|"
        r"automated|handled|processed|analyzed|served)\b[^.\n]{0,40}\b\d[\d,.]*", re.I
    ),
    re.compile(
        r"\b\d[\d,.]*\s+(?:users?|customers?|clients?|records?|rows?|transactions?|students?|"
        r"people|members|requests?|hours?|days?|weeks?|months?|projects?|dashboards?|reports?|"
        r"models?|tests?)\b", re.I
    ),
)
_ACTION_VERBS = re.compile(
    r"(?:^|\n)\s*(?:[-\u2022*\u25aa\u25e6\u2023]\s*)?"
    r"(built|developed|designed|created|led|managed|implemented|launched|improved|reduced|"
    r"increased|analyzed|automated|collaborated|maintained|tested|deployed|wrote|organized|"
    r"presented|delivered|engineered|optimized|streamlined|coordinated|mentored|researched|"
    r"configured|migrated|integrated|documented)\b",
    re.I,
)
_BULLET_LINE = re.compile(
    r"^\s*(?:[-\u2022*\u25aa\u25e6\u2023\u2013\u2014]|\d+[.)])\s+\S", re.M
)
_DATE_RANGE = re.compile(
    r"\b(?:(?:19|20)\d{2}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(?:19|20)\d{2})"
    r"\s*(?:[-\u2013\u2014]|to)\s*"
    r"(?:(?:19|20)\d{2}|present|current)\b",
    re.I,
)
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")


def _ats_score(
    sections: dict[str, bool], contact: dict[str, bool], skill_count: int, word_count: int, text: str = ""
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add(check_id: str, label: str, points: int, maximum: int, detail: str) -> None:
        checks.append({
            "id": check_id, "label": label, "passed": points > 0,
            "points": points, "maxPoints": maximum, "detail": detail,
        })

    add("email", "Professional email", 5 if contact["email"] else 0, 5,
        "Email address detected." if contact["email"] else "Add a professional email address.")
    add("phone", "Phone number", 3 if contact["phone"] else 0, 3,
        "Phone number detected." if contact["phone"] else "Add a phone number with a country code.")
    add("linkedin", "LinkedIn profile", 3 if contact["linkedin"] else 0, 3,
        "LinkedIn link detected." if contact["linkedin"] else "Add a LinkedIn profile link.")
    add("github", "GitHub profile", 3 if contact["github"] else 0, 3,
        "GitHub link detected." if contact["github"] else "Add a GitHub profile link.")

    add("summary", "Summary or objective", 4 if sections["summary"] else 0, 4,
        "Summary section detected." if sections["summary"] else "Add a short summary or objective.")
    add("education", "Education section", 6 if sections["education"] else 0, 6,
        "Education section detected." if sections["education"] else "Add an education section.")
    add("experience", "Experience or internships", 7 if sections["experience"] else 0, 7,
        "Experience section detected." if sections["experience"] else "Add internships, work or training experience.")
    add("projects", "Projects section", 6 if sections["projects"] else 0, 6,
        "Projects section detected." if sections["projects"] else "Add at least one project.")
    add("skills_section", "Skills section", 5 if sections["skills"] else 0, 5,
        "Skills section detected." if sections["skills"] else "Add a dedicated skills section.")
    add("certifications", "Certifications or awards", 1 if sections["certifications"] else 0, 1,
        "Certifications or awards detected." if sections["certifications"] else "Optionally add certifications, courses or awards.")

    if skill_count >= 10:
        skill_points, skill_detail = 13, f"{skill_count} recognized catalog skills found."
    elif skill_count >= 7:
        skill_points, skill_detail = 9, f"{skill_count} recognized catalog skills found; add more if relevant."
    elif skill_count >= 4:
        skill_points, skill_detail = 5, f"{skill_count} recognized catalog skills found; add more if relevant."
    elif skill_count >= 1:
        skill_points, skill_detail = 2, "Very few recognized catalog skills found."
    else:
        skill_points, skill_detail = 0, "No recognized catalog skills found. Add your technical skills."
    add("skill_coverage", "Recognized technical skills", skill_points, 13, skill_detail)

    if 250 <= word_count <= 800:
        word_points, word_detail = 10, f"{word_count} words is within the preferred 250–800 range."
    elif 150 <= word_count < 250 or 800 < word_count <= 1000:
        word_points, word_detail = 6, f"{word_count} words is outside the preferred 250–800 range."
    elif word_count >= 50:
        word_points, word_detail = 2, f"{word_count} words is far outside the preferred range."
    else:
        word_points, word_detail = 0, "The resume is too short to score its length."
    add("length", "Resume length", word_points, 10, word_detail)

    metric_hits: set[str] = set()
    for pattern in _METRIC_PATTERNS:
        for match in pattern.finditer(text):
            snippet = match.group(0).strip().lower()
            if snippet not in {"2025", "2026", "2027"}:
                metric_hits.add(snippet)
    if len(metric_hits) >= 3:
        metric_points, metric_detail = 9, f"{len(metric_hits)} measurable results detected."
    elif len(metric_hits) == 2:
        metric_points, metric_detail = 5, "Some measurable results detected; add one more with a number or percentage."
    elif len(metric_hits) == 1:
        metric_points, metric_detail = 2, "One measurable result detected; quantify more impact with numbers or percentages."
    else:
        metric_points, metric_detail = 0, "No measurable results found. Add numbers, percentages, or time saved."
    add("quantified_impact", "Quantified achievements", metric_points, 9, metric_detail)

    bullet_count = len(_BULLET_LINE.findall(text))
    if bullet_count >= 4:
        bullet_points, bullet_detail = 6, f"{bullet_count} bullet-style lines detected."
    elif bullet_count >= 2:
        bullet_points, bullet_detail = 4, f"{bullet_count} bullet-style lines detected; use bullets for each key achievement."
    elif bullet_count == 1:
        bullet_points, bullet_detail = 2, "One bullet-style line detected; use bullets for each key achievement."
    else:
        bullet_points, bullet_detail = 0, "Use clear bullet points for experience and project lines."
    add("structure_bullets", "Scannable bullet structure", min(bullet_points, 5), 5, bullet_detail)

    verb_matches = {match.group(1).lower() for match in _ACTION_VERBS.finditer(text)}
    if len(verb_matches) >= 6:
        verb_points, verb_detail = 3, f"{len(verb_matches)} distinct strong action verbs detected."
    elif len(verb_matches) >= 2:
        verb_points, verb_detail = 2, f"{len(verb_matches)} distinct strong action verbs detected; vary achievement phrasing."
    elif len(verb_matches) == 1:
        verb_points, verb_detail = 1, "One strong action verb detected; start accomplishment lines with action verbs."
    else:
        verb_points, verb_detail = 0, "Start accomplishment lines with strong action verbs."
    add("action_verbs", "Action-oriented writing", min(verb_points, 3), 3, verb_detail)

    years = set(_YEAR.findall(text))
    has_range = bool(_DATE_RANGE.search(text))
    if has_range or len(years) >= 4:
        date_points, date_detail = 4, "Multiple timeline dates or a date range detected."
    elif len(years) >= 1:
        date_points, date_detail = 2, "Only one or two dates detected; add date ranges for education and experience."
    else:
        date_points, date_detail = 0, "Add dates or date ranges for education and experience."
    add("timeline_dates", "Dated education and experience", min(date_points, 4), 4, date_detail)

    achievement_lines = [
        line for line in text.splitlines()
        if _ACTION_VERBS.search(line) and any(pattern.search(line) for pattern in _METRIC_PATTERNS)
    ]
    achievement_count = len(achievement_lines)
    if achievement_count >= 4:
        achievement_points, achievement_detail = 13, f"{achievement_count} achievement lines combine an action with a measurable result."
    elif achievement_count == 3:
        achievement_points, achievement_detail = 9, "Three achievement lines combine an action with a measurable result; add one more."
    elif achievement_count == 2:
        achievement_points, achievement_detail = 5, "Two achievement lines combine an action with a measurable result; add more quantified outcomes."
    elif achievement_count == 1:
        achievement_points, achievement_detail = 2, "Only one achievement line combines an action with a measurable result."
    else:
        achievement_points, achievement_detail = 0, "Add several action-led experience or project bullets with measurable outcomes."
    add("achievement_evidence", "Action-led measurable achievements", achievement_points, 13, achievement_detail)

    return {"score": sum(check["points"] for check in checks), "checks": checks}


def analyze_text(text: str, file_name: str, links: list[str] | None = None) -> dict[str, Any]:
    text = re.sub(r"\b(?:[A-Za-z] ){3,}[A-Za-z]\b", lambda match: match.group().replace(" ", ""), text)
    if len(text.strip()) < 50:
        raise ApiError(422, "resume_text_not_found", "We couldn’t find readable text. If this is a scanned PDF, export a text-based PDF and retry.")

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    sections: dict[str, bool] = {}
    for key, expression in _SECTION_PATTERNS.items():
        heading = re.compile(expression, re.I)
        sections[key] = any(heading.search(line) for line in lines)
    contact_text = _contact_scan_text(text, links or [])
    contact = {key: bool(pattern.search(contact_text)) for key, pattern in _CONTACT_PATTERNS.items()}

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

    word_count = len(re.findall(r"\S+", text))
    return {
        "fileName": file_name,
        "analyzedAt": datetime.now(timezone.utc).isoformat(),
        "skills": skills,
        "evidence": evidence,
        "sections": sections,
        "contact": contact,
        "wordCount": word_count,
        "ats": _ats_score(sections, contact, len(evidence), word_count, text),
        "catalogVersion": CATALOG_VERSION,
    }


async def analyze_upload(upload: UploadFile) -> dict[str, Any]:
    file_name, extension = _filename(upload)
    content = await _read_limited(upload)
    text, links = _extract_text(content, extension)
    return analyze_text(text, file_name, links)
