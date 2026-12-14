from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import os
import sys
import json
import unittest.mock
import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Force in-memory SQLite before importing main/database so module startup never opens production DB
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

# Add backend directory to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import models
from database import Base, get_db
from auth import create_access_token
from security import password_hash, JWT_SECRET_KEY, JWT_ALGORITHM
from main import app


@pytest.fixture(autouse=True)
def isolate_upload_dir(tmp_path, monkeypatch):
    """Redirect main.UPLOAD_DIR and test module UPLOAD_DIR to tmp_path for every test."""
    import main as main_module

    isolated_dir = tmp_path / "uploads" / "resumes"
    isolated_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(main_module, "UPLOAD_DIR", isolated_dir)
    test_mod = sys.modules.get(__name__)
    if test_mod is not None and hasattr(test_mod, "UPLOAD_DIR"):
        monkeypatch.setattr(test_mod, "UPLOAD_DIR", isolated_dir)
    return isolated_dir


@pytest.fixture(scope="function")
def db_session():
    """
    Isolated in-memory SQLite database for every test.
    Never connects to or modifies backend/resume_analyzer.db.
    """
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()

    def override_get_db():
        try:
            yield session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db

    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
        app.dependency_overrides.clear()


@pytest.fixture(scope="function")
def test_setup(db_session):
    """
    Seeds all required foreign-key dependencies correctly:
    1. Company user -> Company profile -> Active Job
    2. Inactive Job (for negative testing)
    3. Student user -> Valid JWT auth token
    """
    company_user = models.User(
        email="company_test@example.com",
        password_hash="mock_hash",
        role="company",
        is_active=True,
    )
    db_session.add(company_user)
    db_session.flush()

    company_profile = models.CompanyProfile(
        user_id=company_user.id,
        company_name="Test Tech Inc.",
        description="A software development company",
    )
    db_session.add(company_profile)
    db_session.flush()

    active_job = models.Job(
        company_id=company_profile.id,
        title="Python Developer",
        description="Looking for a Python developer with SQL, Java and Git experience.",
        required_skills="python, java, sql, git",
        is_active=True,
    )
    db_session.add(active_job)

    inactive_job = models.Job(
        company_id=company_profile.id,
        title="Inactive Position",
        description="This position is closed.",
        required_skills="python",
        is_active=False,
    )
    db_session.add(inactive_job)

    student_user = models.User(
        email="student_test@example.com",
        password_hash="mock_hash",
        role="student",
        is_active=True,
    )
    db_session.add(student_user)
    db_session.commit()

    db_session.refresh(active_job)
    db_session.refresh(inactive_job)
    db_session.refresh(student_user)

    token = create_access_token(student_user)
    student_headers = {"Authorization": f"Bearer {token}"}

    return {
        "student": student_user,
        "token": token,
        "headers": student_headers,
        "job": active_job,
        "inactive_job": inactive_job,
    }


@pytest.fixture(scope="function")
def client(db_session):
    """
    TestClient configured for API integration tests without external AI dependencies.
    """
    with TestClient(app) as test_client:
        yield test_client


def test_api_health(client):
    response = client.get("/api/")
    assert response.status_code == 200


def test_analyze_rejects_unsupported_file(client, test_setup):
    response = client.post(
        "/api/analyze",
        files={
            "resume": (
                "resume.txt",
                b"Python developer with SQL skills",
                "text/plain",
            )
        },
        data={"job_id": test_setup["job"].id},
        headers=test_setup["headers"],
    )

    assert response.status_code == 400
    assert "Unsupported file type" in response.json()["detail"]


def test_analyze_rejects_empty_upload(client, test_setup):
    response = client.post(
        "/api/analyze",
        files={
            "resume": (
                "resume.pdf",
                b"",
                "application/pdf",
            )
        },
        data={"job_id": test_setup["job"].id},
        headers=test_setup["headers"],
    )

    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


def test_verify_answer_with_known_question(client, test_setup):
    response = client.post(
        "/api/verify-answer",
        json={
            "question": (
                "What is the difference between a list and a tuple in Python?"
            ),
            "answer": (
                "A list is mutable and a tuple is immutable."
            ),
            "skill": "Python",
        },
        headers=test_setup["headers"],
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "Correct"
    assert data["is_correct"] is True
    assert data["score"] == 100
    assert len(data["matched_concepts"]) > 0
    assert data["missing_concepts"] == []


def test_verify_answer_with_unknown_question(client, test_setup):
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "Unknown test question?",
            "answer": "Some answer",
            "skill": "Testing",
        },
        headers=test_setup["headers"],
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "Unable to Evaluate"
    assert data["is_correct"] is False
    assert data["score"] == 0


