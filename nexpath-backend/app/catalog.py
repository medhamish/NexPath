"""Versioned starter role and skill catalog for explainable analysis."""

from __future__ import annotations

import re
from copy import deepcopy
from hashlib import sha256
import json


CATALOG_VERSION = "2026.1"
CATALOG_SOURCE = "NexPath curated starter catalog; not live labor-market data"

_SKILLS = [
    ("html", "HTML", "Web & frontend", ("html5",)),
    ("css", "CSS", "Web & frontend", ("css3",)),
    ("javascript", "JavaScript", "Programming languages", ("js",)),
    ("react", "React", "Web & frontend", ("react.js", "reactjs")),
    ("nodejs", "Node.js", "Backend & databases", ("node", "nodejs")),
    ("sql", "SQL", "Backend & databases", ()),
    ("rest-api", "REST API", "Backend & databases", ("restful api", "rest apis")),
    ("git", "Git", "Cloud & DevOps", ()),
    ("typescript", "TypeScript", "Programming languages", ("ts",)),
    ("mongodb", "MongoDB", "Backend & databases", ("mongo",)),
    ("postgresql", "PostgreSQL", "Backend & databases", ("postgres",)),
    ("docker", "Docker", "Cloud & DevOps", ()),
    ("aws", "AWS", "Cloud & DevOps", ("amazon web services",)),
    ("tailwind-css", "Tailwind CSS", "Web & frontend", ("tailwind",)),
    ("redux", "Redux", "Web & frontend", ()),
    ("nextjs", "Next.js", "Web & frontend", ("nextjs",)),
    ("figma", "Figma", "Web & frontend", ()),
    ("express", "Express.js", "Backend & databases", ("express",)),
    ("redis", "Redis", "Backend & databases", ()),
    ("kubernetes", "Kubernetes", "Cloud & DevOps", ("k8s",)),
    ("ci-cd", "CI/CD", "Cloud & DevOps", ("continuous integration", "continuous delivery")),
    ("linux", "Linux", "Cloud & DevOps", ()),
    ("python", "Python", "Programming languages", ()),
    ("excel", "Excel", "Data & AI", ("microsoft excel",)),
    ("pandas", "Pandas", "Data & AI", ()),
    ("data-analysis", "Data Analysis", "Data & AI", ("data analytics",)),
    ("data-visualization", "Data Visualization", "Data & AI", ("data visualisation",)),
    ("statistics", "Statistics", "Data & AI", ("statistical analysis",)),
    ("tableau", "Tableau", "Data & AI", ()),
    ("power-bi", "Power BI", "Data & AI", ("powerbi",)),
    ("numpy", "NumPy", "Data & AI", ("numpy",)),
    ("matplotlib", "Matplotlib", "Data & AI", ()),
    ("machine-learning", "Machine Learning", "Data & AI", ("ml",)),
    ("scikit-learn", "Scikit-learn", "Data & AI", ("sklearn", "scikit learn")),
    ("deep-learning", "Deep Learning", "Data & AI", ()),
    ("tensorflow", "TensorFlow", "Data & AI", ()),
    ("pytorch", "PyTorch", "Data & AI", ("torch",)),
    ("nlp", "Natural Language Processing", "Data & AI", ("nlp",)),
    ("computer-vision", "Computer Vision", "Data & AI", ()),
    ("terraform", "Terraform", "Cloud & DevOps", ()),
    ("jenkins", "Jenkins", "Cloud & DevOps", ()),
    ("azure", "Azure", "Cloud & DevOps", ("microsoft azure",)),
    ("gcp", "Google Cloud", "Cloud & DevOps", ("gcp", "google cloud platform")),
    ("agile", "Agile", "Professional", ()),
    ("communication", "Communication", "Professional", ()),
]

SKILLS = {
    skill_id: {"skillId": skill_id, "name": name, "category": category, "aliases": list(aliases)}
    for skill_id, name, category, aliases in _SKILLS
}

_ROLE_ROWS = [
    ("full-stack-developer", "Full-stack developer", "Software development", ("full stack", "fullstack developer", "web developer"),
     ("html", "css", "javascript", "react", "nodejs", "sql", "rest-api", "git"),
     ("typescript", "mongodb", "postgresql", "docker", "aws", "agile", "communication")),
    ("frontend-developer", "Frontend developer", "Software development", ("front end developer", "front-end developer", "ui developer"),
     ("html", "css", "javascript", "react", "git", "rest-api"),
     ("typescript", "tailwind-css", "redux", "nextjs", "figma", "communication")),
    ("backend-developer", "Backend developer", "Software development", ("back end developer", "back-end developer", "api developer", "server-side developer"),
     ("nodejs", "sql", "rest-api", "postgresql", "git", "docker"),
     ("express", "redis", "mongodb", "aws", "kubernetes", "ci-cd", "linux")),
    ("data-analyst", "Data analyst", "Data & analytics", ("data analytics", "business intelligence analyst", "bi analyst"),
     ("python", "sql", "excel", "pandas", "data-analysis", "data-visualization", "statistics"),
     ("tableau", "power-bi", "numpy", "matplotlib", "communication")),
    ("data-scientist", "Data scientist / ML engineer", "Data & AI", ("data scientist", "machine learning engineer", "ml engineer", "ai engineer"),
     ("python", "machine-learning", "pandas", "numpy", "scikit-learn", "statistics", "sql"),
     ("deep-learning", "tensorflow", "pytorch", "nlp", "computer-vision", "docker", "aws")),
    ("devops-cloud-engineer", "DevOps / cloud engineer", "Cloud & infrastructure", ("devops engineer", "cloud engineer", "site reliability engineer", "sre"),
     ("linux", "git", "docker", "kubernetes", "aws", "ci-cd"),
     ("terraform", "jenkins", "azure", "gcp", "python")),
]

