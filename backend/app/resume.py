"""Resume parsing: text extraction (PDF/DOCX) + heuristic profile extraction.

The raw file is never persisted and resume text is never logged; only the
parsed profile JSON is stored.
"""
from __future__ import annotations

import io
import re

# Curated skill taxonomy: canonical name -> aliases (lowercase).
SKILL_TAXONOMY: dict[str, tuple[str, ...]] = {
    # languages
    "Python": ("python",), "Java": ("java",), "JavaScript": ("javascript", "js"),
    "TypeScript": ("typescript", "ts"), "C++": ("c++", "cpp"), "C#": ("c#", "csharp"),
    "C": ("c programming",), "Go": ("golang", "go"), "Rust": ("rust",),
    "Kotlin": ("kotlin",), "Swift": ("swift",), "PHP": ("php",), "Ruby": ("ruby",),
    "Scala": ("scala",), "R": ("r programming",), "SQL": ("sql",),
    "HTML": ("html", "html5"), "CSS": ("css", "css3"),
    # backend / frontend frameworks
    "FastAPI": ("fastapi",), "Django": ("django",), "Flask": ("flask",),
    "Spring Boot": ("spring boot", "springboot"), "Node.js": ("node.js", "nodejs", "node"),
    "Express": ("express.js", "express"), "React": ("react", "react.js", "reactjs"),
    "Next.js": ("next.js", "nextjs"), "Angular": ("angular",), "Vue.js": ("vue", "vue.js"),
    "REST APIs": ("rest api", "restful", "rest apis"), "GraphQL": ("graphql",),
    "Microservices": ("microservices", "microservice"),
    # AI / ML
    "Machine Learning": ("machine learning", "ml"), "Deep Learning": ("deep learning",),
    "LLMs": ("llm", "llms", "large language model", "large language models"),
    "Generative AI": ("generative ai", "genai", "gen ai"),
    "RAG": ("rag", "retrieval augmented generation", "retrieval-augmented generation"),
    "Prompt Engineering": ("prompt engineering",),
    "NLP": ("nlp", "natural language processing"),
    "Computer Vision": ("computer vision", "opencv"),
    "PyTorch": ("pytorch",), "TensorFlow": ("tensorflow",), "Keras": ("keras",),
    "scikit-learn": ("scikit-learn", "sklearn"), "Pandas": ("pandas",),
    "NumPy": ("numpy",), "LangChain": ("langchain",), "LangGraph": ("langgraph",),
    "Hugging Face": ("hugging face", "huggingface"),
    "Vector Databases": ("vector database", "vector databases", "pinecone", "chromadb", "faiss", "pgvector"),
    "Embeddings": ("embeddings", "embedding"), "AI Agents": ("ai agents", "ai agent", "agentic"),
    "MCP": ("mcp", "model context protocol"),
    "OpenAI API": ("openai api", "openai"), "Gemini API": ("gemini api", "gemini"),
    "Data Science": ("data science",), "Statistics": ("statistics", "statistical analysis"),
    # data
    "PostgreSQL": ("postgresql", "postgres"), "MySQL": ("mysql",),
    "MongoDB": ("mongodb", "mongo"), "Redis": ("redis",), "SQLite": ("sqlite",),
    "Kafka": ("kafka",), "Spark": ("apache spark", "spark"), "Airflow": ("airflow",),
    "ETL": ("etl",), "Power BI": ("power bi",), "Tableau": ("tableau",),
    "Excel": ("excel",),
    # cloud / devops / tools
    "AWS": ("aws", "amazon web services"), "Azure": ("azure",),
    "GCP": ("gcp", "google cloud"), "Docker": ("docker",),
    "Kubernetes": ("kubernetes", "k8s"), "CI/CD": ("ci/cd", "cicd"),
    "Git": ("git",), "GitHub": ("github",), "Linux": ("linux",),
    "Terraform": ("terraform",), "Jenkins": ("jenkins",),
    "Firebase": ("firebase",), "Supabase": ("supabase",),
    "Testing": ("unit testing", "pytest", "jest", "selenium", "testing"),
    "Agile": ("agile", "scrum"), "System Design": ("system design",),
    "Data Structures": ("data structures", "dsa", "algorithms"),
}

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_EDU_KEYWORDS = ("b.tech", "btech", "b.e.", "bachelor", "m.tech", "mtech", "master",
                 "mca", "bca", "bsc", "b.sc", "msc", "m.sc", "mba", "phd", "ph.d",
                 "university", "institute", "college")


class ResumeError(Exception):
    pass


def extract_text(filename: str, data: bytes) -> str:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        if not data.startswith(b"%PDF"):
            raise ResumeError("File does not look like a valid PDF.")
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
        except Exception as exc:
            raise ResumeError("Could not read text from this PDF.") from exc
    elif lower.endswith(".docx"):
        if not data.startswith(b"PK\x03\x04"):
            raise ResumeError("File does not look like a valid DOCX.")
        try:
            import docx
            doc = docx.Document(io.BytesIO(data))
            parts = [p.text for p in doc.paragraphs]
            for table in doc.tables:
                for row in table.rows:
                    parts.append(" | ".join(cell.text for cell in row.cells))
            text = "\n".join(parts)
        except Exception as exc:
            raise ResumeError("Could not read text from this DOCX.") from exc
    else:
        raise ResumeError("Only PDF and DOCX resumes are supported.")
    if len(text.strip()) < 40:
        raise ResumeError("No readable text found in this resume.")
    return text


def extract_skills(text: str) -> list[str]:
    low = text.lower()
    found = []
    for canonical, aliases in SKILL_TAXONOMY.items():
        for alias in aliases:
            # Word-ish boundaries that still allow c++, c#, node.js, ci/cd.
            pattern = r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])"
            if re.search(pattern, low):
                found.append(canonical)
                break
    return found


def _experience_years(text: str) -> float | None:
    low = text.lower()
    explicit = [float(m) for m in re.findall(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\b", low)]
    explicit = [y for y in explicit if 0 < y <= 40]
    if explicit:
        return max(explicit)
    # Fallback: sum of year ranges like 2021 - 2024 / 2022 - Present (capped).
    total = 0.0
    for start, end in re.findall(r"\b(20\d{2})\s*[-–—]\s*(20\d{2}|present|current)\b", low):
        end_year = 2026 if end in ("present", "current") else int(end)
        span = end_year - int(start)
        if 0 < span <= 15:
            total += span
    return min(total, 40.0) if total else None


def parse_profile(text: str) -> dict:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    email_match = _EMAIL_RE.search(text)
    name = None
    for line in lines[:5]:
        words = line.split()
        if (2 <= len(words) <= 4 and "@" not in line
                and all(w.replace(".", "").isalpha() for w in words)
                and not any(k in line.lower() for k in ("resume", "cv", "curriculum"))):
            name = line.title() if line.isupper() else line
            break
    education = []
    for line in lines:
        if any(k in line.lower() for k in _EDU_KEYWORDS) and len(line) < 160:
            if line not in education:
                education.append(line)
        if len(education) >= 4:
            break
    skills = extract_skills(text)
    exp = _experience_years(text)
    summary_bits = []
    if exp:
        summary_bits.append(f"{exp:g} years of experience")
    if skills:
        summary_bits.append("skills include " + ", ".join(skills[:8]))
    if education:
        summary_bits.append("education: " + education[0])
    return {
        "name": name,
        "email": email_match.group(0) if email_match else None,
        "skills": skills,
        "experience_years": exp,
        "education": education,
        "summary": ("Candidate with " + "; ".join(summary_bits) + ".") if summary_bits
                   else "Candidate profile parsed from resume.",
    }