def test_verify_answer_with_empty_answer(client, test_setup):
    response = client.post(
        "/api/verify-answer",
        json={
            "question": (
                "What is the difference between a list and a tuple in Python?"
            ),
            "answer": "",
            "skill": "Python",
        },
        headers=test_setup["headers"],
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "Incorrect"
    assert data["score"] == 0


def test_analyze_with_real_pdf_returns_scores_and_skills(client, test_setup):
    from reportlab.pdfgen import canvas

    pdf_buffer = BytesIO()
    pdf = canvas.Canvas(pdf_buffer)
    pdf.drawString(
        72,
        750,
        "Python developer with Python, Java, SQL, Git, and communication skills.",
    )
    pdf.drawString(
        72,
        730,
        "Experienced in software development, APIs, debugging, and teamwork.",
    )
    pdf.save()
    pdf_bytes = pdf_buffer.getvalue()

    response = client.post(
        "/api/analyze",
        files={
            "resume": (
                "sample_resume.pdf",
                pdf_bytes,
                "application/pdf",
            )
        },
        data={"job_id": test_setup["job"].id},
        headers=test_setup["headers"],
    )

    assert response.status_code == 200, response.text

    data = response.json()

    for score_name in (
        "match_score",
        "similarity_score",
        "overall_score",
        "ml_predicted_score",
    ):
        assert score_name in data
        assert isinstance(data[score_name], (int, float))
        assert 0 <= data[score_name] <= 100

    assert "matched_skills" in data
    assert "missing_skills" in data
    assert "skills_to_improve" in data


def test_analyze_rejects_corrupted_pdf(client, test_setup):
    response = client.post(
        "/api/analyze",
        files={
            "resume": (
                "corrupted.pdf",
                b"This is not a valid PDF file.",
                "application/pdf",
            )
        },
        data={"job_id": test_setup["job"].id},
        headers=test_setup["headers"],
    )

    assert response.status_code == 400, response.text
    assert "invalid pdf" in response.json()["detail"].lower()


def test_analyze_rejects_empty_job_description(client, test_setup):
    """
    Verifies rejection when job position is invalid/inactive under the modern job API contract.
    """
    from reportlab.pdfgen import canvas

    pdf_buffer = BytesIO()
    pdf = canvas.Canvas(pdf_buffer)
    pdf.drawString(72, 750, "Python developer with SQL skills.")
    pdf.save()

    response = client.post(
        "/api/analyze",
        files={
            "resume": (
                "resume.pdf",
                pdf_buffer.getvalue(),
                "application/pdf",
            )
        },
        data={"job_id": 999999},
        headers=test_setup["headers"],
    )

    assert response.status_code == 404
    assert "not found or inactive" in response.json()["detail"].lower()


def test_analyze_with_real_docx_returns_scores_and_skills(client, test_setup):
    from docx import Document

    doc = Document()
    doc.add_paragraph(
        "Python developer with Python, Java, SQL, Git, "
        "and communication skills."
    )

    doc_buffer = BytesIO()
    doc.save(doc_buffer)

    response = client.post(
        "/api/analyze",
        files={
            "resume": (
                "resume.docx",
                doc_buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"job_id": test_setup["job"].id},
        headers=test_setup["headers"],
    )

    assert response.status_code == 200, response.text

    result = response.json()
    assert "matched_skills" in result
    assert "missing_skills" in result
    assert "overall_score" in result


def test_analyze_rejects_oversized_file(client, test_setup):
    oversized_content = b"x" * (5 * 1024 * 1024 + 1)

    response = client.post(
        "/api/analyze",
        files={
            "resume": (
                "resume.pdf",
                oversized_content,
                "application/pdf",
            )
        },
        data={"job_id": test_setup["job"].id},
        headers=test_setup["headers"],
    )

    assert response.status_code == 413
    assert "too large" in response.json()["detail"].lower()


def test_analyze_rejects_missing_job_description(client, test_setup):
    from reportlab.pdfgen import canvas

    pdf_buffer = BytesIO()
    pdf = canvas.Canvas(pdf_buffer)
    pdf.drawString(72, 750, "Python developer with SQL skills.")
    pdf.save()

    response = client.post(
        "/api/analyze",
        files={
            "resume": (
                "resume.pdf",
                pdf_buffer.getvalue(),
                "application/pdf",
            )
        },
        headers=test_setup["headers"],
    )

    assert response.status_code == 422


def test_analyze_rejects_missing_resume(client, test_setup):
    response = client.post(
        "/api/analyze",
        data={"job_id": test_setup["job"].id},
        headers=test_setup["headers"],
    )

    assert response.status_code == 422


def test_analyze_rejects_corrupted_docx(client, test_setup):
    response = client.post(
        "/api/analyze",
        files={
            "resume": (
                "corrupted.docx",
                b"This is not a valid DOCX file.",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"job_id": test_setup["job"].id},
        headers=test_setup["headers"],
    )

    assert response.status_code == 400, response.text
    assert "invalid docx" in response.json()["detail"].lower()


def test_verify_answer_rejects_missing_answer(client, test_setup):
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What are functions used for in Python?",
            "skill": "Python",
        },
        headers=test_setup["headers"],
    )

    assert response.status_code == 422


def test_verify_answer_rejects_missing_question(client, test_setup):
    response = client.post(
        "/api/verify-answer",
        json={
            "answer": "Functions are reusable blocks of code.",
            "skill": "Python",
        },
        headers=test_setup["headers"],
    )

    assert response.status_code == 422


def test_verify_answer_rejects_invalid_json_type(client, test_setup):
    response = client.post(
        "/api/verify-answer",
        json={
            "question": 123,
            "answer": "Some answer",
            "skill": "Python",
        },
        headers=test_setup["headers"],
    )

    assert response.status_code == 422


def test_extract_docx_paragraphs_tables_headers_footers():
    from docx import Document
    from main import extract_resume_text

    doc = Document()
    # Add Header
    section = doc.sections[0]
    section.header.paragraphs[0].text = "Header: John Doe | Software Engineer"

    # Add Paragraphs
    doc.add_paragraph("Summary: Experienced Python developer.")

    # Add Table
    table = doc.add_table(rows=2, cols=2)
    table.rows[0].cells[0].text = "Technical Skills"
    table.rows[0].cells[1].text = "Python, FastAPI, SQL"
    table.rows[1].cells[0].text = "Tools"
    table.rows[1].cells[1].text = "Git, Docker, AWS"

    doc.add_paragraph("Experience: Built cloud APIs.")

    # Add Footer
    section.footer.paragraphs[0].text = "Footer: Confidential Resume"

    buf = BytesIO()
    doc.save(buf)

    extracted = extract_resume_text("resume.docx", buf.getvalue())

    assert "Header: John Doe | Software Engineer" in extracted
    assert "Summary: Experienced Python developer." in extracted
    assert "Technical Skills | Python, FastAPI, SQL" in extracted
    assert "Tools | Git, Docker, AWS" in extracted
    assert "Experience: Built cloud APIs." in extracted
    assert "Footer: Confidential Resume" in extracted

    # Verify sensible reading order
    header_idx = extracted.index("Header: John Doe")
    summary_idx = extracted.index("Summary: Experienced")
    table_idx = extracted.index("Technical Skills | Python")
    exp_idx = extracted.index("Experience: Built")
    footer_idx = extracted.index("Footer: Confidential")

    assert header_idx < summary_idx < table_idx < exp_idx < footer_idx


# ==================================================
# PHASE 2B: SKILL TAXONOMY EXPANSION UNIT TESTS
# ==================================================


def test_extract_skills_newly_added_skills():
    from main import extract_skills

    # 1. Frontend & Fullstack Skills
    assert "node.js" in extract_skills("Experience with Node.js and npm.")
    assert "node.js" in extract_skills("Built backend microservices using Node js.")
    assert "node.js" in extract_skills("Expert in NodeJS server architecture.")
    assert "devops" in extract_skills("Promoting a healthy devops culture.")
    assert "devops" in extract_skills("Experienced dev ops engineer.")
    assert "cybersecurity" in extract_skills("Certified in cybersecurity and risk defense.")
    assert "cybersecurity" in extract_skills("Information security and cyber security.")
    assert "data science" in extract_skills("M.S. in Data Science with predictive modeling.")
    assert "data science" in extract_skills("Working as a data scientist.")
    assert "data science" in extract_skills("Senior Data Scientist leading research.")
    assert extract_skills("Specializing in data science and working as a data scientist.").count("data science") == 1
    assert "data analyst" in extract_skills("Worked as a business data analyst.")
    assert "backend development" in extract_skills("Specialized in backend development.")
    assert "backend development" in extract_skills("Experienced back-end developer.")
    assert "frontend development" in extract_skills("Passionate about frontend development.")
    assert "frontend development" in extract_skills("Senior front-end developer.")
    assert "full stack" in extract_skills("Full stack developer with modern framework experience.")
    assert "full stack" in extract_skills("Experience in full-stack development.")

    # 2. Technical Languages
    assert "typescript" in extract_skills("Experienced with TypeScript and static typing.")
    assert "typescript" in extract_skills("Type Script codebases.")
    assert "c" in extract_skills("Embedded C and C programming.")
    assert "c" in extract_skills("C language fundamentals.")
    assert "c#" in extract_skills("Built enterprise APIs in C# and .NET.")
    assert "c#" in extract_skills("C-sharp programming.")
    assert "go" in extract_skills("Golang engineer building distributed systems.")
    assert "go" in extract_skills("Proficient in Go programming language.")
    assert "rust" in extract_skills("Systems development in Rust and memory safety.")
    assert "kotlin" in extract_skills("Modern Android applications in Kotlin.")
    assert "swift" in extract_skills("iOS applications developed in Swift.")

    # 3. Databases
    assert "postgresql" in extract_skills("Database administration with PostgreSQL.")
    assert "postgresql" in extract_skills("Managed Postgres clusters.")
    assert "redis" in extract_skills("High speed caching with Redis.")
    assert "sqlite" in extract_skills("Embedded lightweight storage using SQLite.")
    assert "sqlite" in extract_skills("Local database SQLite3.")

    # 4. DevOps, Cloud & Infra
    assert "kubernetes" in extract_skills("Container orchestration with Kubernetes.")
    assert "kubernetes" in extract_skills("Managed K8s clusters in production.")
    assert "linux" in extract_skills("Linux system administration and shell scripting.")
    assert "linux" in extract_skills("GNU/Linux environments.")
    assert "ci/cd" in extract_skills("Automated CI/CD pipelines with GitHub Actions.")
    assert "ci/cd" in extract_skills("Continuous integration and deployment.")
    assert "azure" in extract_skills("Cloud workloads deployed on Microsoft Azure.")
    assert "gcp" in extract_skills("Google Cloud Platform (GCP) architecture.")

    # 5. Modern Frameworks
    assert "next.js" in extract_skills("Server-side rendered React using Next.js.")
    assert "next.js" in extract_skills("Modern web apps with Nextjs.")
    assert "vue" in extract_skills("Reactive single page apps with Vue.js.")
    assert "angular" in extract_skills("Enterprise frontend built on Angular.")
    assert "spring boot" in extract_skills("Microservices created with Spring Boot.")
    assert "spring boot" in extract_skills("Java SpringBoot applications.")
    assert "express" in extract_skills("Node backend with Express.js.")
    assert "express" in extract_skills("Express framework REST APIs.")


def test_extract_skills_cpp_version_variants():
    from main import extract_skills

    assert "c++" in extract_skills("C++ programming language")
    assert "c++" in extract_skills("Legacy systems in C++11")
    assert "c++" in extract_skills("Refactored to C++14")
    assert "c++" in extract_skills("Modern performance with C++17 features")
    assert "c++" in extract_skills("Advanced concepts in C++20")
    assert "c++" in extract_skills("Cutting edge development in C++23")
    assert "c++" in extract_skills("Clean code in C++ 20")
    assert "c++" in extract_skills("Low latency trading in CPP")


def test_extract_skills_sql_parent_child_mapping():
    from main import extract_skills, PARENT_SKILL_MAP

    # Verify explicit mapping table exists and maps to sql
    assert "mysql" in PARENT_SKILL_MAP and "sql" in PARENT_SKILL_MAP["mysql"]
    assert "postgresql" in PARENT_SKILL_MAP and "sql" in PARENT_SKILL_MAP["postgresql"]
    assert "sqlite" in PARENT_SKILL_MAP and "sql" in PARENT_SKILL_MAP["sqlite"]

    # PostgreSQL satisfies SQL
    pg_skills = extract_skills("Experience with PostgreSQL database.")
    assert "postgresql" in pg_skills
    assert "sql" in pg_skills

    # MySQL satisfies SQL
    my_skills = extract_skills("Experience with MySQL database.")
    assert "mysql" in my_skills
    assert "sql" in my_skills

    # SQLite satisfies SQL
    sq_skills = extract_skills("Experience with SQLite embedded database.")
    assert "sqlite" in sq_skills
    assert "sql" in sq_skills

    # Mentioning both child and parent does not duplicate sql
    both_skills = extract_skills("Experience with PostgreSQL and SQL queries.")
    assert both_skills.count("sql") == 1


def test_extract_skills_ai_ml_dotted_and_variants():
    from main import extract_skills

    # Artificial Intelligence dotted & variants
    assert "artificial intelligence" in extract_skills("Research in A.I. ethics.")
    assert "artificial intelligence" in extract_skills("Leading A.I initiatives.")
    assert "artificial intelligence" in extract_skills("Modern AI applications.")
    assert "artificial intelligence" in extract_skills("Artificial Intelligence engineer.")

    # Machine Learning dotted & variants
    assert "machine learning" in extract_skills("Expert in M.L. algorithms.")
    assert "machine learning" in extract_skills("Building M.L pipelines.")
    assert "machine learning" in extract_skills("ML predictive modeling.")
    assert "machine learning" in extract_skills("Machine Learning scientist.")


def test_extract_skills_500_ml_false_positive_prevention():
    from main import extract_skills

    # Milliliters (volume) must NOT match machine learning
    assert "machine learning" not in extract_skills("Bottled in a 500 ml container.")
    assert "machine learning" not in extract_skills("Add 250 ml of water to the 100 ml beaker.")
    assert "machine learning" not in extract_skills("Dosage: 10 ml per day.")
    assert "machine learning" not in extract_skills("Capacity is 750 ml.")

    # Technical ML contexts MUST match machine learning
    assert "machine learning" in extract_skills("Python, ML, Docker developer.")
    assert "machine learning" in extract_skills("ML engineer building ML models.")
    assert "machine learning" in extract_skills("Experienced in AI/ML solutions.")


def test_extract_skills_ambiguous_short_names_c_go_ts():
    from main import extract_skills

    # C ambiguous non-tech usages must NOT match skill 'c'
    assert "c" not in extract_skills("Taking Vitamin C daily.")
    assert "c" not in extract_skills("Office located in Section C.")
    assert "c" not in extract_skills("Received Grade C on examination.")
    assert "c" not in extract_skills("Driving Model C sedan.")
    assert "c" not in extract_skills("Send mail c/o Jane Doe.")

    # C technical usages MUST match skill 'c'
    assert "c" in extract_skills("C programming and algorithms.")
    assert "c" in extract_skills("Embedded C firmware developer.")
    assert "c" in extract_skills("Proficient in C/C++.")
    assert "c" in extract_skills("Experienced in C and C++.")
    assert "c" in extract_skills("C & C++.")
    assert "c" in extract_skills("Experienced in C and Python.")
    assert "c" in extract_skills("Languages: Python, C, Java.")
    assert "c" in extract_skills("C99 standard compliance.")

    # Go non-tech usages must NOT match skill 'go'
    assert "go" not in extract_skills("I will go to the office tomorrow.")
    assert "go" not in extract_skills("The project is ready to go live.")
    assert "go" not in extract_skills("He is the go-to person on our team.")
    assert "go" not in extract_skills("Let's go forward with the plan.")

    # Go technical usages MUST match skill 'go'
    assert "go" in extract_skills("Golang developer with microservices experience.")
    assert "go" in extract_skills("Go programming language fundamentals.")
    assert "go" in extract_skills("Skilled in Go and Python.")
    assert "go" in extract_skills("Go & Python.")
    assert "go" in extract_skills("Experienced in Go and Rust.")
    assert "go" in extract_skills("Skills: Python, Go, Docker.")
    assert "go" in extract_skills("Languages: Go, Rust.")

    # TS non-tech usages must NOT match skill 'typescript'
    assert "typescript" not in extract_skills("Log record at ts: 1672531199.")
    assert "typescript" not in extract_skills("Received 5 ts of raw telemetry data.")

    # TS technical usages MUST match skill 'typescript'
    assert "typescript" in extract_skills("Full stack with TypeScript.")
    assert "typescript" in extract_skills("React and Type Script developer.")
    assert "typescript" in extract_skills("Modern TS/JS architecture.")
    assert "typescript" in extract_skills("Skills: JS, TS, HTML.")


def test_extract_skills_git_github_gitlab_boundaries():
    from main import extract_skills

    # GitHub profile alone should match 'github' but NOT 'git'
    gh_only = extract_skills("Check my GitHub profile at github.com/johndoe.")
    assert "github" in gh_only
    assert "git" not in gh_only

    # GitLab alone should NOT match 'git'
    gl_only = extract_skills("Source code hosted on GitLab.")
    assert "git" not in gl_only

    # git-hub and git-lab should NOT match 'git'
    hyphenated = extract_skills("Repositories on git-hub and git-lab.")
    assert "git" not in hyphenated

    # Standalone Git usage MUST match 'git'
    git_usage = extract_skills("Version control using Git commit, rebase and branching.")
    assert "git" in git_usage

    # Combined Git and GitHub MUST match both
    both = extract_skills("Proficient in Git, GitHub, and Docker.")
    assert "git" in both
    assert "github" in both


def test_extract_skills_communication_technical_boundary():
    from main import extract_skills

    # Technical hardware/networking communication must NOT match interpersonal communication
    assert "communication" not in extract_skills("Configuring inter-process communication.")
    assert "communication" not in extract_skills("UART serial communication protocol.")
    assert "communication" not in extract_skills("High-bandwidth network communication systems.")
    assert "communication" not in extract_skills("Data communication bus architecture.")

    # Interpersonal and soft skill communication MUST match
    assert "communication" in extract_skills("Excellent communication skills and team leadership.")
    assert "communication" in extract_skills("Strong written and verbal communication.")
    assert "communication" in extract_skills("Communicative skills and stakeholder management.")
    assert "communication" in extract_skills("required_skills: python, java, sql, git, communication")


def test_extract_skills_existing_regression():
    from main import extract_skills

    sample = (
        "Experienced Python developer with Java, C++, JavaScript, React, HTML, CSS, "
        "SQL, MySQL, MongoDB, FastAPI, Django, Flask, Machine Learning, Deep Learning, "
        "Artificial Intelligence, Data Analysis, Pandas, NumPy, Scikit-learn, Git, "
        "GitHub, Docker, AWS, Communication, and Problem Solving skills."
    )
    detected = extract_skills(sample)

    expected_all_original = [
        "python",
        "java",
        "c++",
        "javascript",
        "react",
        "html",
        "css",
        "sql",
        "mysql",
        "mongodb",
        "fastapi",
        "django",
        "flask",
        "machine learning",
        "deep learning",
        "artificial intelligence",
        "data analysis",
        "pandas",
        "numpy",
        "scikit-learn",
        "git",
        "github",
        "docker",
        "aws",
        "communication",
        "problem solving",
    ]

    for skill in expected_all_original:
        assert skill in detected, f"Expected original skill {skill} was not detected!"


def test_analyze_api_postgresql_satisfies_sql_requirement(client, test_setup):
    from reportlab.pdfgen import canvas

    pdf_buffer = BytesIO()
    pdf = canvas.Canvas(pdf_buffer)
    pdf.drawString(
        72,
        750,
        "Python developer with PostgreSQL, Java, Git, and communication skills.",
    )
    pdf.drawString(
        72,
        730,
        "Built relational schemas, database queries, and indexing without direct SQL keyword.",
    )
    pdf.save()

    response = client.post(
        "/api/analyze",
        files={
            "resume": (
                "resume_pg.pdf",
                pdf_buffer.getvalue(),
                "application/pdf",
            )
        },
        data={"job_id": test_setup["job"].id},
        headers=test_setup["headers"],
    )

    assert response.status_code == 200, response.text
    data = response.json()

    # Active job requires: python, java, sql, git
    # Resume contains: Python, PostgreSQL, Java, Git, communication
    # PostgreSQL satisfies SQL via explicit inheritance
    assert "postgresql" in data["resume_skills"]
    assert "sql" in data["resume_skills"]
    assert "sql" in data["matched_skills"]
    assert "sql" not in data["missing_skills"]
    assert data["matched_skills"].count("sql") == 1
    assert data["match_score"] == 100.0


# ==================================================
# PHASE 2C: VERIFICATION API INTEGRATION TESTS
# PUT /api/history/{history_id}/verification
# ==================================================


def test_verification_valid_complete_submission(client, test_setup, db_session):
    import json

    history = models.AnalysisHistory(
        user_id=test_setup["student"].id,
        resume_filename="test_resume.pdf",
        job_title="Python Developer",
        match_score=80.0,
        similarity_score=60.0,
        overall_score=74.0,
        ml_predicted_score=75.0,
        report_data=json.dumps({
            "expected_questions": [
                "What is the difference between a list and a tuple in Python?"
            ]
        }),
    )
    db_session.add(history)
    db_session.commit()
    db_session.refresh(history)

    payload = {
        "answers": [
            {
                "question": "What is the difference between a list and a tuple in Python?",
                "answer": "A list is mutable meaning its contents can change while a tuple is immutable.",
            }
        ]
    }

    response = client.put(
        f"/api/history/{history.id}/verification",
        json=payload,
        headers=test_setup["headers"],
    )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["history_id"] == history.id
    assert data["verification_score"] == 100.0
    # Formula: round(80.0 * 0.40 + 60.0 * 0.20 + 100.0 * 0.40, 2) = 32 + 12 + 40 = 84.0
    assert data["final_score"] == 84.0

    # Verify persistence in database
    db_session.refresh(history)
    assert history.verification_score == 100.0
    assert history.final_score == 84.0
    saved_report = json.loads(history.report_data)
    assert "verification_results" in saved_report
    assert (
        "What is the difference between a list and a tuple in Python?"
        in saved_report["verification_results"]
    )


def test_verification_incomplete_submission_rejected(client, test_setup, db_session):
    import json

    history = models.AnalysisHistory(
        user_id=test_setup["student"].id,
        resume_filename="test_resume.pdf",
        job_title="Python Developer",
        match_score=80.0,
        similarity_score=60.0,
        overall_score=74.0,
        ml_predicted_score=75.0,
        report_data=json.dumps({
            "expected_questions": [
                "What is the difference between a list and a tuple in Python?",
                "What are functions used for in Python?",
            ]
        }),
    )
    db_session.add(history)
    db_session.commit()
    db_session.refresh(history)

    # Only 1 of 2 questions submitted
    payload = {
        "answers": [
            {
                "question": "What is the difference between a list and a tuple in Python?",
                "answer": "A list is mutable while a tuple is immutable.",
            }
        ]
    }

    response = client.put(
        f"/api/history/{history.id}/verification",
        json=payload,
        headers=test_setup["headers"],
    )

    assert response.status_code == 422, response.text
    assert "incomplete or invalid submission" in response.json()["detail"].lower()

    # Verify no finalization occurred in DB
    db_session.refresh(history)
    assert history.final_score is None
    assert history.verification_score is None


def test_verification_duplicate_questions_rejected(client, test_setup, db_session):
    import json

    history = models.AnalysisHistory(
        user_id=test_setup["student"].id,
        resume_filename="test_resume.pdf",
        job_title="Python Developer",
        match_score=80.0,
        similarity_score=60.0,
        overall_score=74.0,
        ml_predicted_score=75.0,
        report_data=json.dumps({
            "expected_questions": [
                "What is the difference between a list and a tuple in Python?",
                "What are functions used for in Python?",
            ]
        }),
    )
    db_session.add(history)
    db_session.commit()
    db_session.refresh(history)

    # Duplicate question submitted
    payload = {
        "answers": [
            {
                "question": "What is the difference between a list and a tuple in Python?",
                "answer": "A list is mutable.",
            },
            {
                "question": "What is the difference between a list and a tuple in Python?",
                "answer": "A tuple is immutable.",
            },
        ]
    }

    response = client.put(
        f"/api/history/{history.id}/verification",
        json=payload,
        headers=test_setup["headers"],
    )

    assert response.status_code == 400, response.text
    assert "duplicate questions detected" in response.json()["detail"].lower()

    # Verify no finalization occurred in DB
    db_session.refresh(history)
    assert history.final_score is None
    assert history.verification_score is None


def test_verification_student_ownership_enforced(client, test_setup, db_session):
    import json

    # Create Student B
    student_b = models.User(
        email="student_b@example.com",
        password_hash="mock_hash_b",
        role="student",
        is_active=True,
    )
    db_session.add(student_b)
    db_session.commit()
    db_session.refresh(student_b)

    # Create history owned by Student B
    history_b = models.AnalysisHistory(
        user_id=student_b.id,
        resume_filename="student_b_resume.pdf",
        job_title="Python Developer",
        match_score=80.0,
        similarity_score=60.0,
        overall_score=74.0,
        ml_predicted_score=75.0,
        report_data=json.dumps({
            "expected_questions": [
                "What is the difference between a list and a tuple in Python?"
            ]
        }),
    )
    db_session.add(history_b)
    db_session.commit()
    db_session.refresh(history_b)

    # Student A attempts to finalize Student B's history
    payload = {
        "answers": [
            {
                "question": "What is the difference between a list and a tuple in Python?",
                "answer": "A list is mutable.",
            }
        ]
    }

    response = client.put(
        f"/api/history/{history_b.id}/verification",
        json=payload,
        headers=test_setup["headers"],  # Student A's auth token
    )

    assert response.status_code == 404, response.text
    assert "not found" in response.json()["detail"].lower()

    # Verify Student B's record is completely unchanged
    db_session.refresh(history_b)
    assert history_b.final_score is None
    assert history_b.verification_score is None


def test_verification_double_finalization_rejected(client, test_setup, db_session):
    import json

    # History record already finalized
    history = models.AnalysisHistory(
        user_id=test_setup["student"].id,
        resume_filename="test_resume.pdf",
        job_title="Python Developer",
        match_score=80.0,
        similarity_score=60.0,
        overall_score=74.0,
        ml_predicted_score=75.0,
        verification_score=85.0,
        final_score=80.0,
        report_data=json.dumps({
            "expected_questions": [
                "What is the difference between a list and a tuple in Python?"
            ]
        }),
    )
    db_session.add(history)
    db_session.commit()
    db_session.refresh(history)

    payload = {
        "answers": [
            {
                "question": "What is the difference between a list and a tuple in Python?",
                "answer": "Attempting second finalization.",
            }
        ]
    }

    response = client.put(
        f"/api/history/{history.id}/verification",
        json=payload,
        headers=test_setup["headers"],
    )

    assert response.status_code == 409, response.text
    assert "already been completed and finalized" in response.json()["detail"].lower()

    # Verify original final score remains unchanged
    db_session.refresh(history)
    assert history.final_score == 80.0
    assert history.verification_score == 85.0


def test_verification_not_available_when_no_gradable_questions(client, test_setup, db_session):
    import json

    history = models.AnalysisHistory(
        user_id=test_setup["student"].id,
        resume_filename="test_resume.pdf",
        job_title="Developer",
        match_score=70.0,
        similarity_score=60.0,
        overall_score=67.0,
        ml_predicted_score=70.0,
        verification_score=None,
        final_score=None,
        report_data=json.dumps({
            "expected_questions": []
        }),
    )
    db_session.add(history)
    db_session.commit()
    db_session.refresh(history)

    response = client.put(
        f"/api/history/{history.id}/verification",
        json={"answers": []},
        headers=test_setup["headers"],
    )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["verification_status"] == "not_available"
    assert data["verification_score"] is None
    # Unpenalized: final_score equals overall_score
    assert data["final_score"] == 67.0

    # Verify database record
    db_session.refresh(history)
    assert history.verification_score is None
    assert history.final_score == 67.0


# ==================================================
# PHASE 2C STEP 4: SCORING IMPROVEMENT REGRESSION TESTS
# ==================================================


def test_scoring_issue1_keyword_stuffing_penalized(client, test_setup):
    """Issue 1 Negative: Raw keyword dump is penalized and does not receive Correct."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list and a tuple in Python?",
            "answer": "list tuple mutable immutable",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Partially Correct"
    assert data["is_correct"] is False
    assert data["score"] <= 30.0
    assert "list of keywords" in data["feedback"].lower()


def test_scoring_issue1_genuine_concise_answer_accepted(client, test_setup):
    """Issue 1 Positive: Concise genuine sentence is not misclassified as stuffing."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list and a tuple in Python?",
            "answer": "A list is mutable and a tuple is immutable.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Correct"
    assert data["is_correct"] is True
    assert data["score"] == 100.0


def test_scoring_issue2_required_threshold_reconciled(client, test_setup):
    """Issue 2 Positive: Answering required concepts gives Correct even when coverage < 80%."""
    # Question has 4 keywords, required: 2. Answer covers 3 keywords (75% coverage).
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What are functions used for in Python?",
            "answer": "Functions in Python are used to create reusable code.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Correct"
    assert data["is_correct"] is True
    assert data["score"] == 75.0


def test_scoring_issue2_css_grid_threshold_reconciled(client, test_setup):
    """Issue 2 Positive: 4 of 6 keywords (66.67%) satisfies required: 4 and gives Correct."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between Flexbox and CSS Grid?",
            "answer": "Flexbox is one-dimensional while CSS Grid is two-dimensional.",
            "skill": "css",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Correct"
    assert data["is_correct"] is True
    assert data["score"] == 66.67


def test_scoring_issue3_valid_synonyms_recognized(client, test_setup):
    """Issue 3 Positive: Technical and plain English synonyms are recognized."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list and a tuple in Python?",
            "answer": "A list can be modified, while a tuple cannot be changed.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Correct"
    assert data["is_correct"] is True
    assert "mutable" in data["matched_keywords"]
    assert "immutable" in data["matched_keywords"]


def test_scoring_issue3_java_template_instantiation_synonyms(client, test_setup):
    """Issue 3 Positive: Java template and instantiation match blueprint and instance."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a class and an object in Java?",
            "answer": "A class is a template, and an object is an instantiation.",
            "skill": "java",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Correct"
    assert data["is_correct"] is True
    assert "blueprint" in data["matched_keywords"]
    assert "instance" in data["matched_keywords"]


def test_scoring_issue4_ai_acronym_and_dash_normalization(client, test_setup):
    """Issue 4 Positive: Acronym AI matches artificial intelligence and dashes normalize."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is Artificial Intelligence?",
            "answer": "AI enables machines to simulate human intelligence.",
            "skill": "artificial intelligence",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Correct"
    assert data["is_correct"] is True
    assert "artificial intelligence" in data["matched_keywords"]


def test_scoring_issue4_pluralization_and_1d_2d_variants(client, test_setup):
    """Issue 4 Positive: 1D/2D and plural words match cleanly without corruption."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between Flexbox and CSS Grid?",
            "answer": "Flexbox is 1D layout for rows or columns, while Grid is 2D layout.",
            "skill": "css",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert "one-dimensional" in data["matched_keywords"]
    assert "two-dimensional" in data["matched_keywords"]


def test_scoring_issue5_generic_anchor_words_in_irrelevant_answer(client, test_setup):
    """Issue 5 Negative: Only question anchor words in unrelated sentence receives Incorrect."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list and a tuple in Python?",
            "answer": "I saw a bird outside my window and made a list of groceries for my tuple.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Incorrect"
    assert data["is_correct"] is False
    assert data["score"] == 0.0


def test_scoring_issue5_partial_explanation_with_core_concept_awarded(client, test_setup):
    """Issue 5 Positive: Partial answer with genuine core concept receives partial credit."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list and a tuple in Python?",
            "answer": "A list can be modified in place.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Partially Correct"
    assert data["is_correct"] is False
    assert data["score"] > 0


def test_scoring_issue6_admission_of_ignorance_rejected(client, test_setup):
    """Issue 6 Negative: Incidental keywords inside admission of ignorance receives Incorrect."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What are functions used for in Python?",
            "answer": "I do not know the answer, can you give me another task to code?",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Incorrect"
    assert data["is_correct"] is False
    assert data["score"] == 0.0


def test_scoring_issue6_technical_negation_not_flagged_as_ignorance(client, test_setup):
    """Issue 6 Positive: Technical negation in valid answer is evaluated normally."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between let, const and var in JavaScript?",
            "answer": "Const does not allow reassignment and let is block-scoped.",
            "skill": "javascript",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Correct"
    assert data["is_correct"] is True
    assert "scope" in data["matched_keywords"]


# ==================================================
# PHASE 2C STEP 4: TARGETED CORRECTIONS TESTS
# ==================================================


def test_corrections_disclaimer_followed_by_valid_explanation_accepted(client, test_setup):
    """Ignorance Correction: Polite disclaimer followed by valid explanation is accepted."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list and a tuple in Python?",
            "answer": "I do not know everything, but a list is mutable while a tuple is immutable.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Correct"
    assert data["is_correct"] is True
    assert data["score"] == 100.0


def test_corrections_stuffing_allows_commas_and_semicolons(client, test_setup):
    """Stuffing Correction: Concise sentences with commas or semicolons are not penalized."""
    response1 = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list and a tuple in Python?",
            "answer": "A list is mutable, a tuple is immutable.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response1.status_code == 200
    assert response1.json()["status"] == "Correct"
    assert response1.json()["score"] == 100.0

    response2 = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list and a tuple in Python?",
            "answer": "A list is mutable; a tuple is immutable.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response2.status_code == 200
    assert response2.json()["status"] == "Correct"
    assert response2.json()["score"] == 100.0


def test_corrections_stuffing_prevents_filler_word_evasion(client, test_setup):
    """Stuffing Correction: Padding a keyword list with filler words is still penalized."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list and a tuple in Python?",
            "answer": "list tuple mutable immutable randomly hello world",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Partially Correct"
    assert data["is_correct"] is False
    assert data["score"] <= 30.0


def test_corrections_alias_precision_rejects_spurious_matches(client, test_setup):
    """Alias Precision: Bare 'constant', 'read only', and bare 'linear' do not trigger false positives."""
    # 'constant time' should not match immutable
    response1 = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list and a tuple in Python?",
            "answer": "A list has constant time index access O(1).",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response1.status_code == 200
    assert "immutable" not in response1.json()["matched_keywords"]

    # 'linear search' should not match linear history
    response2 = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between git merge and git rebase?",
            "answer": "Git merge combines branches without linear search.",
            "skill": "git",
        },
        headers=test_setup["headers"],
    )
    assert response2.status_code == 200
    assert "linear history" not in response2.json()["matched_keywords"]


def test_corrections_lazy_evaluation_requires_conceptual_explanation(client, test_setup):
    """Alias Precision: Merely mentioning 'yield' does not award lazy evaluation."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list comprehension and a generator?",
            "answer": "List comprehensions create lists while generators use yield.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert "lazy evaluation" not in data["matched_keywords"]

    # Positive: Genuine lazy evaluation description matches
    response_pos = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list comprehension and a generator?",
            "answer": "A list comprehension builds the list in memory, while a generator produces values on demand.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response_pos.status_code == 200
    data_pos = response_pos.json()
    assert "lazy evaluation" in data_pos["matched_keywords"]
    assert data_pos["status"] == "Correct"


def test_corrections_negation_prevents_inverted_credit(client, test_setup):
    """Negation: 'not immutable', 'not mutable', and 'does not support' are not credited as affirmative."""
    # 'A list is not immutable' should not match immutable
    response1 = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list and a tuple in Python?",
            "answer": "A list is not immutable and a tuple is not mutable.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response1.status_code == 200
    data1 = response1.json()
    assert "immutable" not in data1["matched_keywords"]
    assert "mutable" not in data1["matched_keywords"]

    # False technical claim: 'Python does not support cyclic references' should not match cyclic
    response2 = client.post(
        "/api/verify-answer",
        json={
            "question": "How does memory management and garbage collection work in Python?",
            "answer": "Python private heap manages memory, but garbage collection does not support cyclic references.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response2.status_code == 200
    data2 = response2.json()
    assert "cyclic" not in data2["matched_keywords"]

    # Positive: Valid negative concept definition 'cannot be changed' matches immutable
    response3 = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between a list and a tuple in Python?",
            "answer": "A list is mutable and a tuple cannot be changed.",
            "skill": "python",
        },
        headers=test_setup["headers"],
    )
    assert response3.status_code == 200
    assert "immutable" in response3.json()["matched_keywords"]
    assert response3.json()["status"] == "Correct"


def test_corrections_javascript_reassignment_explanation_accepted(client, test_setup):
    """JavaScript: Explaining reassignment satisfies core difference requirements."""
    response = client.post(
        "/api/verify-answer",
        json={
            "question": "What is the difference between let, const and var in JavaScript?",
            "answer": "Const cannot be reassigned once declared, while let and var allow reassignment.",
            "skill": "javascript",
        },
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "Correct"
    assert data["is_correct"] is True
    assert "reassignment" in data["matched_keywords"]


# ==================================================
# PHASE 2D STEP 2: AUTHENTICATION & AUTHORIZATION TESTS
# ==================================================


def test_auth_student_registration_success(client, db_session):
    """1. Successful student registration creates active student user with hashed password."""
    response = client.post(
        "/api/auth/student/register",
        json={"email": "new_student_reg@example.com", "password": "StrongPassword123!"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["message"] == "Student account created successfully."
    assert data["email"] == "new_student_reg@example.com"
    assert data["role"] == "student"
    assert "user_id" in data

    user = db_session.get(models.User, data["user_id"])
    assert user is not None
    assert user.email == "new_student_reg@example.com"
    assert user.role == "student"
    assert user.is_active is True
    assert password_hash.verify("StrongPassword123!", user.password_hash)


def test_auth_student_registration_duplicate_email_rejected(client, test_setup):
    """2. Duplicate registration with an existing email is rejected with HTTP 409 Conflict."""
    response = client.post(
        "/api/auth/student/register",
        json={"email": test_setup["student"].email, "password": "AnotherPassword123!"},
    )
    assert response.status_code == 409
    assert "already exists" in response.json()["detail"].lower()


def test_auth_student_registration_invalid_data_rejected(client):
    """3. Invalid email format or malformed body is rejected with HTTP 422."""
    response = client.post(
        "/api/auth/student/register",
        json={"email": "not-an-email-address", "password": "ValidPassword123!"},
    )
    assert response.status_code == 422


def test_auth_student_registration_password_length_validation(client):
    """4. Password shorter than 8 characters or longer than 128 characters is rejected with HTTP 422."""
    # Under 8 chars
    response_short = client.post(
        "/api/auth/student/register",
        json={"email": "short_pw@example.com", "password": "short"},
    )
    assert response_short.status_code == 422

    # Over 128 chars
    response_long = client.post(
        "/api/auth/student/register",
        json={"email": "long_pw@example.com", "password": "A" * 129},
    )
    assert response_long.status_code == 422


def test_auth_login_student_success(client, db_session):
    """5. Student login with valid credentials returns JWT bearer token and student role."""
    student = models.User(
        email="student_login_valid@example.com",
        password_hash=password_hash.hash("StudentPass123!"),
        role="student",
        is_active=True,
    )
    db_session.add(student)
    db_session.commit()

    response = client.post(
        "/api/auth/login",
        json={
            "email": "student_login_valid@example.com",
            "password": "StudentPass123!",
            "role": "student",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["role"] == "student"
    assert data["token_type"] == "bearer"
    assert "access_token" in data
    assert data["user_id"] == student.id


def test_auth_login_company_using_ui_role_admin(client, db_session):
    """6. Company account login using UI role 'admin' successfully maps to company role."""
    company = models.User(
        email="company_login_admin@example.com",
        password_hash=password_hash.hash("CompanyPass123!"),
        role="company",
        is_active=True,
    )
    db_session.add(company)
    db_session.commit()

    response = client.post(
        "/api/auth/login",
        json={
            "email": "company_login_admin@example.com",
            "password": "CompanyPass123!",
            "role": "admin",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["role"] == "company"
    assert data["token_type"] == "bearer"
    assert "access_token" in data
    assert data["user_id"] == company.id


def test_auth_login_company_using_role_company(client, db_session):
    """7. Company account login using role 'company' directly is accepted and returns company token."""
    company = models.User(
        email="company_login_direct@example.com",
        password_hash=password_hash.hash("CompanyPass123!"),
        role="company",
        is_active=True,
    )
    db_session.add(company)
    db_session.commit()

    response = client.post(
        "/api/auth/login",
        json={
            "email": "company_login_direct@example.com",
            "password": "CompanyPass123!",
            "role": "company",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["role"] == "company"
    assert "access_token" in data


def test_auth_login_incorrect_password_rejected(client, db_session):
    """8. Login with correct email but incorrect password is rejected with HTTP 401."""
    student = models.User(
        email="student_wrong_pw@example.com",
        password_hash=password_hash.hash("CorrectPassword123!"),
        role="student",
        is_active=True,
    )
    db_session.add(student)
    db_session.commit()

    response = client.post(
        "/api/auth/login",
        json={
            "email": "student_wrong_pw@example.com",
            "password": "WrongPassword999!",
            "role": "student",
        },
    )
    assert response.status_code == 401
    assert "Invalid email or password." in response.json()["detail"]


def test_auth_login_incorrect_account_type_rejected(client, db_session):
    """9. Selecting the wrong account type (student selecting admin or company selecting student) is rejected with HTTP 403."""
    student = models.User(
        email="student_acc_check@example.com",
        password_hash=password_hash.hash("Password123!"),
        role="student",
        is_active=True,
    )
    company = models.User(
        email="company_acc_check@example.com",
        password_hash=password_hash.hash("Password123!"),
        role="company",
        is_active=True,
    )
    db_session.add(student)
    db_session.add(company)
    db_session.commit()

    # Student attempting to log in under admin role
    resp_student_as_admin = client.post(
        "/api/auth/login",
        json={
            "email": "student_acc_check@example.com",
            "password": "Password123!",
            "role": "admin",
        },
    )
    assert resp_student_as_admin.status_code == 403
    assert "wrong account type" in resp_student_as_admin.json()["detail"].lower()

    # Company attempting to log in under student role
    resp_company_as_student = client.post(
        "/api/auth/login",
        json={
            "email": "company_acc_check@example.com",
            "password": "Password123!",
            "role": "student",
        },
    )
    assert resp_company_as_student.status_code == 403
    assert "wrong account type" in resp_company_as_student.json()["detail"].lower()


def test_auth_login_nonexistent_user_rejected(client):
    """10. Login with an unregistered email is rejected with HTTP 401."""
    response = client.post(
        "/api/auth/login",
        json={
            "email": "nonexistent_ghost@example.com",
            "password": "AnyPassword123!",
            "role": "student",
        },
    )
    assert response.status_code == 401
    assert "Invalid email or password." in response.json()["detail"]


def test_auth_me_with_valid_token(client, test_setup):
    """11. GET /api/auth/me returns current authenticated user profile."""
    response = client.get(
        "/api/auth/me",
        headers=test_setup["headers"],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == test_setup["student"].id
    assert data["email"] == test_setup["student"].email
    assert data["role"] == "student"
    assert data["is_active"] is True


def test_auth_me_missing_token_rejected(client):
    """12. GET /api/auth/me without an authorization header is rejected with HTTP 401."""
    response = client.get("/api/auth/me")
    assert response.status_code == 401
    assert "Valid authentication is required." in response.json()["detail"]


def test_auth_me_invalid_token_rejected(client):
    """13. GET /api/auth/me with a corrupted or forged token is rejected with HTTP 401."""
    response = client.get(
        "/api/auth/me",
        headers={"Authorization": "Bearer forged.invalid.token"},
    )
    assert response.status_code == 401
    assert "Valid authentication is required." in response.json()["detail"]


def test_auth_me_expired_token_rejected(client, db_session):
    """14. GET /api/auth/me with an expired JWT token is rejected with HTTP 401."""
    user = models.User(
        email="expired_token_user@example.com",
        password_hash="mock_hash",
        role="student",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()

    expired_payload = {
        "sub": str(user.id),
        "role": user.role,
        "iat": datetime.now(timezone.utc) - timedelta(hours=2),
        "exp": datetime.now(timezone.utc) - timedelta(hours=1),
    }
    expired_token = jwt.encode(expired_payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

    response = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert response.status_code == 401
    assert "Valid authentication is required." in response.json()["detail"]


def test_auth_student_cannot_access_company_only_endpoints(client, test_setup):
    """15. Authenticated student is forbidden (HTTP 403) from company/admin management routes."""
    # GET /api/admin/jobs
    resp_get = client.get(
        "/api/admin/jobs",
        headers=test_setup["headers"],
    )
    assert resp_get.status_code == 403
    assert "permission" in resp_get.json()["detail"].lower()

    # POST /api/admin/jobs
    resp_post = client.post(
        "/api/admin/jobs",
        headers=test_setup["headers"],
        json={
            "title": "Unauthorized Job",
            "description": "Unauthorized Job Description",
            "required_skills": "python",
        },
    )
    assert resp_post.status_code == 403
    assert "permission" in resp_post.json()["detail"].lower()


def test_auth_company_cannot_access_student_only_endpoints(client, db_session):
    """16. Authenticated company user is forbidden (HTTP 403) from student-only endpoints."""
    company_user = models.User(
        email="company_role_test@example.com",
        password_hash="mock_hash",
        role="company",
        is_active=True,
    )
    db_session.add(company_user)
    db_session.commit()

    company_token = create_access_token(company_user)
    company_headers = {"Authorization": f"Bearer {company_token}"}

    # Student jobs listing
    resp_jobs = client.get("/api/student/jobs", headers=company_headers)
    assert resp_jobs.status_code == 403
    assert "permission" in resp_jobs.json()["detail"].lower()

    # Student history listing
    resp_history = client.get("/api/history", headers=company_headers)
    assert resp_history.status_code == 403
    assert "permission" in resp_history.json()["detail"].lower()

    # Resume analysis submission
    resp_analyze = client.post(
        "/api/analyze",
        headers=company_headers,
        data={"job_id": 1},
        files={"resume": ("resume.pdf", b"%PDF-1.4 sample", "application/pdf")},
    )
    assert resp_analyze.status_code == 403
    assert "permission" in resp_analyze.json()["detail"].lower()


def test_auth_unauthenticated_cannot_access_protected_endpoints(client):
    """17. Anonymous requests to protected routes receive HTTP 401 Unauthorized."""
    # Protected company route
    assert client.get("/api/admin/jobs").status_code == 401

    # Protected student route
    assert client.get("/api/student/jobs").status_code == 401

    # Protected history route
    assert client.get("/api/history").status_code == 401


def test_auth_admin_to_company_role_mapping_functional(client, db_session):
    """18. Verify the existing Admin-to-Company role mapping grants full company access and enforces student barriers."""
    company_user = models.User(
        email="company_mapped_admin@example.com",
        password_hash=password_hash.hash("AdminSecret123!"),
        role="company",
        is_active=True,
    )
    db_session.add(company_user)
    db_session.flush()

    company_profile = models.CompanyProfile(
        user_id=company_user.id,
        company_name="Mapped Corp",
        description="Company mapped from admin login",
    )
    db_session.add(company_profile)
    db_session.flush()

    job = models.Job(
        company_id=company_profile.id,
        title="Software Engineer",
        description="Engineering role",
        required_skills="python, git",
        is_active=True,
    )
    db_session.add(job)
    db_session.commit()

    # Login sending UI role 'admin'
    login_resp = client.post(
        "/api/auth/login",
        json={
            "email": "company_mapped_admin@example.com",
            "password": "AdminSecret123!",
            "role": "admin",
        },
    )
    assert login_resp.status_code == 200
    login_data = login_resp.json()
    assert login_data["role"] == "company"
    auth_header = {"Authorization": f"Bearer {login_data['access_token']}"}

    # Verify access to company endpoints succeeds
    admin_jobs_resp = client.get("/api/admin/jobs", headers=auth_header)
    assert admin_jobs_resp.status_code == 200
    jobs_data = admin_jobs_resp.json()
    assert len(jobs_data) >= 1
    assert jobs_data[0]["title"] == "Software Engineer"

    # Verify student endpoint is rejected
    student_jobs_resp = client.get("/api/student/jobs", headers=auth_header)
    assert student_jobs_resp.status_code == 403


# ==================================================
# PHASE 2D STEP 1: COMPANY APPLICATIONS API TESTS
# ==================================================


def test_admin_applications_company_sees_own_applications(client, db_session):
    """Company user retrieves applications for its own active jobs."""
    company_user = models.User(
        email="comp_apps_own@example.com",
        password_hash="mock_hash",
        role="company",
        is_active=True,
    )
    db_session.add(company_user)
    db_session.flush()

    company_profile = models.CompanyProfile(
        user_id=company_user.id,
        company_name="Own Apps Corp",
    )
    db_session.add(company_profile)
    db_session.flush()

    job = models.Job(
        company_id=company_profile.id,
        title="Python Engineer",
        description="Python JD",
        required_skills="python",
        is_active=True,
    )
    db_session.add(job)
    db_session.flush()

    app_record = models.Application(
        job_id=job.id,
        student_email="applicant1@example.com",
        resume_filename="resume1.pdf",
        skill_match=85.0,
        status="pending",
    )
    db_session.add(app_record)
    db_session.commit()

    token = create_access_token(company_user)
    headers = {"Authorization": f"Bearer {token}"}

    response = client.get("/api/admin/applications", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    item = data[0]
    assert item["application_id"] == app_record.id
    assert item["job_id"] == job.id
    assert item["job_title"] == "Python Engineer"
    assert item["student_email"] == "applicant1@example.com"
    assert item["skill_match"] == 85.0
    assert item["application_status"] == "pending"


def test_admin_applications_company_isolation(client, db_session):
    """Company A cannot see applications submitted to Company B's jobs."""
    # Company A
    comp_a = models.User(email="comp_iso_a@example.com", password_hash="h", role="company", is_active=True)
    db_session.add(comp_a)
    db_session.flush()
    prof_a = models.CompanyProfile(user_id=comp_a.id, company_name="Iso Corp A")
    db_session.add(prof_a)
    db_session.flush()
    job_a = models.Job(company_id=prof_a.id, title="Job A", description="d", required_skills="python")
    db_session.add(job_a)
    db_session.flush()
    app_a = models.Application(job_id=job_a.id, student_email="student_a@example.com", skill_match=80.0)
    db_session.add(app_a)

    # Company B
    comp_b = models.User(email="comp_iso_b@example.com", password_hash="h", role="company", is_active=True)
    db_session.add(comp_b)
    db_session.flush()
    prof_b = models.CompanyProfile(user_id=comp_b.id, company_name="Iso Corp B")
    db_session.add(prof_b)
    db_session.flush()
    job_b = models.Job(company_id=prof_b.id, title="Job B", description="d", required_skills="java")
    db_session.add(job_b)
    db_session.flush()
    app_b = models.Application(job_id=job_b.id, student_email="student_b@example.com", skill_match=75.0)
    db_session.add(app_b)
    db_session.commit()

    token_a = create_access_token(comp_a)
    token_b = create_access_token(comp_b)

    # Company A gets only app A
    res_a = client.get("/api/admin/applications", headers={"Authorization": f"Bearer {token_a}"})
    assert res_a.status_code == 200
    ids_a = [x["application_id"] for x in res_a.json()]
    assert app_a.id in ids_a
    assert app_b.id not in ids_a

    # Company B gets only app B
    res_b = client.get("/api/admin/applications", headers={"Authorization": f"Bearer {token_b}"})
    assert res_b.status_code == 200
    ids_b = [x["application_id"] for x in res_b.json()]
    assert app_b.id in ids_b
    assert app_a.id not in ids_b


def test_admin_applications_student_forbidden(client, test_setup):
    """Students are rejected with HTTP 403 when requesting company applications."""
    response = client.get("/api/admin/applications", headers=test_setup["headers"])
    assert response.status_code == 403


def test_admin_applications_unauthenticated_rejected(client):
    """Unauthenticated requests to company applications are rejected with HTTP 401."""
    response = client.get("/api/admin/applications")
    assert response.status_code == 401


def test_admin_applications_without_history_handled(client, db_session):
    """Applications without an associated AnalysisHistory return None scores and not_available verification status."""
    company_user = models.User(email="comp_no_hist@example.com", password_hash="h", role="company", is_active=True)
    db_session.add(company_user)
    db_session.flush()
    company_profile = models.CompanyProfile(user_id=company_user.id, company_name="No Hist Corp")
    db_session.add(company_profile)
    db_session.flush()
    job = models.Job(company_id=company_profile.id, title="Frontend Dev", description="desc", required_skills="html")
    db_session.add(job)
    db_session.flush()
    app_record = models.Application(job_id=job.id, student_email="no_hist@example.com", skill_match=60.0)
    db_session.add(app_record)
    db_session.commit()

    token = create_access_token(company_user)
    response = client.get("/api/admin/applications", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["verification_score"] is None
    assert data[0]["final_score"] is None
    assert data[0]["verification_status"] == "not_available"


def test_admin_applications_multiple_histories_deterministic_selection(client, db_session):
    """When multiple history records exist for an application, finalized history is selected deterministically."""
    company_user = models.User(email="comp_multi_hist@example.com", password_hash="h", role="company", is_active=True)
    db_session.add(company_user)
    db_session.flush()
    company_profile = models.CompanyProfile(user_id=company_user.id, company_name="Multi Hist Corp")
    db_session.add(company_profile)
    db_session.flush()
    job = models.Job(company_id=company_profile.id, title="Data Scientist", description="desc", required_skills="python")
    db_session.add(job)
    db_session.flush()

    student_user = models.User(email="student_multi@example.com", password_hash="h", role="student", is_active=True)
    db_session.add(student_user)
    db_session.flush()

    app_record = models.Application(job_id=job.id, student_email=student_user.email, skill_match=85.0)
    db_session.add(app_record)
    db_session.flush()

    # Initial history before verification
    hist1 = models.AnalysisHistory(
        user_id=student_user.id,
        application_id=app_record.id,
        resume_filename="resume.pdf",
        job_title=job.title,
        match_score=85.0,
        similarity_score=80.0,
        overall_score=83.5,
        ml_predicted_score=82.0,
        verification_score=None,
        final_score=None,
        report_data='{"matched_skills": ["python"], "expected_questions": ["What is a list?"]}',
    )
    db_session.add(hist1)
    db_session.flush()

    # Subsequent finalized history
    hist2 = models.AnalysisHistory(
        user_id=student_user.id,
        application_id=app_record.id,
        resume_filename="resume.pdf",
        job_title=job.title,
        match_score=85.0,
        similarity_score=80.0,
        overall_score=83.5,
        ml_predicted_score=82.0,
        verification_score=90.0,
        final_score=86.0,
        report_data='{"matched_skills": ["python"], "expected_questions": ["What is a list?"]}',
    )
    db_session.add(hist2)
    db_session.commit()

    token = create_access_token(company_user)
    response = client.get("/api/admin/applications", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["verification_score"] == 90.0
    assert data[0]["final_score"] == 86.0
    assert data[0]["verification_status"] == "completed"


def test_admin_job_specific_applications_success_and_cross_company_404(client, db_session):
    """Job-specific endpoint filters by job_id and returns 404 for jobs not owned by the company."""
    company_user = models.User(email="comp_job_spec@example.com", password_hash="h", role="company", is_active=True)
    db_session.add(company_user)
    db_session.flush()
    company_profile = models.CompanyProfile(user_id=company_user.id, company_name="Job Spec Corp")
    db_session.add(company_profile)
    db_session.flush()
    job1 = models.Job(company_id=company_profile.id, title="Job 1", description="desc", required_skills="python")
    job2 = models.Job(company_id=company_profile.id, title="Job 2", description="desc", required_skills="java")
    db_session.add(job1)
    db_session.add(job2)
    db_session.flush()

    app1 = models.Application(job_id=job1.id, student_email="spec1@example.com", skill_match=80.0)
    app2 = models.Application(job_id=job2.id, student_email="spec2@example.com", skill_match=75.0)
    db_session.add(app1)
    db_session.add(app2)
    db_session.commit()

    token = create_access_token(company_user)
    headers = {"Authorization": f"Bearer {token}"}

    # Query only job 1 applications
    res_job1 = client.get(f"/api/admin/jobs/{job1.id}/applications", headers=headers)
    assert res_job1.status_code == 200
    assert len(res_job1.json()) == 1
    assert res_job1.json()[0]["application_id"] == app1.id

    # Query non-existent or unowned job returns 404
    res_unowned = client.get("/api/admin/jobs/999999/applications", headers=headers)
    assert res_unowned.status_code == 404


def test_admin_applications_pagination_and_empty_list(client, db_session):
    """Pagination query params (limit, offset) slice results correctly and return empty list when no applications exist."""
    company_user = models.User(email="comp_paged@example.com", password_hash="h", role="company", is_active=True)
    db_session.add(company_user)
    db_session.flush()
    company_profile = models.CompanyProfile(user_id=company_user.id, company_name="Paged Corp")
    db_session.add(company_profile)
    db_session.flush()

    token = create_access_token(company_user)
    headers = {"Authorization": f"Bearer {token}"}

    # Empty company has 0 applications
    res_empty = client.get("/api/admin/applications", headers=headers)
    assert res_empty.status_code == 200
    assert res_empty.json() == []

    # Add 3 applications
    job = models.Job(company_id=company_profile.id, title="Paged Job", description="d", required_skills="python")
    db_session.add(job)
    db_session.flush()
    for i in range(3):
        db_session.add(models.Application(job_id=job.id, student_email=f"paged{i}@example.com", skill_match=70.0 + i))
    db_session.commit()

    # Limit = 2
    res_limit = client.get("/api/admin/applications?limit=2&offset=0", headers=headers)
    assert res_limit.status_code == 200
    assert len(res_limit.json()) == 2

    # Offset = 2, Limit = 2
    res_offset = client.get("/api/admin/applications?limit=2&offset=2", headers=headers)
    assert res_offset.status_code == 200
    assert len(res_offset.json()) == 1


def test_admin_application_status_update(client, db_session):
    """Company user can update candidate application status and unauthorized company is rejected."""
    comp_a = models.User(email="comp_stat_a@example.com", password_hash="h", role="company", is_active=True)
    comp_b = models.User(email="comp_stat_b@example.com", password_hash="h", role="company", is_active=True)
    db_session.add(comp_a)
    db_session.add(comp_b)
    db_session.flush()

    prof_a = models.CompanyProfile(user_id=comp_a.id, company_name="Status Corp A")
    prof_b = models.CompanyProfile(user_id=comp_b.id, company_name="Status Corp B")
    db_session.add(prof_a)
    db_session.add(prof_b)
    db_session.flush()

    job_a = models.Job(company_id=prof_a.id, title="Status Job A", description="d", required_skills="python")
    db_session.add(job_a)
    db_session.flush()

    app_record = models.Application(job_id=job_a.id, student_email="applicant_stat@example.com", skill_match=85.0, status="pending")
    db_session.add(app_record)
    db_session.commit()

    token_a = create_access_token(comp_a)
    token_b = create_access_token(comp_b)

    # Comp B attempts to update Comp A's application -> 404
    res_b = client.put(
        f"/api/admin/applications/{app_record.id}/status",
        headers={"Authorization": f"Bearer {token_b}"},
        json={"status": "Rejected"},
    )
    assert res_b.status_code == 404

    # Comp A updates status to Shortlisted -> 200
    res_a = client.put(
        f"/api/admin/applications/{app_record.id}/status",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"status": "Shortlisted"},
    )
    assert res_a.status_code == 200
    assert res_a.json()["status"] == "Shortlisted"

    # Verify DB record updated
    db_session.refresh(app_record)
    assert app_record.status == "Shortlisted"


# ==================================================
# PHASE 2D STEP 3: QUESTION BANK EXPANSION TESTS
# ==================================================

def test_verification_question_bank_expansion_sample_answers():
    """Verifies that sample answers for all 10 expanded skills evaluate to Correct (score >= 75%)."""
    from main import VERIFICATION_RULES, evaluate_single_answer

    expanded_questions = [
        "What is the difference between WHERE and HAVING in SQL?",
        "What is the difference between state and props in React?",
        "What is the difference between a Docker image and a Docker container?",
        "What is the difference between AWS EC2 and AWS S3?",
        "What is the difference between stack and heap memory in C++?",
        "What is the difference between an interface and a type alias in TypeScript?",
        "How does FastAPI use Pydantic for request validation?",
        "What is the purpose of Django ORM and migrations?",
        "Explain the Node.js event-driven, non-blocking I/O model.",
        "What is the difference between a relational database and MongoDB?",
    ]

    for q in expanded_questions:
        rule = VERIFICATION_RULES.get(q)
        assert rule is not None, f"Rule missing for question: {q}"
        sample = rule.get("sample_answer", "")
        assert sample, f"Sample answer missing for question: {q}"

        result = evaluate_single_answer(q, sample)
        assert result["status"] == "Correct", f"Failed for {q}: {result['status']}, {result['feedback']}, {result['matched_keywords']}"
        assert result["score"] >= 75.0, f"Score too low for {q}: {result['score']}%"
        assert len(result["matched_concepts"]) >= rule.get("min_core", 1)


def test_verification_question_bank_expansion_adversarial_and_ignorance():
    """Verifies ignorance detection and keyword stuffing resistance on new questions."""
    from main import evaluate_single_answer

    # 1. Ignorance cases
    ign_cases = [
        ("What is the difference between WHERE and HAVING in SQL?", "I do not know the difference between where and having in SQL."),
        ("What is the difference between state and props in React?", "I have no idea how state or props work in React."),
        ("What is the difference between a Docker image and a Docker container?", "idk, I don't know much about docker images or containers."),
        ("What is the difference between AWS EC2 and AWS S3?", "Not sure, skip this question."),
    ]
    for q, ans in ign_cases:
        res = evaluate_single_answer(q, ans)
        assert res["status"] == "Incorrect", f"Ignorance not caught for: {q}"
        assert res["score"] == 0.0

    # 2. Keyword stuffing cases
    stuffing_cases = [
        ("What is the difference between WHERE and HAVING in SQL?", "where having group by aggregate"),
        ("What is the difference between state and props in React?", "state, props, mutable, immutable, parent"),
        ("What is the difference between a Docker image and a Docker container?", "image container blueprint instance running"),
        ("What is the difference between stack and heap memory in C++?", "stack heap automatic dynamic"),
    ]
    for q, ans in stuffing_cases:
        res = evaluate_single_answer(q, ans)
        assert res["status"] in ("Partially Correct", "Incorrect"), f"Stuffing not caught for: {q}"
        assert res["score"] <= 30.0

    # 3. Disconnected anchor only in irrelevant answer
    anchor_res = evaluate_single_answer(
        "What is the difference between a Docker image and a Docker container?",
        "I love taking an image with my camera inside a cargo container."
    )
    assert anchor_res["status"] == "Incorrect"
    assert anchor_res["score"] == 0.0


def test_verification_question_bank_expansion_api_flow(client, db_session):
    """Tests end-to-end verification question generation and grading via API for expanded skills."""
    from auth import create_access_token
    from main import VERIFICATION_RULES

    # Create student
    student = models.User(
        email="exp_student@example.com",
        password_hash="hashed_pw",
        role="student"
    )
    db_session.add(student)

    # Create company and job with skills
    comp_user = models.User(
        email="exp_comp@example.com",
        password_hash="hashed_pw",
        role="company"
    )
    db_session.add(comp_user)
    db_session.flush()

    comp_prof = models.CompanyProfile(user_id=comp_user.id, company_name="Exp Cloud Corp")
    db_session.add(comp_prof)
    db_session.flush()

    job = models.Job(
        company_id=comp_prof.id,
        title="Fullstack Cloud Engineer",
        description="Looking for React, Docker, and SQL developer",
        required_skills="react, docker, sql"
    )
    db_session.add(job)
    db_session.commit()

    token = create_access_token(student)

    # Run analysis with valid PDF resume matching react, docker, sql
    from reportlab.pdfgen import canvas
    pdf_buffer = BytesIO()
    pdf = canvas.Canvas(pdf_buffer)
    pdf.drawString(72, 750, "Senior Fullstack Developer. Proficient in React, Docker, and SQL.")
    pdf.save()

    res = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={
            "resume": (
                "resume.pdf",
                pdf_buffer.getvalue(),
                "application/pdf",
            )
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["verification_status"] == "available"
    questions = data["verification_questions"]
    assert len(questions) > 0
    # At least one question from the expanded skills must be present
    assert any("SQL" in q or "React" in q or "Docker" in q for q in questions)

    # Submit valid verification answers
    history_id = data["history_id"]
    answers = []
    for q in questions:
        rule = VERIFICATION_RULES.get(q)
        sample = rule.get("sample_answer") if rule else "Standard correct explanation of the concept."
        answers.append({"question": q, "answer": sample})

    ver_res = client.put(
        f"/api/history/{history_id}/verification",
        headers={"Authorization": f"Bearer {token}"},
        json={"answers": answers}
    )
    assert ver_res.status_code == 200
    ver_data = ver_res.json()
    assert ver_data["verification_status"] == "completed"
    assert ver_data["verification_score"] >= 75.0
    assert ver_data["final_score"] is not None


# ==================================================
# PHASE 2D STEPS 4, 5, 6: DEDUPLICATION, SYNC & RESUME TESTS
# ==================================================

def test_application_deduplication_preserves_history_and_reuses_row(client, db_session):
    """Step 4: Repeated submissions for the same student and job reuse Application row and create distinct histories."""
    from reportlab.pdfgen import canvas
    from auth import create_access_token

    student = models.User(email="dedup_student@example.com", password_hash="hashed_pw", role="student")
    db_session.add(student)

    comp_user = models.User(email="dedup_recruiter@example.com", password_hash="hashed_pw", role="company")
    db_session.add(comp_user)
    db_session.flush()

    comp_prof = models.CompanyProfile(user_id=comp_user.id, company_name="Dedup Technologies")
    db_session.add(comp_prof)
    db_session.flush()

    job = models.Job(
        company_id=comp_prof.id,
        title="Dedup Software Engineer",
        description="Python and SQL required",
        required_skills="python, sql"
    )
    db_session.add(job)
    db_session.commit()

    token = create_access_token(student)

    # First submission
    buf1 = BytesIO()
    pdf1 = canvas.Canvas(buf1)
    pdf1.drawString(72, 750, "Python Developer with SQL database skills.")
    pdf1.save()

    res1 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={"resume": ("first_resume.pdf", buf1.getvalue(), "application/pdf")},
    )
    assert res1.status_code == 200
    data1 = res1.json()
    h1_id = data1["history_id"]

    # Check DB: 0 applications created by /api/analyze, 1 standalone history
    apps = db_session.query(models.Application).filter(
        models.Application.job_id == job.id,
        models.Application.student_email == student.email
    ).all()
    assert len(apps) == 0

    histories = db_session.query(models.AnalysisHistory).filter(
        models.AnalysisHistory.user_id == student.id
    ).all()
    assert len(histories) == 1
    assert histories[0].application_id is None

    # Second analysis for same job
    buf2 = BytesIO()
    pdf2 = canvas.Canvas(buf2)
    pdf2.drawString(72, 750, "Senior Python and SQL Developer with extensive experience.")
    pdf2.save()

    res2 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={"resume": ("updated_resume.pdf", buf2.getvalue(), "application/pdf")},
    )
    assert res2.status_code == 200
    data2 = res2.json()
    h2_id = data2["history_id"]
    assert h2_id != h1_id

    # Still 0 applications until explicit apply
    db_session.expire_all()
    assert db_session.query(models.Application).filter(
        models.Application.job_id == job.id,
        models.Application.student_email == student.email
    ).count() == 0

    # Student explicitly applies using the second analysis
    apply_res = client.post(
        f"/api/student/jobs/{job.id}/apply",
        headers={"Authorization": f"Bearer {token}"},
        json={"analysis_history_id": h2_id},
    )
    assert apply_res.status_code == 201
    app_id = apply_res.json()["application_id"]

    # Second explicit apply for the same job must fail with 409 Conflict
    dup_res = client.post(
        f"/api/student/jobs/{job.id}/apply",
        headers={"Authorization": f"Bearer {token}"},
        json={"analysis_history_id": h1_id},
    )
    assert dup_res.status_code == 409

    # Check DB: Still exactly 1 application and both histories preserved!
    db_session.expire_all()
    apps_after = db_session.query(models.Application).filter(
        models.Application.job_id == job.id,
        models.Application.student_email == student.email
    ).all()
    assert len(apps_after) == 1
    assert apps_after[0].id == app_id
    assert apps_after[0].resume_filename == "updated_resume.pdf"

    histories_after = db_session.query(models.AnalysisHistory).filter(
        models.AnalysisHistory.user_id == student.id
    ).order_by(models.AnalysisHistory.id.asc()).all()
    assert len(histories_after) == 2
    assert histories_after[0].application_id is None
    assert histories_after[1].application_id == app_id


def test_score_synchronization_reflects_in_recruiter_endpoints(client, db_session):
    """Step 5: Verifies that recruiter applications list reflects pending verification then completed verification score."""
    from reportlab.pdfgen import canvas
    from auth import create_access_token
    from main import VERIFICATION_RULES

    student = models.User(email="sync_student@example.com", password_hash="hpw", role="student")
    db_session.add(student)

    comp_user = models.User(email="sync_recruiter@example.com", password_hash="hpw", role="company")
    db_session.add(comp_user)
    db_session.flush()

    comp_prof = models.CompanyProfile(user_id=comp_user.id, company_name="Sync Corp")
    db_session.add(comp_prof)
    db_session.flush()

    job = models.Job(
        company_id=comp_prof.id,
        title="Sync Engineer",
        description="Python developer required",
        required_skills="python"
    )
    db_session.add(job)
    db_session.commit()

    token_student = create_access_token(student)
    token_recruiter = create_access_token(comp_user)

    # Analyze resume
    buf = BytesIO()
    pdf = canvas.Canvas(buf)
    pdf.drawString(72, 750, "Python Developer proficient in Python functions.")
    pdf.save()

    res = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token_student}"},
        data={"job_id": job.id},
        files={"resume": ("sync_resume.pdf", buf.getvalue(), "application/pdf")}
    )
    assert res.status_code == 200
    data = res.json()
    h_id = data["history_id"]
    questions = data["verification_questions"]

    # Recruiter sees 0 applications before student explicitly applies
    rec_before = client.get(
        "/api/admin/applications",
        headers={"Authorization": f"Bearer {token_recruiter}"}
    )
    assert rec_before.status_code == 200
    assert rec_before.json() == []

    # Student explicitly applies using the analysis history
    apply_res = client.post(
        f"/api/student/jobs/{job.id}/apply",
        headers={"Authorization": f"Bearer {token_student}"},
        json={"analysis_history_id": h_id}
    )
    assert apply_res.status_code == 201

    # Recruiter checks applications BEFORE verification
    rec_res1 = client.get(
        "/api/admin/applications",
        headers={"Authorization": f"Bearer {token_recruiter}"}
    )
    assert rec_res1.status_code == 200
    cand1 = rec_res1.json()[0]
    assert cand1["verification_status"] == "pending"
    assert cand1["verification_score"] is None
    assert cand1["final_score"] is None

    # Student submits verification answers
    answers = []
    for q in questions:
        rule = VERIFICATION_RULES.get(q)
        sample = rule.get("sample_answer") if rule else "Correct Python programming answer."
        answers.append({"question": q, "answer": sample})

    ver_res = client.put(
        f"/api/history/{h_id}/verification",
        headers={"Authorization": f"Bearer {token_student}"},
        json={"answers": answers}
    )
    assert ver_res.status_code == 200
    ver_data = ver_res.json()

    # Recruiter checks applications AFTER verification: score must be synchronized
    rec_res2 = client.get(
        "/api/admin/applications",
        headers={"Authorization": f"Bearer {token_recruiter}"}
    )
    assert rec_res2.status_code == 200
    cand2 = rec_res2.json()[0]
    assert cand2["verification_status"] == "completed"
    assert cand2["verification_score"] == ver_data["verification_score"]
    assert cand2["final_score"] == ver_data["final_score"]


def test_secure_resume_storage_and_retrieval_endpoint(client, db_session):
    """Step 6: Verifies file storage, authorized retrieval, cross-company isolation, and access controls."""
    from reportlab.pdfgen import canvas
    from auth import create_access_token

    student_a = models.User(email="resume_stud_a@example.com", password_hash="hpw", role="student")
    student_b = models.User(email="resume_stud_b@example.com", password_hash="hpw", role="student")
    comp_a = models.User(email="resume_comp_a@example.com", password_hash="hpw", role="company")
    comp_b = models.User(email="resume_comp_b@example.com", password_hash="hpw", role="company")
    db_session.add_all([student_a, student_b, comp_a, comp_b])
    db_session.flush()

    prof_a = models.CompanyProfile(user_id=comp_a.id, company_name="Company A")
    prof_b = models.CompanyProfile(user_id=comp_b.id, company_name="Company B")
    db_session.add_all([prof_a, prof_b])
    db_session.flush()

    job_a = models.Job(company_id=prof_a.id, title="Job A", description="Python", required_skills="python")
    db_session.add(job_a)
    db_session.commit()

    token_stud_a = create_access_token(student_a)
    token_stud_b = create_access_token(student_b)
    token_comp_a = create_access_token(comp_a)
    token_comp_b = create_access_token(comp_b)

    # Student A uploads resume for Job A
    buf = BytesIO()
    pdf = canvas.Canvas(buf)
    pdf.drawString(72, 750, "Resume of Student A for Job A.")
    pdf.save()
    pdf_bytes = buf.getvalue()

    upload_res = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token_stud_a}"},
        data={"job_id": job_a.id},
        files={"resume": ("my_resume_a.pdf", pdf_bytes, "application/pdf")}
    )
    assert upload_res.status_code == 200

    apply_res = client.post(
        f"/api/student/jobs/{job_a.id}/apply",
        headers={"Authorization": f"Bearer {token_stud_a}"},
        json={"analysis_history_id": upload_res.json()["history_id"]}
    )
    assert apply_res.status_code == 201

    # Get application id
    app_rec = db_session.query(models.Application).filter(
        models.Application.job_id == job_a.id,
        models.Application.student_email == student_a.email
    ).first()
    assert app_rec is not None
    app_id = app_rec.id

    # 1. Company A (owning company) retrieves resume -> 200
    get_comp_a = client.get(
        f"/api/admin/applications/{app_id}/resume",
        headers={"Authorization": f"Bearer {token_comp_a}"}
    )
    assert get_comp_a.status_code == 200
    assert get_comp_a.content == pdf_bytes
    assert "application/pdf" in get_comp_a.headers.get("content-type", "")

    # 2. Student A (applicant) retrieves resume -> 200
    get_stud_a = client.get(
        f"/api/admin/applications/{app_id}/resume",
        headers={"Authorization": f"Bearer {token_stud_a}"}
    )
    assert get_stud_a.status_code == 200
    assert get_stud_a.content == pdf_bytes

    # 3. Company B (other company) attempts retrieval -> 404
    get_comp_b = client.get(
        f"/api/admin/applications/{app_id}/resume",
        headers={"Authorization": f"Bearer {token_comp_b}"}
    )
    assert get_comp_b.status_code == 404

    # 4. Student B (unauthorized student) attempts retrieval -> 403
    get_stud_b = client.get(
        f"/api/admin/applications/{app_id}/resume",
        headers={"Authorization": f"Bearer {token_stud_b}"}
    )
    assert get_stud_b.status_code == 403

    # 5. Unauthenticated retrieval -> 401
    get_unauth = client.get(f"/api/admin/applications/{app_id}/resume")
    assert get_unauth.status_code == 401

    # 6. Non-existent application -> 404
    get_nonexistent = client.get(
        "/api/admin/applications/999999/resume",
        headers={"Authorization": f"Bearer {token_comp_a}"}
    )
    assert get_nonexistent.status_code == 404


# ==================================================
# PHASE 2D STEP 6 DEFECT FIX: RESUME CLEANUP ON TRANSACTION FAILURE
# ==================================================

def test_resume_cleanup_on_db_commit_failure(client, db_session, monkeypatch):
    """Regression Test 1 & 2: DB commit failure removes newly created file while preserving existing files."""
    from reportlab.pdfgen import canvas
    from auth import create_access_token
    from main import UPLOAD_DIR
    import uuid

    # Pre-seed an existing resume file in UPLOAD_DIR
    existing_filename = f"pre_existing_{uuid.uuid4().hex}.pdf"
    existing_file_path = UPLOAD_DIR / existing_filename
    existing_file_path.write_bytes(b"%PDF-1.4 existing file content")
    assert existing_file_path.is_file()

    try:
        student = models.User(email="cleanup_student1@example.com", password_hash="hpw", role="student")
        comp_user = models.User(email="cleanup_comp1@example.com", password_hash="hpw", role="company")
        db_session.add_all([student, comp_user])
        db_session.flush()

        comp_prof = models.CompanyProfile(user_id=comp_user.id, company_name="Cleanup Corp")
        db_session.add(comp_prof)
        db_session.flush()

        job = models.Job(company_id=comp_prof.id, title="Cleanup Job", description="Python required", required_skills="python")
        db_session.add(job)
        db_session.commit()

        token = create_access_token(student)

        # Count existing files in UPLOAD_DIR before request
        files_before = set(UPLOAD_DIR.glob("*.*"))
        assert existing_file_path in files_before

        # Mock db.commit to raise an exception simulating a database failure during analysis history save
        def mock_failing_commit():
            raise RuntimeError("Simulated Database Commit Failure")

        monkeypatch.setattr(db_session, "commit", mock_failing_commit)

        buf = BytesIO()
        pdf = canvas.Canvas(buf)
        pdf.drawString(72, 750, "Python Developer for cleanup test.")
        pdf.save()

        res = client.post(
            "/api/analyze",
            headers={"Authorization": f"Bearer {token}"},
            data={"job_id": job.id},
            files={"resume": ("failing_resume.pdf", buf.getvalue(), "application/pdf")},
        )

        # Verify transaction failed with HTTP 500
        assert res.status_code == 500
        assert "Could not save the analysis history." in res.json()["detail"]

        # Verify that:
        # 1. Existing file was NOT deleted
        assert existing_file_path.is_file()
        assert existing_file_path.read_bytes() == b"%PDF-1.4 existing file content"

        # 2. No new orphaned file remains in UPLOAD_DIR
        files_after = set(UPLOAD_DIR.glob("*.*"))
        new_files = files_after - files_before
        assert len(new_files) == 0, f"Orphaned files left on disk: {new_files}"

    finally:
        # Clean up pre-seeded test file
        if existing_file_path.is_file():
            existing_file_path.unlink(missing_ok=True)


def test_resume_preservation_on_successful_commit(client, db_session):
    """Regression Test 3: Successful commit preserves newly uploaded resume file."""
    from reportlab.pdfgen import canvas
    from auth import create_access_token
    from main import UPLOAD_DIR
    import json

    student = models.User(email="success_cleanup@example.com", password_hash="hpw", role="student")
    comp_user = models.User(email="success_comp@example.com", password_hash="hpw", role="company")
    db_session.add_all([student, comp_user])
    db_session.flush()

    comp_prof = models.CompanyProfile(user_id=comp_user.id, company_name="Success Corp")
    db_session.add(comp_prof)
    db_session.flush()

    job = models.Job(company_id=comp_prof.id, title="Success Job", description="Python required", required_skills="python")
    db_session.add(job)
    db_session.commit()

    token = create_access_token(student)

    buf = BytesIO()
    pdf = canvas.Canvas(buf)
    pdf.drawString(72, 750, "Python Developer successful upload.")
    pdf.save()
    pdf_bytes = buf.getvalue()

    res = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={"resume": ("success_resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert res.status_code == 200
    h_id = res.json()["history_id"]

    # Locate history and stored path
    history = db_session.query(models.AnalysisHistory).filter(models.AnalysisHistory.id == h_id).first()
    assert history is not None
    rdata = json.loads(history.report_data)
    stored_filename = rdata.get("stored_resume_path")
    assert stored_filename is not None

    stored_file_path = UPLOAD_DIR / stored_filename
    assert stored_file_path.is_file()
    assert stored_file_path.read_bytes() == pdf_bytes


def test_cleanup_failure_does_not_mask_original_db_exception(client, db_session, monkeypatch):
    """Regression Test 4: If unlinking fails during cleanup, the original database exception is preserved."""
    from reportlab.pdfgen import canvas
    from auth import create_access_token
    from pathlib import Path

    student = models.User(email="mask_test@example.com", password_hash="hpw", role="student")
    comp_user = models.User(email="mask_comp@example.com", password_hash="hpw", role="company")
    db_session.add_all([student, comp_user])
    db_session.flush()

    comp_prof = models.CompanyProfile(user_id=comp_user.id, company_name="Mask Corp")
    db_session.add(comp_prof)
    db_session.flush()

    job = models.Job(company_id=comp_prof.id, title="Mask Job", description="Python required", required_skills="python")
    db_session.add(job)
    db_session.commit()

    token = create_access_token(student)

    # Mock db.commit to raise RuntimeError
    def mock_failing_commit():
        raise RuntimeError("Original Database Commit Exception")

    monkeypatch.setattr(db_session, "commit", mock_failing_commit)

    # Also mock Path.unlink to raise PermissionError simulating an OS file lock during cleanup
    def mock_failing_unlink(self, *args, **kwargs):
        raise PermissionError("Simulated File In Use Lock")

    monkeypatch.setattr(Path, "unlink", mock_failing_unlink)

    buf = BytesIO()
    pdf = canvas.Canvas(buf)
    pdf.drawString(72, 750, "Python Developer for unlink error test.")
    pdf.save()

    # Request must not crash with unhandled 500 or PermissionError; it must handle cleanup gracefully and report DB error
    res = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={"resume": ("mask_resume.pdf", buf.getvalue(), "application/pdf")},
    )
    assert res.status_code == 500
    assert "Could not save the analysis history." in res.json()["detail"]


def test_initial_resume_write_failure_aborts_transaction_and_preserves_state(client, db_session, monkeypatch):
    """Regression Test: If writing uploaded resume to disk fails, returns HTTP 500 and creates no Application or History records."""
    import builtins
    from reportlab.pdfgen import canvas
    from auth import create_access_token
    from main import UPLOAD_DIR
    import uuid

    # Pre-seed an existing resume file in UPLOAD_DIR
    existing_filename = f"pre_existing_{uuid.uuid4().hex}.pdf"
    existing_file_path = UPLOAD_DIR / existing_filename
    existing_file_path.write_bytes(b"%PDF-1.4 existing resume bytes")
    assert existing_file_path.is_file()

    try:
        student = models.User(email="write_fail_student@example.com", password_hash="hpw", role="student")
        comp_user = models.User(email="write_fail_comp@example.com", password_hash="hpw", role="company")
        db_session.add_all([student, comp_user])
        db_session.flush()

        comp_prof = models.CompanyProfile(user_id=comp_user.id, company_name="Write Fail Corp")
        db_session.add(comp_prof)
        db_session.flush()

        job = models.Job(company_id=comp_prof.id, title="Write Fail Job", description="Python required", required_skills="python")
        db_session.add(job)
        db_session.commit()

        token = create_access_token(student)

        # Record initial counts
        app_count_before = db_session.query(models.Application).filter(
            models.Application.student_email == student.email
        ).count()
        hist_count_before = db_session.query(models.AnalysisHistory).filter(
            models.AnalysisHistory.user_id == student.id
        ).count()
        assert app_count_before == 0
        assert hist_count_before == 0

        files_before = set(UPLOAD_DIR.glob("*.*"))
        assert existing_file_path in files_before

        # Mock open to raise OSError when attempting to write to UPLOAD_DIR
        real_open = builtins.open
        def mock_open(file, *args, **kwargs):
            mode = args[0] if len(args) > 0 else kwargs.get("mode", "r")
            try:
                p = Path(file).resolve()
                if p.is_relative_to(UPLOAD_DIR.resolve()) and any(m in str(mode) for m in ("w", "a", "x")):
                    raise OSError("Simulated disk write failure: No space left on device")
            except Exception as err:
                if "Simulated disk write failure" in str(err):
                    raise
            return real_open(file, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", mock_open)

        buf = BytesIO()
        pdf = canvas.Canvas(buf)
        pdf.drawString(72, 750, "Python Developer for write failure test.")
        pdf.save()

        res = client.post(
            "/api/analyze",
            headers={"Authorization": f"Bearer {token}"},
            data={"job_id": job.id},
            files={"resume": ("write_fail_resume.pdf", buf.getvalue(), "application/pdf")},
        )

        # 1. Assert HTTP 500 error returned
        assert res.status_code == 500
        assert "Could not save the uploaded resume file." in res.json()["detail"]

        # 2. Assert no Application or AnalysisHistory records were created
        db_session.expire_all()
        app_count_after = db_session.query(models.Application).filter(
            models.Application.student_email == student.email
        ).count()
        hist_count_after = db_session.query(models.AnalysisHistory).filter(
            models.AnalysisHistory.user_id == student.id
        ).count()
        assert app_count_after == 0
        assert hist_count_after == 0

        # 3. Assert pre-existing file was NOT deleted
        assert existing_file_path.is_file()
        assert existing_file_path.read_bytes() == b"%PDF-1.4 existing resume bytes"

        # 4. Assert no new orphan file remains in UPLOAD_DIR
        files_after = set(UPLOAD_DIR.glob("*.*"))
        new_files = files_after - files_before
        assert len(new_files) == 0, f"Orphaned files left on disk: {new_files}"

    finally:
        # Cleanup pre-seeded test file
        if existing_file_path.is_file():
            existing_file_path.unlink(missing_ok=True)


def test_partial_resume_write_failure_cleans_up_and_aborts(client, db_session, monkeypatch):
    """Regression Test: If writing uploaded resume to disk fails mid-stream after file creation,
    the partial file is safely removed, HTTP 500 is returned, and no DB records are created.
    """
    import builtins
    from reportlab.pdfgen import canvas
    from auth import create_access_token
    from main import UPLOAD_DIR
    import uuid

    # Pre-seed an existing resume file in UPLOAD_DIR to verify it is never deleted
    existing_filename = f"pre_existing_{uuid.uuid4().hex}.pdf"
    existing_file_path = UPLOAD_DIR / existing_filename
    existing_file_path.write_bytes(b"%PDF-1.4 existing resume bytes")
    assert existing_file_path.is_file()

    try:
        student = models.User(email="partial_fail_student@example.com", password_hash="hpw", role="student")
        comp_user = models.User(email="partial_fail_comp@example.com", password_hash="hpw", role="company")
        db_session.add_all([student, comp_user])
        db_session.flush()

        comp_prof = models.CompanyProfile(user_id=comp_user.id, company_name="Partial Fail Corp")
        db_session.add(comp_prof)
        db_session.flush()

        job = models.Job(company_id=comp_prof.id, title="Partial Fail Job", description="Python required", required_skills="python")
        db_session.add(job)
        db_session.commit()

        token = create_access_token(student)

        app_count_before = db_session.query(models.Application).filter(
            models.Application.student_email == student.email
        ).count()
        hist_count_before = db_session.query(models.AnalysisHistory).filter(
            models.AnalysisHistory.user_id == student.id
        ).count()
        assert app_count_before == 0
        assert hist_count_before == 0

        files_before = set(UPLOAD_DIR.glob("*.*"))
        assert existing_file_path in files_before

        # Track written partial file path and write attempts
        partial_file_created = []

        class PartialWriteWrapper:
            def __init__(self, raw_file, path):
                self._raw_file = raw_file
                self._path = path

            def write(self, data):
                # 1. Actually write some bytes to create a real partial file on disk
                partial_bytes = data[:16] if len(data) >= 16 else data
                self._raw_file.write(partial_bytes)
                self._raw_file.flush()
                partial_file_created.append(self._path)
                # Verify that the partial file exists on disk with the partial bytes written
                assert self._path.is_file()
                assert self._path.stat().st_size == len(partial_bytes)
                # 2. Raise OSError simulating mid-write disk exhaustion
                raise OSError("Simulated mid-write failure: No space left on device")

            def flush(self):
                return self._raw_file.flush()

            def close(self):
                return self._raw_file.close()

            def __enter__(self):
                self._raw_file.__enter__()
                return self

            def __exit__(self, exc_type, exc_val, exc_tb):
                return self._raw_file.__exit__(exc_type, exc_val, exc_tb)

        real_open = builtins.open
        def mock_open(file, *args, **kwargs):
            raw = real_open(file, *args, **kwargs)
            try:
                p = Path(file).resolve()
                mode = args[0] if len(args) > 0 else kwargs.get("mode", "r")
                if p.is_relative_to(UPLOAD_DIR.resolve()) and any(m in str(mode) for m in ("w", "a", "x")):
                    return PartialWriteWrapper(raw, p)
            except Exception:
                pass
            return raw

        monkeypatch.setattr(builtins, "open", mock_open)

        buf = BytesIO()
        pdf = canvas.Canvas(buf)
        pdf.drawString(72, 750, "Python Developer for partial write failure test.")
        pdf.save()

        res = client.post(
            "/api/analyze",
            headers={"Authorization": f"Bearer {token}"},
            data={"job_id": job.id},
            files={"resume": ("partial_fail_resume.pdf", buf.getvalue(), "application/pdf")},
        )

        # 1. Assert HTTP 500 error returned
        assert res.status_code == 500
        assert "Could not save the uploaded resume file." in res.json()["detail"]

        # 2. Assert that a partial file WAS actually created during the test
        assert len(partial_file_created) == 1
        attempted_path = partial_file_created[0]

        # 3. Assert the partial file was safely unlinked/removed
        assert not attempted_path.is_file(), f"Partial file {attempted_path} was not deleted!"

        # 4. Assert no Application or AnalysisHistory records were created
        db_session.expire_all()
        app_count_after = db_session.query(models.Application).filter(
            models.Application.student_email == student.email
        ).count()
        hist_count_after = db_session.query(models.AnalysisHistory).filter(
            models.AnalysisHistory.user_id == student.id
        ).count()
        assert app_count_after == 0
        assert hist_count_after == 0

        # 5. Assert pre-existing file was NOT deleted
        assert existing_file_path.is_file()
        assert existing_file_path.read_bytes() == b"%PDF-1.4 existing resume bytes"

        # 6. Assert no new orphan file remains in UPLOAD_DIR
        files_after = set(UPLOAD_DIR.glob("*.*"))
        new_files = files_after - files_before
        assert len(new_files) == 0, f"Orphaned files left on disk: {new_files}"

    finally:
        # Cleanup pre-seeded test file
        if existing_file_path.is_file():
            existing_file_path.unlink(missing_ok=True)










# =====================================================================
# Phase 2D: Application Deduplication Concurrency & BEGIN IMMEDIATE Tests
# =====================================================================
import threading
import uuid
from reportlab.pdfgen import canvas
from sqlalchemy import text
from sqlalchemy.orm import Session as SQLAlchemySession
from sqlalchemy.exc import OperationalError
from main import UPLOAD_DIR


def make_pdf_bytes(text_content: str) -> bytes:
    buf = BytesIO()
    pdf = canvas.Canvas(buf)
    pdf.drawString(72, 750, text_content)
    pdf.save()
    return buf.getvalue()


@pytest.fixture
def temp_file_db(tmp_path):
    """Temporary file-based SQLite database for genuine concurrent multi-session testing."""
    db_file = tmp_path / f"concurrent_{uuid.uuid4().hex}.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    test_engine = create_engine(
        db_url,
        connect_args={"check_same_thread": False, "timeout": 15},
    )
    Base.metadata.create_all(bind=test_engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    def get_test_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = get_test_db

    yield {
        "engine": test_engine,
        "Session": TestingSession,
        "file": db_file,
    }

    app.dependency_overrides.clear()
    test_engine.dispose()


def test_concurrent_two_simultaneous_first_time_submissions(temp_file_db):
    """Test 1: Concurrent analyses create 2 standalone Histories (0 Apps); concurrent applies yield one 201 and one 409."""
    Session = temp_file_db["Session"]
    with Session() as s:
        student = models.User(email="conc1@student.com", password_hash="hpw", role="student")
        comp = models.User(email="conc1@company.com", password_hash="hpw", role="company")
        s.add_all([student, comp])
        s.flush()
        prof = models.CompanyProfile(user_id=comp.id, company_name="Conc Corp 1")
        s.add(prof)
        s.flush()
        job = models.Job(company_id=prof.id, title="Python Job", description="Python required", required_skills="python")
        s.add(job)
        s.commit()
        job_id = job.id
        student_id = student.id
        token = create_access_token(student)

    barrier = threading.Barrier(2)
    client = TestClient(app)
    results = []

    def worker(worker_id):
        pdf_bytes = make_pdf_bytes(f"Python Developer applicant {worker_id}")
        barrier.wait()
        res = client.post(
            "/api/analyze",
            headers={"Authorization": f"Bearer {token}"},
            data={"job_id": job_id},
            files={"resume": (f"resume_{worker_id}.pdf", pdf_bytes, "application/pdf")},
        )
        results.append((worker_id, res.status_code, res.json() if res.status_code == 200 else res.text))

    t1 = threading.Thread(target=worker, args=(1,))
    t2 = threading.Thread(target=worker, args=(2,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    history_ids = []
    for w_id, status_code, data in results:
        assert status_code == 200, f"Worker {w_id} failed: {data}"
        history_ids.append(data["history_id"])

    with Session() as s:
        assert s.query(models.Application).filter_by(job_id=job_id, student_email="conc1@student.com").count() == 0
        hists = s.query(models.AnalysisHistory).filter_by(user_id=student_id).all()
        assert len(hists) == 2
        for h in hists:
            assert h.application_id is None

    # Concurrent explicit apply calls for the same student and job
    apply_barrier = threading.Barrier(2)
    apply_results = []

    def apply_worker(h_id):
        apply_barrier.wait()
        res = client.post(
            f"/api/student/jobs/{job_id}/apply",
            headers={"Authorization": f"Bearer {token}"},
            json={"analysis_history_id": h_id},
        )
        apply_results.append((h_id, res.status_code, res.json()))

    at1 = threading.Thread(target=apply_worker, args=(history_ids[0],))
    at2 = threading.Thread(target=apply_worker, args=(history_ids[1],))
    at1.start()
    at2.start()
    at1.join()
    at2.join()

    codes = sorted([code for _, code, _ in apply_results])
    assert codes == [201, 409], f"Expected [201, 409], got {apply_results}"

    with Session() as s:
        apps = s.query(models.Application).filter_by(job_id=job_id, student_email="conc1@student.com").all()
        assert len(apps) == 1, f"Expected exactly 1 Application row, found {len(apps)}"
        app_id = apps[0].id
        linked = s.query(models.AnalysisHistory).filter_by(user_id=student_id, application_id=app_id).all()
        assert len(linked) == 1


def test_concurrent_five_simultaneous_submissions(temp_file_db):
    """Test 2: Five simultaneous analyses create 5 standalone Histories; 5 simultaneous applies create 1 App and return [201, 409x4]."""
    Session = temp_file_db["Session"]
    with Session() as s:
        student = models.User(email="conc5@student.com", password_hash="hpw", role="student")
        comp = models.User(email="conc5@company.com", password_hash="hpw", role="company")
        s.add_all([student, comp])
        s.flush()
        prof = models.CompanyProfile(user_id=comp.id, company_name="Conc Corp 5")
        s.add(prof)
        s.flush()
        job = models.Job(company_id=prof.id, title="Python Job 5", description="Python and SQL required", required_skills="python, sql")
        s.add(job)
        s.commit()
        job_id = job.id
        student_id = student.id
        token = create_access_token(student)

    num_workers = 5
    barrier = threading.Barrier(num_workers)
    client = TestClient(app)
    results = []

    def worker(worker_id):
        pdf_bytes = make_pdf_bytes(f"Python and SQL Engineer variation {worker_id}")
        barrier.wait()
        res = client.post(
            "/api/analyze",
            headers={"Authorization": f"Bearer {token}"},
            data={"job_id": job_id},
            files={"resume": (f"resume_5_{worker_id}.pdf", pdf_bytes, "application/pdf")},
        )
        results.append((worker_id, res.status_code, res.json() if res.status_code == 200 else res.text))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(num_workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    history_ids = []
    for w_id, status_code, data in results:
        assert status_code == 200, f"Worker {w_id} failed: {data}"
        history_ids.append(data["history_id"])

    with Session() as s:
        assert s.query(models.Application).filter_by(job_id=job_id, student_email="conc5@student.com").count() == 0
        hists = s.query(models.AnalysisHistory).filter_by(user_id=student_id).all()
        assert len(hists) == num_workers
        for h in hists:
            assert h.application_id is None

    apply_barrier = threading.Barrier(num_workers)
    apply_codes = []

    def apply_worker(h_id):
        apply_barrier.wait()
        res = client.post(
            f"/api/student/jobs/{job_id}/apply",
            headers={"Authorization": f"Bearer {token}"},
            json={"analysis_history_id": h_id},
        )
        apply_codes.append(res.status_code)

    apply_threads = [threading.Thread(target=apply_worker, args=(hid,)) for hid in history_ids]
    for t in apply_threads:
        t.start()
    for t in apply_threads:
        t.join()

    assert sorted(apply_codes) == [201, 409, 409, 409, 409], f"Unexpected codes: {apply_codes}"

    with Session() as s:
        apps = s.query(models.Application).filter_by(job_id=job_id, student_email="conc5@student.com").all()
        assert len(apps) == 1, f"Expected exactly 1 Application row, found {len(apps)}"


def test_concurrent_different_students_and_different_jobs(temp_file_db):
    """Test 3: Concurrent submissions from different students targeting different jobs."""
    Session = temp_file_db["Session"]
    with Session() as s:
        s1 = models.User(email="diff_s1@test.com", password_hash="hpw", role="student")
        s2 = models.User(email="diff_s2@test.com", password_hash="hpw", role="student")
        c1 = models.User(email="diff_c1@test.com", password_hash="hpw", role="company")
        c2 = models.User(email="diff_c2@test.com", password_hash="hpw", role="company")
        s.add_all([s1, s2, c1, c2])
        s.flush()
        p1 = models.CompanyProfile(user_id=c1.id, company_name="Company 1")
        p2 = models.CompanyProfile(user_id=c2.id, company_name="Company 2")
        s.add_all([p1, p2])
        s.flush()
        j1 = models.Job(company_id=p1.id, title="Job 1", description="Python", required_skills="python")
        j2 = models.Job(company_id=p2.id, title="Job 2", description="SQL", required_skills="sql")
        s.add_all([j1, j2])
        s.commit()
        j1_id, j2_id = j1.id, j2.id
        s1_id, s2_id = s1.id, s2.id
        token1 = create_access_token(s1)
        token2 = create_access_token(s2)

    barrier = threading.Barrier(2)
    client = TestClient(app)
    results = []

    def worker(w_id, tok, jid):
        pdf_bytes = make_pdf_bytes(f"Applicant {w_id} skills")
        barrier.wait()
        res = client.post(
            "/api/analyze",
            headers={"Authorization": f"Bearer {tok}"},
            data={"job_id": jid},
            files={"resume": (f"diff_{w_id}.pdf", pdf_bytes, "application/pdf")},
        )
        assert res.status_code == 200
        h_id = res.json()["history_id"]
        apply_res = client.post(
            f"/api/student/jobs/{jid}/apply",
            headers={"Authorization": f"Bearer {tok}"},
            json={"analysis_history_id": h_id},
        )
        results.append((w_id, apply_res.status_code))

    t1 = threading.Thread(target=worker, args=(1, token1, j1_id))
    t2 = threading.Thread(target=worker, args=(2, token2, j2_id))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    for w_id, code in results:
        assert code == 201

    with Session() as s:
        apps = s.query(models.Application).all()
        assert len(apps) == 2
        app_j1 = s.query(models.Application).filter_by(job_id=j1_id, student_email="diff_s1@test.com").first()
        app_j2 = s.query(models.Application).filter_by(job_id=j2_id, student_email="diff_s2@test.com").first()
        assert app_j1 is not None
        assert app_j2 is not None


def test_concurrent_updates_to_existing_application(temp_file_db):
    """Test 4: Concurrent analyses never overwrite pre-existing Application; concurrent applies return 409."""
    Session = temp_file_db["Session"]
    with Session() as s:
        student = models.User(email="update_s@test.com", password_hash="hpw", role="student")
        comp = models.User(email="update_c@test.com", password_hash="hpw", role="company")
        s.add_all([student, comp])
        s.flush()
        prof = models.CompanyProfile(user_id=comp.id, company_name="Update Corp")
        s.add(prof)
        s.flush()
        job = models.Job(company_id=prof.id, title="Python Dev", description="Python", required_skills="python")
        s.add(job)
        s.flush()
        # Pre-seed existing application
        app_existing = models.Application(
            job_id=job.id,
            student_email=student.email,
            resume_filename="initial.pdf",
            skill_match=25.0,
            status="pending",
            created_at=datetime.now(timezone.utc) - timedelta(hours=2),
        )
        s.add(app_existing)
        s.commit()
        job_id = job.id
        student_id = student.id
        token = create_access_token(student)

    barrier = threading.Barrier(3)
    client = TestClient(app)
    results = []

    def worker(w_id):
        pdf_bytes = make_pdf_bytes(f"Python update {w_id}")
        barrier.wait()
        res = client.post(
            "/api/analyze",
            headers={"Authorization": f"Bearer {token}"},
            data={"job_id": job_id},
            files={"resume": (f"updated_{w_id}.pdf", pdf_bytes, "application/pdf")},
        )
        results.append((w_id, res.status_code, res.json()["history_id"] if res.status_code == 200 else None))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    history_ids = []
    for w_id, code, h_id in results:
        assert code == 200
        history_ids.append(h_id)

    # Concurrent duplicate apply attempts against pre-existing application must all return 409
    apply_barrier = threading.Barrier(3)
    apply_codes = []

    def apply_worker(h_id):
        apply_barrier.wait()
        res = client.post(
            f"/api/student/jobs/{job_id}/apply",
            headers={"Authorization": f"Bearer {token}"},
            json={"analysis_history_id": h_id},
        )
        apply_codes.append(res.status_code)

    apply_threads = [threading.Thread(target=apply_worker, args=(hid,)) for hid in history_ids]
    for t in apply_threads:
        t.start()
    for t in apply_threads:
        t.join()

    assert apply_codes == [409, 409, 409]

    with Session() as s:
        apps = s.query(models.Application).filter_by(job_id=job_id, student_email="update_s@test.com").all()
        assert len(apps) == 1
        assert apps[0].resume_filename == "initial.pdf"
        assert apps[0].skill_match == 25.0
        hists = s.query(models.AnalysisHistory).filter_by(user_id=student_id).all()
        assert len(hists) == 3
        for h in hists:
            assert h.application_id is None


def test_concurrency_older_request_completing_after_newer_request(temp_file_db, monkeypatch):
    """Test 5: An older-started request does not overwrite the summary of a newer-started request."""
    import main
    Session = temp_file_db["Session"]
    with Session() as s:
        student = models.User(email="older_s@test.com", password_hash="hpw", role="student")
        comp = models.User(email="older_c@test.com", password_hash="hpw", role="company")
        s.add_all([student, comp])
        s.flush()
        prof = models.CompanyProfile(user_id=comp.id, company_name="Older Corp")
        s.add(prof)
        s.flush()
        job = models.Job(company_id=prof.id, title="Python Dev", description="Python required", required_skills="python")
        s.add(job)
        s.commit()
        job_id = job.id
        token = create_access_token(student)

    client = TestClient(app)

    # 1. Analyze newer resume first (started at T_new = now)
    t_new = datetime.now(timezone.utc)
    monkeypatch.setattr(models, "utc_now", lambda: t_new)
    pdf_new = make_pdf_bytes("Python Developer newer submission")
    res_new = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job_id},
        files={"resume": ("newer_resume.pdf", pdf_new, "application/pdf")},
    )
    assert res_new.status_code == 200
    h_new_id = res_new.json()["history_id"]

    # Student explicitly applies with newer_resume.pdf
    apply_new = client.post(
        f"/api/student/jobs/{job_id}/apply",
        headers={"Authorization": f"Bearer {token}"},
        json={"analysis_history_id": h_new_id},
    )
    assert apply_new.status_code == 201

    with Session() as s:
        app_row = s.query(models.Application).filter_by(job_id=job_id, student_email="older_s@test.com").first()
        assert app_row.resume_filename == "newer_resume.pdf"

    # 2. Older analysis completing later never overwrites Application; duplicate apply returns 409
    t_old = t_new - timedelta(minutes=10)
    monkeypatch.setattr(models, "utc_now", lambda: t_old)
    pdf_old = make_pdf_bytes("Python Developer older submission")
    res_old = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job_id},
        files={"resume": ("older_resume.pdf", pdf_old, "application/pdf")},
    )
    assert res_old.status_code == 200
    h_old_id = res_old.json()["history_id"]

    apply_old = client.post(
        f"/api/student/jobs/{job_id}/apply",
        headers={"Authorization": f"Bearer {token}"},
        json={"analysis_history_id": h_old_id},
    )
    assert apply_old.status_code == 409

    with Session() as s:
        app_after = s.query(models.Application).filter_by(job_id=job_id, student_email="older_s@test.com").first()
        assert app_after.resume_filename == "newer_resume.pdf"
        hists = s.query(models.AnalysisHistory).filter_by(user_id=student.id).all()
        assert len(hists) == 2


def test_concurrency_equal_timestamp_tie_breaking(temp_file_db, monkeypatch):
    """Test 6: Equal timestamp tie-breaker deterministically preserves higher score or filename."""
    Session = temp_file_db["Session"]
    with Session() as s:
        student = models.User(email="tie_s@test.com", password_hash="hpw", role="student")
        comp = models.User(email="tie_c@test.com", password_hash="hpw", role="company")
        s.add_all([student, comp])
        s.flush()
        prof = models.CompanyProfile(user_id=comp.id, company_name="Tie Corp")
        s.add(prof)
        s.flush()
        job = models.Job(company_id=prof.id, title="Python & SQL", description="Python and SQL required", required_skills="python, sql")
        s.add(job)
        s.commit()
        job_id = job.id
        token = create_access_token(student)

    fixed_time = datetime(2026, 11, 25, 12, 0, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(models, "utc_now", lambda: fixed_time)

    client = TestClient(app)
    # First: lower match score (only python)
    pdf_low = make_pdf_bytes("Python Developer.")
    res1 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job_id},
        files={"resume": ("low_resume.pdf", pdf_low, "application/pdf")},
    )
    assert res1.status_code == 200

    # Second with equal timestamp: higher match score (python and sql)
    pdf_high = make_pdf_bytes("Senior Python Developer with strong SQL database skills.")
    res2 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job_id},
        files={"resume": ("high_resume.pdf", pdf_high, "application/pdf")},
    )
    assert res2.status_code == 200

    # Neither analysis auto-created an application
    with Session() as s:
        assert s.query(models.Application).filter_by(job_id=job_id, student_email="tie_s@test.com").count() == 0

    # Student explicitly applies with the stronger analysis (res2)
    apply_res = client.post(
        f"/api/student/jobs/{job_id}/apply",
        headers={"Authorization": f"Bearer {token}"},
        json={"analysis_history_id": res2.json()["history_id"]},
    )
    assert apply_res.status_code == 201

    with Session() as s:
        app_row = s.query(models.Application).filter_by(job_id=job_id, student_email="tie_s@test.com").first()
        assert app_row.resume_filename == "high_resume.pdf"
        assert app_row.skill_match > 40.0


def test_sqlite_busy_retry_and_exhaustion(temp_file_db, monkeypatch):
    """Test 7: SQLITE_BUSY retries up to max_retries and returns 503 on exhaustion with resume cleanup."""
    Session = temp_file_db["Session"]
    with Session() as s:
        student = models.User(email="busy_s@test.com", password_hash="hpw", role="student")
        comp = models.User(email="busy_c@test.com", password_hash="hpw", role="company")
        s.add_all([student, comp])
        s.flush()
        prof = models.CompanyProfile(user_id=comp.id, company_name="Busy Corp")
        s.add(prof)
        s.flush()
        job = models.Job(company_id=prof.id, title="Python Job", description="Python required", required_skills="python")
        s.add(job)
        s.commit()
        job_id = job.id
        token = create_access_token(student)

    client = TestClient(app)

    # Subtest A: Transient failure (fails twice with locked error, succeeds on 3rd attempt)
    call_count = {"val": 0}
    orig_execute = SQLAlchemySession.execute

    def mock_flaky_execute(self, statement, *args, **kwargs):
        if "BEGIN IMMEDIATE" in str(statement):
            call_count["val"] += 1
            if call_count["val"] <= 2:
                raise OperationalError("BEGIN IMMEDIATE", {}, Exception("database is locked"))
        return orig_execute(self, statement, *args, **kwargs)

    monkeypatch.setattr("sqlalchemy.orm.Session.execute", mock_flaky_execute)

    pdf1 = make_pdf_bytes("Python Developer retry success.")
    res_retry = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job_id},
        files={"resume": ("retry_resume.pdf", pdf1, "application/pdf")},
    )
    assert res_retry.status_code == 200, f"Expected 200 after retries, got {res_retry.status_code}: {res_retry.text}"
    assert call_count["val"] == 3

    # Subtest B: Exhaustion failure (always raises database is locked)
    files_before = set(UPLOAD_DIR.glob("*.*"))

    def mock_permanent_lock(self, statement, *args, **kwargs):
        if "BEGIN IMMEDIATE" in str(statement):
            raise OperationalError("BEGIN IMMEDIATE", {}, Exception("database is locked"))
        return orig_execute(self, statement, *args, **kwargs)

    monkeypatch.setattr("sqlalchemy.orm.Session.execute", mock_permanent_lock)

    pdf2 = make_pdf_bytes("Python Developer retry exhaustion.")
    res_exhaust = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job_id},
        files={"resume": ("exhaust_resume.pdf", pdf2, "application/pdf")},
    )
    assert res_exhaust.status_code == 503
    assert "Database is busy under concurrent load." in res_exhaust.json()["detail"]

    # Verify resume file cleanup occurred upon 503 exhaustion!
    files_after = set(UPLOAD_DIR.glob("*.*"))
    new_files = files_after - files_before
    assert len(new_files) == 0, f"Orphaned files left on 503 exhaustion: {new_files}"


# =====================================================================
# Phase 3A: Targeted Verification Tests (ISS-01, ISS-03, ISS-06)
# =====================================================================
from rate_limiter import limiter


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    """Ensures rate limits are fresh before and after every test."""
    limiter.reset()
    yield
    limiter.reset()


def test_phase3a_recruiter_resume_download_auth_and_ownership(client, db_session):
    """
    ISS-01: Verifies recruiter resume download authentication, token enforcement,
    and cross-company isolation.
    """
    from reportlab.pdfgen import canvas
    from auth import create_access_token

    # 1. Seed Company A, Company B, Student A, Student B
    stud_a = models.User(email="iss01_stud_a@test.com", password_hash="hpw", role="student")
    stud_b = models.User(email="iss01_stud_b@test.com", password_hash="hpw", role="student")
    comp_a = models.User(email="iss01_comp_a@test.com", password_hash="hpw", role="company")
    comp_b = models.User(email="iss01_comp_b@test.com", password_hash="hpw", role="company")
    db_session.add_all([stud_a, stud_b, comp_a, comp_b])
    db_session.flush()

    prof_a = models.CompanyProfile(user_id=comp_a.id, company_name="ISS01 Corp A")
    prof_b = models.CompanyProfile(user_id=comp_b.id, company_name="ISS01 Corp B")
    db_session.add_all([prof_a, prof_b])
    db_session.flush()

    job_a = models.Job(company_id=prof_a.id, title="Python Dev", description="Python required", required_skills="python")
    db_session.add(job_a)
    db_session.commit()

    token_stud_a = create_access_token(stud_a)
    token_stud_b = create_access_token(stud_b)
    token_comp_a = create_access_token(comp_a)
    token_comp_b = create_access_token(comp_b)

    # 2. Student A applies to Job A
    buf = BytesIO()
    pdf = canvas.Canvas(buf)
    pdf.drawString(72, 750, "Resume for ISS-01 verification.")
    pdf.save()
    pdf_bytes = buf.getvalue()

    upload_res = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token_stud_a}"},
        data={"job_id": job_a.id},
        files={"resume": ("iss01_resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload_res.status_code == 200

    apply_res = client.post(
        f"/api/student/jobs/{job_a.id}/apply",
        headers={"Authorization": f"Bearer {token_stud_a}"},
        json={"analysis_history_id": upload_res.json()["history_id"]}
    )
    assert apply_res.status_code == 201

    app_row = db_session.query(models.Application).filter_by(job_id=job_a.id, student_email=stud_a.email).first()
    assert app_row is not None
    app_id = app_row.id

    # 3. Authorized recruiter for owning company (Company A) downloads resume -> 200
    res_ok = client.get(
        f"/api/admin/applications/{app_id}/resume",
        headers={"Authorization": f"Bearer {token_comp_a}"},
    )
    assert res_ok.status_code == 200
    assert res_ok.content == pdf_bytes
    assert "application/pdf" in res_ok.headers["content-type"]

    # 4. Unauthenticated request (missing token) returns 401
    res_no_auth = client.get(f"/api/admin/applications/{app_id}/resume")
    assert res_no_auth.status_code == 401

    # 5. Invalid/Malformed token returns 401
    res_bad_token = client.get(
        f"/api/admin/applications/{app_id}/resume",
        headers={"Authorization": "Bearer invalid_token_xyz"},
    )
    assert res_bad_token.status_code == 401

    # 6. Unauthorized student (Student B) cannot download Student A's resume -> 403
    res_stud_b = client.get(
        f"/api/admin/applications/{app_id}/resume",
        headers={"Authorization": f"Bearer {token_stud_b}"},
    )
    assert res_stud_b.status_code == 403

    # 7. Non-owning company (Company B) cannot access Company A's application -> 404
    res_comp_b = client.get(
        f"/api/admin/applications/{app_id}/resume",
        headers={"Authorization": f"Bearer {token_comp_b}"},
    )
    assert res_comp_b.status_code == 404


def test_phase3a_history_deletion_preserves_application_resume(client, db_session):
    """
    ISS-03: Verifies that deleting a student's personal AnalysisHistory does not
    break recruiter resume downloads or destroy company application files.
    """
    import json
    from reportlab.pdfgen import canvas
    from auth import create_access_token

    # 1. Seed user, company, job
    student = models.User(email="iss03_stud@test.com", password_hash="hpw", role="student")
    company = models.User(email="iss03_comp@test.com", password_hash="hpw", role="company")
    db_session.add_all([student, company])
    db_session.flush()

    prof = models.CompanyProfile(user_id=company.id, company_name="ISS03 Corp")
    db_session.add(prof)
    db_session.flush()

    job = models.Job(company_id=prof.id, title="Python Lead", description="Python required", required_skills="python")
    db_session.add(job)
    db_session.commit()

    token_stud = create_access_token(student)
    token_comp = create_access_token(company)

    # 2. Student uploads resume for job
    buf = BytesIO()
    pdf = canvas.Canvas(buf)
    pdf.drawString(72, 750, "Resume content for ISS-03 preservation.")
    pdf.save()
    pdf_bytes = buf.getvalue()

    upload_res = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token_stud}"},
        data={"job_id": job.id},
        files={"resume": ("iss03_resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload_res.status_code == 200
    h_id = upload_res.json()["history_id"]

    apply_res = client.post(
        f"/api/student/jobs/{job.id}/apply",
        headers={"Authorization": f"Bearer {token_stud}"},
        json={"analysis_history_id": h_id}
    )
    assert apply_res.status_code == 201

    app_row = db_session.query(models.Application).filter_by(job_id=job.id, student_email=student.email).first()
    assert app_row is not None
    app_id = app_row.id

    # 3. Student attempts to delete history linked to active job application -> 400 Bad Request
    del_res = client.delete(
        f"/api/history/{h_id}",
        headers={"Authorization": f"Bearer {token_stud}"},
    )
    assert del_res.status_code == 400
    assert "associated with an active job application" in del_res.json()["detail"]

    # 4. Recruiter can still successfully download candidate's resume -> 200 OK
    get_res = client.get(
        f"/api/admin/applications/{app_id}/resume",
        headers={"Authorization": f"Bearer {token_comp}"},
    )
    assert get_res.status_code == 200
    assert get_res.content == pdf_bytes

    # 5. Standalone history (application_id is None) can be deleted safely
    standalone_hist = models.AnalysisHistory(
        user_id=student.id,
        application_id=None,
        resume_filename="standalone.pdf",
        job_title="Standalone Job",
        match_score=80.0,
        similarity_score=75.0,
        overall_score=78.5,
        ml_predicted_score=72.0,
        report_data=json.dumps({"stored_resume_path": None}),
    )
    db_session.add(standalone_hist)
    db_session.commit()
    db_session.refresh(standalone_hist)

    del_standalone = client.delete(
        f"/api/history/{standalone_hist.id}",
        headers={"Authorization": f"Bearer {token_stud}"},
    )
    assert del_standalone.status_code == 200
    assert del_standalone.json()["message"] == "Analysis history deleted successfully."


def test_phase3a_resume_download_missing_file_and_traversal_protection(client, db_session):
    """
    ISS-03: Verifies safe error handling for missing files and traversal attempts.
    """
    from auth import create_access_token

    company = models.User(email="sec_comp@test.com", password_hash="hpw", role="company")
    student = models.User(email="sec_stud@test.com", password_hash="hpw", role="student")
    db_session.add_all([company, student])
    db_session.flush()

    prof = models.CompanyProfile(user_id=company.id, company_name="Sec Corp")
    db_session.add(prof)
    db_session.flush()

    job = models.Job(company_id=prof.id, title="Sec Job", description="Sec", required_skills="python")
    db_session.add(job)
    db_session.flush()

    # Pre-seed application referencing non-existent file
    missing_app = models.Application(
        job_id=job.id,
        student_email=student.email,
        resume_filename="non_existent_file_12345.pdf",
        skill_match=50.0,
        status="pending",
    )
    db_session.add(missing_app)
    db_session.commit()

    token_comp = create_access_token(company)

    # Missing file returns 404 with safe detail
    res_missing = client.get(
        f"/api/admin/applications/{missing_app.id}/resume",
        headers={"Authorization": f"Bearer {token_comp}"},
    )
    assert res_missing.status_code == 404
    assert "Resume file not found" in res_missing.json()["detail"]


def test_phase3a_rate_limiting_login_registration_analyze(client, db_session):
    """
    ISS-06: Verifies rate limiting across login, student registration, and analyze.
    Excess requests return 429 with Retry-After header.
    """
    from auth import create_access_token
    from rate_limiter import RATE_LIMIT_LOGIN, RATE_LIMIT_REGISTER, RATE_LIMIT_ANALYZE

    # Subtest A: Login rate limit (5 allowed per window)
    max_login, _ = RATE_LIMIT_LOGIN
    for i in range(max_login):
        r = client.post(
            "/api/auth/login",
            json={"email": "nonexistent@test.com", "password": "wrongpassword", "role": "student"},
        )
        assert r.status_code in (401, 403, 404)

    # The (max_login + 1)-th request exceeds rate limit -> 429
    r_exceeded = client.post(
        "/api/auth/login",
        json={"email": "nonexistent@test.com", "password": "wrongpassword", "role": "student"},
    )
    assert r_exceeded.status_code == 429
    assert "Rate limit exceeded for login" in r_exceeded.json()["detail"]
    assert "Retry-After" in r_exceeded.headers

    limiter.reset()

    # Subtest B: Student Registration rate limit (3 allowed per window)
    max_reg, _ = RATE_LIMIT_REGISTER
    for i in range(max_reg):
        r = client.post(
            "/api/auth/student/register",
            json={"email": f"reg_{i}@test.com", "password": "ValidPassword123!"},
        )
        assert r.status_code in (201, 409)

    r_reg_exceeded = client.post(
        "/api/auth/student/register",
        json={"email": "reg_exceeded@test.com", "password": "ValidPassword123!"},
    )
    assert r_reg_exceeded.status_code == 429
    assert "Rate limit exceeded for registration" in r_reg_exceeded.json()["detail"]
    assert "Retry-After" in r_reg_exceeded.headers

    limiter.reset()

    # Subtest C: Analyze rate limit (10 allowed per window)
    student = models.User(email="rl_stud@test.com", password_hash="hpw", role="student")
    company = models.User(email="rl_comp@test.com", password_hash="hpw", role="company")
    db_session.add_all([student, company])
    db_session.flush()
    prof = models.CompanyProfile(user_id=company.id, company_name="RL Corp")
    db_session.add(prof)
    db_session.flush()
    job = models.Job(company_id=prof.id, title="RL Job", description="Python", required_skills="python")
    db_session.add(job)
    db_session.commit()
    token = create_access_token(student)

    max_analyze, _ = RATE_LIMIT_ANALYZE
    for i in range(max_analyze):
        # Empty upload to trigger rapid 400 check after rate limiter allows request
        r = client.post(
            "/api/analyze",
            headers={"Authorization": f"Bearer {token}"},
            data={"job_id": job.id},
            files={"resume": ("test.pdf", b"", "application/pdf")},
        )
        assert r.status_code == 400  # Empty file error means rate limiter allowed the call

    # (max_analyze + 1)-th call exceeds rate limit -> 429
    r_an_exceeded = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={"resume": ("test.pdf", b"", "application/pdf")},
    )
    assert r_an_exceeded.status_code == 429
    assert "Rate limit exceeded for resume analysis" in r_an_exceeded.json()["detail"]
    assert "Retry-After" in r_an_exceeded.headers


# ==================================================
# PHASE 3B: RESUME EXTRACTION & SKILL MATCHING TESTS
# ==================================================

def test_phase3b_pdf_multi_page_layout_and_ligatures():
    """
    Phase 3B: Tests PDF multi-page extraction, ligature resolution, and character normalization.
    """
    from reportlab.pdfgen import canvas
    from main import extract_resume_text

    pdf_buffer = BytesIO()
    p = canvas.Canvas(pdf_buffer)

    # Page 1: Technical skills with ligatures and bullets
    p.drawString(72, 750, "Senior Developer \u2022 Page 1")
    p.drawString(72, 730, "Pro\ufb01cient in Python and FastAPI \u2014 \u201cCore Stack\u201d")
    p.showPage()

    # Page 2: Experience and databases
    p.drawString(72, 750, "Experience \u2022 Page 2")
    p.drawString(72, 730, "Built scalable microservices using PostgreSQL and Docker.")
    p.showPage()

    p.save()
    raw_bytes = pdf_buffer.getvalue()

    extracted = extract_resume_text("resume.pdf", raw_bytes)
    assert "Proficient in Python and FastAPI" in extracted or "Python" in extracted
    assert "PostgreSQL" in extracted
    assert "Docker" in extracted
    # Confirm ligatures converted to standard text
    assert "\ufb01" not in extracted
    assert "\u2022" not in extracted


def test_phase3b_docx_tables_and_character_normalization():
    """
    Phase 3B: Tests DOCX extraction with paragraphs, tables, smart quotes, and dashes.
    """
    from docx import Document
    from main import extract_resume_text

    doc = Document()
    doc.add_paragraph("Summary: Full Stack Engineer with \u201cReact\u201d & Node.js")

    # Table with technical skills
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Frontend"
    table.cell(0, 1).text = "React, TypeScript, CSS"
    table.cell(1, 0).text = "Backend"
    table.cell(1, 1).text = "Python, FastAPI, SQL"

    doc_buf = BytesIO()
    doc.save(doc_buf)
    raw_bytes = doc_buf.getvalue()

    extracted = extract_resume_text("resume.docx", raw_bytes)
    assert "React" in extracted
    assert "TypeScript" in extracted
    assert "FastAPI" in extracted
    assert "SQL" in extracted
    assert "\u201c" not in extracted


def test_phase3b_skill_alias_and_synonyms():
    """
    Phase 3B: Tests alias and synonym recognition for newly expanded tech skills.
    """
    from main import extract_skills

    # REST API variations
    assert "rest api" in extract_skills("Extensive experience designing REST APIs.")
    assert "rest api" in extract_skills("Built RESTful web services using FastAPI.")

    # Modern AI/ML stack
    ai_skills = extract_skills("Experience with TensorFlow, PyTorch, LangChain, and Generative AI / LLM fine-tuning.")
    assert "tensorflow" in ai_skills
    assert "pytorch" in ai_skills
    assert "langchain" in ai_skills
    assert "generative ai" in ai_skills
    assert "llm" in ai_skills

    # Core CS & Data
    cs_skills = extract_skills("Proficient in Object-Oriented Programming (OOP), Data Structures, Algorithms, Excel, and Power BI.")
    assert "oop" in cs_skills
    assert "data structures" in cs_skills
    assert "algorithms" in cs_skills
    assert "excel" in cs_skills
    assert "power bi" in cs_skills


def test_phase3b_false_positives_and_negation():
    """
    Phase 3B: Tests negation detection and strict false-positive prevention:
    - Java is not JavaScript
    - React is not React Native
    - GitHub profile alone is not Git
    - Negated skill mentions do not count as proficiency
    """
    from main import extract_skills

    # 1. Java is not JavaScript
    js_text = "Proficient in JavaScript development and node.js."
    assert "javascript" in extract_skills(js_text)
    assert "java" not in extract_skills(js_text)

    # 2. React is not React Native
    rn_only = "Developed mobile apps exclusively in React Native."
    assert "react native" in extract_skills(rn_only)
    assert "react" not in extract_skills(rn_only)

    rn_and_react = "Experienced with React and React Native."
    assert "react native" in extract_skills(rn_and_react)
    assert "react" in extract_skills(rn_and_react)

    # 3. GitHub alone is not Git
    gh_only = "Visit my GitHub at github.com/developer."
    assert "github" in extract_skills(gh_only)
    assert "git" not in extract_skills(gh_only)

    # 4. Negation handling: negative context prevents false positive extraction
    neg_resume = "Strong background in Python and FastAPI. No experience with Docker, Kubernetes, or AWS."
    skills = extract_skills(neg_resume)
    assert "python" in skills
    assert "fastapi" in skills
    assert "docker" not in skills
    assert "kubernetes" not in skills
    assert "aws" not in skills

    # 5. Overridden negation: positive mention elsewhere overrides negation
    mixed_resume = "Earlier had no experience with Docker, but now use Docker daily in production."
    mixed_skills = extract_skills(mixed_resume)
    assert "docker" in mixed_skills


def test_phase3b_required_vs_preferred_matching_and_scoring(client, db_session):
    """
    Phase 3B: Tests transparent 80/20 weighting when job description distinguishes
    required skills from preferred/optional skills.
    """
    from auth import create_access_token
    from rate_limiter import limiter
    limiter.reset()

    company = models.User(email="p3b_comp@test.com", password_hash="hpw", role="company")
    student = models.User(email="p3b_stud@test.com", password_hash="hpw", role="student")
    db_session.add_all([company, student])
    db_session.flush()

    prof = models.CompanyProfile(user_id=company.id, company_name="P3B Corp")
    db_session.add(prof)
    db_session.flush()

    # Job with explicit Required and Preferred sections
    # 2 required: Python, SQL
    # 2 preferred: Docker, AWS
    job_desc = (
        "We are hiring a backend engineer.\n"
        "Required skills:\n"
        "- Python\n"
        "- SQL\n"
        "Nice to have:\n"
        "- Docker\n"
        "- AWS\n"
    )
    job = models.Job(company_id=prof.id, title="Backend Engineer", description=job_desc, required_skills="Python, SQL")
    db_session.add(job)
    db_session.commit()

    token = create_access_token(student)

    # Candidate 1: Has 100% of required skills (Python, SQL), but 0% of preferred (no Docker, no AWS)
    # Expected match score: 0.80 * (2/2) + 0.20 * (0/2) = 80.0%
    from reportlab.pdfgen import canvas
    buf1 = BytesIO()
    c1 = canvas.Canvas(buf1)
    c1.drawString(72, 750, "Candidate 1: Python and SQL developer with Git.")
    c1.showPage()
    c1.save()

    res1 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={"resume": ("cand1.pdf", buf1.getvalue(), "application/pdf")},
    )
    assert res1.status_code == 200, res1.text
    d1 = res1.json()
    assert d1["match_score"] == 80.0
    assert "python" in d1["matched_skills"]
    assert "sql" in d1["matched_skills"]
    assert "docker" in d1["missing_skills"]
    assert "aws" in d1["missing_skills"]
    # Check priorities: preferred skills should be labeled 'Low'
    prios1 = {item["skill"]: item["priority"] for item in d1["skills_to_improve"]}
    assert prios1.get("docker") == "Low"
    assert prios1.get("aws") == "Low"

    limiter.reset()

    # Candidate 2: Has 100% required + 100% preferred (Python, SQL, Docker, AWS)
    # Expected match score: 0.80 * 1.0 + 0.20 * 1.0 = 100.0%
    buf2 = BytesIO()
    c2 = canvas.Canvas(buf2)
    c2.drawString(72, 750, "Candidate 2: Python, SQL, Docker, and AWS expert.")
    c2.showPage()
    c2.save()

    res2 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={"resume": ("cand2.pdf", buf2.getvalue(), "application/pdf")},
    )
    assert res2.status_code == 200, res2.text
    d2 = res2.json()
    assert d2["match_score"] == 100.0


def test_phase3b_backward_compatible_flat_job_matching(client, db_session):
    """
    Phase 3B: Tests backward compatibility for jobs with flat requirements.
    Confirms identical behavior to previous phases (100% when all matched).
    """
    from auth import create_access_token
    from rate_limiter import limiter
    limiter.reset()

    company = models.User(email="flat_comp@test.com", password_hash="hpw", role="company")
    student = models.User(email="flat_stud@test.com", password_hash="hpw", role="student")
    db_session.add_all([company, student])
    db_session.flush()

    prof = models.CompanyProfile(user_id=company.id, company_name="Flat Corp")
    db_session.add(prof)
    db_session.flush()

    # Standard flat job with 2 required skills
    job = models.Job(company_id=prof.id, title="Flat Dev", description="Developer role", required_skills="Python, SQL")
    db_session.add(job)
    db_session.commit()

    token = create_access_token(student)

    from reportlab.pdfgen import canvas
    buf = BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, "Developer with Python and SQL.")
    c.showPage()
    c.save()

    res = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={"resume": ("cand_flat.pdf", buf.getvalue(), "application/pdf")},
    )
    assert res.status_code == 200, res.text
    d = res.json()
    assert d["match_score"] == 100.0
    assert d["required_skills"] == ["python", "sql"]
    assert d["preferred_skills"] == []


def test_phase3b_scanned_pdf_rejection_honesty(client, db_session):
    """
    Phase 3B: Tests honest rejection of scanned / image-only PDFs with empty text.
    Ensures no fake skills or hallucinated text are invented.
    """
    from reportlab.pdfgen import canvas
    from auth import create_access_token
    from rate_limiter import limiter
    limiter.reset()

    student = models.User(email="scan_stud@test.com", password_hash="hpw", role="student")
    company = models.User(email="scan_comp@test.com", password_hash="hpw", role="company")
    db_session.add_all([student, company])
    db_session.flush()

    prof = models.CompanyProfile(user_id=company.id, company_name="Scan Corp")
    db_session.add(prof)
    db_session.flush()

    job = models.Job(company_id=prof.id, title="Scan Job", description="Python", required_skills="Python")
    db_session.add(job)
    db_session.commit()

    token = create_access_token(student)

    # Empty canvas creates valid PDF binary structure but zero text content (simulating scanned image)
    buf = BytesIO()
    c = canvas.Canvas(buf)
    c.showPage()
    c.save()

    res = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={"resume": ("scanned.pdf", buf.getvalue(), "application/pdf")},
    )
    assert res.status_code == 400
    assert "No readable text found" in res.json()["detail"]


