import React, { useState, useRef } from "react";
import "./ResultsDashboard.css";
import {
  Radar,
  RadarChart,
  PolarGrid,
  PolarAngleAxis,
  ResponsiveContainer,
  RadialBarChart,
  RadialBar,
  PolarAngleAxis as RadialAngleAxis,
} from "recharts";
import {
  CheckCircle2,
  AlertCircle,
  Play,
  Sparkles,
  BrainCircuit,
  ArrowRight,
  Info,
  ExternalLink,
  BookOpen,
  Video,
  Code,
  ChevronDown,
  ChevronUp,
  Award,
  Check,
  HelpCircle,
} from "lucide-react";
import {
  findRoadmapBySkill,
  getPersonalizedLearningSequence,
  buildFallbackLearningGuidance,
} from "./utils/learningRoadmapUtils.js";

const normalizeSkillKey = (skill) => {
  const s = String(skill || "")
    .toLowerCase()
    .trim()
    .replace(/\s+/g, " ");

  const aliasMap = {
    sklearn: "scikit-learn",
    "scikit learn": "scikit-learn",
    tf: "tensorflow",
    "tensor flow": "tensorflow",
    "py torch": "pytorch",
    nodejs: "node.js",
    node: "node.js",
    k8s: "kubernetes",
    "ci-cd": "ci/cd",
    cicd: "ci/cd",
    "ml ops": "mlops",
    golang: "go",
    cpp: "c++",
    "c sharp": "c#",
    "c-sharp": "c#",
    postgres: "postgresql",
    "postgre sql": "postgresql",
    sqlite3: "sqlite",
    "mongo db": "mongodb",
    nextjs: "next.js",
    "next js": "next.js",
    reactjs: "react",
    vuejs: "vue",
    angularjs: "angular",
    "express.js": "express",
    expressjs: "express",
    "power bi": "power bi",
    powerbi: "power bi",
    genai: "generative ai",
    "android-sdk": "android sdk",
    "android-studio": "android studio",
    "backend-development": "backend development",
    "frontend-development": "frontend development",
  };

  return aliasMap[s] || s;
};

const extractSkillList = (value) => {
  if (Array.isArray(value)) {
    return value.map((s) => String(s).trim()).filter(Boolean);
  }
  if (typeof value === "string") {
    return value.split(",").map((s) => s.trim()).filter(Boolean);
  }
  return [];
};

const formatSkillName = (skill) => {
  const map = {
    python: "Python",
    java: "Java",
    javascript: "JavaScript",
    typescript: "TypeScript",
    c: "C",
    "c++": "C++",
    "c#": "C#",
    go: "Go",
    rust: "Rust",
    kotlin: "Kotlin",
    swift: "Swift",
    html: "HTML",
    css: "CSS",
    sql: "SQL",
    mysql: "MySQL",
    postgresql: "PostgreSQL",
    mongodb: "MongoDB",
    redis: "Redis",
    sqlite: "SQLite",
    fastapi: "FastAPI",
    django: "Django",
    flask: "Flask",
    react: "React",
    "react native": "React Native",
    "node.js": "Node.js",
    "next.js": "Next.js",
    vue: "Vue",
    angular: "Angular",
    "spring boot": "Spring Boot",
    express: "Express",
    hibernate: "Hibernate",
    redux: "Redux",
    git: "Git",
    github: "GitHub",
    docker: "Docker",
    kubernetes: "Kubernetes",
    linux: "Linux",
    "ci/cd": "CI/CD",
    jenkins: "Jenkins",
    aws: "AWS",
    azure: "Azure",
    gcp: "GCP",
    devops: "DevOps",
    mlops: "MLOps",
    tensorflow: "TensorFlow",
    pytorch: "PyTorch",
    "scikit-learn": "Scikit-learn",
    "machine learning": "Machine Learning",
    "deep learning": "Deep Learning",
    "artificial intelligence": "Artificial Intelligence",
    "generative ai": "Generative AI",
    llm: "LLM",
    nlp: "NLP",
    langchain: "LangChain",
    "data science": "Data Science",
    "data analyst": "Data Analyst",
    "data analysis": "Data Analysis",
    "data visualization": "Data Visualization",
    statistics: "Statistics",
    pandas: "Pandas",
    numpy: "NumPy",
    "rest api": "REST API",
    apis: "APIs",
    api: "API",
    "responsive design": "Responsive Design",
    "backend development": "Backend Development",
    "frontend development": "Frontend Development",
    algorithms: "Algorithms",
    "data structures": "Data Structures",
    oop: "OOP",
    authentication: "Authentication",
    "android sdk": "Android SDK",
    "android studio": "Android Studio",
    firebase: "Firebase",
    networking: "Networking",
    "network security": "Network Security",
    owasp: "OWASP",
    siem: "SIEM",
    cryptography: "Cryptography",
    excel: "Excel",
    "power bi": "Power BI",
    ai: "AI",
    ml: "ML",
  };
  const key = normalizeSkillKey(skill);
  return (
    map[key] ||
    String(skill).charAt(0).toUpperCase() + String(skill).slice(1)
  );
};

