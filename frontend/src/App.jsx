import { useState, useEffect, useMemo, useCallback, useRef } from "react";
import "./App.css";
import Login from "./Login.jsx";
import AdminDashboard from "./AdminDashboard";
import PlatformAdminDashboard from "./PlatformAdminDashboard.jsx";
import ResultsDashboard from "./ResultsDashboard.jsx";
import { apiUrl, parseApiResponse } from "./apiConfig";
import { learningRoadmapCatalog } from "./learningRoadmapCatalog.js";
import {
  findRoadmapBySkill,
  getPersonalizedLearningSequence,
} from "./utils/learningRoadmapUtils.js";
import {
  LayoutDashboard,
  FileUp,
  Briefcase,
  Send,
  Target,
  Compass,
  Award,
  History,
  User,
  LogOut,
  Search,
  Menu,
  X,
  ChevronRight,
  CheckCircle2,
  AlertCircle,
  TrendingUp,
  Moon,
  Sun,
  Sparkles,
  ArrowRight,
  ExternalLink,
  BookOpen,
} from "lucide-react";

const STUDENT_NAV = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard, subtitle: "Overview, readiness metrics, and quick resume analysis" },
  { id: "analyze", label: "Analyze Resume", icon: FileUp, subtitle: "Upload your PDF or DOCX resume and compare against an active job" },
  { id: "jobs", label: "Browse Jobs", icon: Briefcase, subtitle: "Explore active job openings and start role-specific skill analysis" },
  { id: "applications", label: "My Applications", icon: Send, subtitle: "Review jobs analyzed and submitted from your student account" },
  { id: "skill-gap", label: "Skill Gap Analysis", icon: Target, subtitle: "Inspect matched skills, missing gaps, and category alignment" },
  { id: "roadmap", label: "Learning Roadmap", icon: Compass, subtitle: "Follow structured 3-stage study paths across 59 verified skills" },
  { id: "quiz", label: "Quiz & Verify", icon: Award, subtitle: "Answer verification questions to unlock your verified Final Score" },
  { id: "history", label: "Analysis History", icon: History, subtitle: "Review and manage your saved resume analysis reports" },
  { id: "profile", label: "Profile", icon: User, subtitle: "View student account details and appearance preferences" },
];

const SEARCHABLE_TABS = new Set(["dashboard", "jobs", "applications", "roadmap", "history"]);