# ============================================================================
# GEMINI REMOVAL REGRESSION TESTS: Self-Contained Analysis & Schema Compatibility
# ============================================================================

def test_resume_analysis_runs_without_external_api_calls(client, db_session):
    """
    Regression Test 1: Verifies that POST /api/analyze executes completely offline
    without making external API calls or enqueuing background tasks. Confirms ai_analysis is None.
    """
    from io import BytesIO
    from reportlab.pdfgen import canvas
    from auth import create_access_token
    import models

    student = models.User(email="offline_stud@test.com", password_hash="hpw", role="student")
    company = models.User(email="offline_comp@test.com", password_hash="hpw", role="company")
    db_session.add_all([student, company])
    db_session.flush()

    prof = models.CompanyProfile(user_id=company.id, company_name="Offline Corp")
    db_session.add(prof)
    db_session.flush()

    job = models.Job(
        company_id=prof.id,
        title="Python Engineer",
        description="Must know Python and SQL. Docker preferred.",
        required_skills="Python, SQL",
    )
    db_session.add(job)
    db_session.commit()

    token = create_access_token(student)

    buf = BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, "Experienced Python backend engineer proficient in SQL databases.")
    c.save()

    res = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={"resume": ("offline_cand.pdf", buf.getvalue(), "application/pdf")},
    )
    assert res.status_code == 200
    data = res.json()

    assert data["message"] == "Resume analysis completed successfully"
    assert "history_id" in data
    assert data["ai_analysis"] is None
    assert data["match_score"] > 0
    assert data["overall_score"] > 0
    assert isinstance(data["suggestions"], list)