const getSkillCategory = (skill) => {
  const key = normalizeSkillKey(skill);

  // Programming
  if (
    [
      "python",
      "java",
      "javascript",
      "typescript",
      "c",
      "c++",
      "c#",
      "go",
      "rust",
      "kotlin",
      "swift",
    ].includes(key)
  ) {
    return "Programming";
  }

  // Databases
  if (
    ["sql", "mysql", "postgresql", "mongodb", "redis", "sqlite"].includes(key)
  ) {
    return "Databases";
  }

  // Frameworks
  if (
    [
      "fastapi",
      "django",
      "flask",
      "react",
      "react native",
      "node.js",
      "next.js",
      "vue",
      "angular",
      "spring boot",
      "express",
      "hibernate",
      "redux",
    ].includes(key)
  ) {
    return "Frameworks";
  }

  // AI / ML (includes ML frameworks: TensorFlow, PyTorch, Scikit-learn per requirements)
  if (
    [
      "machine learning",
      "deep learning",
      "artificial intelligence",
      "generative ai",
      "llm",
      "nlp",
      "langchain",
      "tensorflow",
      "pytorch",
      "scikit-learn",
      "data science",
      "data analyst",
      "data analysis",
      "data visualization",
      "statistics",
      "pandas",
      "numpy",
    ].includes(key)
  ) {
    return "AI / ML";
  }

  // DevOps & Tools (includes MLOps, CI/CD, Containerization & Cloud per requirements)
  if (
    [
      "git",
      "github",
      "docker",
      "kubernetes",
      "linux",
      "ci/cd",
      "jenkins",
      "aws",
      "azure",
      "gcp",
      "devops",
      "mlops",
      "cybersecurity",
      "network security",
      "networking",
      "owasp",
      "siem",
      "cryptography",
    ].includes(key)
  ) {
    return "DevOps & Tools";
  }

  // Frontend
  if (
    ["html", "css", "responsive design", "frontend development"].includes(key)
  ) {
    return "Frontend";
  }

  return "Core Technical";
};

const skillMatchesSuggestion = (skill, suggestion) => {
  if (!skill || !suggestion) return false;
  const sText = String(suggestion).toLowerCase();
  const rawKey = String(skill).toLowerCase().trim();
  const normalizedKey = normalizeSkillKey(rawKey);
  const formattedKey = formatSkillName(rawKey).toLowerCase();

  const patterns = Array.from(
    new Set([rawKey, normalizedKey, formattedKey].filter(Boolean)),
  );
  return patterns.some((p) => {
    const escaped = p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const regex = new RegExp(`(^|\\W)${escaped}(\\W|$)`, "i");
    return regex.test(sText);
  });
};