function App() {
  const [activeTab, setActiveTab] = useState("dashboard");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedRoadmapId, setSelectedRoadmapId] = useState("");

  const [resume, setResume] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [selectedJobId, setSelectedJobId] = useState("");
  const selectedJob = jobs.find(
    (job) => String(job.id) === String(selectedJobId),
  );
  const [jobsLoading, setJobsLoading] = useState(true);
  const [jobsError, setJobsError] = useState("");
  const [jobLocationFilter, setJobLocationFilter] = useState("");
  const [jobDetails, setJobDetails] = useState(null);
  const [eligibleAnalyses, setEligibleAnalyses] = useState([]);
  const [eligibleLoading, setEligibleLoading] = useState(false);
  const [eligibleError, setEligibleError] = useState("");
  const [eligibleLoaded, setEligibleLoaded] = useState(false);
  const [selectedAnalysisId, setSelectedAnalysisId] = useState("");
  const [applicationSubmitting, setApplicationSubmitting] = useState(false);
  const [applicationFeedback, setApplicationFeedback] = useState(null);
  const [applications, setApplications] = useState([]);
  const [applicationsLoading, setApplicationsLoading] = useState(false);
  const [applicationsError, setApplicationsError] = useState("");
  const [analyzeFromBrowse, setAnalyzeFromBrowse] = useState(false);
  const sessionGenerationRef = useRef(0);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [analyzeError, setAnalyzeError] = useState("");
  const [verificationFeedback, setVerificationFeedback] = useState(null);

  const [enableQA, setEnableQA] = useState(true);
  const [qaAnswers, setQaAnswers] = useState({});
  const [verificationResults, setVerificationResults] = useState({});
  const [verificationLoading, setVerificationLoading] = useState(false);
  const [verificationScore, setVerificationScore] = useState(null);
  const [candidateFinalScore, setCandidateFinalScore] = useState(null);

  const [theme, setTheme] = useState(() => {
    try {
      return localStorage.getItem("resume-analyzer-theme") || "dark";
    } catch {
      return "dark";
    }
  });

  const handleThemeToggle = () => {
    setTheme((currentTheme) => {
      const nextTheme = currentTheme === "light" ? "dark" : "light";

      try {
        localStorage.setItem("resume-analyzer-theme", nextTheme);
      } catch {
        // Theme still works if browser storage is unavailable.
      }

      return nextTheme;
    });
  };

  const verificationQuestions = useMemo(() => {
    if (!enableQA || !result) return [];

    if (Array.isArray(result.verification_questions)) {
      return result.verification_questions;
    }

    if (Array.isArray(result.expected_questions)) {
      return result.expected_questions;
    }

    if (Array.isArray(result.report_data?.expected_questions)) {
      return result.report_data.expected_questions;
    }

    return [];
  }, [enableQA, result]);

  const clearVerification = () => {
    setVerificationResults({});
    setVerificationScore(null);
    setCandidateFinalScore(null);
  };

  const [showLogin, setShowLogin] = useState(true);
  const [authNotice, setAuthNotice] = useState("");
  const [authLoading, setAuthLoading] = useState(true);
  const [userRole, setUserRole] = useState("");
  const [userProfile, setUserProfile] = useState(null);

  const [historyRecords, setHistoryRecords] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [selectedHistory, setSelectedHistory] = useState(null);
  const [latestHistoryDetail, setLatestHistoryDetail] = useState(null);
  const [historyDetailLoading, setHistoryDetailLoading] = useState(false);
  const [deleteConfirmId, setDeleteConfirmId] = useState(null);

  const handleLogout = () => {
    sessionGenerationRef.current += 1;
    localStorage.removeItem("access_token");
    localStorage.removeItem("user_role");
    localStorage.removeItem("user_id");

    const fileInput = document.getElementById("resume-upload");
    if (fileInput) {
      fileInput.value = "";
    }

    setUserRole("");
    setUserProfile(null);
    setAuthNotice("");
    setSearchQuery("");
    setSelectedRoadmapId("");
    setResume(null);
    setSelectedJobId("");
    setJobs([]);
    setJobsLoading(false);
    setJobsError("");
    setJobLocationFilter("");
    setJobDetails(null);
    setEligibleAnalyses([]);
    setEligibleLoading(false);
    setEligibleError("");
    setEligibleLoaded(false);
    setSelectedAnalysisId("");
    setApplicationSubmitting(false);
    setApplicationFeedback(null);
    setApplications([]);
    setApplicationsLoading(false);
    setApplicationsError("");
    setAnalyzeFromBrowse(false);
    setResult(null);
    setLoading(false);
    setAnalyzeError("");
    setVerificationFeedback(null);
    setQaAnswers({});
    clearVerification();
    setHistoryRecords([]);
    setHistoryLoading(false);
    setHistoryError("");
    setLatestHistoryDetail(null);
    setSelectedHistory(null);
    setHistoryDetailLoading(false);
    setDeleteConfirmId(null);
    setActiveTab("dashboard");
    setSidebarOpen(false);
    setShowLogin(true);
  };

  const fetchHistory = useCallback(async () => {
    const requestGen = sessionGenerationRef.current;
    setHistoryLoading(true);
    setHistoryError("");

    try {
      const token = localStorage.getItem("access_token");
      const response = await fetch(apiUrl("/api/history"), {
        headers: { Authorization: `Bearer ${token}` },
      });

      const data = await parseApiResponse(response, "Could not load analysis history.");
      if (sessionGenerationRef.current !== requestGen) return;

      const list = Array.isArray(data) ? data : [];
      setHistoryRecords(list);

      if (list.length > 0) {
        try {
          const detailResp = await fetch(apiUrl(`/api/history/${list[0].id}`), {
            headers: { Authorization: `Bearer ${token}` },
          });
          if (detailResp.ok && sessionGenerationRef.current === requestGen) {
            const detailData = await parseApiResponse(detailResp, "Could not load report details.");
            if (sessionGenerationRef.current === requestGen) {
              setLatestHistoryDetail(detailData);
            }
          }
        } catch {
          // Overview gracefully falls back to summary history list if detail fetch fails
        }
      } else {
        setLatestHistoryDetail(null);
      }
    } catch (err) {
      if (sessionGenerationRef.current !== requestGen) return;
      setHistoryError(err.message || "Could not load analysis history.");
    } finally {
      if (sessionGenerationRef.current === requestGen) {
        setHistoryLoading(false);
      }
    }
  }, []);

  const fetchApplications = useCallback(async () => {
    const requestGen = sessionGenerationRef.current;
    setApplicationsLoading(true);
    setApplicationsError("");
    try {
      const token = localStorage.getItem("access_token");
      const response = await fetch(apiUrl("/api/student/applications"), {
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await parseApiResponse(response, "Could not load applications.");
      if (sessionGenerationRef.current !== requestGen) return;
      setApplications(Array.isArray(data) ? data : []);
    } catch (err) {
      if (sessionGenerationRef.current !== requestGen) return;
      setApplicationsError(err.message || "Could not load applications.");
      setApplications([]);
    } finally {
      if (sessionGenerationRef.current === requestGen) {
        setApplicationsLoading(false);
      }
    }
  }, []);

  const openHistoryDetail = async (historyId) => {
    const requestGen = sessionGenerationRef.current;
    setHistoryDetailLoading(true);
    setHistoryError("");
    setSelectedHistory(null);

    try {
      const token = localStorage.getItem("access_token");
      const response = await fetch(apiUrl(`/api/history/${historyId}`), {
        headers: { Authorization: `Bearer ${token}` },
      });

      const data = await parseApiResponse(response, "Could not load report details.");
      if (sessionGenerationRef.current !== requestGen) return;
      setSelectedHistory(data);
    } catch (err) {
      if (sessionGenerationRef.current !== requestGen) return;
      setHistoryError(err.message || "Could not load report details.");
    } finally {
      if (sessionGenerationRef.current === requestGen) {
        setHistoryDetailLoading(false);
      }
    }
  };

  const deleteHistoryRecord = async (historyId) => {
    const requestGen = sessionGenerationRef.current;
    setHistoryError("");

    try {
      const token = localStorage.getItem("access_token");
      const response = await fetch(apiUrl(`/api/history/${historyId}`), {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });

      await parseApiResponse(response, "Could not delete this report.");
      if (sessionGenerationRef.current !== requestGen) return;

      setHistoryRecords((previous) =>
        previous.filter((record) => record.id !== historyId),
      );

      if (selectedHistory?.id === historyId) {
        setSelectedHistory(null);
      }
      if (latestHistoryDetail?.id === historyId) {
        setLatestHistoryDetail(null);
      }

      setDeleteConfirmId(null);
    } catch (err) {
      setHistoryError(err.message);
    }
  };

  const handleResumeChange = (event) => {
    const file = event.target.files?.[0];

    if (file) {
      setResume(file);
      setResult(null);
      setQaAnswers({});
      clearVerification();
      setAnalyzeError("");
    }
  };

  const handleAnalyze = async () => {
    if (!resume) {
      setAnalyzeError("Please upload your resume first.");
      return;
    }

    if (!selectedJobId) {
      setAnalyzeError("Please select a job first.");
      return;
    }

    const formData = new FormData();
    formData.append("resume", resume);
    formData.append("job_id", selectedJobId);

    try {
      setLoading(true);
      setAnalyzeError("");
      setResult(null);
      setQaAnswers({});
      clearVerification();

      const token = localStorage.getItem("access_token");

      const requestGen = sessionGenerationRef.current;
      const response = await fetch(apiUrl("/api/analyze"), {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token}`,
        },
        body: formData,
      });

      const data = await parseApiResponse(response, "Analysis failed");
      if (sessionGenerationRef.current !== requestGen) return;
      setResult(data);
      fetchHistory();
    } catch (err) {
      console.error(err);
      setAnalyzeError(
        err.message || "Something went wrong while analyzing the resume.",
      );
    } finally {
      setLoading(false);
    }
  };

  const handleVerifyAnswers = async () => {
    if (verificationQuestions.length === 0) {
      setVerificationFeedback({
        type: "error",
        message: "No verification questions are available for this session.",
      });
      return;
    }

    if (!result?.history_id) {
      setVerificationFeedback({
        type: "error",
        message: "History ID missing. Please analyze the resume again.",
      });
      return;
    }

    const unanswered = verificationQuestions.findIndex(
      (_, index) => !(qaAnswers[index] || "").trim(),
    );

    if (unanswered !== -1) {
      setVerificationFeedback({
        type: "error",
        message: `Please answer question ${unanswered + 1} first.`,
      });
      return;
    }

    setVerificationLoading(true);
    setVerificationFeedback(null);
    clearVerification();

    try {
      const token = localStorage.getItem("access_token");
      const answersPayload = verificationQuestions.map((question, index) => ({
        question,
        answer: (qaAnswers[index] || "").trim(),
      }));

      const saveResponse = await fetch(
        apiUrl(`/api/history/${result.history_id}/verification`),
        {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ answers: answersPayload }),
        },
      );

      const saveData = await parseApiResponse(
        saveResponse,
        "Could not complete answer verification.",
      );

      const results = {};
      verificationQuestions.forEach((question, index) => {
        const res = saveData.results?.[question] || {};
        const score = Number(res.score) || 0;
        results[index] = {
          status:
            res.status ||
            (score >= 75
              ? "Correct"
              : score > 0
                ? "Partially Correct"
                : "Needs Improvement"),
          score,
          feedback: res.feedback || "",
          missing_concepts: res.missing_concepts || [],
          matched_concepts: res.matched_concepts || [],
          matched_keywords: res.matched_keywords || [],
        };
      });

      setVerificationResults(results);
      setVerificationScore(saveData.verification_score);
      setCandidateFinalScore(saveData.final_score);
      fetchHistory();

      setVerificationFeedback({
        type: "success",
        message: "Answers evaluated and verified by server successfully.",
      });
    } catch (err) {
      console.error("Verification error:", err);
      setVerificationFeedback({
        type: "error",
        message:
          err.message || "Something went wrong while verifying the answers.",
      });
    } finally {
      setVerificationLoading(false);
    }
  };

  const handleAnswerChange = (index, value) => {
    setQaAnswers((previous) => ({
      ...previous,
      [index]: value,
    }));

    setVerificationResults((previous) => {
      const updated = { ...previous };
      delete updated[index];
      return updated;
    });

    setVerificationScore(null);
    setCandidateFinalScore(null);
  };

  useEffect(() => {
    const verifySession = async () => {
      const token = localStorage.getItem("access_token");

      if (!token) {
        setAuthLoading(false);
        return;
      }

      let clearToken = false;

      try {
        const response = await fetch(apiUrl("/api/auth/me"), {
          method: "GET",
          headers: {
            Authorization: `Bearer ${token}`,
          },
        });

        if (response.status === 401 || response.status === 403) {
          clearToken = true;
          throw new Error("Session expired.");
        }

        if (!response.ok) {
          throw new Error("Could not verify session.");
        }

        const user = await response.json();

        if (!user.is_active || !["student", "company", "superadmin"].includes(user.role)) {
          clearToken = true;
          throw new Error("Invalid user session.");
        }

        if (
          user.role === "company" &&
          user.verification_status &&
          user.verification_status !== "approved"
        ) {
          clearToken = true;
          setAuthNotice(
            user.verification_status === "rejected"
              ? "Your company registration was rejected and cannot access the recruiter dashboard."
              : "Your company account is pending administrative verification. Recruiter dashboard access is disabled until approved.",
          );
          throw new Error("Company account verification required.");
        }

        localStorage.setItem("user_role", user.role);
        localStorage.setItem("user_id", String(user.id));

        setUserRole(user.role);
        setUserProfile({ id: user.id, email: user.email, role: user.role });
        setShowLogin(false);
      } catch {
        if (clearToken) {
          localStorage.removeItem("access_token");
          localStorage.removeItem("user_role");
          localStorage.removeItem("user_id");
        }

        setUserRole("");
        setShowLogin(true);
      } finally {
        setAuthLoading(false);
      }
    };

    verifySession();
  }, []);

  useEffect(() => {
    if (showLogin || userRole !== "student") {
      return;
    }

    let cancelled = false;
    const requestGen = sessionGenerationRef.current;

    const fetchJobs = async () => {
      setJobsLoading(true);
      setJobsError("");

      try {
        const token = localStorage.getItem("access_token");

        const response = await fetch(apiUrl("/api/student/jobs"), {
          method: "GET",
          headers: {
            Authorization: `Bearer ${token}`,
          },
        });

        const data = await parseApiResponse(response, "Could not load jobs.");
        if (cancelled || sessionGenerationRef.current !== requestGen) return;

        setJobs(Array.isArray(data) ? data : []);
      } catch (err) {
        if (cancelled || sessionGenerationRef.current !== requestGen) return;
        setJobs([]);
        setJobsError(err.message || "Could not load jobs.");
      } finally {
        if (!cancelled && sessionGenerationRef.current === requestGen) {
          setJobsLoading(false);
        }
      }
    };

    Promise.resolve().then(() => {
      if (cancelled || sessionGenerationRef.current !== requestGen) return;
      fetchJobs();
      fetchApplications();
      fetchHistory();
    });

    return () => {
      cancelled = true;
    };
  }, [showLogin, userRole, fetchHistory, fetchApplications]);

  useEffect(() => {
    if (!jobDetails) return;
    const onKeyDown = (event) => {
      if (event.key === "Escape") {
        setJobDetails(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [jobDetails]);

  // Data-backed derived metrics for Student Dashboard Overview (zero fabricated values)
  const activeAnalysisSource = result || latestHistoryDetail || historyRecords[0] || null;
  const activeMatchedSkills = useMemo(() => {
    if (Array.isArray(result?.matched_skills)) return result.matched_skills;
    if (Array.isArray(latestHistoryDetail?.report_data?.matched_skills)) {
      return latestHistoryDetail.report_data.matched_skills;
    }
    return [];
  }, [result, latestHistoryDetail]);

  const activeMissingSkills = useMemo(() => {
    if (Array.isArray(result?.missing_skills)) return result.missing_skills;
    if (Array.isArray(latestHistoryDetail?.report_data?.missing_skills)) {
      return latestHistoryDetail.report_data.missing_skills;
    }
    return [];
  }, [result, latestHistoryDetail]);

  const hasSkillBreakdown =
    Boolean(result) ||
    Boolean(latestHistoryDetail?.report_data);

  const latestMatchScore =
    activeAnalysisSource && activeAnalysisSource.match_score !== undefined && activeAnalysisSource.match_score !== null
      ? Number(activeAnalysisSource.match_score)
      : null;

  const uniqueAnalyzedJobsCount = useMemo(
    () => new Set(historyRecords.map((r) => r.job_title).filter(Boolean)).size,
    [historyRecords],
  );

  const learningProgressPct = useMemo(() => {
    const total = activeMatchedSkills.length + activeMissingSkills.length;
    if (!hasSkillBreakdown || total === 0) return null;
    return Math.round((activeMatchedSkills.length / total) * 100);
  }, [hasSkillBreakdown, activeMatchedSkills.length, activeMissingSkills.length]);

  const verifiedQuizzesCount = useMemo(
    () =>
      historyRecords.filter(
        (r) => r.verification_score !== null && r.verification_score !== undefined,
      ).length,
    [historyRecords],
  );

  const recommendedRoadmaps = useMemo(() => {
    return activeMissingSkills
      .map((skill) => ({
        raw: skill,
        roadmap: findRoadmapBySkill(skill),
      }))
      .slice(0, 4);
  }, [activeMissingSkills]);

  const allCatalogRoadmaps = useMemo(
    () => Object.values(learningRoadmapCatalog),
    [],
  );

  const filteredJobs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return jobs.filter((job) => {
      const matchesQuery = !q || [job.title, job.company_name, job.location, job.required_skills, job.preferred_skills, job.description]
        .filter(Boolean)
        .join(" ")
        .toLowerCase().includes(q);
      const matchesLocation = !jobLocationFilter || job.location === jobLocationFilter;
      return matchesQuery && matchesLocation;
    });
  }, [jobs, searchQuery, jobLocationFilter]);

  const applicationsByJobId = useMemo(() => {
    const map = new Map();
    for (const item of applications) {
      map.set(String(item.job_id), item);
    }
    return map;
  }, [applications]);

  const selectedAnalysis = useMemo(
    () =>
      eligibleAnalyses.find(
        (item) => String(item.id) === String(selectedAnalysisId),
      ) || null,
    [eligibleAnalyses, selectedAnalysisId],
  );

  const filteredApplications = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return applications;
    return applications.filter((application) =>
      [application.job_title, application.company_name, application.application_status, application.resume_filename]
        .filter(Boolean).join(" ").toLowerCase().includes(q),
    );
  }, [applications, searchQuery]);

  const filteredHistory = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return historyRecords;
    return historyRecords.filter((rec) =>
      [rec.job_title, rec.resume_filename]
        .filter(Boolean)
        .join(" ")
        .toLowerCase()
        .includes(q),
    );
  }, [historyRecords, searchQuery]);

  const filteredCatalog = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return allCatalogRoadmaps;
    return allCatalogRoadmaps.filter((item) =>
      [item.skillName, item.category, ...(item.aliases || [])]
        .join(" ")
        .toLowerCase()
        .includes(q),
    );
  }, [allCatalogRoadmaps, searchQuery]);

  const activeRoadmapEntry = useMemo(() => {
    if (selectedRoadmapId && learningRoadmapCatalog[selectedRoadmapId]) {
      return learningRoadmapCatalog[selectedRoadmapId];
    }
    const firstMissingWithMap = activeMissingSkills
      .map((s) => findRoadmapBySkill(s))
      .find(Boolean);
    return firstMissingWithMap || allCatalogRoadmaps[0] || null;
  }, [selectedRoadmapId, activeMissingSkills, allCatalogRoadmaps]);

  const activeRoadmapSequence = useMemo(
    () =>
      activeRoadmapEntry
        ? getPersonalizedLearningSequence(activeRoadmapEntry, activeMatchedSkills)
        : null,
    [activeRoadmapEntry, activeMatchedSkills],
  );

  const switchTab = (tabId) => {
    setActiveTab(tabId);
    setSidebarOpen(false);
    setSearchQuery("");
    if (tabId === "history") {
      setSelectedHistory(null);
      fetchHistory();
    }
  };

  const handleSelectJobForAnalysis = (job, { fromBrowse = false } = {}) => {
    setSelectedJobId(String(job.id));
    setResult(null);
    setQaAnswers({});
    clearVerification();
    setAnalyzeError("");
    setAnalyzeFromBrowse(fromBrowse);
    setActiveTab("analyze");
    setSidebarOpen(false);
  };

  const openJobDetails = (job) => {
    setJobDetails(job);
    setEligibleAnalyses([]);
    setEligibleLoading(false);
    setEligibleError("");
    setEligibleLoaded(false);
    setSelectedAnalysisId("");
    const existingApplication = applicationsByJobId.get(String(job.id));
    setApplicationFeedback(
      existingApplication
        ? {
            type: "info",
            message: `You have already applied for this job (${existingApplication.application_status || "pending"}).`,
          }
        : null,
    );
  };

  const loadEligibleAnalyses = async () => {
    if (!jobDetails) return;
    const requestGen = sessionGenerationRef.current;
    const targetJobId = jobDetails.id;
    setEligibleLoading(true);
    setEligibleError("");
    setEligibleLoaded(false);
    try {
      const token = localStorage.getItem("access_token");
      const response = await fetch(
        apiUrl(`/api/student/jobs/${targetJobId}/eligible-analyses`),
        {
          headers: { Authorization: `Bearer ${token}` },
        },
      );
      const data = await parseApiResponse(
        response,
        "Could not load eligible analyses.",
      );
      if (sessionGenerationRef.current !== requestGen) return;
      setEligibleAnalyses(Array.isArray(data) ? data : []);
      setSelectedAnalysisId("");
      setEligibleLoaded(true);
    } catch (err) {
      if (sessionGenerationRef.current !== requestGen) return;
      setEligibleError(err.message || "Could not load eligible analyses.");
    } finally {
      if (sessionGenerationRef.current === requestGen) {
        setEligibleLoading(false);
      }
    }
  };

  const submitJobApplication = async () => {
    if (!jobDetails || !selectedAnalysisId || applicationSubmitting) return;
    const requestGen = sessionGenerationRef.current;
    const targetJobId = jobDetails.id;
    setApplicationSubmitting(true);
    setApplicationFeedback(null);
    try {
      const token = localStorage.getItem("access_token");
      const response = await fetch(apiUrl(`/api/student/jobs/${targetJobId}/apply`), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ analysis_history_id: Number(selectedAnalysisId) }),
      });
      await parseApiResponse(response, "Could not submit your application.");
      if (sessionGenerationRef.current !== requestGen) return;
      setApplicationFeedback({
        type: "success",
        message: "Application submitted successfully.",
      });
      setEligibleAnalyses((previous) =>
        previous.filter(
          (analysis) => String(analysis.id) !== String(selectedAnalysisId),
        ),
      );
      setSelectedAnalysisId("");
      await fetchApplications();
    } catch (err) {
      if (sessionGenerationRef.current !== requestGen) return;
      if (err.status === 409) {
        setApplicationFeedback({
          type: "error",
          message: err.message || "You have already applied for this job.",
        });
        await fetchApplications();
      } else {
        setApplicationFeedback({
          type: "error",
          message: err.message || "Could not submit your application.",
        });
      }
    } finally {
      if (sessionGenerationRef.current === requestGen) {
        setApplicationSubmitting(false);
      }
    }
  };

  if (authLoading) {
    return (
      <div className="sd-auth-loading">
        Checking session...
      </div>
    );
  }

  if (showLogin) {
    return (
      <Login
        initialNotice={authNotice}
        onLoginSuccess={async (data) => {
          setAuthNotice("");
          setUserRole(data.role);

          try {
            const token = localStorage.getItem("access_token");

            const response = await fetch(apiUrl("/api/auth/me"), {
              headers: {
                Authorization: `Bearer ${token}`,
              },
            });

            if (!response.ok) {
              throw new Error("Could not load user profile.");
            }

            const user = await response.json();

            if (
              user.role === "company" &&
              user.verification_status &&
              user.verification_status !== "approved"
            ) {
              localStorage.removeItem("access_token");
              localStorage.removeItem("user_role");
              localStorage.removeItem("user_id");
              setUserRole("");
              setAuthNotice(
                user.verification_status === "rejected"
                  ? "Your company registration was rejected and cannot access the recruiter dashboard."
                  : "Your company account is pending administrative verification. Recruiter dashboard access is disabled until approved.",
              );
              setShowLogin(true);
              return;
            }

            setUserProfile({
              id: user.id,
              email: user.email,
              role: user.role,
            });
          } catch (err) {
            console.error("Profile loading error:", err);
            setUserProfile(null);
          }

          setShowLogin(false);
        }}
      />
    );
  }

  if (userRole === "superadmin") {
    return (
      <PlatformAdminDashboard
        userEmail={userProfile?.email}
        onLogout={handleLogout}
      />
    );
  }

  if (userRole === "company") {
    return (
      <AdminDashboard
        onLogout={handleLogout}
      />
    );
  }

  const currentNavMeta =
    STUDENT_NAV.find((n) => n.id === activeTab) || STUDENT_NAV[0];
  const studentEmail = userProfile?.email || "Student Account";
  const studentInitials = (studentEmail.slice(0, 2) || "ST").toUpperCase();
  const dashboardResultsSource =
    result ||
    (latestHistoryDetail
      ? {
          ...latestHistoryDetail,
          history_id: latestHistoryDetail.id,
          matched_skills: latestHistoryDetail.report_data?.matched_skills,
          missing_skills: latestHistoryDetail.report_data?.missing_skills,
          required_skills: latestHistoryDetail.report_data?.required_skills,
          preferred_skills: latestHistoryDetail.report_data?.preferred_skills,
          skills_to_improve: latestHistoryDetail.report_data?.skills_to_improve,
          suggestions: latestHistoryDetail.report_data?.suggestions,
          expected_questions: latestHistoryDetail.report_data?.expected_questions,
        }
      : null);

  const renderAnalyzeWorkspace = ({ compact = false } = {}) => (
    <>
      <section
        className={`analysis-card ${compact ? "sd-analyze-compact" : ""}`}
        aria-label="Resume upload and job matching"
      >
        <div className="upload-box">
          <div className="upload-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none">
              <path
                d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5M5 15v4a1 1 0 001 1h12a1 1 0 001-1v-4"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </div>

          <h2>Upload Your Resume</h2>
          <p>Choose a resume in PDF or DOCX format.</p>

          <input
            type="file"
            id="resume-upload"
            accept=".pdf,.doc,.docx"
            onChange={handleResumeChange}
            hidden
          />

          <label htmlFor="resume-upload" className="upload-btn">
            {resume ? "Replace file" : "Choose file"}
          </label>

          {resume ? (
            <div className="file-name" title={resume.name}>
              <span className="file-check" aria-hidden="true">
                &#10003;
              </span>
              <span>{resume.name}</span>

              <button
                type="button"
                className="remove-file-btn"
                onClick={() => {
                  setResume(null);
                  const inputEl = document.getElementById("resume-upload");
                  if (inputEl) inputEl.value = "";
                  setResult(null);
                  setQaAnswers({});
                  clearVerification();
                }}
              >
                Remove
              </button>
            </div>
          ) : (
            <span className="file-hint">PDF &#183; DOCX (max 5 MB)</span>
          )}
        </div>

        <div className="jd-box">
          <div className="section-heading">
            <h2>Select Job Position</h2>
            <p>Choose an active job posted by a verified company.</p>
          </div>

          {jobsLoading ? (
            <p className="sd-muted-copy">Loading available jobs...</p>
          ) : jobsError ? (
            <p className="sd-error-copy">{jobsError}</p>
          ) : jobs.length === 0 ? (
            <p className="sd-muted-copy">No active jobs available right now.</p>
          ) : (
            <>
              <select
                className="job-select"
                value={selectedJobId}
                onChange={(event) => {
                  setSelectedJobId(event.target.value);
                  setResult(null);
                  setQaAnswers({});
                  clearVerification();
                }}
              >
                <option value="">-- Select a Job --</option>

                {jobs.map((job) => (
                  <option key={job.id} value={job.id}>
                    {job.title} - {job.location || "Location not specified"}
                  </option>
                ))}
              </select>

              {selectedJob && (
                <div className="selected-job-preview">
                  <div className="job-preview-header">
                    <h3>{selectedJob.title}</h3>
                    <span>
                      {selectedJob.location || "Location not specified"}
                    </span>
                  </div>

                  <div className="job-preview-section">
                    <h4>Job Description</h4>
                    <p>
                      {selectedJob.description || "No description available."}
                    </p>
                  </div>

                  <div className="job-preview-section">
                    <h4>Required Skills</h4>
                    <p>{selectedJob.required_skills || "Not specified"}</p>
                  </div>
                </div>
              )}
            </>
          )}

          {analyzeError && (
            <div className="app-feedback-banner error" role="alert">
              <span>{analyzeError}</span>
              <button
                type="button"
                onClick={() => setAnalyzeError("")}
                aria-label="Dismiss error"
              >
                ✕
              </button>
            </div>
          )}

          <button
            className="analyze-btn"
            onClick={handleAnalyze}
            disabled={loading || !resume || !selectedJobId}
          >
            {loading ? (
              <>
                <span className="spinner" />
                Analyzing resume...
              </>
            ) : (
              <>
                Analyze Resume <span aria-hidden="true">&#8594;</span>
              </>
            )}
          </button>
        </div>
      </section>

      {result && (
        <ResultsDashboard
          result={result}
          enableQA={enableQA}
          onEnableAndScrollQA={() => setEnableQA(true)}
          verificationQuestions={verificationQuestions}
          qaAnswers={qaAnswers}
          onAnswerChange={handleAnswerChange}
          verificationResults={verificationResults}
          verificationLoading={verificationLoading}
          onVerifyAnswers={handleVerifyAnswers}
          verificationScore={verificationScore}
          candidateFinalScore={candidateFinalScore}
          verificationFeedback={verificationFeedback}
          onDismissVerificationFeedback={() => setVerificationFeedback(null)}
        />
      )}
    </>
  );

  return (
    <div className="app sd-shell" data-theme={theme}>
      {sidebarOpen && (
        <div
          className="sd-sidebar-backdrop"
          onClick={() => setSidebarOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside
        className={`sd-sidebar ${sidebarOpen ? "open" : ""}`}
        aria-label="Student Navigation Sidebar"
      >
        <div className="sd-sidebar-top">
          <a
            className="sd-brand"
            href="#top"
            onClick={(e) => {
              e.preventDefault();
              switchTab("dashboard");
            }}
          >
            <span className="logo-mark">R</span>
            <span className="brand-copy">
              <strong>SkillGap Studio</strong>
              <small>Student Career Hub</small>
            </span>
          </a>

          <button
            type="button"
            className="sd-sidebar-close"
            onClick={() => setSidebarOpen(false)}
            aria-label="Close navigation menu"
          >
            <X size={18} />
          </button>
        </div>

        <nav className="sd-nav" role="tablist" aria-label="Student dashboard sections">
          {STUDENT_NAV.map((item) => {
            const Icon = item.icon;
            const isActive = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={isActive}
                className={`sd-nav-item ${isActive ? "active" : ""}`}
                onClick={() => switchTab(item.id)}
              >
                <Icon size={17} />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="sd-sidebar-footer">
          <div className="sd-sidebar-user">
            <span className="sd-avatar">{studentInitials}</span>
            <div className="sd-sidebar-user-meta">
              <strong title={studentEmail}>{studentEmail}</strong>
              <small>Student Account</small>
            </div>
          </div>

          <button
            type="button"
            className="sd-logout-btn"
            onClick={handleLogout}
          >
            <LogOut size={16} />
            <span>Logout</span>
          </button>
        </div>
      </aside>

      <div className="sd-workspace" id="top">
        <header className="sd-topbar">
          <div className="sd-topbar-left">
            <button
              type="button"
              className="sd-menu-toggle"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open navigation menu"
            >
              <Menu size={20} />
            </button>
            <div>
              <span className="sd-topbar-eyebrow">STUDENT WORKSPACE</span>
              <h1 className="sd-page-title">{currentNavMeta.label}</h1>
            </div>
          </div>

          <div className="sd-topbar-right">
            {SEARCHABLE_TABS.has(activeTab) && (
              <label className="sd-search-box" aria-label="Filter dashboard items">
                <Search size={15} />
                <input
                  type="search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder={
                    activeTab === "roadmap"
                      ? "Search 59 skill roadmaps..."
                      : activeTab === "applications"
                        ? "Filter applications by job, company, or status..."
                        : activeTab === "history"
                          ? "Filter reports by job or resume..."
                        : activeTab === "jobs"
                          ? "Search open jobs or skills..."
                          : "Filter recommended jobs..."
                  }
                />
              </label>
            )}

            <button
              type="button"
              className="sd-icon-btn"
              onClick={handleThemeToggle}
              aria-label={theme === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode"}
              title={theme === "dark" ? "Light Mode" : "Dark Mode"}
            >
              {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
            </button>

            <button
              type="button"
              className="sd-profile-chip"
              onClick={() => switchTab("profile")}
              title="Open Profile"
            >
              <span className="sd-avatar sm">{studentInitials}</span>
              <span className="sd-profile-chip-email">{studentEmail}</span>
            </button>

            <button
              type="button"
              className="sd-topbar-logout"
              onClick={handleLogout}
              title="Logout"
              aria-label="Logout"
            >
              <LogOut size={15} />
            </button>
          </div>
        </header>

        <main className="sd-main">
          {activeTab === "dashboard" && (
            <div className="sd-dashboard-content">
              <section className="sd-kpi-grid" aria-label="Dashboard overview summary cards">
                <article className="sd-kpi-card highlight">
                  <div className="sd-kpi-top">
                    <span>Latest Resume Match Score</span>
                    <Sparkles size={16} />
                  </div>
                  <strong>
                    {latestMatchScore !== null
                      ? `${latestMatchScore.toFixed(1)}%`
                      : "—"}
                  </strong>
                  <small>
                    {activeAnalysisSource?.job_title ||
                      selectedJob?.title ||
                      "No resume analysis run yet"}
                  </small>
                </article>

                <article className="sd-kpi-card">
                  <div className="sd-kpi-top">
                    <span>Matched Skills</span>
                    <CheckCircle2 size={16} className="sd-text-green" />
                  </div>
                  <strong>
                    {hasSkillBreakdown ? activeMatchedSkills.length : "—"}
                  </strong>
                  <small>
                    {hasSkillBreakdown
                      ? activeMatchedSkills.length > 0
                        ? activeMatchedSkills.slice(0, 3).join(", ")
                        : "0 skills matched in latest scan"
                      : "Upload a resume to extract"}
                  </small>
                </article>

                <article className="sd-kpi-card">
                  <div className="sd-kpi-top">
                    <span>Missing Skills</span>
                    <AlertCircle size={16} className="sd-text-amber" />
                  </div>
                  <strong>
                    {hasSkillBreakdown ? activeMissingSkills.length : "—"}
                  </strong>
                  <small>
                    {hasSkillBreakdown
                      ? activeMissingSkills.length > 0
                        ? "Target gaps for improvement"
                        : "Zero missing gaps found"
                      : "Run an analysis to identify gaps"}
                  </small>
                </article>

                <article className="sd-kpi-card">
                  <div className="sd-kpi-top">
                    <span>Analysis Submissions</span>
                    <History size={16} className="sd-text-purple" />
                  </div>
                  <strong>{historyRecords.length}</strong>
                  <small>
                    {historyRecords.length > 0
                      ? `Across ${uniqueAnalyzedJobsCount} unique role title${uniqueAnalyzedJobsCount === 1 ? "" : "s"}`
                      : "No analysis runs recorded yet"}
                  </small>
                </article>

                <article className="sd-kpi-card">
                  <div className="sd-kpi-top">
                    <span>Total Applications</span>
                    <Send size={16} className="sd-text-purple" />
                  </div>
                  <strong>{applicationsError ? "—" : applicationsLoading ? "…" : applications.length}</strong>
                  <small>{applicationsError ? "Application count unavailable" : "Submitted applications"}</small>
                </article>

                <article className="sd-kpi-card">
                  <div className="sd-kpi-top">
                    <span>Skill Coverage &amp; Quizzes</span>
                    <TrendingUp size={16} className="sd-text-cyan" />
                  </div>
                  <strong>
                    {learningProgressPct !== null
                      ? `${learningProgressPct}%`
                      : "—"}
                  </strong>
                  <small>
                    {learningProgressPct !== null
                      ? `${activeMatchedSkills.length}/${activeMatchedSkills.length + activeMissingSkills.length} role skills matched · ${verifiedQuizzesCount} quiz verified`
                      : `${verifiedQuizzesCount} quiz verified · Run scan for coverage`}
                  </small>
                </article>
              </section>

              {renderAnalyzeWorkspace({ compact: true })}

              <section className="sd-overview-grid" aria-label="Workspace insights">
                {/* 1. Skill Gap Summary */}
                <article className="sd-panel sd-panel-accent">
                  <div className="sd-panel-head">
                    <div>
                      <h2>Skill Gap Summary</h2>
                      <p>Matched vs missing requirements from latest scan</p>
                    </div>
                    <button
                      type="button"
                      className="sd-link-btn"
                      onClick={() => switchTab("skill-gap")}
                    >
                      Full Table <ChevronRight size={14} />
                    </button>
                  </div>

                  {!hasSkillBreakdown ? (
                    <div className="sd-empty-box">
                      <p>Skill gap tags will appear here once you analyze a resume against a target job.</p>
                    </div>
                  ) : (
                    <div className="sd-gap-groups">
                      <div>
                        <span className="sd-label-caps">Matched ({activeMatchedSkills.length})</span>
                        <div className="sd-tag-wrap">
                          {activeMatchedSkills.length > 0 ? (
                            activeMatchedSkills.slice(0, 8).map((s) => (
                              <span key={s} className="sd-tag matched">
                                {s}
                              </span>
                            ))
                          ) : (
                            <small className="sd-muted-copy">None detected</small>
                          )}
                        </div>
                      </div>
                      <div>
                        <span className="sd-label-caps">Missing ({activeMissingSkills.length})</span>
                        <div className="sd-tag-wrap">
                          {activeMissingSkills.length > 0 ? (
                            activeMissingSkills.slice(0, 8).map((s) => (
                              <span key={s} className="sd-tag missing">
                                {s}
                              </span>
                            ))
                          ) : (
                            <small className="sd-muted-copy">No missing skills</small>
                          )}
                        </div>
                      </div>
                    </div>
                  )}
                </article>

                {/* 2. Continue Learning */}
                <article className="sd-panel sd-panel-accent">
                  <div className="sd-panel-head">
                    <div>
                      <h2>Continue Learning</h2>
                      <p>Guided roadmaps for your top missing skills</p>
                    </div>
                    <button
                      type="button"
                      className="sd-link-btn"
                      onClick={() => switchTab("roadmap")}
                    >
                      All Roadmaps <ChevronRight size={14} />
                    </button>
                  </div>

                  {recommendedRoadmaps.length > 0 ? (
                    <div className="sd-list-stack">
                      {recommendedRoadmaps.map(({ raw, roadmap }) => (
                        <div className="sd-list-item" key={raw}>
                          <div>
                            <strong>{roadmap ? roadmap.skillName : raw}</strong>
                            <small>
                              {roadmap
                                ? `${roadmap.category} · 3 Learning Stages`
                                : "General Learning Fallback"}
                            </small>
                          </div>
                          <button
                            type="button"
                            className="sd-mini-action"
                            onClick={() => {
                              if (roadmap) {
                                setSelectedRoadmapId(roadmap.skillId);
                              }
                              switchTab("roadmap");
                            }}
                          >
                            Open <BookOpen size={13} />
                          </button>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="sd-empty-box">
                      <p>Analyze a resume to get prioritized roadmaps, or browse all 59 skill tracks anytime.</p>
                      <button
                        type="button"
                        className="sd-secondary-btn"
                        onClick={() => switchTab("roadmap")}
                      >
                        Browse 59 Roadmaps <ArrowRight size={14} />
                      </button>
                    </div>
                  )}
                </article>

                {/* 3. Recent Resume Analysis */}
                <article className="sd-panel">
                  <div className="sd-panel-head">
                    <div>
                      <h2>Recent Resume Analysis</h2>
                      <p>Latest evaluation snapshot from your account</p>
                    </div>
                    <button
                      type="button"
                      className="sd-link-btn"
                      onClick={() => switchTab("history")}
                    >
                      History <ChevronRight size={14} />
                    </button>
                  </div>

                  {historyLoading && !activeAnalysisSource ? (
                    <p className="sd-empty-state">Loading recent analysis...</p>
                  ) : activeAnalysisSource ? (
                    <div className="sd-recent-card">
                      <div className="sd-recent-row">
                        <div>
                          <h3>
                            {activeAnalysisSource.job_title ||
                              selectedJob?.title ||
                              "Analyzed Position"}
                          </h3>
                          <p className="sd-muted-copy">
                            {activeAnalysisSource.resume_filename ||
                              activeAnalysisSource.filename ||
                              "Uploaded Resume"}
                          </p>
                        </div>
                        <span className="sd-score-pill">
                          {latestMatchScore !== null
                            ? `${latestMatchScore.toFixed(1)}% Match`
                            : "Analyzed"}
                        </span>
                      </div>

                      <div className="sd-mini-metrics">
                        <div>
                          <span>Similarity</span>
                          <strong>
                            {activeAnalysisSource.similarity_score !== undefined
                              ? `${Number(activeAnalysisSource.similarity_score).toFixed(1)}%`
                              : "—"}
                          </strong>
                        </div>
                        <div>
                          <span>Final Score</span>
                          <strong>
                            {activeAnalysisSource.final_score !== null &&
                            activeAnalysisSource.final_score !== undefined
                              ? `${Number(activeAnalysisSource.final_score).toFixed(1)}%`
                              : "Pending Quiz"}
                          </strong>
                        </div>
                      </div>

                      <button
                        type="button"
                        className="sd-secondary-btn"
                        onClick={() => switchTab("skill-gap")}
                      >
                        Inspect Skill Gap Breakdown <ArrowRight size={14} />
                      </button>
                    </div>
                  ) : (
                    <div className="sd-empty-box">
                      <p>No resume analyses completed yet. Upload your resume above to generate your first match report.</p>
                    </div>
                  )}
                </article>

                {/* 4. Recommended Jobs */}
                <article className="sd-panel">
                  <div className="sd-panel-head">
                    <div>
                      <h2>Recommended Jobs</h2>
                      <p>
                        {searchQuery.trim()
                          ? `${filteredJobs.length} matching active opening${filteredJobs.length === 1 ? "" : "s"}`
                          : "Active openings loaded from verified employers"}
                      </p>
                    </div>
                    <button
                      type="button"
                      className="sd-link-btn"
                      onClick={() => switchTab("jobs")}
                    >
                      View All ({jobs.length}) <ChevronRight size={14} />
                    </button>
                  </div>

                  {jobsLoading ? (
                    <p className="sd-empty-state">Loading active job listings...</p>
                  ) : jobsError ? (
                    <p className="sd-error-copy">{jobsError}</p>
                  ) : filteredJobs.length === 0 ? (
                    <div className="sd-empty-box">
                      <p>
                        {jobs.length === 0
                          ? "No active job postings are currently available."
                          : "No jobs match your search query."}
                      </p>
                    </div>
                  ) : (
                    <div className="sd-list-stack">
                      {filteredJobs.slice(0, 4).map((job) => (
                        <div className="sd-list-item" key={job.id}>
                          <div>
                            <strong>{job.title}</strong>
                            <small>{job.location || "Location not specified"}</small>
                          </div>
                          <button
                            type="button"
                            className="sd-mini-action"
                            onClick={() => handleSelectJobForAnalysis(job)}
                          >
                            Analyze <ArrowRight size={13} />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </article>

                {/* 5. Recent Application Activity */}
                <article className="sd-panel sd-panel-wide">
                  <div className="sd-panel-head">
                    <div>
                      <h2>Recent Submission Activity</h2>
                      <p>Latest role evaluations saved to your account history</p>
                    </div>
                    <button
                      type="button"
                      className="sd-link-btn"
                      onClick={() => switchTab("applications")}
                    >
                      All Submissions <ChevronRight size={14} />
                    </button>
                  </div>

                  {historyLoading && historyRecords.length === 0 ? (
                    <p className="sd-empty-state">Loading submission activity...</p>
                  ) : historyRecords.length === 0 ? (
                    <div className="sd-empty-box">
                      <p>No application or analysis activity recorded yet.</p>
                    </div>
                  ) : (
                    <div className="sd-activity-list">
                      {historyRecords.slice(0, 4).map((rec) => (
                        <div className="sd-activity-row" key={rec.id}>
                          <div>
                            <strong>{rec.job_title}</strong>
                            <small>
                              {rec.resume_filename} ·{" "}
                              {new Date(rec.created_at).toLocaleDateString()}
                            </small>
                          </div>
                          <div className="sd-activity-right">
                            <span className="sd-score-pill">
                              {Number(rec.match_score).toFixed(1)}%
                            </span>
                            <button
                              type="button"
                              className="sd-mini-action"
                              onClick={() => {
                                switchTab("history");
                                openHistoryDetail(rec.id);
                              }}
                            >
                              View Report
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </article>
              </section>
            </div>
          )}

          {activeTab === "analyze" && (
            <div className="sd-tab-section">
              <div className="sd-section-intro sd-section-intro-row">
                <p>{currentNavMeta.subtitle}</p>
                {analyzeFromBrowse && (
                  <button
                    type="button"
                    className="sd-secondary-btn"
                    onClick={() => {
                      setAnalyzeFromBrowse(false);
                      switchTab("jobs");
                    }}
                  >
                    Back to Browse Jobs
                  </button>
                )}
              </div>
              {renderAnalyzeWorkspace()}
            </div>
          )}

          {activeTab === "jobs" && (
            <section className="sd-panel" aria-label="Browse active jobs">
              <div className="sd-panel-head">
                <div>
                  <h2>Open Job Positions ({filteredJobs.length})</h2>
                  <p>Explore verified employers, review role requirements, and choose an analysis when you apply.</p>
                </div>
                <div className="sd-jobs-toolbar">
                  <label className="sd-jobs-inline-search" aria-label="Search open jobs or skills">
                    <Search size={14} />
                    <input
                      type="search"
                      value={searchQuery}
                      onChange={(event) => setSearchQuery(event.target.value)}
                      placeholder="Search jobs, company, or skills..."
                    />
                  </label>
                  <select className="sd-job-location-filter" aria-label="Filter jobs by location" value={jobLocationFilter} onChange={(event) => setJobLocationFilter(event.target.value)}>
                    <option value="">All locations</option>
                    {[...new Set(jobs.map((job) => job.location).filter(Boolean))].sort().map((location) => <option key={location} value={location}>{location}</option>)}
                  </select>
                </div>
              </div>

              {jobsLoading ? (
                <p className="sd-empty-state">Loading active jobs...</p>
              ) : jobsError ? (
                <p className="sd-error-copy" role="alert">{jobsError}</p>
              ) : filteredJobs.length === 0 ? (
                <div className="sd-empty-box">
                  <p>
                    {jobs.length === 0
                      ? "No active jobs posted yet."
                      : "No active jobs match your search filter."}
                  </p>
                </div>
              ) : (
                <div className="sd-jobs-grid">
                  {filteredJobs.map((job) => {
                    const appliedApp = applicationsByJobId.get(String(job.id));
                    const appliedStatus = appliedApp?.application_status || "pending";
                    return (
                      <article className="sd-job-card" key={job.id}>
                        <div className="sd-job-card-head">
                          <div className="sd-job-card-top">
                            <h3>{job.title}</h3>
                            {appliedApp && (
                              <span
                                className={`sd-status-pill ${String(appliedStatus).toLowerCase()}`}
                                aria-label={`Already applied (${appliedStatus})`}
                              >
                                Applied · {appliedStatus}
                              </span>
                            )}
                          </div>
                          <span>{job.company_name || "Verified employer"} · {job.location || "Location not specified"}</span>
                        </div>
                        <p className="sd-job-desc">{job.description}</p>
                        <div className="sd-job-skill-section"><strong>Required skills</strong><div className="sd-tag-wrap">
                          {String(job.required_skills || "")
                            .split(",")
                            .map((s) => s.trim())
                            .filter(Boolean)
                            .slice(0, 8)
                            .map((skill) => (
                              <span key={skill} className="sd-tag neutral">
                                {skill}
                              </span>
                            ))}
                        </div></div>
                        {job.preferred_skills && <div className="sd-job-skill-section"><strong>Preferred skills</strong><div className="sd-tag-wrap">{String(job.preferred_skills).split(",").map((skill) => skill.trim()).filter(Boolean).map((skill) => <span key={skill} className="sd-tag neutral">{skill}</span>)}</div></div>}
                        <button
                          type="button"
                          className="sd-secondary-btn"
                          onClick={() => openJobDetails(job)}
                        >
                          View job details <ArrowRight size={14} />
                        </button>
                        <button type="button" className="sd-primary-btn" onClick={() => handleSelectJobForAnalysis(job, { fromBrowse: true })}>Analyze Resume for This Job <ArrowRight size={14} /></button>
                      </article>
                    );
                  })}
                </div>
              )}
            </section>
          )}

          {activeTab === "applications" && (
            <section className="sd-panel" aria-label="My Applications">
              <div className="sd-panel-head">
                <div>
                  <h2>My Applications ({filteredApplications.length})</h2>
                  <p>Track submitted applications and the analysis scores linked to each one.</p>
                </div>
              </div>

              {applicationsLoading ? <p className="sd-empty-state">Loading applications...</p> : applicationsError ? <p className="sd-error-copy" role="alert">{applicationsError}</p> : filteredApplications.length === 0 ? (
                <div className="sd-empty-box">
                  <p>
                    {applications.length === 0 ? "You have not applied to any jobs yet." : "No applications match your search."}
                  </p>
                  <button
                    type="button"
                    className="sd-primary-btn"
                    onClick={() => switchTab("jobs")}
                  >
                    Browse jobs <ArrowRight size={14} />
                  </button>
                </div>
              ) : (
                <div className="sd-activity-list">
                  {filteredApplications.map((application) => (
                    <div className="sd-activity-row sd-application-row" key={application.application_id}>
                      <div>
                        <strong>{application.job_title}</strong>
                        <small>{application.company_name} · Applied {application.applied_date ? new Date(application.applied_date).toLocaleDateString() : "date unavailable"}</small>
                        {application.resume_filename && <small>Resume: {application.resume_filename}</small>}
                      </div>
                      <div className="sd-activity-right">
                        <span className={`sd-status-pill ${String(application.application_status || "pending").toLowerCase()}`}>{application.application_status || "Pending"}</span>
                        {application.match_score != null && <span className="sd-score-pill">{Number(application.match_score).toFixed(1)}% Match</span>}
                        {application.verification_score != null && <span className="sd-tag neutral">Verified: {Number(application.verification_score).toFixed(1)}%</span>}
                        {application.final_score != null && <span className="sd-tag matched">Final: {Number(application.final_score).toFixed(1)}%</span>}
                        {application.linked_analysis_id && <button type="button" className="sd-mini-action" onClick={() => { switchTab("history"); openHistoryDetail(application.linked_analysis_id); }}>Open Analysis</button>}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}

          {activeTab === "skill-gap" && (
            <div className="sd-tab-section">
              {dashboardResultsSource ? (
                <ResultsDashboard
                  result={dashboardResultsSource}
                  enableQA={enableQA}
                  onEnableAndScrollQA={() => setEnableQA(true)}
                  verificationQuestions={verificationQuestions}
                  qaAnswers={qaAnswers}
                  onAnswerChange={handleAnswerChange}
                  verificationResults={verificationResults}
                  verificationLoading={verificationLoading}
                  onVerifyAnswers={handleVerifyAnswers}
                  verificationScore={
                    result
                      ? verificationScore
                      : dashboardResultsSource.verification_score
                  }
                  candidateFinalScore={
                    result
                      ? candidateFinalScore
                      : dashboardResultsSource.final_score
                  }
                  verificationFeedback={verificationFeedback}
                  onDismissVerificationFeedback={() =>
                    setVerificationFeedback(null)
                  }
                />
              ) : (
                <section className="sd-panel">
                  <div className="sd-empty-box">
                    <h2>No Skill Gap Report Available Yet</h2>
                    <p>Upload your resume and select a job to view your Skill Gap Radar, priority alignment table, and personalized action steps.</p>
                    <button
                      type="button"
                      className="sd-primary-btn"
                      onClick={() => switchTab("analyze")}
                    >
                      Analyze Resume Now <ArrowRight size={14} />
                    </button>
                  </div>
                </section>
              )}
            </div>
          )}

          {activeTab === "roadmap" && (
            <section className="sd-panel" aria-label="Learning Roadmap Explorer">
              <div className="sd-panel-head">
                <div>
                  <h2>59-Skill Learning Roadmap Catalog</h2>
                  <p>
                    Select any skill below to inspect prerequisites, 3-stage topics, official documentation, and hands-on projects.
                  </p>
                </div>
              </div>

              <div className="sd-roadmap-explorer">
                <div className="sd-roadmap-sidebar-list">
                  {filteredCatalog.length === 0 ? (
                    <p className="sd-muted-copy">No matching skills found.</p>
                  ) : (
                    filteredCatalog.map((item) => {
                      const isMissingTarget = activeMissingSkills.some(
                        (ms) =>
                          findRoadmapBySkill(ms)?.skillId === item.skillId,
                      );
                      const isSelected =
                        activeRoadmapEntry?.skillId === item.skillId;
                      return (
                        <button
                          key={item.skillId}
                          type="button"
                          className={`sd-catalog-item ${isSelected ? "active" : ""}`}
                          onClick={() => setSelectedRoadmapId(item.skillId)}
                        >
                          <div>
                            <strong>{item.skillName}</strong>
                            <small>{item.category}</small>
                          </div>
                          {isMissingTarget && (
                            <span className="sd-tag missing">Gap</span>
                          )}
                        </button>
                      );
                    })
                  )}
                </div>

                <div className="sd-roadmap-detail-pane">
                  {activeRoadmapEntry && activeRoadmapSequence ? (
                    <div className="sd-roadmap-detail">
                      <div className="sd-roadmap-detail-head">
                        <div>
                          <span className="sd-label-caps">
                            {activeRoadmapEntry.category}
                          </span>
                          <h3>{activeRoadmapEntry.skillName}</h3>
                        </div>
                        {activeRoadmapSequence.isAccelerated && (
                          <span className="sd-tag matched">
                            Accelerated Track Eligible
                          </span>
                        )}
                      </div>

                      <p className="sd-muted-copy">
                        {activeRoadmapEntry.personalizedSuggestion}
                      </p>

                      {activeRoadmapSequence.isAccelerated && (
                        <div className="sd-accel-note">
                          <Sparkles size={15} />
                          <span>{activeRoadmapSequence.accelerationSummary}</span>
                        </div>
                      )}

                      <div className="sd-stages-stack">
                        {activeRoadmapEntry.learningStages.map((st) => (
                          <div className="sd-stage-box" key={st.stageNumber}>
                            <h4>
                              Stage {st.stageNumber}: {st.stageName}
                            </h4>
                            <ul>
                              {st.orderedTopics.map((topic, idx) => (
                                <li key={idx}>{topic}</li>
                              ))}
                            </ul>
                            <small>{st.completionCriteria}</small>
                          </div>
                        ))}
                      </div>

                      {activeRoadmapEntry.documentationResources?.length > 0 && (
                        <div className="sd-resource-links">
                          {activeRoadmapEntry.documentationResources.map((doc, idx) => (
                            <a
                              key={idx}
                              href={doc.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="sd-doc-link"
                            >
                              <BookOpen size={13} />
                              <span>{doc.title}</span>
                              <ExternalLink size={12} />
                            </a>
                          ))}
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="sd-empty-box">
                      <p>Select a skill from the list to view its learning path.</p>
                    </div>
                  )}
                </div>
              </div>
            </section>
          )}

          {activeTab === "quiz" && (
            <section className="sd-panel" aria-label="Skill Verification Quiz">
              <div className="sd-panel-head">
                <div>
                  <h2>Skill Verification &amp; Final Score</h2>
                  <p>
                    {result
                      ? "Your active resume analysis quiz is ready below."
                      : "Analyze a resume with gradable matched skills to generate up to 5 technical verification questions."}
                  </p>
                </div>
              </div>

              {result ? (
                <div className="sd-quiz-embedded">
                  <p className="sd-muted-copy">
                    Questions available for this session: <strong>{verificationQuestions.length}</strong>.{" "}
                    {candidateFinalScore !== null
                      ? `Verified Final Score: ${candidateFinalScore}%`
                      : "Complete the knowledge check in the dashboard below to finalize your score."}
                  </p>
                  <ResultsDashboard
                    result={result}
                    enableQA={true}
                    onEnableAndScrollQA={() => setEnableQA(true)}
                    verificationQuestions={verificationQuestions}
                    qaAnswers={qaAnswers}
                    onAnswerChange={handleAnswerChange}
                    verificationResults={verificationResults}
                    verificationLoading={verificationLoading}
                    onVerifyAnswers={handleVerifyAnswers}
                    verificationScore={verificationScore}
                    candidateFinalScore={candidateFinalScore}
                    verificationFeedback={verificationFeedback}
                    onDismissVerificationFeedback={() =>
                      setVerificationFeedback(null)
                    }
                  />
                </div>
              ) : (
                <div className="sd-empty-box">
                  <p>
                    You have completed <strong>{verifiedQuizzesCount}</strong> verified quiz session{verifiedQuizzesCount === 1 ? "" : "s"} in history. Start a new resume analysis to unlock a verification quiz.
                  </p>
                  <button
                    type="button"
                    className="sd-primary-btn"
                    onClick={() => switchTab("analyze")}
                  >
                    Go to Analyze Resume <ArrowRight size={14} />
                  </button>
                </div>
              )}
            </section>
          )}

          {activeTab === "history" && (
            <section className="sd-panel" aria-label="Final Report History">
              <div className="sd-panel-head">
                <div>
                  <h2>Final Report History</h2>
                  <p>View and manage your previous resume analyses.</p>
                </div>
              </div>

              {historyError && (
                <div className="history-error">
                  {historyError}
                  <button
                    type="button"
                    onClick={() =>
                      selectedHistory
                        ? openHistoryDetail(selectedHistory.id)
                        : fetchHistory()
                    }
                  >
                    Retry
                  </button>
                </div>
              )}

              {historyDetailLoading && (
                <div className="history-status">Loading report details...</div>
              )}

              {!historyDetailLoading && selectedHistory && (
                <div className="history-detail">
                  <button
                    type="button"
                    className="profile-back-btn"
                    onClick={() => {
                      setSelectedHistory(null);
                      setHistoryError("");
                    }}
                  >
                    ← Back to History
                  </button>

                  <h2>{selectedHistory.job_title}</h2>
                  <p className="history-filename">
                    Resume: {selectedHistory.resume_filename}
                  </p>
                  <p className="history-date">
                    {new Date(selectedHistory.created_at).toLocaleString()}
                  </p>

                  <div className="history-score-panel">
                    <span>Skill Match Score</span>
                    <strong>
                      {Number(selectedHistory.match_score).toFixed(1)}%
                    </strong>
                  </div>

                  <div className="history-metrics">
                    <div>
                      <span>Similarity</span>
                      <strong>
                        {Number(selectedHistory.similarity_score).toFixed(1)}%
                      </strong>
                    </div>
                    <div>
                      <span>Overall Score</span>
                      <strong>
                        {Number(selectedHistory.overall_score).toFixed(1)}%
                      </strong>
                    </div>
                    <div>
                      <span>ML Predicted</span>
                      <strong>
                        {Number(selectedHistory.ml_predicted_score).toFixed(1)}%
                      </strong>
                    </div>
                  </div>

                  {selectedHistory.report_data ? (
                    <>
                      {[
                        { key: "resume_skills", title: "Resume Skills" },
                        { key: "jd_skills", title: "Job Required Skills" },
                        { key: "matched_skills", title: "Matched Skills" },
                        { key: "missing_skills", title: "Missing Skills" },
                      ].map((section) => (
                        <div className="history-report-section" key={section.key}>
                          <h3>{section.title}</h3>
                          <div className="history-skill-list">
                            {selectedHistory.report_data[section.key]?.length ? (
                              selectedHistory.report_data[section.key].map(
                                (skill, index) => (
                                  <span
                                    className="history-skill-tag"
                                    key={`${skill}-${index}`}
                                  >
                                    {skill}
                                  </span>
                                ),
                              )
                            ) : (
                              <p>No skills recorded.</p>
                            )}
                          </div>
                        </div>
                      ))}

                      <div className="history-report-section">
                        <h3>Skills to Improve</h3>
                        {selectedHistory.report_data.skills_to_improve?.length ? (
                          selectedHistory.report_data.skills_to_improve.map(
                            (item, index) => (
                              <div
                                className="history-improve-item"
                                key={`${item.skill}-${index}`}
                              >
                                <strong>{item.skill}</strong>
                                <span>{item.priority} Priority</span>
                              </div>
                            ),
                          )
                        ) : (
                          <p>No improvement skills recorded.</p>
                        )}
                      </div>

                      <div className="history-report-section">
                        <h3>Suggestions</h3>
                        {selectedHistory.report_data.suggestions?.length ? (
                          <ul>
                            {selectedHistory.report_data.suggestions.map(
                              (item, index) => (
                                <li key={index}>{item}</li>
                              ),
                            )}
                          </ul>
                        ) : (
                          <p>No suggestions recorded.</p>
                        )}
                      </div>
                    </>
                  ) : (
                    <p>Detailed report unavailable for this record.</p>
                  )}
                </div>
              )}

              {!selectedHistory && !historyDetailLoading && (
                <>
                  {historyLoading ? (
                    <div className="history-status">
                      Loading your analysis history...
                    </div>
                  ) : filteredHistory.length === 0 ? (
                    <div className="history-empty">
                      <h2>No Analysis History Found</h2>
                      <p>
                        {historyRecords.length === 0
                          ? "Your completed resume analyses will appear here."
                          : "No reports match your search filter."}
                      </p>
                    </div>
                  ) : (
                    <div className="history-list">
                      {filteredHistory.map((record) => (
                        <article className="history-record-card" key={record.id}>
                          <div className="history-record-info">
                            <h3>{record.job_title}</h3>
                            <p>{record.resume_filename}</p>
                            <span>
                              {new Date(record.created_at).toLocaleString()}
                            </span>
                          </div>

                          <div className="history-record-score">
                            <strong>
                              {Number(record.match_score).toFixed(1)}%
                            </strong>
                            <span>Skill Match</span>
                          </div>

                          <div className="history-record-actions">
                            <button
                              type="button"
                              className="history-view-btn"
                              onClick={() => openHistoryDetail(record.id)}
                            >
                              View Report
                            </button>

                            <button
                              type="button"
                              className="history-delete-btn"
                              onClick={() => setDeleteConfirmId(record.id)}
                            >
                              Delete
                            </button>
                          </div>

                          {deleteConfirmId === record.id && (
                            <div className="history-delete-confirm">
                              <p>Delete this report permanently?</p>
                              <button
                                type="button"
                                onClick={() => deleteHistoryRecord(record.id)}
                              >
                                Confirm Delete
                              </button>
                              <button
                                type="button"
                                onClick={() => setDeleteConfirmId(null)}
                              >
                                Cancel
                              </button>
                            </div>
                          )}
                        </article>
                      ))}
                    </div>
                  )}
                </>
              )}
            </section>
          )}

          {activeTab === "profile" && (
            <div className="sd-profile-stack">
              <section className="sd-panel" aria-label="My Profile">
                <div className="sd-panel-head">
                  <div>
                    <h2>My Profile</h2>
                    <p>View your registered student account details.</p>
                  </div>
                </div>

                <div className="sd-profile-hero">
                  <span className="sd-avatar lg">{studentInitials}</span>
                  <div>
                    <h3>{studentEmail}</h3>
                    <span className="profile-role-badge">Student Account</span>
                  </div>
                </div>

                <div className="profile-details">
                  <div className="profile-detail-item">
                    <span>Registered Email</span>
                    <strong>{userProfile?.email || "Not available"}</strong>
                  </div>

                  <div className="profile-detail-item">
                    <span>User ID</span>
                    <strong>{userProfile?.id ?? "Not available"}</strong>
                  </div>

                  <div className="profile-detail-item">
                    <span>Account Role</span>
                    <strong>Student</strong>
                  </div>

                  <div className="profile-detail-item">
                    <span>Account Status</span>
                    <strong className="profile-active-status">Active</strong>
                  </div>
                </div>
              </section>

              <section className="sd-panel" aria-label="Appearance Settings">
                <div className="sd-panel-head">
                  <div>
                    <h2>Appearance &amp; Preferences</h2>
                    <p>Choose how your student dashboard looks.</p>
                  </div>
                </div>

                <div className="settings-option">
                  <div>
                    <strong>Theme Mode</strong>
                    <p>
                      Current theme:{" "}
                      <strong>{theme === "dark" ? "Dark Navy" : "Light"}</strong>
                    </p>
                  </div>

                  <button
                    type="button"
                    className="profile-back-btn"
                    onClick={handleThemeToggle}
                  >
                    {theme === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode"}
                  </button>
                </div>
              </section>
            </div>
          )}

          {jobDetails && (() => {
            const existingJobApplication = applicationsByJobId.get(String(jobDetails.id));
            const isAppliedSuccess = applicationFeedback?.type === "success";
            return (
              <div className="sd-modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !applicationSubmitting) setJobDetails(null); }}>
                <section className="sd-job-detail-modal" role="dialog" aria-modal="true" aria-labelledby="job-detail-title">
                  <button type="button" className="sd-modal-close" aria-label="Close job details" disabled={applicationSubmitting} onClick={() => setJobDetails(null)}><X size={18} /></button>
                  <span className="sd-job-company">{jobDetails.company_name || "Verified employer"}</span>
                  <h2 id="job-detail-title">{jobDetails.title}</h2>
                  <p className="sd-job-location">{jobDetails.location || "Location not specified"}</p>
                  <div className="sd-job-detail-block"><h3>Job description</h3><p>{jobDetails.description || "No description available."}</p></div>
                  <div className="sd-job-detail-block"><h3>Required skills</h3><p>{jobDetails.required_skills || "Not specified"}</p></div>
                  <div className="sd-job-detail-block"><h3>Preferred skills</h3><p>{jobDetails.preferred_skills || "Not specified by employer"}</p></div>

                  {applicationFeedback && (
                    <p
                      className={applicationFeedback.type === "success" ? "sd-success-copy" : "sd-error-copy"}
                      role={applicationFeedback.type === "error" ? "alert" : "status"}
                    >
                      {applicationFeedback.message}
                    </p>
                  )}

                  {isAppliedSuccess ? (
                    <div className="sd-modal-actions-row">
                      <button
                        className="sd-secondary-btn"
                        type="button"
                        onClick={() => {
                          setJobDetails(null);
                          switchTab("applications");
                        }}
                      >
                        View My Applications
                      </button>
                      <button className="sd-primary-btn" type="button" onClick={() => setJobDetails(null)}>
                        Done
                      </button>
                    </div>
                  ) : existingJobApplication ? (
                    <div className="sd-modal-actions-row">
                      <button
                        className="sd-secondary-btn"
                        type="button"
                        onClick={() => {
                          setJobDetails(null);
                          switchTab("applications");
                        }}
                      >
                        View My Applications
                      </button>
                      <button
                        className="sd-link-btn"
                        type="button"
                        onClick={() => {
                          handleSelectJobForAnalysis(jobDetails, { fromBrowse: true });
                          setJobDetails(null);
                        }}
                      >
                        Analyze Resume for This Job <ArrowRight size={14} />
                      </button>
                    </div>
                  ) : (
                    <>
                      {!eligibleLoaded && !eligibleLoading && !eligibleError && (
                        <button className="sd-secondary-btn" type="button" disabled={applicationSubmitting} onClick={loadEligibleAnalyses}>
                          Apply Now · Choose an analysis
                        </button>
                      )}

                      {eligibleLoading && (
                        <p className="sd-empty-state" role="status">
                          Loading eligible resume analyses...
                        </p>
                      )}

                      {eligibleError && (
                        <div className="sd-eligible-analysis">
                          <p className="sd-error-copy" role="alert">
                            {eligibleError}
                          </p>
                          <button className="sd-secondary-btn" type="button" onClick={loadEligibleAnalyses}>
                            Retry loading analyses
                          </button>
                        </div>
                      )}

                      {eligibleLoaded && !eligibleLoading && !eligibleError && eligibleAnalyses.length === 0 && (
                        <div className="sd-empty-box" role="status">
                          <p>
                            No eligible resume analysis found for <strong>{jobDetails.title}</strong>. An unlinked analysis for this selected job is required before applying.
                          </p>
                          <div className="sd-modal-actions-row">
                            <button
                              className="sd-primary-btn"
                              type="button"
                              onClick={() => {
                                handleSelectJobForAnalysis(jobDetails, { fromBrowse: true });
                                setJobDetails(null);
                              }}
                            >
                              Analyze Resume for This Job <ArrowRight size={14} />
                            </button>
                            <button className="sd-secondary-btn" type="button" onClick={loadEligibleAnalyses}>
                              Retry
                            </button>
                          </div>
                        </div>
                      )}

                      {eligibleAnalyses.length > 0 && (
                        <div className="sd-eligible-analysis">
                          <label htmlFor="eligible-analysis">Select an analysis for this job</label>
                          <select
                            id="eligible-analysis"
                            value={selectedAnalysisId}
                            disabled={applicationSubmitting}
                            onChange={(event) => setSelectedAnalysisId(event.target.value)}
                          >
                            <option value="">Choose resume analysis</option>
                            {eligibleAnalyses.map((analysis) => (
                              <option key={analysis.id} value={analysis.id}>
                                {analysis.resume_filename} · {Number(analysis.match_score).toFixed(1)}% match · {new Date(analysis.created_at).toLocaleDateString()}
                              </option>
                            ))}
                          </select>

                          {selectedAnalysis && (
                            <div className="sd-apply-confirm-box" aria-label="Application confirmation summary">
                              <span>
                                Applying to <strong>{jobDetails.title}</strong> at <strong>{jobDetails.company_name || "Verified employer"}</strong>
                              </span>
                              <span>
                                Using <strong>{selectedAnalysis.resume_filename}</strong> ({Number(selectedAnalysis.match_score).toFixed(1)}% match · analyzed {new Date(selectedAnalysis.created_at).toLocaleDateString()})
                              </span>
                            </div>
                          )}

                          <button
                            className="sd-primary-btn"
                            type="button"
                            disabled={!selectedAnalysisId || applicationSubmitting}
                            onClick={submitJobApplication}
                          >
                            {applicationSubmitting ? "Submitting..." : "Submit application"}
                          </button>
                        </div>
                      )}

                      {!(eligibleLoaded && !eligibleLoading && !eligibleError && eligibleAnalyses.length === 0) && (
                        <button
                          className="sd-link-btn"
                          type="button"
                          disabled={applicationSubmitting}
                          onClick={() => {
                            handleSelectJobForAnalysis(jobDetails, { fromBrowse: true });
                            setJobDetails(null);
                          }}
                        >
                          Analyze Resume for This Job <ArrowRight size={14} />
                        </button>
                      )}
                    </>
                  )}
                </section>
              </div>
            );
          })()}

          <footer className="footer">
            Resume Skill Gap Analyzer &#183; Skill matching and verification insights
          </footer>
        </main>
      </div>
    </div>
  );
}

export default App;