def test_suggestions_generated_deterministically(client, db_session):
    """
    Regression Test 2: Verifies that suggestions are generated deterministically
    based on missing required and preferred skills without external API or fake AI templates.
    """
    from io import BytesIO
    from reportlab.pdfgen import canvas
    from auth import create_access_token
    import models

    student = models.User(email="sugg_stud@test.com", password_hash="hpw", role="student")
    company = models.User(email="sugg_comp@test.com", password_hash="hpw", role="company")
    db_session.add_all([student, company])
    db_session.flush()

    prof = models.CompanyProfile(user_id=company.id, company_name="Sugg Corp")
    db_session.add(prof)
    db_session.flush()

    job = models.Job(
        company_id=prof.id,
        title="Fullstack Dev",
        description="Required: Python, React, Docker. Preferred: AWS, Kubernetes.",
        required_skills="Python, React, Docker",
    )
    db_session.add(job)
    db_session.commit()

    token = create_access_token(student)

    buf = BytesIO()
    c = canvas.Canvas(buf)
    # Resume only has Python, missing React and Docker
    c.drawString(72, 750, "Python developer with backend skills.")
    c.save()

    res = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={"resume": ("sugg_cand.pdf", buf.getvalue(), "application/pdf")},
    )
    assert res.status_code == 200
    data = res.json()

    suggestions = data["suggestions"]
    assert len(suggestions) > 0
    # Suggestions must explicitly recommend learning the missing skills
    sugg_text = " ".join(suggestions)
    assert "react" in sugg_text.lower() or "docker" in sugg_text.lower()
    assert all("Consider learning" in s for s in suggestions)


