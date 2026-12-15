"""Versioned starter role and skill catalog for explainable analysis."""

from __future__ import annotations

import re
from copy import deepcopy
from hashlib import sha256
import json


CATALOG_VERSION = "2026.2"
CATALOG_SOURCE = "NexPath curated starter catalog; not live labor-market data"

_SKILLS = [
    ("html", "HTML", "Web & frontend", ("html5",)),
    ("css", "CSS", "Web & frontend", ("css3",)),
    ("javascript", "JavaScript", "Programming languages", ("js",)),
    ("react", "React", "Web & frontend", ("react.js", "reactjs", "react js")),
    ("nodejs", "Node.js", "Backend & databases", ("node", "nodejs", "node js")),
    ("sql", "SQL", "Backend & databases", ("structured query language",)),
    ("rest-api", "REST API", "Backend & databases", ("restful api", "rest apis", "restful services")),
    ("git", "Git", "Cloud & DevOps", ()),
    ("typescript", "TypeScript", "Programming languages", ("ts",)),
    ("mongodb", "MongoDB", "Backend & databases", ("mongo",)),
    ("postgresql", "PostgreSQL", "Backend & databases", ("postgres",)),
    ("docker", "Docker", "Cloud & DevOps", ()),
    ("aws", "AWS", "Cloud & DevOps", ("amazon web services",)),
    ("tailwind-css", "Tailwind CSS", "Web & frontend", ("tailwind", "tailwindcss")),
    ("redux", "Redux", "Web & frontend", ("redux toolkit",)),
    ("nextjs", "Next.js", "Web & frontend", ("nextjs", "next js")),
    ("figma", "Figma", "Web & frontend", ()),
    ("express", "Express.js", "Backend & databases", ("express", "expressjs")),
    ("redis", "Redis", "Backend & databases", ()),
    ("kubernetes", "Kubernetes", "Cloud & DevOps", ("k8s",)),
    ("ci-cd", "CI/CD", "Cloud & DevOps", ("continuous integration", "continuous delivery", "github actions")),
    ("linux", "Linux", "Cloud & DevOps", ()),
    ("python", "Python", "Programming languages", ("python3",)),
    ("java", "Java", "Programming languages", ("core java", "java 8", "java 11", "java 17", "java 21")),
    ("cpp", "C++", "Programming languages", ("c plus plus",)),
    ("mysql", "MySQL", "Backend & databases", ()),
    ("django", "Django", "Backend & databases", ("django rest framework", "drf")),
    ("flask", "Flask", "Backend & databases", ()),
    ("spring-boot", "Spring Boot", "Backend & databases", ("springboot", "spring framework", "spring mvc")),
    ("graphql", "GraphQL", "Backend & databases", ()),
    ("authentication", "Authentication & Authorization", "Backend & databases", ("authentication", "authorization", "jwt", "oauth")),
    ("oop", "Object-Oriented Programming", "Programming languages", ("oop", "object oriented programming", "object-oriented design")),
    ("data-structures", "Data Structures & Algorithms", "Programming languages", ("data structures", "algorithms", "dsa", "data structures and algorithms")),
    ("system-design", "System Design", "Backend & databases", ("distributed systems", "microservices", "software architecture", "scalability")),
    ("responsive-design", "Responsive Design", "Web & frontend", ("responsive web design", "mobile-first design")),
    ("web-accessibility", "Web Accessibility", "Web & frontend", ("accessibility", "wcag", "a11y")),
    ("webpack", "Webpack", "Web & frontend", ("vite", "module bundler")),
    ("jest", "Jest", "Web & frontend", ("react testing library",)),
    ("excel", "Excel", "Data & AI", ("microsoft excel", "ms excel", "advanced excel")),
    ("pandas", "Pandas", "Data & AI", ()),
    ("data-analysis", "Data Analysis", "Data & AI", ("data analytics",)),
    ("data-visualization", "Data Visualization", "Data & AI", ("data visualisation",)),
    ("statistics", "Statistics", "Data & AI", ("statistical analysis",)),
    ("data-cleaning", "Data Cleaning", "Data & AI", ("data wrangling", "data preprocessing", "cleaning data")),
    ("data-modeling", "Data Modeling", "Data & AI", ("data modelling", "dimensional modeling", "schema design")),
    ("reporting", "Reporting", "Data & AI", ("report generation", "dashboard reporting")),
    ("etl", "ETL", "Data & AI", ("extract transform load", "data pipelines", "data pipeline")),
    ("a-b-testing", "A/B Testing", "Data & AI", ("ab testing", "a/b test", "experimentation")),
    ("google-analytics", "Google Analytics", "Data & AI", ("ga4",)),
    ("tableau", "Tableau", "Data & AI", ()),
    ("power-bi", "Power BI", "Data & AI", ("powerbi", "power bi")),
    ("numpy", "NumPy", "Data & AI", ("numpy",)),
    ("matplotlib", "Matplotlib", "Data & AI", ()),
    ("machine-learning", "Machine Learning", "Data & AI", ("ml", "supervised learning", "unsupervised learning")),
    ("scikit-learn", "Scikit-learn", "Data & AI", ("sklearn", "scikit learn")),
    ("deep-learning", "Deep Learning", "Data & AI", ("neural networks", "neural network")),
    ("feature-engineering", "Feature Engineering", "Data & AI", ()),
    ("model-evaluation", "Model Evaluation", "Data & AI", ("model validation", "cross validation", "cross-validation")),
    ("big-data", "Big Data", "Data & AI", ("apache spark", "spark", "hadoop", "pyspark")),
    ("mlops", "MLOps", "Data & AI", ("model deployment", "ml deployment", "model monitoring")),
    ("tensorflow", "TensorFlow", "Data & AI", ()),
    ("pytorch", "PyTorch", "Data & AI", ("torch",)),
    ("nlp", "Natural Language Processing", "Data & AI", ("nlp",)),
    ("computer-vision", "Computer Vision", "Data & AI", ()),
    ("bash", "Bash / Shell Scripting", "Cloud & DevOps", ("bash", "shell scripting", "shell script", "unix shell")),
    ("terraform", "Terraform", "Cloud & DevOps", ()),
    ("jenkins", "Jenkins", "Cloud & DevOps", ()),
    ("ansible", "Ansible", "Cloud & DevOps", ()),
    ("nginx", "Nginx", "Cloud & DevOps", ("reverse proxy",)),
    ("monitoring", "Monitoring & Observability", "Cloud & DevOps", ("monitoring", "observability", "logging", "alerting")),
    ("prometheus", "Prometheus", "Cloud & DevOps", ("promql",)),
    ("grafana", "Grafana", "Cloud & DevOps", ()),
    ("networking", "Computer Networking", "Cloud & DevOps", ("networking", "tcp/ip", "dns", "http protocol")),
    ("security", "Security Fundamentals", "Cloud & DevOps", ("cybersecurity", "security", "owasp", "encryption")),
    ("azure", "Azure", "Cloud & DevOps", ("microsoft azure",)),
    ("gcp", "Google Cloud", "Cloud & DevOps", ("gcp", "google cloud platform")),
    ("testing", "Testing & Debugging", "Professional", ("software testing", "unit testing", "test automation", "automated testing", "debugging")),
    ("agile", "Agile", "Professional", ("scrum", "kanban")),
    ("communication", "Communication", "Professional", ()),
    ("jira", "Jira", "Professional", ("atlassian jira",)),
    ("presentation", "Presentation & Storytelling", "Professional", ("presentation", "data storytelling", "storytelling", "public speaking")),
    ("critical-thinking", "Critical Thinking", "Professional", ("analytical thinking",)),
    ("problem-solving", "Problem Solving", "Professional", ("analytical skills",)),
    ("teamwork", "Teamwork", "Professional", ("collaboration", "cross-functional collaboration")),
    ("operating-systems", "Operating Systems", "Programming languages", ("operating system", "os concepts")),
    ("database-design", "Database Design", "Backend & databases", ("dbms", "database management", "database management system")),
    ("hibernate", "Hibernate / JPA", "Backend & databases", ("hibernate", "jpa", "hibernate orm")),
    ("maven", "Maven / Gradle", "Backend & databases", ("maven", "gradle", "apache maven")),
    ("junit", "JUnit", "Backend & databases", ("junit5",)),
    ("kafka", "Apache Kafka", "Backend & databases", ("kafka",)),
    ("selenium", "Selenium", "Quality assurance", ("selenium webdriver", "webdriver")),
    ("cypress", "Cypress / Playwright", "Quality assurance", ("cypress", "playwright", "end-to-end testing", "e2e testing")),
    ("postman", "Postman", "Quality assurance", ("api testing", "insomnia")),
    ("performance-testing", "Performance Testing", "Quality assurance", ("load testing", "jmeter", "k6")),
    ("ui-ux-design", "UI/UX Design", "Design", ("ui design", "ux design", "user experience design", "user interface design")),
    ("wireframing", "Wireframing", "Design", ("wireframes", "wireframe")),
    ("prototyping", "Prototyping", "Design", ("prototypes", "interactive prototypes")),
    ("user-research", "User Research", "Design", ("usability testing", "user interviews", "ux research")),
    ("design-systems", "Design Systems", "Design", ("design system", "component library")),
    ("airflow", "Apache Airflow", "Data & AI", ("airflow",)),
    ("dbt", "dbt", "Data & AI", ("data build tool",)),
    ("snowflake", "Snowflake", "Data & AI", ("snowflake data warehouse",)),
    ("data-warehouse", "Data Warehouse", "Data & AI", ("data warehousing", "warehouse design")),
    ("cloud-security", "Cloud Security", "Cloud & DevOps", ("cloud security", "iam", "identity and access management")),
    ("network-security", "Network Security", "Cloud & DevOps", ("network security", "firewall", "firewalls", "intrusion detection")),
    ("penetration-testing", "Penetration Testing", "Cloud & DevOps", ("pen testing", "pentesting", "ethical hacking")),
    ("cryptography", "Cryptography", "Cloud & DevOps", ("cryptographic", "public key cryptography")),
    ("siem", "SIEM", "Cloud & DevOps", ("splunk", "security information and event management", "log analysis")),
    ("incident-response", "Incident Response", "Cloud & DevOps", ("incident handling", "soc operations")),
    ("vulnerability-assessment", "Vulnerability Assessment", "Cloud & DevOps", ("vulnerability scanning", "nessus", "qualys")),
]