export default function ResultsDashboard({
  result,
  enableQA,
  onEnableAndScrollQA,
  verificationQuestions,
  qaAnswers,
  onAnswerChange,
  verificationResults,
  verificationLoading,
  onVerifyAnswers,
  verificationScore,
  candidateFinalScore,
  verificationFeedback,
  onDismissVerificationFeedback,
}) {
  const suggestionsRef = useRef(null);
  const [selectedImproveSkill, setSelectedImproveSkill] = useState(null);
  const [expandedRoadmapStages, setExpandedRoadmapStages] = useState({
    1: true,
    2: false,
    3: false,
  });
  const [showKnowledgeAnswer, setShowKnowledgeAnswer] = useState(false);

  const toggleRoadmapStage = (stageNumber) => {
    setExpandedRoadmapStages((prev) => ({
      ...prev,
      [stageNumber]: !prev[stageNumber],
    }));
  };

  const handleImproveSkill = (skillRaw) => {
    setSelectedImproveSkill(skillRaw);
    setShowKnowledgeAnswer(false);
    setExpandedRoadmapStages({ 1: true, 2: false, 3: false });
    setTimeout(() => {
      if (suggestionsRef.current) {
        suggestionsRef.current.scrollIntoView({
          behavior: "smooth",
          block: "start",
        });
      } else {
        document
          .getElementById("resume-suggestions")
          ?.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    }, 50);
  };

  const allSuggestions =
    result.suggestions ??
    result.report_data?.suggestions ??
    [];

  const matchScore = Number(result.match_score) || 0;
  const similarityScore = Number(result.similarity_score) || 0;
  const mlScore = Number(result.ml_predicted_score) || 0;

  const matchedSkills =
    result.matched_skills ??
    result.report_data?.matched_skills ??
    [];
  const missingSkills =
    result.missing_skills ??
    result.report_data?.missing_skills ??
    [];
  const improveList =
    result.skills_to_improve ??
    result.report_data?.skills_to_improve ??
    [];

  // Priority lookup map from skills_to_improve
  const priorityMap = {};
  improveList.forEach((item) => {
    if (typeof item === "string") {
      priorityMap[item.toLowerCase()] = "Medium";
    } else if (item?.skill) {
      priorityMap[item.skill.toLowerCase()] = item.priority || "High";
    }
  });

  // Extract required and preferred skills supporting both current analysis and historical data
  const requiredSkillSource =
    result.required_skills ??
    result.report_data?.required_skills ??
    [];
  const preferredSkillSource =
    result.preferred_skills ??
    result.report_data?.preferred_skills ??
    [];

  const requiredSkillList = extractSkillList(requiredSkillSource);
  const preferredSkillList = extractSkillList(preferredSkillSource);

  const requiredSkillSet = new Set(
    requiredSkillList.map((s) => normalizeSkillKey(s)),
  );
  const preferredSkillSet = new Set(
    preferredSkillList.map((s) => normalizeSkillKey(s)),
  );

  const calculateSkillDemand = (skillRaw) => {
    if (!skillRaw) return null;
    const normalizedKey = normalizeSkillKey(skillRaw);

    if (requiredSkillSet.has(normalizedKey)) {
      return 5;
    }
    if (preferredSkillSet.has(normalizedKey)) {
      return 3;
    }

    return null;
  };

  const uniqueSkills = new Map();

  matchedSkills.forEach((skill) => {
    const key = String(skill).toLowerCase().trim();

    if (key) {
      uniqueSkills.set(key, {
        raw: skill,
        status: "Matched",
      });
    }
  });

  missingSkills.forEach((skill) => {
    const key = String(skill).toLowerCase().trim();

    if (key && !uniqueSkills.has(key)) {
      uniqueSkills.set(key, {
        raw: skill,
        status: "Missing",
      });
    }
  });

  const tableRows = Array.from(uniqueSkills.values()).map((item) => ({
    ...item,
    name: formatSkillName(item.raw),
    category: getSkillCategory(item.raw),
    priority: priorityMap[String(item.raw).toLowerCase()] || "—",
    demand: calculateSkillDemand(item.raw),
    action: item.status === "Matched" ? "Verify via Quiz" : "Improve / Learn",
  }));

  // Dynamic Radar Chart Data based on category coverage
  const categories = [
    "Programming",
    "Databases",
    "Frameworks",
    "DevOps & Tools",
    "AI / ML",
  ];
  const radarData = categories.map((cat) => {
    const matchedInCat = matchedSkills.filter(
      (s) => getSkillCategory(s) === cat,
    ).length;
    const missingInCat = missingSkills.filter(
      (s) => getSkillCategory(s) === cat,
    ).length;
    const totalInCat = matchedInCat + missingInCat;

    return {
      subject: cat.replace(" & Tools", ""),
      jobReq: totalInCat > 0 ? 100 : 0,
      resume:
        totalInCat > 0
          ? Math.round((matchedInCat / totalInCat) * 100)
          : 0,
    };
  });

  const hasCategoryData = radarData.some((d) => d.jobReq > 0);

  // Radial Gauge Data
  const isCalculated = candidateFinalScore !== null;

  const finalScoreValue = isCalculated
    ? Math.min(100, Math.max(0, Number(candidateFinalScore) || 0))
    : 0;

  const gaugeData = [
    {
      name: "Final Score",
      value: finalScoreValue,
      fill: isCalculated ? "#10b981" : "#f59e0b",
    },
  ];

  const handleJumpToQuiz = () => {
    if (!enableQA && onEnableAndScrollQA) {
      onEnableAndScrollQA();
    }
    setTimeout(() => {
      document
        .getElementById("knowledge-check-section")
        ?.scrollIntoView({ behavior: "smooth" });
    }, 100);
  };

  return (
    <section className="rd-wrapper" aria-live="polite">
      {/* Top Header */}
      <div className="rd-header">
        <div>
          <span className="rd-eyebrow">YOUR RESULTS</span>
          <h2>Analysis Result</h2>
          <p>Here is how your resume aligns with the job description.</p>
        </div>
        <span className="rd-complete-pill">
          <span className="rd-dot" /> Analysis complete
        </span>
      </div>

      {/* Top 3 Charts Grid */}
      <div className="rd-charts-grid">
        {/* 1. Overall Match & Final Score Radial Gauge */}
        <article className="rd-card rd-gauge-card">
          <h3>Overall Match & Final Score</h3>
          <div className="rd-gauge-box">
            <ResponsiveContainer width="100%" height={175}>
              <RadialBarChart
                cx="50%"
                cy="56%"
                innerRadius="74%"
                outerRadius="96%"
                barSize={12}
                data={gaugeData}
                startAngle={215}
                endAngle={-35}
              >
                <RadialAngleAxis
                  type="number"
                  domain={[0, 100]}
                  angleAxisId={0}
                  tick={false}
                />
                <RadialBar
                  background={{ fill: "rgba(148, 163, 184, 0.16)" }}
                  dataKey="value"
                  cornerRadius={10}
                />
              </RadialBarChart>
            </ResponsiveContainer>

            <div className="rd-gauge-center">
              <strong>{isCalculated ? `${finalScoreValue.toFixed(1)}%` : "--"}</strong>
              <span>{isCalculated ? "Final Score" : "?"}</span>
            </div>
          </div>

          {isCalculated ? (
            <div className="rd-status-footer">
              <span className="rd-badge-verified">EVALUATION COMPLETE</span>
              <small>40% Skill + 20% Similarity + 40% Quiz</small>
            </div>
          ) : (
            <div className="rd-status-footer">
              <span className="rd-badge-awaiting">AWAITING VERIFICATION</span>
              <button
                type="button"
                className="rd-unlock-link"
                onClick={handleJumpToQuiz}
              >
                Verify via Quiz →
              </button>
            </div>
          )}
        </article>

        {/* 2. Match Metrics Breakdown */}
        <article className="rd-card rd-metrics-card">
          <h3>Match Metrics Breakdown</h3>

          <div className="rd-metric-row">
            <div className="rd-metric-label">
              <span>
                <CheckCircle2 size={15} className="rd-icon-green" /> Skill Match
              </span>
              <strong>{matchScore}%</strong>
            </div>
            <div className="rd-bar-track">
              <div
                className="rd-bar-fill rd-green"
                style={{ width: `${Math.min(100, matchScore)}%` }}
              />
            </div>
            <small>Required skills found (40% Final Weight)</small>
          </div>

          <div className="rd-metric-row">
            <div className="rd-metric-label">
              <span>
                <Sparkles size={15} className="rd-icon-blue" /> Text Similarity
              </span>
              <strong>{similarityScore}%</strong>
            </div>
            <div className="rd-bar-track">
              <div
                className="rd-bar-fill rd-blue"
                style={{ width: `${Math.min(100, similarityScore)}%` }}
              />
            </div>
            <small>TF-IDF + cosine similarity (20% Final Weight)</small>
          </div>

          <div className="rd-metric-row">
            <div className="rd-metric-label">
              <span>
                <BrainCircuit size={15} className="rd-icon-purple" /> ML
                Prediction
              </span>
              <strong>{mlScore}%</strong>
            </div>
            <div className="rd-bar-track">
              <div
                className="rd-bar-fill rd-purple"
                style={{ width: `${Math.min(100, mlScore)}%` }}
              />
            </div>
            <small>Supporting model estimate (not in Final Score)</small>
          </div>
        </article>

        {/* 3. Skills Gap Radar */}
        <article className="rd-card rd-radar-card">
          <h3>Skills Gap Radar</h3>
          {hasCategoryData ? (
            <div className="rd-radar-box">
              <ResponsiveContainer width="100%" height={195}>
                <RadarChart cx="50%" cy="50%" outerRadius="70%" data={radarData}>
                  <PolarGrid stroke="rgba(148, 163, 184, 0.2)" />
                  <PolarAngleAxis
                    dataKey="subject"
                    tick={{ fill: "#94a3b8", fontSize: 11 }}
                  />
                  <Radar
                    name="Job Requirements"
                    dataKey="jobReq"
                    stroke="#8b5cf6"
                    fill="#8b5cf6"
                    fillOpacity={0.25}
                  />
                  <Radar
                    name="Your Profile"
                    dataKey="resume"
                    stroke="#10b981"
                    fill="#10b981"
                    fillOpacity={0.35}
                  />
                </RadarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div
              className="rd-radar-box"
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                minHeight: "195px",
                color: "#94a3b8",
                fontSize: "0.85rem",
                textAlign: "center",
                padding: "16px",
              }}
            >
              <span>No skill requirements available for radar analysis</span>
            </div>
          )}
          <div className="rd-radar-legend">
            <span>
              <i className="rd-leg-purple" /> Job Description Needs
            </span>
            <span>
              <i className="rd-leg-green" /> Your Profile
            </span>
          </div>
        </article>
      </div>

      {/* Skill Alignment & Action Table */}
      <article className="rd-card rd-table-card">
        <div className="rd-table-top">
          <div>
            <h3>Skill Alignment & Action Gap</h3>
            <p className="rd-table-sub">
              Unified breakdown of matched skills, missing gaps, and priority
              actions.
            </p>
          </div>
          <button
            type="button"
            className="rd-cta-green"
            onClick={handleJumpToQuiz}
          >
            Start Knowledge Check <ArrowRight size={16} />
          </button>
        </div>

        <div className="rd-table-scroll">
          <table className="rd-table">
            <thead>
              <tr>
                <th>Skill Name</th>
                <th>Category</th>
                <th>Status</th>
                <th>Gap Priority</th>
                <th>Target Job Demand</th>
                <th>Next Action</th>
              </tr>
            </thead>
            <tbody>
              {tableRows.length > 0 ? (
                tableRows.map((row, idx) => (
                  <tr key={`${row.raw}-${idx}`}>
                    <td>
                      <span
                        className={`rd-skill-pill ${row.status.toLowerCase()}`}
                      >
                        {row.name}
                      </span>
                    </td>
                    <td className="rd-muted">{row.category}</td>
                    <td>
                      <span
                        className={`rd-status-tag ${row.status.toLowerCase()}`}
                      >
                        {row.status === "Matched" ? (
                          <CheckCircle2 size={13} />
                        ) : (
                          <AlertCircle size={13} />
                        )}
                        {row.status}
                      </span>
                    </td>
                    <td>
                      {row.priority !== "—" ? (
                        <span
                          className={`rd-priority ${row.priority.toLowerCase()}`}
                        >
                          ● {row.priority}
                        </span>
                      ) : (
                        <span className="rd-muted">—</span>
                      )}
                    </td>
                    <td>
                      {typeof row.demand === "number" &&
                      row.demand >= 1 &&
                      row.demand <= 5 ? (
                        <div
                          className="rd-demand-indicator"
                          title={`Target Job Demand: ${row.demand}/5 (${row.demand === 5 ? "Required Skill" : "Preferred Skill"})`}
                          aria-label={`Target Job Demand: ${row.demand} out of 5`}
                        >
                          <div className="rd-demand-track" aria-hidden="true">
                            {[1, 2, 3, 4, 5].map((level) => (
                              <span
                                key={level}
                                className={`rd-demand-segment ${level <= row.demand ? "active" : ""}`}
                              />
                            ))}
                          </div>
                          <span className="rd-demand-value">{row.demand}/5</span>
                        </div>
                      ) : (
                        <span className="rd-demand-na" title="Demand: Not specified for this skill">
                          N/A
                        </span>
                      )}
                    </td>
                    <td>
                      <button
                        type="button"
                        className={`rd-row-btn ${row.status === "Missing" ? "improve-btn" : "verify-btn"}`}
                        onClick={() => {
                          if (row.status === "Missing") {
                            handleImproveSkill(row.raw);
                          } else {
                            handleJumpToQuiz();
                          }
                        }}
                      >
                        <Play size={12} /> {row.action}
                      </button>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan="6" className="rd-muted">
                    No skill data extracted.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </article>

      {/* Final Score Formula Breakdown (Appears after Quiz Evaluation) */}
      {candidateFinalScore !== null && verificationScore !== null && (
        <article className="rd-card rd-formula-card">
          <div className="rd-formula-header">
            <div>
              <span className="rd-eyebrow">SCORING BREAKDOWN</span>
              <h3>Candidate Evaluation Summary</h3>
            </div>
            <div className="rd-final-pill">
              <span>Final Score</span>
              <strong>{candidateFinalScore}%</strong>
            </div>
          </div>

          <div className="rd-formula-math">
            <span>({matchScore}% × 40%)</span>
            <span>+</span>
            <span>({similarityScore}% × 20%)</span>
            <span>+</span>
            <span>({verificationScore}% × 40%)</span>
            <span>=</span>
            <strong>{candidateFinalScore}%</strong>
          </div>
        </article>
      )}

      {/* Knowledge Check Q&A Section */}
      <div id="knowledge-check-section">
        {!enableQA && (
          <div className="rd-notice">
            <Info size={18} />
            <div>
              <strong>Skill verification is currently off</strong>
              <p>
                Click{" "}
                <button
                  type="button"
                  className="rd-inline-btn"
                  onClick={handleJumpToQuiz}
                >
                  Verify via Quiz
                </button>{" "}
                to answer verification questions and unlock your Final Score.
              </p>
            </div>
          </div>
        )}

        {enableQA && verificationQuestions.length === 0 && (
          <div className="rd-notice rd-notice-warn">
            <Info size={18} />
            <div>
              <strong>No verification questions available</strong>
              <p>
                No questions are configured for the currently matched skills.
              </p>
            </div>
          </div>
        )}

        {enableQA && verificationQuestions.length > 0 && (
          <article className="rd-card rd-qa-card">
            <div className="rd-qa-head">
              <span className="rd-eyebrow">KNOWLEDGE CHECK</span>
              <h3>Skill Verification Questions</h3>
              <p>
                Answer the questions below to verify your matched skills and
                calculate your Final Score.
              </p>
            </div>

            <div className="rd-qa-list">
              {verificationQuestions.map((question, index) => (
                <div className="rd-qa-item" key={`${index}-${question}`}>
                  <label htmlFor={`qa-answer-${index}`}>
                    <span className="rd-q-num">{index + 1}</span>
                    {question}
                  </label>

                  <textarea
                    id={`qa-answer-${index}`}
                    value={qaAnswers[index] || ""}
                    onChange={(e) => onAnswerChange(index, e.target.value)}
                    placeholder="Write your answer..."
                  />

                  {verificationResults[index] && (
                    <div
                      className={`rd-eval-box ${
                        verificationResults[index].score >= 75
                          ? "pass"
                          : "improve"
                      }`}
                    >
                      <div className="rd-eval-top">
                        <strong>{verificationResults[index].status}</strong>
                        <span>Score: {verificationResults[index].score}%</span>
                      </div>
                      <p>{verificationResults[index].feedback}</p>
                    </div>
                  )}
                </div>
              ))}
            </div>

            <button
              type="button"
              className="rd-cta-green"
              onClick={onVerifyAnswers}
              disabled={verificationLoading}
            >
              {verificationLoading
                ? "Evaluating answers..."
                : "Evaluate Answers →"}
            </button>

            {verificationFeedback && (
              <div
                className={`rd-feedback-banner ${verificationFeedback.type}`}
                role="status"
              >
                <span>{verificationFeedback.message}</span>
                {onDismissVerificationFeedback && (
                  <button
                    type="button"
                    onClick={onDismissVerificationFeedback}
                    aria-label="Dismiss feedback"
                  >
                    ✕
                  </button>
                )}
              </div>
            )}
          </article>
        )}
      </div>

      {/* Suggestions Card */}
      {(allSuggestions.length > 0 || missingSkills.length > 0 || selectedImproveSkill) && (
        <article
          className="rd-card rd-suggestions"
          id="resume-suggestions"
          ref={suggestionsRef}
        >
          <div className="rd-suggestions-header">
            <div>
              <span className="rd-eyebrow">NEXT STEPS</span>
              <h3>
                {selectedImproveSkill && findRoadmapBySkill(selectedImproveSkill)
                  ? `Learning Roadmap: ${findRoadmapBySkill(selectedImproveSkill).skillName}`
                  : "Resume Suggestions"}
              </h3>
            </div>
            {selectedImproveSkill && (
              <button
                type="button"
                className="rd-filter-clear-btn"
                onClick={() => {
                  setSelectedImproveSkill(null);
                  setShowKnowledgeAnswer(false);
                }}
                title="View all suggestions"
              >
                Show All Suggestions ✕
              </button>
            )}
          </div>

          {selectedImproveSkill ? (
            (() => {
              const activeRoadmap = findRoadmapBySkill(selectedImproveSkill);
              const sequence = activeRoadmap
                ? getPersonalizedLearningSequence(activeRoadmap, matchedSkills)
                : null;

              const matchedSuggestions = allSuggestions.filter((s) =>
                skillMatchesSuggestion(selectedImproveSkill, s),
              );
              const otherSuggestions = allSuggestions.filter(
                (s) => !skillMatchesSuggestion(selectedImproveSkill, s),
              );

              const otherMissingSkills = missingSkills.filter(
                (s) =>
                  String(s).toLowerCase().trim() !==
                  String(selectedImproveSkill).toLowerCase().trim(),
              );

              const skillPriority =
                priorityMap[String(selectedImproveSkill).toLowerCase()] || "High";
              const skillDemand = calculateSkillDemand(selectedImproveSkill);

              if (activeRoadmap && sequence) {
                return (
                  <div className="rd-roadmap-view">
                    {/* Skill Summary & Badges */}
                    <div className="rd-roadmap-hero">
                      <div className="rd-roadmap-badges">
                        <span className="rd-roadmap-pill category">
                          {activeRoadmap.category}
                        </span>
                        <span
                          className={`rd-roadmap-pill priority ${skillPriority.toLowerCase()}`}
                        >
                          ● Gap Priority: {skillPriority}
                        </span>
                        {skillDemand !== null && (
                          <span className="rd-roadmap-pill demand">
                            Target Job Demand: {skillDemand}/5 (
                            {skillDemand === 5 ? "Required" : "Preferred"})
                          </span>
                        )}
                      </div>

                      {/* Personalized Suggestion Paragraph */}
                      <p className="rd-roadmap-personalized-desc">
                        {activeRoadmap.personalizedSuggestion}
                      </p>

                      {/* Prerequisite Evaluation */}
                      {activeRoadmap.prerequisites &&
                        activeRoadmap.prerequisites.length > 0 && (
                          <div className="rd-prereq-container">
                            <h4 className="rd-section-subhead">
                              <Info size={14} /> Prerequisite Evaluation
                            </h4>
                            <div className="rd-prereq-list">
                              {sequence.prerequisiteEvaluation.evaluations.map(
                                (prereq) => (
                                  <div
                                    key={prereq.skillId}
                                    className={`rd-prereq-card ${
                                      prereq.isSatisfied
                                        ? "satisfied"
                                        : "recommended"
                                    }`}
                                  >
                                    <div className="rd-prereq-top">
                                      {prereq.isSatisfied ? (
                                        <span className="rd-prereq-status-tag satisfied">
                                          <Check size={12} /> Satisfied
                                        </span>
                                      ) : (
                                        <span className="rd-prereq-status-tag recommended">
                                          Recommended Prior
                                        </span>
                                      )}
                                      <strong>{prereq.skillName}</strong>
                                    </div>
                                    <p className="rd-prereq-msg">
                                      {prereq.statusMessage}
                                    </p>
                                  </div>
                                ),
                              )}
                            </div>
                          </div>
                        )}

                      {/* Acceleration Callout */}
                      {sequence.isAccelerated && (
                        <div className="rd-acceleration-callout" role="status">
                          <Sparkles size={16} />
                          <div>
                            <strong>Accelerated Learning Track Active:</strong>
                            <p>{sequence.accelerationSummary}</p>
                          </div>
                        </div>
                      )}
                    </div>

                    {/* Three-Stage Learning Roadmap */}
                    <div className="rd-roadmap-stages-wrapper">
                      <div className="rd-roadmap-stages-header">
                        <h4>Three-Stage Progressive Learning Roadmap</h4>
                        <span className="rd-stages-hint">
                          Click each stage to expand / collapse
                        </span>
                      </div>

                      <div className="rd-roadmap-stages-list">
                        {activeRoadmap.learningStages.map((stage) => {
                          const isExpanded =
                            !!expandedRoadmapStages[stage.stageNumber];
                          return (
                            <div
                              key={stage.stageNumber}
                              className={`rd-stage-card ${
                                isExpanded ? "open" : "collapsed"
                              }`}
                            >
                              <button
                                type="button"
                                className="rd-stage-toggle-btn"
                                onClick={() =>
                                  toggleRoadmapStage(stage.stageNumber)
                                }
                                aria-expanded={isExpanded}
                              >
                                <div className="rd-stage-btn-left">
                                  <span className="rd-stage-num">
                                    {stage.stageNumber}
                                  </span>
                                  <strong>{stage.stageName}</strong>
                                </div>
                                <div className="rd-stage-btn-right">
                                  <span className="rd-stage-criteria-preview">
                                    {stage.learningObjectives.length} Objectives
                                  </span>
                                  {isExpanded ? (
                                    <ChevronUp size={16} />
                                  ) : (
                                    <ChevronDown size={16} />
                                  )}
                                </div>
                              </button>

                              {isExpanded && (
                                <div className="rd-stage-content">
                                  {/* Learning Objectives */}
                                  <div className="rd-stage-block">
                                    <h5>Key Learning Objectives:</h5>
                                    <ul className="rd-stage-bullets">
                                      {stage.learningObjectives.map((obj, i) => (
                                        <li key={i}>
                                          <CheckCircle2
                                            size={13}
                                            className="rd-icon-green"
                                          />
                                          <span>{obj}</span>
                                        </li>
                                      ))}
                                    </ul>
                                  </div>

                                  {/* Ordered Topics */}
                                  <div className="rd-stage-block">
                                    <h5>Ordered Core Topics:</h5>
                                    <ol className="rd-stage-ordered">
                                      {stage.orderedTopics.map((top, i) => (
                                        <li key={i}>{top}</li>
                                      ))}
                                    </ol>
                                  </div>

                                  {/* Practical Exercises */}
                                  <div className="rd-stage-block">
                                    <h5>Hands-on Practice Tasks:</h5>
                                    <ul className="rd-stage-exercises">
                                      {stage.practicalExercises.map(
                                        (ex, i) => (
                                          <li key={i}>
                                            <Code
                                              size={13}
                                              className="rd-icon-purple"
                                            />
                                            <span>{ex}</span>
                                          </li>
                                        ),
                                      )}
                                    </ul>
                                  </div>

                                  {/* Completion Criteria */}
                                  <div className="rd-stage-criteria">
                                    <strong>Completion Milestone:</strong>{" "}
                                    {stage.completionCriteria}
                                  </div>
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>

                    {/* Curated Learning Resources */}
                    <div className="rd-resources-section">
                      <h4 className="rd-section-subhead">
                        <BookOpen size={15} /> Curated External Learning Resources
                      </h4>
                      <p className="rd-resources-sub">
                        Direct links to free, official documentation, interactive platforms, and video courses.
                      </p>

                      <div className="rd-resources-grid">
                        {/* Official Documentation */}
                        {activeRoadmap.documentationResources.map((doc, i) => (
                          <div key={`doc-${i}`} className="rd-resource-card doc">
                            <div className="rd-res-top">
                              <span className="rd-res-badge doc">
                                Official Docs
                              </span>
                              <a
                                href={doc.url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="rd-res-link"
                              >
                                Open Docs <ExternalLink size={12} />
                              </a>
                            </div>
                            <h5>{doc.title}</h5>
                            <p>{doc.whatToStudy}</p>
                          </div>
                        ))}

                        {/* Free Practice Resources */}
                        {activeRoadmap.freePracticeResources.map((prac, i) => (
                          <div
                            key={`prac-${i}`}
                            className="rd-resource-card practice"
                          >
                            <div className="rd-res-top">
                              <span className="rd-res-badge practice">
                                {prac.platform}
                              </span>
                              <span className="rd-res-tag-free">100% Free</span>
                            </div>
                            <h5>{prac.name}</h5>
                            <p>{prac.description}</p>
                            <a
                              href={prac.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="rd-res-action-btn"
                            >
                              Start Practice <ExternalLink size={12} />
                            </a>
                          </div>
                        ))}

                        {/* YouTube Tutorials */}
                        {activeRoadmap.youtubeResources.map((yt, i) => (
                          <div key={`yt-${i}`} className="rd-resource-card video">
                            <div className="rd-res-top">
                              <span className="rd-res-badge video">
                                {yt.type}
                              </span>
                              <span className="rd-res-channel">{yt.channel}</span>
                            </div>
                            <h5>{yt.title}</h5>
                            <p>Language: {yt.language}</p>
                            <a
                              href={yt.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="rd-res-action-btn video-btn"
                            >
                              <Video size={13} /> Watch Tutorial{" "}
                              <ExternalLink size={12} />
                            </a>
                          </div>
                        ))}
                      </div>
                    </div>

                    {/* Practical Portfolio Project */}
                    {activeRoadmap.projects &&
                      activeRoadmap.projects.length > 0 && (
                        <div className="rd-project-section">
                          <h4 className="rd-section-subhead">
                            <Award size={15} /> Recommended Portfolio Project
                          </h4>
                          {activeRoadmap.projects.map((proj, i) => (
                            <div key={`proj-${i}`} className="rd-project-card">
                              <div className="rd-project-header">
                                <div>
                                  <span className="rd-project-level">
                                    {proj.level} Level Project
                                  </span>
                                  <h5>{proj.title}</h5>
                                </div>
                              </div>
                              <p className="rd-project-desc">
                                {proj.description}
                              </p>

                              <div className="rd-project-deliverables">
                                <strong>Key Implementation Deliverables:</strong>
                                <ul>
                                  {proj.keyDeliverables.map((del, dIdx) => (
                                    <li key={dIdx}>
                                      <Check size={12} /> {del}
                                    </li>
                                  ))}
                                </ul>
                              </div>

                              {/* Resume Bullet Example */}
                              {proj.resumeBulletExample && (
                                <div className="rd-resume-bullet-box">
                                  <span className="rd-bullet-eyebrow">
                                    SAMPLE RESUME BULLET POINT
                                  </span>
                                  <p className="rd-bullet-text">
                                    "{proj.resumeBulletExample}"
                                  </p>
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                      )}

                    {/* Resume Writing Guidance */}
                    {activeRoadmap.resumeGuidance && (
                      <div className="rd-resume-guidance-container">
                        <div className="rd-guidance-left">
                          <strong>Recommended Action Verbs:</strong>
                          <div className="rd-verb-pills">
                            {activeRoadmap.resumeGuidance.actionVerbs.map(
                              (verb) => (
                                <span key={verb} className="rd-verb-pill">
                                  {verb}
                                </span>
                              ),
                            )}
                          </div>
                        </div>
                        {activeRoadmap.resumeGuidance.metricsToHighlight && (
                          <div className="rd-guidance-right">
                            <strong>Metrics to Highlight:</strong>
                            <p>
                              {activeRoadmap.resumeGuidance.metricsToHighlight}
                            </p>
                          </div>
                        )}
                      </div>
                    )}

                    {/* Knowledge Check (Self-Assessment) */}
                    {activeRoadmap.knowledgeCheck && (
                      <div className="rd-knowledge-check-card">
                        <div className="rd-kc-head">
                          <span className="rd-eyebrow">
                            SELF-ASSESSMENT PRACTICE
                          </span>
                          <h5>
                            Knowledge Check: {activeRoadmap.skillName}
                          </h5>
                        </div>
                        <p className="rd-kc-question">
                          {activeRoadmap.knowledgeCheck.question}
                        </p>

                        <button
                          type="button"
                          className="rd-kc-toggle-btn"
                          onClick={() =>
                            setShowKnowledgeAnswer(!showKnowledgeAnswer)
                          }
                        >
                          <HelpCircle size={14} />
                          {showKnowledgeAnswer
                            ? "Hide Verified Sample Answer ▲"
                            : "Reveal Verified Sample Answer ▼"}
                        </button>

                        {showKnowledgeAnswer && (
                          <div className="rd-kc-answer-box">
                            <strong>Verified Answer:</strong>
                            <p>{activeRoadmap.knowledgeCheck.sampleAnswer}</p>
                            {activeRoadmap.knowledgeCheck.coreConcepts && (
                              <div className="rd-kc-concepts">
                                <span>Core Anchors:</span>
                                {activeRoadmap.knowledgeCheck.coreConcepts.map(
                                  (c) => (
                                    <span key={c} className="rd-kc-tag">
                                      {c}
                                    </span>
                                  ),
                                )}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    )}

                    {/* Other Missing Skills Quick Switcher */}
                    {otherMissingSkills.length > 0 && (
                      <div className="rd-other-missing-container">
                        <span className="rd-other-missing-label">
                          Switch to Another Missing Skill:
                        </span>
                        <div className="rd-other-missing-buttons">
                          {otherMissingSkills.map((otherSkill) => (
                            <button
                              key={otherSkill}
                              type="button"
                              className="rd-switch-skill-btn"
                              onClick={() => handleImproveSkill(otherSkill)}
                            >
                              Learn {formatSkillName(otherSkill)} →
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Original Suggestions Reference */}
                    {matchedSuggestions.length > 0 && (
                      <div className="rd-original-suggestions-box">
                        <span className="rd-original-eyebrow">
                          Original Job Suggestion:
                        </span>
                        <ul className="rd-suggestions-list">
                          {matchedSuggestions.map((s, idx) => (
                            <li key={idx} className="rd-suggestion-item">
                              <span className="rd-suggestion-bullet">•</span> {s}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                );
              }

              // Fallback for future/uncatalogued skills without a dedicated roadmap
              const fallbackGuidance = buildFallbackLearningGuidance(
                selectedImproveSkill,
                matchedSkills,
                getSkillCategory(selectedImproveSkill),
                matchedSuggestions,
              );

              return (
                <div className="rd-suggestions-filtered rd-fallback-guidance-view">
                  <div className="rd-suggestion-pill-badge">
                    <span>
                      Target Skill: <strong>{formatSkillName(selectedImproveSkill)}</strong>
                    </span>
                    <span className="rd-fallback-badge">
                      General Learning Fallback (No Dedicated Roadmap)
                    </span>
                    <span className="rd-suggestion-count">
                      {matchedSuggestions.length} suggestion{matchedSuggestions.length === 1 ? "" : "s"}
                    </span>
                  </div>

                  {fallbackGuidance && (
                    <div className="rd-fallback-guidance-card" role="region" aria-label={`Learning guidance for ${formatSkillName(selectedImproveSkill)}`}>
                      <div className="rd-fallback-header">
                        <span className="rd-roadmap-pill category">
                          {fallbackGuidance.category}
                        </span>
                        <h4>
                          Suggested Learning Path: {formatSkillName(fallbackGuidance.skillName)}
                        </h4>
                      </div>
                      <p className="rd-fallback-summary">
                        {fallbackGuidance.personalizedSuggestion}
                      </p>
                      <p className="rd-fallback-foundation">
                        {fallbackGuidance.foundationNote}
                      </p>

                      <div className="rd-fallback-directions">
                        <h5>Recommended Starting Steps:</h5>
                        <ul>
                          {fallbackGuidance.startingDirections.map((step, idx) => (
                            <li key={`fb-step-${idx}`}>{step}</li>
                          ))}
                        </ul>
                      </div>

                      <div className="rd-fallback-resources">
                        <h5>Verified Reference &amp; Search Links:</h5>
                        <div className="rd-fallback-links-grid">
                          {fallbackGuidance.verifiedResources.map((res, idx) => (
                            <a
                              key={`fb-res-${idx}`}
                              href={res.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="rd-fallback-resource-link"
                            >
                              <span>{res.label}</span>
                              <small>{res.kind}</small>
                            </a>
                          ))}
                        </div>
                      </div>

                      <p className="rd-fallback-resume-tip">
                        <strong>Resume Note:</strong> {fallbackGuidance.resumeTip}
                      </p>
                    </div>
                  )}

                  {matchedSuggestions.length > 0 && (
                    <div className="rd-focused-suggestions">
                      <h4 className="rd-focused-title">
                        Recommended Actions for {formatSkillName(selectedImproveSkill)}:
                      </h4>
                      <ul className="rd-suggestions-list focused">
                        {matchedSuggestions.map((s, i) => (
                          <li
                            key={`matched-${i}`}
                            className="rd-suggestion-item highlighted"
                          >
                            <span className="rd-suggestion-bullet">•</span> {s}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {otherMissingSkills.length > 0 && (
                    <div className="rd-other-missing-container">
                      <span className="rd-other-missing-label">
                        Explore Other Missing Skills:
                      </span>
                      <div className="rd-other-missing-buttons">
                        {otherMissingSkills.map((otherSkill) => (
                          <button
                            key={otherSkill}
                            type="button"
                            className="rd-switch-skill-btn"
                            onClick={() => handleImproveSkill(otherSkill)}
                          >
                            Learn {formatSkillName(otherSkill)} →
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {otherSuggestions.length > 0 && (
                    <div className="rd-other-suggestions">
                      <h4 className="rd-other-title">Other Resume Suggestions:</h4>
                      <ul className="rd-suggestions-list other">
                        {otherSuggestions.map((s, i) => (
                          <li key={`other-${i}`} className="rd-suggestion-item">
                            <span className="rd-suggestion-bullet">•</span> {s}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              );
            })()
          ) : allSuggestions.length > 0 ? (
            <ul className="rd-suggestions-list">
              {allSuggestions.map((s, i) => (
                <li key={i} className="rd-suggestion-item">
                  <span className="rd-suggestion-bullet">•</span> {s}
                </li>
              ))}
            </ul>
          ) : (
            <div className="rd-other-missing-container">
              <span className="rd-other-missing-label">
                Select any missing skill above or below to view personalized learning guidance and resume tips:
              </span>
              <div className="rd-other-missing-buttons">
                {missingSkills.map((skill) => (
                  <button
                    key={skill}
                    type="button"
                    className="rd-switch-skill-btn"
                    onClick={() => handleImproveSkill(skill)}
                  >
                    Learn {formatSkillName(skill)} →
                  </button>
                ))}
              </div>
            </div>
          )}
        </article>
      )}
    </section>
  );
}