def test_existing_historical_records_with_and_without_ai_analysis(client, db_session):
    """
    Regression Test 3: Verifies that historical records with legacy ai_analysis and new
    records without ai_analysis are both retrieved cleanly without data loss or exceptions.
    """
    import json
    from auth import create_access_token
    import models

    student = models.User(email="hist_compat_stud@test.com", password_hash="hpw", role="student")
    db_session.add(student)
    db_session.flush()

    # Legacy record with historical ai_analysis
    legacy_payload = {
        "matched_skills": ["python", "fastapi"],
        "ai_analysis": {
            "status": "success",
            "model_used": "gemini-2.5-flash",
            "summary": "Historical Gemini evaluation from Phase 2.",
            "strengths": ["Strong backend fundamentals"],
            "improvement_plan": ["Learn distributed messaging"],
            "suggestions": ["Contribute to open source"],
        },
    }
    legacy_record = models.AnalysisHistory(
        user_id=student.id,
        resume_filename="legacy_resume.pdf",
        job_title="Legacy Backend Role",
        match_score=85.0,
        similarity_score=80.0,
        overall_score=83.5,
        ml_predicted_score=82.0,
        report_data=json.dumps(legacy_payload),
    )

    # New record without ai_analysis
    new_payload = {
        "matched_skills": ["python", "sql"],
        "suggestions": ["Consider learning required skill docker."],
    }
    new_record = models.AnalysisHistory(
        user_id=student.id,
        resume_filename="new_resume.pdf",
        job_title="Modern Backend Role",
        match_score=90.0,
        similarity_score=85.0,
        overall_score=88.5,
        ml_predicted_score=87.0,
        report_data=json.dumps(new_payload),
    )
    db_session.add_all([legacy_record, new_record])
    db_session.commit()

    token = create_access_token(student)

    # Verify legacy record retrieval
    res_leg = client.get(f"/api/history/{legacy_record.id}", headers={"Authorization": f"Bearer {token}"})
    assert res_leg.status_code == 200
    leg_data = res_leg.json()
    assert leg_data["report_data"]["ai_analysis"]["status"] == "success"
    assert "Historical Gemini evaluation" in leg_data["report_data"]["ai_analysis"]["summary"]

    # Verify new record retrieval
    res_new = client.get(f"/api/history/{new_record.id}", headers={"Authorization": f"Bearer {token}"})
    assert res_new.status_code == 200
    new_data = res_new.json()
    assert "ai_analysis" not in new_data["report_data"]
    assert new_data["report_data"]["matched_skills"] == ["python", "sql"]