SKILLS = {
    skill_id: {"skillId": skill_id, "name": name, "category": category, "aliases": list(aliases)}
    for skill_id, name, category, aliases in _SKILLS
}

_ROLE_ROWS = [
    ("full-stack-developer", "Full-stack developer", "Software development",
     ("full stack", "fullstack developer", "web developer", "full stack developer"),
     ("html", "css", "javascript", "react", "nodejs", "sql", "rest-api", "git", "typescript", "postgresql", "docker"),
     ("mongodb", "tailwind-css", "redux", "nextjs", "express", "aws", "agile", "communication", "testing", "system-design", "webpack")),
    ("frontend-developer", "Frontend developer", "Software development",
     ("front end developer", "front-end developer", "ui developer", "react developer", "web designer"),
     ("html", "css", "javascript", "react", "git", "rest-api", "typescript", "responsive-design", "web-accessibility", "testing", "tailwind-css"),
     ("redux", "nextjs", "figma", "jest", "webpack", "communication", "agile", "problem-solving", "teamwork")),
    ("backend-developer", "Backend developer", "Software development",
     ("back end developer", "back-end developer", "api developer", "server-side developer", "node developer", "python developer"),
     ("nodejs", "sql", "rest-api", "postgresql", "git", "docker", "python", "linux", "mysql", "testing", "system-design"),
     ("express", "redis", "mongodb", "aws", "kubernetes", "ci-cd", "graphql", "django", "flask", "authentication", "communication")),
    ("data-analyst", "Data analyst", "Data & analytics",
     ("data analytics", "business intelligence analyst", "bi analyst", "business analyst", "data analyst"),
     ("python", "sql", "excel", "pandas", "data-analysis", "data-visualization", "statistics", "data-cleaning", "reporting", "data-modeling", "problem-solving"),
     ("tableau", "power-bi", "numpy", "matplotlib", "communication", "critical-thinking", "etl", "a-b-testing", "google-analytics", "presentation", "teamwork")),
    ("data-scientist", "Data scientist / ML engineer", "Data & AI",
     ("data scientist", "machine learning engineer", "ml engineer", "ai engineer", "ai/ml engineer", "data science"),
     ("python", "machine-learning", "pandas", "numpy", "scikit-learn", "statistics", "sql", "data-visualization", "deep-learning", "feature-engineering", "model-evaluation"),
     ("tensorflow", "pytorch", "nlp", "computer-vision", "docker", "aws", "big-data", "mlops", "communication", "problem-solving")),
    ("devops-cloud-engineer", "DevOps / cloud engineer", "Cloud & infrastructure",
     ("devops engineer", "cloud engineer", "site reliability engineer", "sre", "devops", "cloud architect", "platform engineer"),
     ("linux", "git", "docker", "kubernetes", "aws", "ci-cd", "bash", "monitoring", "networking", "security", "python"),
     ("terraform", "jenkins", "azure", "gcp", "ansible", "nginx", "prometheus", "grafana", "agile", "problem-solving")),
    ("software-engineer", "Software engineer", "Software engineering",
     ("software developer", "swe", "sde", "software development engineer", "programmer", "application developer"),
     ("data-structures", "oop", "git", "sql", "rest-api", "testing", "system-design", "operating-systems", "database-design", "problem-solving", "communication"),
     ("javascript", "python", "java", "docker", "agile", "teamwork", "critical-thinking", "aws", "ci-cd")),
    ("java-developer", "Java developer", "Software engineering",
     ("java engineer", "java backend developer", "spring boot developer", "jee developer", "java full stack developer"),
     ("java", "spring-boot", "mysql", "sql", "rest-api", "git", "docker", "oop", "data-structures", "testing", "system-design"),
     ("hibernate", "maven", "junit", "kafka", "redis", "aws", "ci-cd", "agile", "communication")),
    ("data-engineer", "Data engineer", "Data engineering",
     ("data engineering", "etl developer", "analytics engineer", "big data engineer"),
     ("python", "sql", "etl", "data-modeling", "data-warehouse", "big-data", "data-cleaning", "git", "docker", "linux", "problem-solving"),
     ("airflow", "dbt", "snowflake", "kafka", "aws", "gcp", "postgresql", "communication", "teamwork")),
    ("cybersecurity-analyst", "Cybersecurity analyst", "Cybersecurity",
     ("security analyst", "cyber security analyst", "information security analyst", "soc analyst", "cyber security", "cybersecurity"),
     ("security", "networking", "linux", "python", "bash", "monitoring", "siem", "incident-response", "vulnerability-assessment", "network-security", "problem-solving"),
     ("penetration-testing", "cryptography", "cloud-security", "docker", "aws", "critical-thinking", "communication", "teamwork")),
    ("qa-engineer", "QA / test engineer", "Quality assurance",
     ("qa engineer", "quality assurance engineer", "test engineer", "automation tester", "sdet", "software tester", "qa tester"),
     ("testing", "selenium", "python", "java", "rest-api", "git", "ci-cd", "jira", "performance-testing", "problem-solving", "critical-thinking"),
     ("cypress", "postman", "sql", "docker", "agile", "communication", "teamwork")),
    ("ui-ux-designer", "UI/UX designer", "Design",
     ("ui designer", "ux designer", "product designer", "ui/ux", "user experience designer", "interaction designer"),
     ("figma", "ui-ux-design", "wireframing", "prototyping", "user-research", "design-systems", "web-accessibility", "responsive-design", "communication", "problem-solving", "critical-thinking"),
     ("html", "css", "javascript", "react", "teamwork", "presentation")),
]