_PREREQUISITES = {
    "react": ("html", "css", "javascript"), "nodejs": ("javascript",),
    "typescript": ("javascript",), "nextjs": ("react",), "redux": ("javascript",),
    "pandas": ("python",), "numpy": ("python",), "matplotlib": ("python",),
    "scikit-learn": ("python", "statistics"), "machine-learning": ("python", "statistics"),
    "deep-learning": ("machine-learning",), "tensorflow": ("machine-learning",),
    "pytorch": ("machine-learning",), "nlp": ("python",), "computer-vision": ("python",),
    "kubernetes": ("docker",), "terraform": ("linux",), "jenkins": ("ci-cd",),
}

ROLES = {
    role_id: {
        "roleId": role_id,
        "title": title,
        "domain": domain,
        "aliases": list(aliases),
        "requiredSkills": [
            {**deepcopy(SKILLS[s]), "prerequisites": list(_PREREQUISITES.get(s, ())) }
            for s in required
        ],
        "preferredSkills": [
            {**deepcopy(SKILLS[s]), "prerequisites": list(_PREREQUISITES.get(s, ())) }
            for s in preferred
        ],
        "catalogVersion": CATALOG_VERSION,
        "source": CATALOG_SOURCE,
    }
    for role_id, title, domain, aliases, required, preferred in _ROLE_ROWS
}


def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9+#]+", " ", value.casefold()).strip()


def list_catalog() -> dict[str, object]:
    return {
        "catalogVersion": CATALOG_VERSION,
        "source": CATALOG_SOURCE,
        "roles": deepcopy(list(ROLES.values())),
        "skills": deepcopy(list(SKILLS.values())),
    }


def resolve_role(query: str) -> dict[str, object]:
    normalized = normalize(query)
    if not normalized:
        return {"status": "unmatched", "query": query, "matches": []}
    exact = [role for role in ROLES.values() if normalized in {
        normalize(role["title"]), normalize(role["domain"]), *(normalize(a) for a in role["aliases"])
    }]
    candidates = exact or [
        role for role in ROLES.values()
        if normalized in normalize(role["title"]) or normalized in normalize(role["domain"])
        or any(normalized in normalize(alias) for alias in role["aliases"])
    ]
    status = "resolved" if len(candidates) == 1 else "ambiguous" if len(candidates) > 1 else "unmatched"
    return {"status": status, "query": query, "role": deepcopy(candidates[0]) if status == "resolved" else None,
            "matches": [{"roleId": item["roleId"], "title": item["title"]} for item in candidates]}


def resolve_skill(query: str) -> dict[str, object] | None:
    normalized = normalize(query)
    for skill in SKILLS.values():
        if normalized in {normalize(skill["name"]), *(normalize(alias) for alias in skill["aliases"])}:
            return skill
    return None


def compare_skills(role_id: str, evidence_rows: list[dict[str, object]]) -> dict[str, object]:
    role = ROLES.get(role_id)
    if role is None:
        raise KeyError(role_id)
    present = {
        str(row["skillId"]): row
        for row in evidence_rows
        if row.get("status") == "present" and row.get("skillId") in SKILLS
    }

    def group(skill_rows: list[dict[str, object]]) -> dict[str, list[dict[str, object]]]:
        matched = []
        missing = []
        for skill in skill_rows:
            source = present.get(skill["skillId"])
            if source:
                matched.append({**source, "status": "present"})
            else:
                missing.append({
                    "skillId": skill["skillId"], "name": skill["name"], "status": "missing",
                    "confidence": None,
                    "evidence": "Not found in the evidence you provided; this does not mean you lack the skill.",
                    "source": "resume",
                })
        return {"matched": matched, "missing": missing}

    required = group(role["requiredSkills"])
    preferred = group(role["preferredSkills"])
    denominator = len(role["requiredSkills"])
    score = round(100 * len(required["matched"]) / denominator) if denominator else 0
    fingerprint_payload = sorted(
        (str(row.get("skillId", "")), str(row.get("status", "")), str(row.get("source", "")), str(row.get("evidence", "")))
        for row in evidence_rows
        if row.get("status") == "present" and row.get("skillId") in SKILLS
    )
    fingerprint = sha256(json.dumps(fingerprint_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
    return {
        "roleId": role_id, "role": role["title"], "score": score,
        "required": required, "preferred": preferred,
        "basis": "required_skill_coverage", "catalogVersion": CATALOG_VERSION,
        "evidenceFingerprint": fingerprint,
    }