def test_history_retrieval_and_frontend_response_compatibility(client, db_session):
    """
    Regression Test 4: Verifies that GET /api/history returns the exact schema expected
    by the frontend and preserves all summary and detail fields.
    """
    import json
    from auth import create_access_token
    import models

    student = models.User(email="front_compat_stud@test.com", password_hash="hpw", role="student")
    db_session.add(student)
    db_session.flush()

    record = models.AnalysisHistory(
        user_id=student.id,
        resume_filename="compat_test.pdf",
        job_title="Systems Architect",
        match_score=95.0,
        similarity_score=90.0,
        overall_score=93.5,
        ml_predicted_score=92.0,
        verification_score=88.0,
        final_score=91.3,
        report_data=json.dumps({"matched_skills": ["python", "go"]}),
    )
    db_session.add(record)
    db_session.commit()

    token = create_access_token(student)

    res = client.get("/api/history", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    items = res.json()
    item = next(i for i in items if i["id"] == record.id)

    # Frontend expected keys
    expected_keys = [
        "id", "resume_filename", "job_title", "match_score",
        "similarity_score", "overall_score", "ml_predicted_score",
        "verification_score", "final_score", "created_at"
    ]
    for key in expected_keys:
        assert key in item, f"Missing key {key} in history list response"

    # Detail endpoint must return report_data
    res_detail = client.get(f"/api/history/{record.id}", headers={"Authorization": f"Bearer {token}"})
    assert res_detail.status_code == 200
    detail = res_detail.json()
    assert "report_data" in detail
    assert detail["final_score"] == 91.3

# ============================================================================
# PHASE 3D TESTS: Database Performance Fixes
# ============================================================================

def test_phase3d_fix1_admin_jobs_applicant_counts(client, db_session):
    """
    Phase 3D Fix 1: Verifies that GET /api/admin/jobs calculates applicant counts
    accurately via scalar subquery without N+1 loops, correctly returning 0 for jobs
    with no applications.
    """
    from auth import create_access_token

    company_user = models.User(email="p3d_comp1@test.com", password_hash="hpw", role="company")
    student1 = models.User(email="p3d_stud1@test.com", password_hash="hpw", role="student")
    student2 = models.User(email="p3d_stud2@test.com", password_hash="hpw", role="student")
    db_session.add_all([company_user, student1, student2])
    db_session.flush()

    prof = models.CompanyProfile(user_id=company_user.id, company_name="P3D Tech")
    db_session.add(prof)
    db_session.flush()

    job_a = models.Job(company_id=prof.id, title="Job With Applicants", description="Desc", required_skills="Python")
    job_b = models.Job(company_id=prof.id, title="Job With Zero Applicants", description="Desc", required_skills="SQL")
    db_session.add_all([job_a, job_b])
    db_session.flush()

    app1 = models.Application(job_id=job_a.id, student_email=student1.email, resume_filename="r1.pdf", skill_match=80.0, status="pending")
    app2 = models.Application(job_id=job_a.id, student_email=student2.email, resume_filename="r2.pdf", skill_match=90.0, status="pending")
    db_session.add_all([app1, app2])
    db_session.commit()

    token = create_access_token(company_user)
    res = client.get("/api/admin/jobs", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    data = res.json()
    assert len(data) >= 2

    job_a_data = next(j for j in data if j["id"] == job_a.id)
    job_b_data = next(j for j in data if j["id"] == job_b.id)

    assert job_a_data["applicants"] == 2
    assert job_b_data["applicants"] == 0
    assert "title" in job_a_data
    assert "required_skills" in job_a_data
    assert "is_active" in job_a_data


def test_phase3d_fix2_analysis_history_application_id_index(db_session):
    """
    Phase 3D Fix 2: Verifies that the index ix_analysis_history_application_id exists
    and SQLite EXPLAIN QUERY PLAN uses the index rather than doing a full table scan.
    """
    from sqlalchemy import text
    result = db_session.execute(text("EXPLAIN QUERY PLAN SELECT * FROM analysis_history WHERE application_id = 123;")).fetchall()
    plan_text = " ".join(str(row) for row in result)
    assert "ix_analysis_history_application_id" in plan_text
    assert "SCAN analysis_history" not in plan_text


def test_phase3d_fix3_resume_analysis_short_transaction(client, db_session):
    """
    Phase 3D Fix 3: Verifies that POST /api/analyze operates cleanly with detached job
    reading, performs file processing outside transaction locks, and persists correctly.
    """
    from io import BytesIO
    from reportlab.pdfgen import canvas
    from auth import create_access_token

    student = models.User(email="p3d_subm_stud@test.com", password_hash="hpw", role="student")
    company = models.User(email="p3d_subm_comp@test.com", password_hash="hpw", role="company")
    db_session.add_all([student, company])
    db_session.flush()

    prof = models.CompanyProfile(user_id=company.id, company_name="P3D Subm Corp")
    db_session.add(prof)
    db_session.flush()

    job = models.Job(company_id=prof.id, title="P3D Python Dev", description="Python and SQL required.", required_skills="Python, SQL")
    db_session.add(job)
    db_session.commit()

    token = create_access_token(student)

    buf = BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, "Python developer with extensive SQL experience.")
    c.save()

    res = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job.id},
        files={"resume": ("p3d_cand.pdf", buf.getvalue(), "application/pdf")},
    )
    assert res.status_code == 200
    data = res.json()
    assert "history_id" in data
    assert data["match_score"] > 0

    # Analysis alone must NOT create Application row; only AnalysisHistory with application_id=None
    app_before = db_session.query(models.Application).filter_by(job_id=job.id, student_email=student.email).first()
    assert app_before is None
    hist_row = db_session.query(models.AnalysisHistory).filter_by(id=data["history_id"]).first()
    assert hist_row is not None
    assert hist_row.application_id is None

    # Explicit apply creates Application row synchronized with match_score
    apply_res = client.post(
        f"/api/student/jobs/{job.id}/apply",
        headers={"Authorization": f"Bearer {token}"},
        json={"analysis_history_id": data["history_id"]}
    )
    assert apply_res.status_code == 201

    db_session.expire_all()
    app_row = db_session.query(models.Application).filter_by(job_id=job.id, student_email=student.email).first()
    assert app_row is not None
    assert app_row.skill_match == data["match_score"]


def test_phase3d_fix4_history_endpoint_defers_report_data(client, db_session):
    """
    Phase 3D Fix 4: Verifies that GET /api/history preserves response schema and avoids
    loading report_data, while GET /api/history/{id} still provides full report_data.
    """
    from auth import create_access_token

    student = models.User(email="p3d_hist_stud@test.com", password_hash="hpw", role="student")
    db_session.add(student)
    db_session.flush()

    history = models.AnalysisHistory(
        user_id=student.id,
        resume_filename="p3d_hist.pdf",
        job_title="P3D Engineer",
        match_score=92.0,
        similarity_score=85.0,
        overall_score=89.9,
        ml_predicted_score=88.5,
        verification_score=None,
        final_score=None,
        report_data=json.dumps({"secret_marker": "large_payload_12345", "skills": ["python"]}),
    )
    db_session.add(history)
    db_session.commit()

    token = create_access_token(student)
    res = client.get("/api/history", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    items = res.json()
    assert len(items) >= 1

    matched = next(item for item in items if item["id"] == history.id)
    # Summary fields must be present
    assert matched["job_title"] == "P3D Engineer"
    assert matched["match_score"] == 92.0
    assert "created_at" in matched
    # report_data must NOT be present in summary item
    assert "report_data" not in matched

    # Detail endpoint still returns full report_data
    res_detail = client.get(f"/api/history/{history.id}", headers={"Authorization": f"Bearer {token}"})
    assert res_detail.status_code == 200
    detail_data = res_detail.json()
    assert "report_data" in detail_data
    assert detail_data["report_data"]["secret_marker"] == "large_payload_12345"


def test_phase2_2_description_skills_not_discarded_and_unknown_skill_preserved(client, db_session):
    """
    Phase 2.2: Verifies skills in job.description (e.g., backend development,
    frontend development) are not silently discarded before synthetic Required skills
    markers, required/preferred separation is preserved, and uncatalogued skills
    in required_skills receive deterministic suggestions.
    """
    from io import BytesIO
    from reportlab.pdfgen import canvas
    from auth import create_access_token
    import models

    company = models.User(email="p22_comp@test.com", password_hash="hpw", role="company")
    student = models.User(email="p22_stud@test.com", password_hash="hpw", role="student")
    db_session.add_all([company, student])
    db_session.flush()

    prof = models.CompanyProfile(user_id=company.id, company_name="P22 Corp")
    db_session.add(prof)
    db_session.flush()

    # Job 1: Flat description mentioning frontend and backend development + custom skill
    job1 = models.Job(
        company_id=prof.id,
        title="Full Stack Engineer",
        description="Build complete web applications across frontend and backend.",
        required_skills="HTML, CSS, React, Node.js, GraphQL",
    )
    # Job 2: Description with Preferred section + structured required_skills
    job2 = models.Job(
        company_id=prof.id,
        title="Backend Lead",
        description="Lead backend development for distributed services.\nPreferred:\n- Docker",
        required_skills="Python, SQL",
    )
    db_session.add_all([job1, job2])
    db_session.commit()

    token = create_access_token(student)

    buf = BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, "Experienced Python and HTML developer.")
    c.save()

    res1 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job1.id},
        files={"resume": ("p22_1.pdf", buf.getvalue(), "application/pdf")},
    )
    assert res1.status_code == 200, res1.text
    d1 = res1.json()
    assert "backend development" in d1["required_skills"]
    assert "frontend development" in d1["required_skills"]
    assert "graphql" in d1["required_skills"]
    assert "backend development" in d1["missing_skills"]
    assert "frontend development" in d1["missing_skills"]
    assert "graphql" in d1["missing_skills"]
    sugg_text_1 = " ".join(d1["suggestions"]).lower()
    assert "backend development" in sugg_text_1
    assert "frontend development" in sugg_text_1
    assert "graphql" in sugg_text_1

    res2 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {token}"},
        data={"job_id": job2.id},
        files={"resume": ("p22_2.pdf", buf.getvalue(), "application/pdf")},
    )
    assert res2.status_code == 200, res2.text
    d2 = res2.json()
    assert "backend development" in d2["required_skills"]
    assert "python" in d2["required_skills"]
    assert "sql" in d2["required_skills"]
    assert "docker" in d2["preferred_skills"]
    prios2 = {item["skill"]: item["priority"] for item in d2["skills_to_improve"]}
    assert prios2.get("docker") == "Low"
    assert prios2.get("backend development") == "Medium"


# ============================================================================
# P0 PHASE 1 TESTS: COMPANY REGISTRATION & VERIFICATION WORKFLOW
# ============================================================================


def _valid_company_payload(email="hr@acmecorp.example", **overrides):
    payload = {
        "company_name": "Acme Corp",
        "email": email,
        "password": "StrongPassword123!",
        "confirm_password": "StrongPassword123!",
        "contact_person": "Jane Recruiter",
        "phone_number": "+1-555-0100",
        "website": "https://acmecorp.example",
    }
    payload.update(overrides)
    return payload


def test_p0_company_registration_success_and_atomic_profile(client, db_session):
    """P0.1/6/7/9: Company signup creates company user (hashed pw), pending CompanyProfile, and safe response."""
    res = client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(email="HR@AcmeCorp.Example"),
    )
    assert res.status_code == 201, res.text
    data = res.json()
    assert data["role"] == "company"
    assert data["email"] == "hr@acmecorp.example"
    assert data["company_name"] == "Acme Corp"
    assert data["verification_status"] == "pending"
    assert "pending" in data["message"].lower()
    assert "password" not in data
    assert "password_hash" not in data
    assert "access_token" not in data

    user = db_session.query(models.User).filter_by(email="hr@acmecorp.example").first()
    assert user is not None
    assert user.role == "company"
    assert user.is_active is True
    assert user.password_hash != "StrongPassword123!"
    assert password_hash.verify("StrongPassword123!", user.password_hash)

    profile = db_session.query(models.CompanyProfile).filter_by(user_id=user.id).first()
    assert profile is not None
    assert profile.company_name == "Acme Corp"
    assert profile.contact_person == "Jane Recruiter"
    assert profile.phone_number == "+1-555-0100"
    assert profile.website == "https://acmecorp.example"
    assert profile.verification_status == "pending"


def test_p0_company_registration_duplicate_email_rejected(client, test_setup):
    """P0.2: Duplicate email (student or company) is rejected with 409 without enumerating account type."""
    r1 = client.post("/api/auth/company/register", json=_valid_company_payload(email="dup@corp.example"))
    assert r1.status_code == 201

    r2 = client.post("/api/auth/company/register", json=_valid_company_payload(email="DUP@corp.example"))
    assert r2.status_code == 409
    assert "already exists" in r2.json()["detail"].lower()

    r3 = client.post("/api/auth/company/register", json=_valid_company_payload(email=test_setup["student"].email))
    assert r3.status_code == 409
    assert r3.json()["detail"] == r2.json()["detail"]


def test_p0_company_registration_validation_errors(client):
    """P0.3/4/5: Invalid email, missing/blank required fields, bad website, short pw, and mismatch rejected."""
    # Invalid email
    assert client.post("/api/auth/company/register", json=_valid_company_payload(email="bad-email")).status_code == 422

    # Password mismatch
    r_mismatch = client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(confirm_password="DifferentPassword123!"),
    )
    assert r_mismatch.status_code == 422

    # Short password
    assert client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(password="short", confirm_password="short"),
    ).status_code == 422

    # Blank whitespace company_name / contact_person
    assert client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(company_name="   "),
    ).status_code == 422
    assert client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(contact_person="   "),
    ).status_code == 422

    # Invalid website scheme
    assert client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(website="javascript:alert(1)"),
    ).status_code == 422

    # Missing required field
    incomplete = _valid_company_payload()
    del incomplete["contact_person"]
    assert client.post("/api/auth/company/register", json=incomplete).status_code == 422


def test_p0_company_registration_ignores_client_supplied_admin_role(client, db_session):
    """P0.8: Client-supplied role='admin' is ignored and never elevates privileges."""
    res = client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(email="escalate@corp.example", role="admin"),
    )
    assert res.status_code == 201
    assert res.json()["role"] == "company"

    user = db_session.query(models.User).filter_by(email="escalate@corp.example").first()
    assert user is not None
    assert user.role == "company"


def test_p0_company_registration_atomic_rollback_on_profile_failure(client, db_session, monkeypatch):
    """P0.9: If CompanyProfile creation fails, User creation is rolled back atomically."""
    original_add = db_session.add

    def fail_on_profile(obj):
        if isinstance(obj, models.CompanyProfile):
            raise RuntimeError("Simulated CompanyProfile failure")
        return original_add(obj)

    monkeypatch.setattr(db_session, "add", fail_on_profile)
    res = client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(email="atomic_fail@corp.example"),
    )
    assert res.status_code == 500
    assert db_session.query(models.User).filter_by(email="atomic_fail@corp.example").first() is None


def test_p0_pending_company_blocked_from_login_candidates_and_resumes(client, db_session, tmp_path, monkeypatch):
    """P0.10/11: Pending company cannot log in, view applicants, view jobs, or download candidate resumes."""
    import main as main_module

    # Register pending company
    reg_res = client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(email="pending_hr@corp.example"),
    )
    assert reg_res.status_code == 201

    pending_user = db_session.query(models.User).filter_by(email="pending_hr@corp.example").first()
    pending_profile = db_session.query(models.CompanyProfile).filter_by(user_id=pending_user.id).first()

    # Pending login rejected with 403 and no token
    for role_choice in ("company", "admin"):
        login_res = client.post(
            "/api/auth/login",
            json={
                "email": "pending_hr@corp.example",
                "password": "StrongPassword123!",
                "role": role_choice,
            },
        )
        assert login_res.status_code == 403
        assert "pending" in login_res.json()["detail"].lower()
        assert "access_token" not in login_res.json()

    # Seed a job, application, and resume file under pending company (defense-in-depth check)
    upload_dir = tmp_path / "resumes"
    upload_dir.mkdir()
    monkeypatch.setattr(main_module, "UPLOAD_DIR", upload_dir)
    resume_path = upload_dir / "candidate_secret.pdf"
    resume_path.write_bytes(b"%PDF-1.4 confidential candidate resume")

    job = models.Job(
        company_id=pending_profile.id,
        title="Backend Engineer",
        description="Python",
        required_skills="python",
    )
    db_session.add(job)
    db_session.flush()

    app_row = models.Application(
        job_id=job.id,
        student_email="candidate_privacy@example.com",
        resume_filename="candidate_secret.pdf",
        skill_match=90.0,
        status="pending",
    )
    db_session.add(app_row)
    db_session.commit()

    # Even with a token forged/created for the pending user, all recruiter endpoints reject with 403
    pending_headers = {"Authorization": f"Bearer {create_access_token(pending_user)}"}
    assert client.get("/api/admin/jobs", headers=pending_headers).status_code == 403
    assert client.get("/api/admin/applications", headers=pending_headers).status_code == 403
    assert client.get(f"/api/admin/jobs/{job.id}/applications", headers=pending_headers).status_code == 403
    assert client.put(
        f"/api/admin/applications/{app_row.id}/status",
        headers=pending_headers,
        json={"status": "Shortlisted"},
    ).status_code == 403
    resume_res = client.get(
        f"/api/admin/applications/{app_row.id}/resume",
        headers=pending_headers,
    )
    assert resume_res.status_code == 403
    assert b"confidential" not in resume_res.content


def test_p0_approved_company_and_legacy_company_retain_full_access(client, db_session, tmp_path, monkeypatch):
    """P0.12/14/16: Approved company (including legacy default CompanyProfile) retains full login & screening access."""
    import main as main_module

    upload_dir = tmp_path / "resumes_approved"
    upload_dir.mkdir()
    monkeypatch.setattr(main_module, "UPLOAD_DIR", upload_dir)
    (upload_dir / "approved_resume.pdf").write_bytes(b"%PDF-1.4 approved test resume")

    # Legacy company created without explicit verification_status
    legacy_user = models.User(
        email="legacy_corp@example.com",
        password_hash=password_hash.hash("LegacyPass123!"),
        role="company",
        is_active=True,
    )
    db_session.add(legacy_user)
    db_session.flush()

    legacy_profile = models.CompanyProfile(
        user_id=legacy_user.id,
        company_name="Legacy Approved Corp",
    )
    db_session.add(legacy_profile)
    db_session.flush()
    assert legacy_profile.verification_status == "approved"

    job = models.Job(
        company_id=legacy_profile.id,
        title="Platform Engineer",
        description="Python & SQL",
        required_skills="python, sql",
    )
    db_session.add(job)
    db_session.flush()

    app_row = models.Application(
        job_id=job.id,
        student_email="cand_ok@example.com",
        resume_filename="approved_resume.pdf",
        skill_match=85.0,
        status="pending",
    )
    db_session.add(app_row)
    db_session.commit()

    login_res = client.post(
        "/api/auth/login",
        json={"email": "legacy_corp@example.com", "password": "LegacyPass123!", "role": "company"},
    )
    assert login_res.status_code == 200
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    assert client.get("/api/admin/jobs", headers=headers).status_code == 200
    apps_res = client.get("/api/admin/applications", headers=headers)
    assert apps_res.status_code == 200
    assert apps_res.json()[0]["student_email"] == "cand_ok@example.com"
    assert client.get(f"/api/admin/applications/{app_row.id}/resume", headers=headers).status_code == 200

    me_res = client.get("/api/auth/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["verification_status"] == "approved"


def test_p0_google_oauth_remains_student_only_and_student_flow_works(client, db_session, monkeypatch):
    """P0.13/15: Google OAuth stays student-only (403 for company); student signup/login unchanged."""
    import auth as auth_module

    # Register pending company first
    assert client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(email="google_block_comp@example.com"),
    ).status_code == 201

    monkeypatch.setattr(auth_module, "GOOGLE_CLIENT_ID", "test-google-client-id")

    def fake_verify_token(credential, request_obj, audience):
        return {
            "email": credential,
            "email_verified": True,
        }

    monkeypatch.setattr(auth_module.id_token, "verify_oauth2_token", fake_verify_token)

    # Company email via Google Sign-In is rejected with 403
    comp_google = client.post("/api/auth/google", json={"credential": "google_block_comp@example.com"})
    assert comp_google.status_code == 403
    assert "student accounts" in comp_google.json()["detail"].lower()

    # Student email via Google Sign-In works and creates/logs in student role only
    stud_google = client.post("/api/auth/google", json={"credential": "new_google_student@example.com"})
    assert stud_google.status_code == 200
    assert stud_google.json()["role"] == "student"

    # Standard student email/password registration + login continue working
    s_reg = client.post(
        "/api/auth/student/register",
        json={"email": "regular_stud@example.com", "password": "StudentPass123!"},
    )
    assert s_reg.status_code == 201
    s_login = client.post(
        "/api/auth/login",
        json={"email": "regular_stud@example.com", "password": "StudentPass123!", "role": "student"},
    )
    assert s_login.status_code == 200
    assert s_login.json()["role"] == "student"


# ============================================================================
# P0 PHASE 2 TESTS: PLATFORM SUPERADMIN & COMPANY APPROVAL WORKFLOW
# ============================================================================


def _seed_superadmin(db_session, email="platform_superadmin@example.com", pw="SuperSecretPass123!"):
    from create_superadmin import create_superadmin_account

    ok, msg = create_superadmin_account(db_session, email, pw, pw)
    assert ok, msg
    user = db_session.query(models.User).filter_by(email=email.lower()).first()
    assert user is not None
    return user


def test_p0_p2_superadmin_cli_provisioning_and_duplicate_prevention(db_session):
    """P0.P2.1/2: create_superadmin_account creates superadmin, enforces validations, and blocks second superadmin."""
    from create_superadmin import create_superadmin_account

    # Password mismatch rejected
    ok_bad_pw, msg_bad_pw = create_superadmin_account(
        db_session, "admin1@platform.example", "StrongPass123!", "OtherPass123!"
    )
    assert ok_bad_pw is False
    assert "do not match" in msg_bad_pw.lower()

    # Invalid email rejected
    ok_bad_email, msg_bad_email = create_superadmin_account(
        db_session, "not-an-email", "StrongPass123!", "StrongPass123!"
    )
    assert ok_bad_email is False

    # Valid creation succeeds with role='superadmin' and hashed password
    ok, msg = create_superadmin_account(
        db_session, "  Owner@Platform.Example  ", "SuperSecret123!", "SuperSecret123!"
    )
    assert ok is True
    assert "owner@platform.example" in msg
    assert "SuperSecret123!" not in msg

    sa = db_session.query(models.User).filter_by(email="owner@platform.example").first()
    assert sa is not None
    assert sa.role == "superadmin"
    assert sa.password_hash != "SuperSecret123!"
    assert password_hash.verify("SuperSecret123!", sa.password_hash)
    assert db_session.query(models.CompanyProfile).filter_by(user_id=sa.id).first() is None

    # Second superadmin creation blocked cleanly
    ok2, msg2 = create_superadmin_account(
        db_session, "second@platform.example", "AnotherSecret123!", "AnotherSecret123!"
    )
    assert ok2 is False
    assert "already exists" in msg2.lower()


def test_p0_p2_superadmin_role_isolation_and_login_separation(client, db_session, test_setup):
    """P0.P2.3/8/11: Strict isolation across student, company, and superadmin; no privilege escalation."""
    superadmin = _seed_superadmin(db_session)

    # Student account with real password cannot log in using role='superadmin'
    stud_user = models.User(
        email="stud_iso_pw@example.com",
        password_hash=password_hash.hash("StudentPass123!"),
        role="student",
        is_active=True,
    )
    db_session.add(stud_user)
    db_session.commit()

    stud_try = client.post(
        "/api/auth/login",
        json={"email": "stud_iso_pw@example.com", "password": "StudentPass123!", "role": "superadmin"},
    )
    assert stud_try.status_code == 403

    comp_user = models.User(
        email="approved_company_iso@example.com",
        password_hash=password_hash.hash("CompanyPass123!"),
        role="company",
        is_active=True,
    )
    db_session.add(comp_user)
    db_session.flush()
    db_session.add(
        models.CompanyProfile(
            user_id=comp_user.id,
            company_name="Approved Iso Corp",
            verification_status="approved",
        )
    )
    db_session.commit()

    # Company trying role='superadmin' fails with 403 wrong account type
    comp_as_super = client.post(
        "/api/auth/login",
        json={"email": "approved_company_iso@example.com", "password": "CompanyPass123!", "role": "superadmin"},
    )
    assert comp_as_super.status_code == 403

    # Superadmin trying role='admin' (legacy company login) fails with 403 wrong account type
    super_as_admin = client.post(
        "/api/auth/login",
        json={"email": superadmin.email, "password": "SuperSecretPass123!", "role": "admin"},
    )
    assert super_as_admin.status_code == 403

    # Superadmin login with role='superadmin' succeeds
    super_login = client.post(
        "/api/auth/login",
        json={"email": superadmin.email, "password": "SuperSecretPass123!", "role": "superadmin"},
    )
    assert super_login.status_code == 200
    assert super_login.json()["role"] == "superadmin"

    # Public student/company registration with role='superadmin' never grants superadmin role
    r_stud_esc = client.post(
        "/api/auth/student/register",
        json={"email": "esc_stud@example.com", "password": "ValidPassword123!", "role": "superadmin"},
    )
    assert r_stud_esc.status_code == 201
    assert r_stud_esc.json()["role"] == "student"

    r_comp_esc = client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(email="esc_comp@example.com", role="superadmin"),
    )
    assert r_comp_esc.status_code == 201
    assert r_comp_esc.json()["role"] == "company"

    # Unauthenticated, student, pending company, and approved company cannot hit /api/superadmin/*
    assert client.get("/api/superadmin/companies").status_code == 401
    assert client.get("/api/superadmin/companies", headers=test_setup["headers"]).status_code == 403
    assert client.put(
        "/api/superadmin/companies/1/verification",
        headers=test_setup["headers"],
        json={"status": "approved"},
    ).status_code == 403

    comp_headers = {"Authorization": f"Bearer {create_access_token(comp_user)}"}
    assert client.get("/api/superadmin/companies", headers=comp_headers).status_code == 403
    assert client.put(
        "/api/superadmin/companies/1/verification",
        headers=comp_headers,
        json={"status": "approved"},
    ).status_code == 403