_PREREQUISITES = {
    "react": ("html", "css", "javascript"), "nodejs": ("javascript",),
    "typescript": ("javascript",), "nextjs": ("react",), "redux": ("javascript",),
    "express": ("nodejs",), "jest": ("javascript",),
    "pandas": ("python",), "numpy": ("python",), "matplotlib": ("python",),
    "django": ("python",), "flask": ("python",), "spring-boot": ("java",),
    "data-cleaning": ("python",), "data-modeling": ("sql",), "a-b-testing": ("statistics",),
    "feature-engineering": ("python",), "model-evaluation": ("machine-learning",),
    "scikit-learn": ("python", "statistics"), "machine-learning": ("python", "statistics"),
    "deep-learning": ("machine-learning",), "tensorflow": ("machine-learning",),
    "pytorch": ("machine-learning",), "nlp": ("python",), "computer-vision": ("python",),
    "big-data": ("python", "sql"), "mlops": ("docker",),
    "kubernetes": ("docker",), "terraform": ("linux",), "jenkins": ("ci-cd",),
    "prometheus": ("monitoring",), "grafana": ("monitoring",), "ansible": ("linux",),
    "hibernate": ("java",), "maven": ("java",), "junit": ("java", "testing"),
    "selenium": ("testing",), "cypress": ("testing",), "postman": ("rest-api",),
    "performance-testing": ("testing",),
    "database-design": ("sql",), "data-warehouse": ("data-modeling",),
    "airflow": ("python",), "dbt": ("sql",), "snowflake": ("data-warehouse",),
    "design-systems": ("ui-ux-design",), "user-research": ("ui-ux-design",),
    "network-security": ("networking",), "siem": ("networking",),
    "incident-response": ("security",), "vulnerability-assessment": ("networking",),
    "penetration-testing": ("security",), "cloud-security": ("security",),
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