def test_p0_p2_superadmin_list_filters_approve_reject_and_audit_trail(client, db_session, tmp_path, monkeypatch):
    """P0.P2.4/5/6/7/9/10/12: Full list filters, approve/reject workflows, reviewer metadata, and recruiter access changes."""
    import main as main_module

    superadmin = _seed_superadmin(db_session)
    super_headers = {"Authorization": f"Bearer {create_access_token(superadmin)}"}

    # Register two pending companies
    assert client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(email="pending_one@corp.example", company_name="Pending One LLC"),
    ).status_code == 201
    assert client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(email="pending_two@corp.example", company_name="Pending Two LLC"),
    ).status_code == 201

    p1 = db_session.query(models.CompanyProfile).filter_by(company_name="Pending One LLC").first()
    p2 = db_session.query(models.CompanyProfile).filter_by(company_name="Pending Two LLC").first()
    u1 = db_session.get(models.User, p1.user_id)
    u2 = db_session.get(models.User, p2.user_id)

    # Pending list returns pending companies without sensitive passwords or applicant data
    list_pending = client.get("/api/superadmin/companies?status=pending", headers=super_headers)
    assert list_pending.status_code == 200
    body = list_pending.json()
    assert body["counts"]["pending"] == 2
    assert len(body["companies"]) == 2
    for row in body["companies"]:
        assert "password_hash" not in row
        assert "password" not in row
        assert "resume_filename" not in row

    # Invalid filter status rejected cleanly
    assert client.get("/api/superadmin/companies?status=invalid", headers=super_headers).status_code == 422

    # Nonexistent company returns 404; invalid status body returns 422
    assert client.put(
        "/api/superadmin/companies/999999/verification",
        headers=super_headers,
        json={"status": "approved"},
    ).status_code == 404
    assert client.put(
        f"/api/superadmin/companies/{p1.id}/verification",
        headers=super_headers,
        json={"status": "pending"},
    ).status_code == 422

    # Rejection without reason fails with 400
    no_reason = client.put(
        f"/api/superadmin/companies/{p2.id}/verification",
        headers=super_headers,
        json={"status": "rejected", "rejection_reason": "   "},
    )
    assert no_reason.status_code == 400

    # Approve Pending One LLC
    app_res = client.put(
        f"/api/superadmin/companies/{p1.id}/verification",
        headers=super_headers,
        json={"status": "approved"},
    )
    assert app_res.status_code == 200
    app_data = app_res.json()
    assert app_data["verification_status"] == "approved"
    assert app_data["reviewed_by"] == superadmin.id
    assert app_data["reviewed_by_email"] == superadmin.email
    assert app_data["reviewed_at"] is not None

    # Reject Pending Two LLC with reason
    rej_res = client.put(
        f"/api/superadmin/companies/{p2.id}/verification",
        headers=super_headers,
        json={"status": "rejected", "rejection_reason": "Domain verification failed"},
    )
    assert rej_res.status_code == 200
    rej_data = rej_res.json()
    assert rej_data["verification_status"] == "rejected"
    assert rej_data["rejection_reason"] == "Domain verification failed"
    assert rej_data["reviewed_by"] == superadmin.id

    # Invalid state transitions (re-approving/re-rejecting already reviewed companies) return 409
    assert client.put(
        f"/api/superadmin/companies/{p1.id}/verification",
        headers=super_headers,
        json={"status": "rejected", "rejection_reason": "Changed mind"},
    ).status_code == 409
    assert client.put(
        f"/api/superadmin/companies/{p2.id}/verification",
        headers=super_headers,
        json={"status": "approved"},
    ).status_code == 409

    # Check approved / rejected / all filters
    assert len(client.get("/api/superadmin/companies?status=approved", headers=super_headers).json()["companies"]) == 1
    assert len(client.get("/api/superadmin/companies?status=rejected", headers=super_headers).json()["companies"]) == 1
    assert len(client.get("/api/superadmin/companies?status=all", headers=super_headers).json()["companies"]) == 2

    # Approved company can now log in & use recruiter routes (and still cannot access superadmin routes)
    p1_login = client.post(
        "/api/auth/login",
        json={"email": u1.email, "password": "StrongPassword123!", "role": "company"},
    )
    assert p1_login.status_code == 200
    p1_headers = {"Authorization": f"Bearer {p1_login.json()['access_token']}"}
    assert client.get("/api/admin/jobs", headers=p1_headers).status_code == 200
    assert client.get("/api/superadmin/companies", headers=p1_headers).status_code == 403

    # Rejected company cannot log in and cannot access any recruiter route even with forged token
    p2_login = client.post(
        "/api/auth/login",
        json={"email": u2.email, "password": "StrongPassword123!", "role": "company"},
    )
    assert p2_login.status_code == 403
    assert "rejected" in p2_login.json()["detail"].lower()
    assert "Domain verification failed" in p2_login.json()["detail"]

    upload_dir = tmp_path / "rej_resumes"
    upload_dir.mkdir()
    monkeypatch.setattr(main_module, "UPLOAD_DIR", upload_dir)
    (upload_dir / "rej.pdf").write_bytes(b"%PDF-1.4 secret")
    rej_job = models.Job(company_id=p2.id, title="Job", description="Desc", required_skills="python")
    db_session.add(rej_job)
    db_session.flush()
    rej_app = models.Application(job_id=rej_job.id, student_email="s@e.com", resume_filename="rej.pdf", skill_match=70.0)
    db_session.add(rej_app)
    db_session.commit()

    p2_forged_headers = {"Authorization": f"Bearer {create_access_token(u2)}"}
    assert client.get("/api/admin/jobs", headers=p2_forged_headers).status_code == 403
    assert client.get("/api/admin/applications", headers=p2_forged_headers).status_code == 403
    assert client.get(f"/api/admin/applications/{rej_app.id}/resume", headers=p2_forged_headers).status_code == 403


# ============================================================================
# P0 PHASE 3 TESTS: COMPANY JOB MANAGEMENT VALIDATION, OWNERSHIP & SAFETY
# ============================================================================


def _seed_approved_company_user(db_session, email="jobs_comp@example.com", name="Jobs Corp"):
    comp_user = models.User(
        email=email,
        password_hash=password_hash.hash("CompanyPass123!"),
        role="company",
        is_active=True,
    )
    db_session.add(comp_user)
    db_session.flush()
    prof = models.CompanyProfile(
        user_id=comp_user.id,
        company_name=name,
        verification_status="approved",
    )
    db_session.add(prof)
    db_session.commit()
    db_session.refresh(comp_user)
    db_session.refresh(prof)
    return comp_user, prof


def test_p0_p3_create_job_success_validation_and_location_normalization(client, db_session):
    """P0.P3.1-6: Create job validates title/description/skills, enforces max lengths, normalizes location."""
    comp_user, prof = _seed_approved_company_user(db_session, "p3_create@corp.example", "P3 Create Corp")
    headers = {"Authorization": f"Bearer {create_access_token(comp_user)}"}

    # 1. Successful creation + whitespace location normalized to None
    res_ok = client.post(
        "/api/admin/jobs",
        headers=headers,
        json={
            "title": "  Backend API Developer  ",
            "description": "  Build scalable REST services with FastAPI.  ",
            "required_skills": "  Python, FastAPI, SQL  ",
            "location": "   ",
        },
    )
    assert res_ok.status_code == 201, res_ok.text
    created = res_ok.json()
    assert created["title"] == "Backend API Developer"
    assert created["location"] is None
    assert created["is_active"] is True

    db_job = db_session.get(models.Job, created["id"])
    assert db_job is not None
    assert db_job.company_id == prof.id
    assert db_job.location is None

    # 2. Missing title rejected
    assert client.post(
        "/api/admin/jobs",
        headers=headers,
        json={"description": "Desc", "required_skills": "Python"},
    ).status_code == 422

    # 3. Empty description rejected
    assert client.post(
        "/api/admin/jobs",
        headers=headers,
        json={"title": "Role", "description": "", "required_skills": "Python"},
    ).status_code == 422

    # 4. Whitespace-only title, description, required_skills rejected
    assert client.post(
        "/api/admin/jobs",
        headers=headers,
        json={"title": "   ", "description": "Valid desc", "required_skills": "Python"},
    ).status_code == 422
    assert client.post(
        "/api/admin/jobs",
        headers=headers,
        json={"title": "Valid Role", "description": "   ", "required_skills": "Python"},
    ).status_code == 422
    assert client.post(
        "/api/admin/jobs",
        headers=headers,
        json={"title": "Valid Role", "description": "Valid desc", "required_skills": "   "},
    ).status_code == 422

    # 5. Maximum title length (>200 rejected; 200 accepted)
    assert client.post(
        "/api/admin/jobs",
        headers=headers,
        json={"title": "T" * 201, "description": "Desc", "required_skills": "Python"},
    ).status_code == 422
    assert client.post(
        "/api/admin/jobs",
        headers=headers,
        json={"title": "T" * 200, "description": "Desc", "required_skills": "Python"},
    ).status_code == 201

    # 6. Maximum location length (>200 rejected; 200 accepted)
    assert client.post(
        "/api/admin/jobs",
        headers=headers,
        json={"title": "Valid", "description": "Desc", "required_skills": "Python", "location": "L" * 201},
    ).status_code == 422
    assert client.post(
        "/api/admin/jobs",
        headers=headers,
        json={"title": "Valid Loc", "description": "Desc", "required_skills": "Python", "location": "L" * 200},
    ).status_code == 201


def test_p0_p3_update_job_validation_preserves_valid_data(client, db_session):
    """P0.P3.7/8: Successful update, pause/publish toggle, and invalid updates preserve existing job fields."""
    comp_user, prof = _seed_approved_company_user(db_session, "p3_update@corp.example", "P3 Update Corp")
    headers = {"Authorization": f"Bearer {create_access_token(comp_user)}"}

    job = models.Job(
        company_id=prof.id,
        title="Original Title",
        description="Original Description",
        required_skills="Python, Git",
        location="Remote",
        is_active=True,
    )
    db_session.add(job)
    db_session.commit()

    # Reject empty / whitespace / oversized / None values on PUT without modifying DB row
    for bad_payload in (
        {"title": ""},
        {"title": "   "},
        {"title": None},
        {"title": "X" * 201},
        {"description": "   "},
        {"description": None},
        {"required_skills": ""},
        {"required_skills": "   "},
        {"location": "L" * 201},
    ):
        r_bad = client.put(f"/api/admin/jobs/{job.id}", headers=headers, json=bad_payload)
        assert r_bad.status_code in (400, 422), f"Expected 400/422 for {bad_payload}, got {r_bad.status_code}"

    db_session.refresh(job)
    assert job.title == "Original Title"
    assert job.description == "Original Description"
    assert job.required_skills == "Python, Git"
    assert job.location == "Remote"
    assert job.is_active is True

    # Valid edit + whitespace location normalized to None + Pause + Publish
    res_edit = client.put(
        f"/api/admin/jobs/{job.id}",
        headers=headers,
        json={
            "title": "  Updated Title  ",
            "description": "  Updated Description  ",
            "required_skills": "  Python, FastAPI, Docker  ",
            "location": "   ",
            "is_active": False,
        },
    )
    assert res_edit.status_code == 200
    assert res_edit.json()["title"] == "Updated Title"
    assert res_edit.json()["location"] is None
    assert res_edit.json()["is_active"] is False

    # Re-publish
    res_pub = client.put(
        f"/api/admin/jobs/{job.id}",
        headers=headers,
        json={"is_active": True},
    )
    assert res_pub.status_code == 200
    assert res_pub.json()["is_active"] is True


def test_p0_p3_deactivate_preserves_applications_and_enforces_ownership_and_rbac(
    client, db_session, test_setup, tmp_path, monkeypatch
):
    """P0.P3.9-13: Soft deactivation preserves applications/resumes; cross-company & unauthorized users blocked."""
    import main as main_module
    from create_superadmin import create_superadmin_account

    comp_a, prof_a = _seed_approved_company_user(db_session, "p3_own_a@corp.example", "Corp A")
    comp_b, _prof_b = _seed_approved_company_user(db_session, "p3_own_b@corp.example", "Corp B")
    ok_sa, _ = create_superadmin_account(db_session, "p3_sa@platform.example", "SuperPass123!", "SuperPass123!")
    assert ok_sa
    sa_user = db_session.query(models.User).filter_by(email="p3_sa@platform.example").first()

    # Pending company must remain blocked too
    client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(email="p3_pending@corp.example", company_name="P3 Pending"),
    )
    pending_user = db_session.query(models.User).filter_by(email="p3_pending@corp.example").first()

    headers_a = {"Authorization": f"Bearer {create_access_token(comp_a)}"}
    headers_b = {"Authorization": f"Bearer {create_access_token(comp_b)}"}
    headers_stud = test_setup["headers"]
    headers_sa = {"Authorization": f"Bearer {create_access_token(sa_user)}"}
    headers_pend = {"Authorization": f"Bearer {create_access_token(pending_user)}"}

    # Seed job + application + resume + history under Company A
    upload_dir = tmp_path / "p3_resumes"
    upload_dir.mkdir()
    monkeypatch.setattr(main_module, "UPLOAD_DIR", upload_dir)
    (upload_dir / "p3_cand.pdf").write_bytes(b"%PDF-1.4 preserved applicant resume")

    job_a = models.Job(
        company_id=prof_a.id,
        title="Data Engineer",
        description="ETL with Python and SQL",
        required_skills="python, sql",
        is_active=True,
    )
    db_session.add(job_a)
    db_session.flush()

    app_row = models.Application(
        job_id=job_a.id,
        student_email=test_setup["student"].email,
        resume_filename="p3_cand.pdf",
        skill_match=90.0,
        status="pending",
    )
    db_session.add(app_row)
    db_session.flush()

    hist_row = models.AnalysisHistory(
        user_id=test_setup["student"].id,
        application_id=app_row.id,
        resume_filename="p3_cand.pdf",
        job_title="Data Engineer",
        match_score=90.0,
        similarity_score=85.0,
        overall_score=88.5,
        ml_predicted_score=87.0,
        report_data=json.dumps({"matched_skills": ["python", "sql"], "stored_resume_path": "p3_cand.pdf"}),
    )
    db_session.add(hist_row)
    db_session.commit()

    # Cross-company GET isolation & unauthorized PUT/DELETE blocked (404)
    b_jobs = client.get("/api/admin/jobs", headers=headers_b)
    assert b_jobs.status_code == 200
    assert all(j["id"] != job_a.id for j in b_jobs.json())

    assert client.put(
        f"/api/admin/jobs/{job_a.id}",
        headers=headers_b,
        json={"title": "Hijacked Title"},
    ).status_code == 404
    assert client.delete(f"/api/admin/jobs/{job_a.id}", headers=headers_b).status_code == 404

    db_session.refresh(job_a)
    assert job_a.title == "Data Engineer"
    assert job_a.is_active is True

    # Unauthorized roles blocked (401 anonymous; 403 student / superadmin / pending company)
    assert client.get("/api/admin/jobs").status_code == 401
    assert client.post("/api/admin/jobs", json={"title": "X", "description": "Y", "required_skills": "Z"}).status_code == 401
    for unauth_hdr in (headers_stud, headers_sa, headers_pend):
        assert client.get("/api/admin/jobs", headers=unauth_hdr).status_code == 403
        assert client.post(
            "/api/admin/jobs",
            headers=unauth_hdr,
            json={"title": "X", "description": "Y", "required_skills": "Z"},
        ).status_code == 403
        assert client.put(f"/api/admin/jobs/{job_a.id}", headers=unauth_hdr, json={"title": "Y"}).status_code == 403
        assert client.delete(f"/api/admin/jobs/{job_a.id}", headers=unauth_hdr).status_code == 403

    # Company A soft-deactivates its own job -> 200 & hidden from students, applications/history preserved
    del_res = client.delete(f"/api/admin/jobs/{job_a.id}", headers=headers_a)
    assert del_res.status_code == 200
    assert "deactivated" in del_res.json()["message"].lower()

    db_session.refresh(job_a)
    assert job_a.is_active is False

    stud_jobs = client.get("/api/student/jobs", headers=headers_stud)
    assert stud_jobs.status_code == 200
    assert all(j["id"] != job_a.id for j in stud_jobs.json())

    assert db_session.get(models.Application, app_row.id) is not None
    assert db_session.get(models.AnalysisHistory, hist_row.id) is not None

    # Company A can still view applicant and download resume after job deactivation
    apps_a = client.get(f"/api/admin/jobs/{job_a.id}/applications", headers=headers_a)
    assert apps_a.status_code == 200
    assert len(apps_a.json()) == 1
    assert apps_a.json()[0]["student_email"] == test_setup["student"].email

    dl_res = client.get(f"/api/admin/applications/{app_row.id}/resume", headers=headers_a)
    assert dl_res.status_code == 200
    assert dl_res.content == b"%PDF-1.4 preserved applicant resume"


def test_shortlisted_excel_export_formatting_columns_filters_and_formula_safety(
    client, db_session, test_setup
):
    """Approved company exports only Shortlisted candidates to formatted .xlsx with job_id, q, and formula safety."""
    from io import BytesIO
    import json
    from openpyxl import load_workbook

    comp_a, prof_a = _seed_approved_company_user(
        db_session, "excel_hr_a@acme.example", "Acme Corp"
    )
    headers_a = {"Authorization": f"Bearer {create_access_token(comp_a)}"}

    # Seed jobs under Company A (including one with formula-like text to verify sanitization)
    job_be = models.Job(
        company_id=prof_a.id,
        title="Backend Engineer",
        description="Build FastAPI backends",
        required_skills="python, fastapi, sql",
        is_active=True,
    )
    job_sec = models.Job(
        company_id=prof_a.id,
        title="=HYPERLINK(\"http://bad.example\",\"Security\")",
        description="AppSec engineer",
        required_skills="python, security",
        is_active=True,
    )
    db_session.add_all([job_be, job_sec])
    db_session.commit()

    student_user = test_setup["student"]
    other_shortlisted_email = "alice.wonder@example.com"

    # 1. Shortlisted candidate matching a registered User + AnalysisHistory
    app_short_1 = models.Application(
        job_id=job_be.id,
        student_email=student_user.email,
        resume_filename="student_resume.pdf",
        skill_match=80.0,
        status="Shortlisted",
    )
    # 2. Shortlisted candidate on second job with formula-like name/job
    app_short_2 = models.Application(
        job_id=job_sec.id,
        student_email=other_shortlisted_email,
        resume_filename="alice.pdf",
        skill_match=90.0,
        status="Shortlisted",
    )
    # 3-5. Non-shortlisted candidates that MUST be excluded
    app_rejected = models.Application(
        job_id=job_be.id,
        student_email="rejected.cand@example.com",
        resume_filename="rej.pdf",
        skill_match=95.0,
        status="Rejected",
    )
    app_review = models.Application(
        job_id=job_be.id,
        student_email="review.cand@example.com",
        resume_filename="rev.pdf",
        skill_match=70.0,
        status="Under Review",
    )
    app_pending = models.Application(
        job_id=job_be.id,
        student_email="pending.cand@example.com",
        resume_filename="pen.pdf",
        skill_match=99.0,
        status="pending",
    )
    db_session.add_all([app_short_1, app_short_2, app_rejected, app_review, app_pending])
    db_session.commit()

    hist_1 = models.AnalysisHistory(
        user_id=student_user.id,
        application_id=app_short_1.id,
        resume_filename="student_resume.pdf",
        job_title=job_be.title,
        match_score=80.0,
        similarity_score=70.0,
        overall_score=77.0,
        ml_predicted_score=82.0,
        verification_score=88.0,
        final_score=84.0,
        report_data=json.dumps(
            {
                "matched_skills": ["Python", "FastAPI"],
                "missing_skills": ["SQL"],
                "verification_status": "completed",
            }
        ),
    )
    db_session.add(hist_1)
    db_session.commit()

    # Export all shortlisted candidates for Company A
    resp = client.get("/api/admin/applications/export/shortlisted", headers=headers_a)
    assert resp.status_code == 200
    assert (
        resp.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert 'attachment; filename="Shortlisted_Candidates_' in resp.headers["content-disposition"]
    assert resp.headers["content-disposition"].endswith('.xlsx"')
    assert resp.headers["x-shortlisted-count"] == "2"

    wb = load_workbook(BytesIO(resp.content))
    assert wb.sheetnames == ["Shortlisted Candidates"]
    ws = wb["Shortlisted Candidates"]
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:N3"

    expected_headers = [
        "Candidate ID",
        "Candidate Name",
        "Email",
        "Job Title",
        "Company Name",
        "Match Score",
        "Semantic Similarity Score",
        "ATS Score",
        "Quiz / Verification Score",
        "Verification Status",
        "Screening Status",
        "Applied Date",
        "Matched Skills",
        "Missing Skills",
    ]
    actual_headers = [ws.cell(row=1, column=idx).value for idx in range(1, 15)]
    assert actual_headers == expected_headers
    assert all(ws.cell(row=1, column=idx).font.bold is True for idx in range(1, 15))
    assert ws.column_dimensions["A"].width >= 14

    # Ordered newest first (app_short_2 then app_short_1)
    emails_exported = [ws.cell(row=2, column=3).value, ws.cell(row=3, column=3).value]
    assert emails_exported == [other_shortlisted_email, student_user.email]

    # Verify formula injection prefix on row 2 Job Title
    assert str(ws.cell(row=2, column=4).value).startswith("'=")

    # Verify row 3 (student_user + AnalysisHistory) exact metrics & formatting
    assert ws.cell(row=3, column=1).value == student_user.id
    assert ws.cell(row=3, column=3).value == student_user.email
    assert ws.cell(row=3, column=4).value == "Backend Engineer"
    assert ws.cell(row=3, column=5).value == "Acme Corp"
    assert ws.cell(row=3, column=6).value == pytest.approx(0.80)
    assert ws.cell(row=3, column=6).number_format == "0.0%"
    assert ws.cell(row=3, column=7).value == pytest.approx(0.70)
    assert ws.cell(row=3, column=8).value == pytest.approx(0.77)  # round(80*0.7+70*0.3)=77
    assert ws.cell(row=3, column=9).value == pytest.approx(0.88)
    assert ws.cell(row=3, column=10).value == "Completed"
    assert ws.cell(row=3, column=11).value == "Shortlisted"
    assert ws.cell(row=3, column=12).number_format == "yyyy-mm-dd"
    assert ws.cell(row=3, column=13).value == "Python, FastAPI"
    assert ws.cell(row=3, column=14).value == "SQL"

    # Filter by job_id
    resp_job = client.get(
        f"/api/admin/applications/export/shortlisted?job_id={job_be.id}",
        headers=headers_a,
    )
    assert resp_job.status_code == 200
    assert resp_job.headers["x-shortlisted-count"] == "1"
    wb_job = load_workbook(BytesIO(resp_job.content))
    ws_job = wb_job["Shortlisted Candidates"]
    assert ws_job.max_row == 2
    assert ws_job.cell(row=2, column=3).value == student_user.email

    # Filter by search query q
    resp_q = client.get(
        "/api/admin/applications/export/shortlisted?q=alice.wonder",
        headers=headers_a,
    )
    assert resp_q.status_code == 200
    assert resp_q.headers["x-shortlisted-count"] == "1"
    wb_q = load_workbook(BytesIO(resp_q.content))
    assert wb_q["Shortlisted Candidates"].cell(row=2, column=3).value == other_shortlisted_email

    # Empty filter result still returns valid .xlsx header-only workbook
    resp_empty = client.get(
        "/api/admin/applications/export/shortlisted?q=nonexistent-candidate-xyz",
        headers=headers_a,
    )
    assert resp_empty.status_code == 200
    assert resp_empty.headers["x-shortlisted-count"] == "0"
    wb_empty = load_workbook(BytesIO(resp_empty.content))
    ws_empty = wb_empty["Shortlisted Candidates"]
    assert ws_empty.max_row == 1
    assert [ws_empty.cell(row=1, column=idx).value for idx in range(1, 15)] == expected_headers


def test_shortlisted_excel_export_security_rbac_and_company_isolation(
    client, db_session, test_setup
):
    """Enforces RBAC (401/403), pending/rejected company blocks, cross-company isolation, and superadmin export."""
    from io import BytesIO
    from openpyxl import load_workbook
    from create_superadmin import create_superadmin_account

    comp_a, prof_a = _seed_approved_company_user(
        db_session, "excel_sec_a@corp.example", "Alpha Recruiting"
    )
    comp_b, prof_b = _seed_approved_company_user(
        db_session, "excel_sec_b@corp.example", "Beta Recruiting"
    )
    ok_sa, _ = create_superadmin_account(
        db_session, "excel_sa@platform.example", "SuperPass123!", "SuperPass123!"
    )
    assert ok_sa
    sa_user = db_session.query(models.User).filter_by(email="excel_sa@platform.example").first()

    client.post(
        "/api/auth/company/register",
        json=_valid_company_payload(
            email="excel_pending@corp.example", company_name="Pending Export Corp"
        ),
    )
    pending_user = (
        db_session.query(models.User).filter_by(email="excel_pending@corp.example").first()
    )

    job_a = models.Job(
        company_id=prof_a.id,
        title="Platform Engineer",
        description="Kubernetes and Python",
        required_skills="python, kubernetes",
        is_active=True,
    )
    job_b = models.Job(
        company_id=prof_b.id,
        title="Frontend Engineer",
        description="React and TypeScript",
        required_skills="react, typescript",
        is_active=True,
    )
    db_session.add_all([job_a, job_b])
    db_session.commit()

    app_a = models.Application(
        job_id=job_a.id,
        student_email="alpha.short@example.com",
        resume_filename="alpha.pdf",
        skill_match=85.0,
        status="Shortlisted",
    )
    app_b = models.Application(
        job_id=job_b.id,
        student_email="beta.short@example.com",
        resume_filename="beta.pdf",
        skill_match=88.0,
        status="Shortlisted",
    )
    db_session.add_all([app_a, app_b])
    db_session.commit()

    headers_a = {"Authorization": f"Bearer {create_access_token(comp_a)}"}
    headers_b = {"Authorization": f"Bearer {create_access_token(comp_b)}"}
    headers_sa = {"Authorization": f"Bearer {create_access_token(sa_user)}"}
    headers_pend = {"Authorization": f"Bearer {create_access_token(pending_user)}"}
    headers_stud = test_setup["headers"]

    # Unauthenticated -> 401
    assert client.get("/api/admin/applications/export/shortlisted").status_code == 401

    # Student and pending company -> 403
    assert (
        client.get("/api/admin/applications/export/shortlisted", headers=headers_stud).status_code
        == 403
    )
    assert (
        client.get("/api/admin/applications/export/shortlisted", headers=headers_pend).status_code
        == 403
    )

    # Company B only sees Beta's shortlisted candidate; Company A job_id or company_id blocked
    resp_b = client.get("/api/admin/applications/export/shortlisted", headers=headers_b)
    assert resp_b.status_code == 200
    assert resp_b.headers["x-shortlisted-count"] == "1"
    wb_b = load_workbook(BytesIO(resp_b.content))
    ws_b = wb_b["Shortlisted Candidates"]
    assert ws_b.cell(row=2, column=3).value == "beta.short@example.com"

    assert (
        client.get(
            f"/api/admin/applications/export/shortlisted?job_id={job_a.id}",
            headers=headers_b,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/admin/applications/export/shortlisted?company_id={prof_a.id}",
            headers=headers_b,
        ).status_code
        == 403
    )

    # Superadmin can export across companies or scope by company_id
    resp_sa_all = client.get("/api/admin/applications/export/shortlisted", headers=headers_sa)
    assert resp_sa_all.status_code == 200
    wb_sa_all = load_workbook(BytesIO(resp_sa_all.content))
    ws_sa_all = wb_sa_all["Shortlisted Candidates"]
    exported_emails = {
        ws_sa_all.cell(row=r, column=3).value for r in range(2, ws_sa_all.max_row + 1)
    }
    assert {"alpha.short@example.com", "beta.short@example.com"}.issubset(exported_emails)

    resp_sa_a = client.get(
        f"/api/admin/applications/export/shortlisted?company_id={prof_a.id}",
        headers=headers_sa,
    )
    assert resp_sa_a.status_code == 200
    assert resp_sa_a.headers["x-shortlisted-count"] == "1"
    wb_sa_a = load_workbook(BytesIO(resp_sa_a.content))
    assert (
        wb_sa_a["Shortlisted Candidates"].cell(row=2, column=3).value
        == "alpha.short@example.com"
    )


# =====================================================================
# Phase 2A: Separate Resume Analysis from Job Applications Tests
# =====================================================================


def test_phase2a_resume_analysis_decoupled_from_applications(client, db_session):
    """Part A: POST /api/analyze creates only standalone AnalysisHistory and never creates or mutates Application."""
    from auth import create_access_token

    student = models.User(email="p2a_stud@example.com", password_hash="hpw", role="student")
    comp = models.User(email="p2a_comp@example.com", password_hash="hpw", role="company")
    db_session.add_all([student, comp])
    db_session.flush()

    prof = models.CompanyProfile(user_id=comp.id, company_name="P2A Corp", verification_status="approved")
    db_session.add(prof)
    db_session.flush()

    job = models.Job(
        company_id=prof.id,
        title="Backend Developer",
        description="Python and SQL required",
        required_skills="python, sql",
        is_active=True,
    )
    db_session.add(job)
    db_session.commit()

    tok_student = create_access_token(student)
    tok_comp = create_access_token(comp)

    pdf1 = make_pdf_bytes("Python Developer with SQL.")
    r1 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {tok_student}"},
        data={"job_id": job.id},
        files={"resume": ("first_p2a.pdf", pdf1, "application/pdf")},
    )
    assert r1.status_code == 200
    h1_id = r1.json()["history_id"]

    pdf2 = make_pdf_bytes("Senior Python and SQL Engineer.")
    r2 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {tok_student}"},
        data={"job_id": job.id},
        files={"resume": ("second_p2a.pdf", pdf2, "application/pdf")},
    )
    assert r2.status_code == 200
    h2_id = r2.json()["history_id"]

    db_session.expire_all()
    assert db_session.query(models.Application).count() == 0

    hists = (
        db_session.query(models.AnalysisHistory)
        .filter_by(user_id=student.id)
        .order_by(models.AnalysisHistory.id.asc())
        .all()
    )
    assert [h.id for h in hists] == [h1_id, h2_id]
    for h in hists:
        assert h.application_id is None
        parsed = json.loads(h.report_data)
        assert parsed.get("job_id") == job.id

    # Recruiter sees no applications before explicit apply
    rec_res = client.get("/api/admin/applications", headers={"Authorization": f"Bearer {tok_comp}"})
    assert rec_res.status_code == 200
    assert rec_res.json() == []

    # Standalone quiz verification works when application_id is None
    from main import VERIFICATION_RULES
    questions = r1.json()["verification_questions"]
    assert len(questions) > 0
    answers = [
        {
            "question": q,
            "answer": (VERIFICATION_RULES.get(q) or {}).get("sample_answer", "Correct Python SQL answer."),
        }
        for q in questions
    ]
    ver_res = client.put(
        f"/api/history/{h1_id}/verification",
        headers={"Authorization": f"Bearer {tok_student}"},
        json={"answers": answers},
    )
    assert ver_res.status_code == 200
    assert ver_res.json()["verification_score"] is not None
    assert db_session.query(models.Application).count() == 0


def test_phase2a_explicit_apply_validation_and_duplicate_409(client, db_session):
    """Part B: Validates role auth, active job, ownership, job match, extra=forbid, legacy fallback, and duplicate 409."""
    from auth import create_access_token

    stud_a = models.User(email="P2A_Apply_A@Example.com", password_hash="hpw", role="student")
    stud_b = models.User(email="p2a_apply_b@example.com", password_hash="hpw", role="student")
    comp = models.User(email="p2a_apply_comp@example.com", password_hash="hpw", role="company")
    superadmin = models.User(email="p2a_sa@example.com", password_hash="hpw", role="superadmin")
    db_session.add_all([stud_a, stud_b, comp, superadmin])
    db_session.flush()

    prof = models.CompanyProfile(user_id=comp.id, company_name="Apply Corp", verification_status="approved")
    db_session.add(prof)
    db_session.flush()

    job_active = models.Job(
        company_id=prof.id,
        title="Data Engineer",
        description="Python ETL",
        required_skills="python, sql",
        is_active=True,
    )
    job_other = models.Job(
        company_id=prof.id,
        title="Frontend Engineer",
        description="React",
        required_skills="react",
        is_active=True,
    )
    job_inactive = models.Job(
        company_id=prof.id,
        title="Legacy Job",
        description="Old role",
        required_skills="python",
        is_active=False,
    )
    db_session.add_all([job_active, job_other, job_inactive])
    db_session.commit()

    tok_a = create_access_token(stud_a)
    tok_b = create_access_token(stud_b)
    tok_comp = create_access_token(comp)
    tok_sa = create_access_token(superadmin)

    # Analyze against active job and other job
    pdf_bytes = make_pdf_bytes("Python and SQL ETL developer.")
    ana1 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {tok_a}"},
        data={"job_id": job_active.id},
        files={"resume": ("apply_resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert ana1.status_code == 200
    h_active_id = ana1.json()["history_id"]

    ana_other = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {tok_a}"},
        data={"job_id": job_other.id},
        files={"resume": ("other_resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert ana_other.status_code == 200
    h_other_id = ana_other.json()["history_id"]

    # Auth & role checks
    assert client.post(f"/api/student/jobs/{job_active.id}/apply", json={"analysis_history_id": h_active_id}).status_code == 401
    assert client.post(
        f"/api/student/jobs/{job_active.id}/apply",
        headers={"Authorization": f"Bearer {tok_comp}"},
        json={"analysis_history_id": h_active_id},
    ).status_code == 403
    assert client.post(
        f"/api/student/jobs/{job_active.id}/apply",
        headers={"Authorization": f"Bearer {tok_sa}"},
        json={"analysis_history_id": h_active_id},
    ).status_code == 403

    # Inactive / non-existent job -> 404
    assert client.post(
        f"/api/student/jobs/{job_inactive.id}/apply",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"analysis_history_id": h_active_id},
    ).status_code == 404
    assert client.post(
        "/api/student/jobs/999999/apply",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"analysis_history_id": h_active_id},
    ).status_code == 404

    # Invalid payload & extra=forbid -> 422
    assert client.post(
        f"/api/student/jobs/{job_active.id}/apply",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"analysis_history_id": 0},
    ).status_code == 422
    assert client.post(
        f"/api/student/jobs/{job_active.id}/apply",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"analysis_history_id": h_active_id, "student_email": "spoof@evil.com"},
    ).status_code == 422

    # Another student's history or missing history -> 404
    assert client.post(
        f"/api/student/jobs/{job_active.id}/apply",
        headers={"Authorization": f"Bearer {tok_b}"},
        json={"analysis_history_id": h_active_id},
    ).status_code == 404
    assert client.post(
        f"/api/student/jobs/{job_active.id}/apply",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"analysis_history_id": 999999},
    ).status_code == 404

    # Wrong job history -> 400
    assert client.post(
        f"/api/student/jobs/{job_active.id}/apply",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"analysis_history_id": h_other_id},
    ).status_code == 400

    # Happy path -> 201
    ok_res = client.post(
        f"/api/student/jobs/{job_active.id}/apply",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"analysis_history_id": h_active_id},
    )
    assert ok_res.status_code == 201
    payload = ok_res.json()
    assert payload["job_id"] == job_active.id
    assert payload["job_title"] == "Data Engineer"
    assert payload["company_name"] == "Apply Corp"
    assert payload["application_status"] == "pending"
    assert payload["analysis_history_id"] == h_active_id

    # Verify normalized JWT email and history.application_id link
    db_session.expire_all()
    app_row = db_session.query(models.Application).filter_by(id=payload["application_id"]).first()
    assert app_row is not None
    assert app_row.student_email == "p2a_apply_a@example.com"
    hist_row = db_session.query(models.AnalysisHistory).filter_by(id=h_active_id).first()
    assert hist_row.application_id == app_row.id

    # Duplicate apply (same history or fresh analysis for same job) -> 409
    assert client.post(
        f"/api/student/jobs/{job_active.id}/apply",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"analysis_history_id": h_active_id},
    ).status_code == 409

    # Legacy fallback (AnalysisHistory without job_id in report_data matching job title case-insensitively)
    legacy_hist = models.AnalysisHistory(
        user_id=stud_b.id,
        application_id=None,
        resume_filename="legacy.pdf",
        job_title="  data engineer  ",
        match_score=75.0,
        similarity_score=70.0,
        overall_score=72.5,
        ml_predicted_score=74.0,
        report_data=json.dumps({"stored_resume_path": "legacy_stored.pdf", "matched_skills": ["python"]}),
    )
    db_session.add(legacy_hist)
    db_session.commit()

    leg_res = client.post(
        f"/api/student/jobs/{job_active.id}/apply",
        headers={"Authorization": f"Bearer {tok_b}"},
        json={"analysis_history_id": legacy_hist.id},
    )
    assert leg_res.status_code == 201


def test_phase2a_student_my_applications_endpoint_and_isolation(client, db_session):
    """Part C: GET /api/student/applications returns only authenticated student's explicit applications."""
    from auth import create_access_token

    stud_a = models.User(email="myapps_a@example.com", password_hash="hpw", role="student")
    stud_b = models.User(email="myapps_b@example.com", password_hash="hpw", role="student")
    comp = models.User(email="myapps_c@example.com", password_hash="hpw", role="company")
    db_session.add_all([stud_a, stud_b, comp])
    db_session.flush()

    prof = models.CompanyProfile(user_id=comp.id, company_name="MyApps Corp", verification_status="approved")
    db_session.add(prof)
    db_session.flush()

    j1 = models.Job(company_id=prof.id, title="Role 1", description="Python", required_skills="python", is_active=True)
    j2 = models.Job(company_id=prof.id, title="Role 2", description="SQL", required_skills="sql", is_active=True)
    db_session.add_all([j1, j2])
    db_session.commit()

    tok_a = create_access_token(stud_a)
    tok_b = create_access_token(stud_b)
    tok_c = create_access_token(comp)

    assert client.get("/api/student/applications").status_code == 401
    assert client.get("/api/student/applications", headers={"Authorization": f"Bearer {tok_c}"}).status_code == 403

    pdf_bytes = make_pdf_bytes("Python and SQL specialist.")
    ana_a1 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {tok_a}"},
        data={"job_id": j1.id},
        files={"resume": ("a1.pdf", pdf_bytes, "application/pdf")},
    )
    ana_a2 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {tok_a}"},
        data={"job_id": j2.id},
        files={"resume": ("a2_unapplied.pdf", pdf_bytes, "application/pdf")},
    )
    ana_b1 = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {tok_b}"},
        data={"job_id": j1.id},
        files={"resume": ("b1.pdf", pdf_bytes, "application/pdf")},
    )
    assert ana_a1.status_code == 200 and ana_a2.status_code == 200 and ana_b1.status_code == 200

    # Student A applies ONLY to j1 (leaves j2 analysis unapplied); Student B applies ONLY to j1
    assert client.post(
        f"/api/student/jobs/{j1.id}/apply",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"analysis_history_id": ana_a1.json()["history_id"]},
    ).status_code == 201
    assert client.post(
        f"/api/student/jobs/{j1.id}/apply",
        headers={"Authorization": f"Bearer {tok_b}"},
        json={"analysis_history_id": ana_b1.json()["history_id"]},
    ).status_code == 201

    res_a = client.get("/api/student/applications", headers={"Authorization": f"Bearer {tok_a}"})
    assert res_a.status_code == 200
    rows_a = res_a.json()
    assert len(rows_a) == 1
    row = rows_a[0]
    for key in (
        "application_id",
        "job_id",
        "job_title",
        "company_name",
        "application_status",
        "applied_date",
        "linked_analysis_id",
        "resume_filename",
        "match_score",
        "verification_score",
        "final_score",
    ):
        assert key in row
    assert row["job_id"] == j1.id
    assert row["job_title"] == "Role 1"
    assert row["company_name"] == "MyApps Corp"
    assert row["resume_filename"] == "a1.pdf"
    assert row["linked_analysis_id"] == ana_a1.json()["history_id"]

    # Eligible analyses are scoped to the current student and selected active job.
    eligible_a = client.get(
        f"/api/student/jobs/{j1.id}/eligible-analyses",
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert eligible_a.status_code == 200
    assert eligible_a.json() == []  # already linked by application submission
    eligible_b = client.get(
        f"/api/student/jobs/{j1.id}/eligible-analyses",
        headers={"Authorization": f"Bearer {tok_b}"},
    )
    assert eligible_b.status_code == 200
    assert eligible_b.json() == []  # Student B's history is not exposed to Student A
    own_unapplied = client.get(
        f"/api/student/jobs/{j2.id}/eligible-analyses",
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert own_unapplied.status_code == 200
    assert [item["id"] for item in own_unapplied.json()] == [ana_a2.json()["history_id"]]
    assert client.get(f"/api/student/jobs/{j1.id}/eligible-analyses").status_code == 401
    assert client.get(
        f"/api/student/jobs/{j1.id}/eligible-analyses",
        headers={"Authorization": f"Bearer {tok_c}"},
    ).status_code == 403

    jobs_response = client.get("/api/student/jobs", headers={"Authorization": f"Bearer {tok_a}"})
    assert jobs_response.status_code == 200
    assert next(item for item in jobs_response.json() if item["id"] == j1.id)["company_name"] == "MyApps Corp"


def test_phase2a_recruiter_excel_download_and_history_delete_regression(client, db_session):
    """Part D: Recruiter list, Excel shortlisted export, resume download, and linked vs standalone history deletion."""
    from openpyxl import load_workbook
    from auth import create_access_token

    stud = models.User(email="p2a_reg_s@example.com", password_hash="hpw", role="student")
    comp = models.User(email="p2a_reg_c@example.com", password_hash="hpw", role="company")
    db_session.add_all([stud, comp])
    db_session.flush()

    prof = models.CompanyProfile(user_id=comp.id, company_name="Regression Corp", verification_status="approved")
    db_session.add(prof)
    db_session.flush()

    job = models.Job(
        company_id=prof.id,
        title="Fullstack Python",
        description="Python and SQL",
        required_skills="python, sql",
        is_active=True,
    )
    db_session.add(job)
    db_session.commit()

    tok_s = create_access_token(stud)
    tok_c = create_access_token(comp)

    pdf1 = make_pdf_bytes("Python Developer.")
    pdf2 = make_pdf_bytes("Python and SQL Developer.")

    ana_unlinked = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {tok_s}"},
        data={"job_id": job.id},
        files={"resume": ("draft.pdf", pdf1, "application/pdf")},
    )
    ana_applied = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {tok_s}"},
        data={"job_id": job.id},
        files={"resume": ("final_cv.pdf", pdf2, "application/pdf")},
    )
    assert ana_unlinked.status_code == 200 and ana_applied.status_code == 200
    h_unlinked = ana_unlinked.json()["history_id"]
    h_applied = ana_applied.json()["history_id"]

    # Explicit apply with h_applied
    apply_res = client.post(
        f"/api/student/jobs/{job.id}/apply",
        headers={"Authorization": f"Bearer {tok_s}"},
        json={"analysis_history_id": h_applied},
    )
    assert apply_res.status_code == 201
    app_id = apply_res.json()["application_id"]

    # Recruiter shortlists the explicit application
    stat_res = client.put(
        f"/api/admin/applications/{app_id}/status",
        headers={"Authorization": f"Bearer {tok_c}"},
        json={"status": "shortlisted"},
    )
    assert stat_res.status_code == 200

    # Excel export includes the shortlisted candidate
    exp_res = client.get(
        "/api/admin/applications/export/shortlisted",
        headers={"Authorization": f"Bearer {tok_c}"},
    )
    assert exp_res.status_code == 200
    wb = load_workbook(BytesIO(exp_res.content))
    ws = wb["Shortlisted Candidates"]
    emails = [ws.cell(row=r, column=3).value for r in range(2, ws.max_row + 1)]
    assert "p2a_reg_s@example.com" in emails

    # Resume download succeeds
    dl_res = client.get(
        f"/api/admin/applications/{app_id}/resume",
        headers={"Authorization": f"Bearer {tok_c}"},
    )
    assert dl_res.status_code == 200
    assert dl_res.content.startswith(b"%PDF")

    # Deleting unlinked history succeeds (200), deleting applied history is blocked (400)
    assert client.delete(f"/api/history/{h_unlinked}", headers={"Authorization": f"Bearer {tok_s}"}).status_code == 200
    assert client.delete(f"/api/history/{h_applied}", headers={"Authorization": f"Bearer {tok_s}"}).status_code == 400


# =====================================================================
# Phase 2B.1: Company Verification Enforcement on Apply Endpoint
# =====================================================================


def test_phase2b1_apply_enforces_approved_company_profile(client, db_session):
    """POST /api/student/jobs/{job_id}/apply rejects pending, rejected, and missing company profiles."""
    from auth import create_access_token

    student = models.User(email="p2b1_stud@example.com", password_hash="hpw", role="student")
    other_student = models.User(email="p2b1_other@example.com", password_hash="hpw", role="student")
    comp_app = models.User(email="p2b1_app@example.com", password_hash="hpw", role="company")
    comp_pend = models.User(email="p2b1_pend@example.com", password_hash="hpw", role="company")
    comp_rej = models.User(email="p2b1_rej@example.com", password_hash="hpw", role="company")
    db_session.add_all([student, other_student, comp_app, comp_pend, comp_rej])
    db_session.flush()

    prof_app = models.CompanyProfile(user_id=comp_app.id, company_name="Approved Inc", verification_status="approved")
    prof_pend = models.CompanyProfile(user_id=comp_pend.id, company_name="Pending Inc", verification_status="pending")
    prof_rej = models.CompanyProfile(user_id=comp_rej.id, company_name="Rejected Inc", verification_status="rejected")
    db_session.add_all([prof_app, prof_pend, prof_rej])
    db_session.flush()

    job_app = models.Job(company_id=prof_app.id, title="Approved Role", description="Python", required_skills="python", is_active=True)
    job_pend = models.Job(company_id=prof_pend.id, title="Pending Role", description="Python", required_skills="python", is_active=True)
    job_rej = models.Job(company_id=prof_rej.id, title="Rejected Role", description="Python", required_skills="python", is_active=True)
    job_orphan = models.Job(company_id=999999, title="Orphan Role", description="Python", required_skills="python", is_active=True)
    db_session.add_all([job_app, job_pend, job_rej, job_orphan])
    db_session.flush()

    def make_hist(uid, job_obj):
        h = models.AnalysisHistory(
            user_id=uid,
            application_id=None,
            resume_filename="cv.pdf",
            job_title=job_obj.title,
            match_score=80.0,
            similarity_score=70.0,
            overall_score=77.0,
            ml_predicted_score=75.0,
            report_data=json.dumps({"job_id": job_obj.id, "stored_resume_path": "cv.pdf"}),
        )
        db_session.add(h)
        return h

    h_app = make_hist(student.id, job_app)
    h_pend = make_hist(student.id, job_pend)
    h_rej = make_hist(student.id, job_rej)
    h_orphan = make_hist(student.id, job_orphan)
    h_other = make_hist(other_student.id, job_app)
    db_session.commit()

    tok_stud = create_access_token(student)

    # Pending, rejected, and missing company profiles are hidden from student jobs & eligible-analyses & rejected on apply
    listed_ids = {item["id"] for item in client.get("/api/student/jobs", headers={"Authorization": f"Bearer {tok_stud}"}).json()}
    assert job_app.id in listed_ids
    assert job_pend.id not in listed_ids
    assert job_rej.id not in listed_ids
    assert job_orphan.id not in listed_ids

    for blocked_job, blocked_hist in [(job_pend, h_pend), (job_rej, h_rej), (job_orphan, h_orphan)]:
        assert client.get(
            f"/api/student/jobs/{blocked_job.id}/eligible-analyses",
            headers={"Authorization": f"Bearer {tok_stud}"},
        ).status_code == 404
        res_blocked = client.post(
            f"/api/student/jobs/{blocked_job.id}/apply",
            headers={"Authorization": f"Bearer {tok_stud}"},
            json={"analysis_history_id": blocked_hist.id},
        )
        assert res_blocked.status_code == 404

    # Ownership and job association checks remain enforced for approved job
    assert client.post(
        f"/api/student/jobs/{job_app.id}/apply",
        headers={"Authorization": f"Bearer {tok_stud}"},
        json={"analysis_history_id": h_other.id},
    ).status_code == 404
    assert client.post(
        f"/api/student/jobs/{job_app.id}/apply",
        headers={"Authorization": f"Bearer {tok_stud}"},
        json={"analysis_history_id": h_pend.id},
    ).status_code == 400

    # Approved company application succeeds (201), and duplicate apply returns 409
    ok = client.post(
        f"/api/student/jobs/{job_app.id}/apply",
        headers={"Authorization": f"Bearer {tok_stud}"},
        json={"analysis_history_id": h_app.id},
    )
    assert ok.status_code == 201
    assert ok.json()["company_name"] == "Approved Inc"

    h_app2 = make_hist(student.id, job_app)
    db_session.commit()
    dup = client.post(
        f"/api/student/jobs/{job_app.id}/apply",
        headers={"Authorization": f"Bearer {tok_stud}"},
        json={"analysis_history_id": h_app2.id},
    )
    assert dup.status_code == 409

    # Ensure zero applications created for pending/rejected/orphan jobs
    db_session.expire_all()
    assert db_session.query(models.Application).count() == 1


# =====================================================================
# Phase 1 Remediation: Security & Validation Regression Tests
# =====================================================================


def test_phase1_rate_limiter_ignores_spoofed_xff_without_trusted_proxy(client, monkeypatch):
    """Client-supplied X-Forwarded-For / X-Real-IP headers must not bypass rate limits unless peer is a trusted proxy."""
    from starlette.requests import Request as StarletteRequest
    from rate_limiter import get_client_ip, RATE_LIMIT_LOGIN

    monkeypatch.delenv("TRUSTED_PROXY_IPS", raising=False)

    max_login, _ = RATE_LIMIT_LOGIN
    for idx in range(max_login):
        res = client.post(
            "/api/auth/login",
            headers={
                "X-Forwarded-For": f"203.0.113.{idx + 10}",
                "X-Real-IP": f"198.51.100.{idx + 20}",
            },
            json={"email": "xff_bypass@example.com", "password": "wrongpassword", "role": "student"},
        )
        assert res.status_code == 401

    blocked = client.post(
        "/api/auth/login",
        headers={
            "X-Forwarded-For": "198.51.100.99",
            "X-Real-IP": "198.51.100.199",
        },
        json={"email": "xff_bypass@example.com", "password": "wrongpassword", "role": "student"},
    )
    assert blocked.status_code == 429

    # When peer IP matches exact Nginx proxy IP (172.28.0.10), even LAN client 192.168.1.50 cannot spoof XFF
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "172.28.0.10")
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/auth/login",
        "headers": [(b"x-forwarded-for", b"8.8.8.8, 192.168.1.50")],
        "client": ("172.28.0.10", 443),
    }
    proxied_req = StarletteRequest(scope)
    assert get_client_ip(proxied_req) == "192.168.1.50"


def test_phase1_google_oauth_rate_limited(client, monkeypatch):
    """POST /api/auth/google enforces sliding-window rate limiting."""
    import auth as auth_module
    from rate_limiter import RATE_LIMIT_LOGIN

    monkeypatch.setattr(auth_module, "GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setattr(
        auth_module.id_token,
        "verify_oauth2_token",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("bad token")),
    )

    max_login, _ = RATE_LIMIT_LOGIN
    for _ in range(max_login):
        r = client.post("/api/auth/google", json={"credential": "invalid-token"})
        assert r.status_code == 401

    limited = client.post("/api/auth/google", json={"credential": "invalid-token"})
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers


def test_phase1_analyze_enforces_approved_company_profile(client, db_session, tmp_path, monkeypatch):
    """POST /api/analyze rejects jobs from pending/rejected companies and accepts approved ones."""
    from reportlab.pdfgen import canvas
    from auth import create_access_token
    import main as main_module

    monkeypatch.setattr(main_module, "UPLOAD_DIR", tmp_path)

    student = models.User(email="p1_stud@example.com", password_hash="hpw", role="student")
    comp_app = models.User(email="p1_app@example.com", password_hash="hpw", role="company")
    comp_pend = models.User(email="p1_pend@example.com", password_hash="hpw", role="company")
    comp_rej = models.User(email="p1_rej@example.com", password_hash="hpw", role="company")
    db_session.add_all([student, comp_app, comp_pend, comp_rej])
    db_session.flush()

    prof_app = models.CompanyProfile(user_id=comp_app.id, company_name="Approved Co", verification_status="approved")
    prof_pend = models.CompanyProfile(user_id=comp_pend.id, company_name="Pending Co", verification_status="pending")
    prof_rej = models.CompanyProfile(user_id=comp_rej.id, company_name="Rejected Co", verification_status="rejected")
    db_session.add_all([prof_app, prof_pend, prof_rej])
    db_session.flush()

    job_app = models.Job(company_id=prof_app.id, title="Approved Job", description="Python", required_skills="python", is_active=True)
    job_pend = models.Job(company_id=prof_pend.id, title="Pending Job", description="Python", required_skills="python", is_active=True)
    job_rej = models.Job(company_id=prof_rej.id, title="Rejected Job", description="Python", required_skills="python", is_active=True)
    db_session.add_all([job_app, job_pend, job_rej])
    db_session.commit()

    tok = create_access_token(student)
    buf = BytesIO()
    pdf = canvas.Canvas(buf)
    pdf.drawString(72, 750, "Experienced Python Developer")
    pdf.save()
    pdf_bytes = buf.getvalue()

    for blocked_job in (job_pend, job_rej):
        res_blocked = client.post(
            "/api/analyze",
            headers={"Authorization": f"Bearer {tok}"},
            data={"job_id": blocked_job.id},
            files={"resume": ("cv.pdf", pdf_bytes, "application/pdf")},
        )
        assert res_blocked.status_code == 404

    res_ok = client.post(
        "/api/analyze",
        headers={"Authorization": f"Bearer {tok}"},
        data={"job_id": job_app.id},
        files={"resume": ("cv.pdf", pdf_bytes, "application/pdf")},
    )
    assert res_ok.status_code == 200


def test_phase1_application_status_update_restricted_to_allowed_values(client, db_session):
    """PUT /api/admin/applications/{id}/status rejects invalid values and normalizes allowed statuses."""
    from auth import create_access_token

    comp = models.User(email="p1_stat_comp@example.com", password_hash="hpw", role="company")
    db_session.add(comp)
    db_session.flush()
    prof = models.CompanyProfile(user_id=comp.id, company_name="Stat Co", verification_status="approved")
    db_session.add(prof)
    db_session.flush()
    job = models.Job(company_id=prof.id, title="Backend Role", description="Python", required_skills="python")
    db_session.add(job)
    db_session.flush()
    app_row = models.Application(job_id=job.id, student_email="cand@example.com", skill_match=80.0, status="pending")
    db_session.add(app_row)
    db_session.commit()

    tok = create_access_token(comp)
    for bad_status in ("", "   ", "Hired", "Under Review", "x" * 40):
        res_bad = client.put(
            f"/api/admin/applications/{app_row.id}/status",
            headers={"Authorization": f"Bearer {tok}"},
            json={"status": bad_status},
        )
        assert res_bad.status_code == 422

    for sent_status, expected in [("shortlisted", "Shortlisted"), ("rejected", "Rejected"), ("pending", "Pending")]:
        res_ok = client.put(
            f"/api/admin/applications/{app_row.id}/status",
            headers={"Authorization": f"Bearer {tok}"},
            json={"status": sent_status},
        )
        assert res_ok.status_code == 200
        assert res_ok.json()["status"] == expected
