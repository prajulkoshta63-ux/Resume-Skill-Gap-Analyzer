import { useState, useMemo, useEffect, useCallback } from "react";
import "./AdminDashboard.css";
import { apiUrl } from "./apiConfig";
import {
  Sparkles,
  ShieldCheck,
  LogOut,
  Building2,
  Briefcase,
  Plus,
  Pencil,
  PauseCircle,
  PlayCircle,
  Trash2,
  ChevronRight,
  SlidersHorizontal,
  RotateCcw,
  Users,
  TrendingUp,
  UserPlus,
  BarChart3,
  CheckCircle2,
  Settings,
  Search,
  Filter,
  Eye,
  X,
  FileText,
  Download,
} from "lucide-react";

// NAVIGATION
const NAV = [
  ["dashboard", BarChart3, "Dashboard"],
  ["jobs", Briefcase, "Job Management"],
  ["leaderboard", Users, "Candidates Leaderboard"],
  ["configs", Settings, "Job Configurations"],
  ["analytics", TrendingUp, "Analytics"],
];

const INITIAL_JOB_FORM = {
  title: "",
  description: "",
  required_skills: "",
  location: "",
};

const parseFastApiDetail = (data, fallback = "Request failed. Please try again.") => {
  if (!data) return fallback;
  if (typeof data.detail === "string" && data.detail.trim()) return data.detail;
  if (Array.isArray(data.detail) && data.detail.length > 0) {
    return data.detail
      .map((item) => String(item?.msg || "").replace(/^Value error,\s*/i, "").trim())
      .filter(Boolean)
      .join(" ");
  }
  return fallback;
};

const normalizePersistedStatus = (rawStatus) => {
  const lower = String(rawStatus || "pending").trim().toLowerCase();
  if (lower === "shortlisted") return "Shortlisted";
  if (lower === "rejected") return "Rejected";
  return "Pending";
};

export default function AdminDashboard({ onLogout }) {
  const [tab, setTab] = useState("dashboard");
  const [jobId, setJobId] = useState("all");
  const [jobs, setJobs] = useState([]);
  const [jobsLoading, setJobsLoading] = useState(true);
  const [jobsError, setJobsError] = useState("");
  const [applications, setApplications] = useState([]);
  const [appsLoading, setAppsLoading] = useState(true);
  const [appsError, setAppsError] = useState("");
  const [weights, setWeights] = useState({
    hard: 85,
    semantic: 80,
    ats: 65,
  });
  const [cutoff, setCutoff] = useState(75);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("All");
  const [overrides, setOverrides] = useState({});
  const [selected, setSelected] = useState(null);
  const [pendingStatusIds, setPendingStatusIds] = useState({});
  const [statusFeedback, setStatusFeedback] = useState(null);
  const [downloadingAppId, setDownloadingAppId] = useState(null);
  const [confirmRejectId, setConfirmRejectId] = useState(null);
  const [exportingExcel, setExportingExcel] = useState(false);

  // Job Management state
  const [jobStatusFilter, setJobStatusFilter] = useState("all");
  const [jobModalOpen, setJobModalOpen] = useState(false);
  const [editingJob, setEditingJob] = useState(null);
  const [jobForm, setJobForm] = useState(INITIAL_JOB_FORM);
  const [jobFormErrors, setJobFormErrors] = useState({});
  const [jobFormErrorBanner, setJobFormErrorBanner] = useState("");
  const [jobSubmitting, setJobSubmitting] = useState(false);
  const [jobFeedback, setJobFeedback] = useState(null);
  const [jobActionConfirm, setJobActionConfirm] = useState(null);
  const [jobActionSubmitting, setJobActionSubmitting] = useState(false);

  const fetchJobs = useCallback(async () => {
    try {
      setJobsLoading(true);
      setJobsError("");

      const token = localStorage.getItem("access_token");

      const response = await fetch(apiUrl("/api/admin/jobs"), {
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });

      if (!response.ok) {
        const errData = await response.json().catch(() => ({}));
        throw new Error(parseFastApiDetail(errData, `Failed to load jobs (${response.status})`));
      }

      const data = await response.json();
      setJobs(Array.isArray(data) ? data : []);
    } catch (error) {
      setJobsError(error.message || "Unable to load jobs");
    } finally {
      setJobsLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.resolve().then(() => {
      if (!cancelled) fetchJobs();
    });
    return () => {
      cancelled = true;
    };
  }, [fetchJobs]);

  const fetchApplications = useCallback(async () => {
    try {
      setAppsLoading(true);
      setAppsError("");

      const token = localStorage.getItem("access_token");
      const endpoint =
        jobId === "all"
          ? "/api/admin/applications"
          : `/api/admin/jobs/${jobId}/applications`;

      const response = await fetch(apiUrl(endpoint), {
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });

      if (!response.ok) {
        throw new Error(`Failed to load applications (${response.status})`);
      }

      const data = await response.json();
      setApplications(Array.isArray(data) ? data : []);
    } catch (error) {
      setAppsError(error.message || "Failed to load candidate applications");
      setApplications([]);
    } finally {
      setAppsLoading(false);
    }
  }, [jobId]);

  useEffect(() => {
    let cancelled = false;
    Promise.resolve().then(() => {
      if (!cancelled) fetchApplications();
    });
    return () => {
      cancelled = true;
    };
  }, [fetchApplications]);

  const candidates = useMemo(() => {
    return applications.map((app) => {
      const email = app.student_email || "";
      const emailUser = email.split("@")[0] || "Candidate";
      const name =
        emailUser.charAt(0).toUpperCase() + emailUser.slice(1).replace(".", " ");
      const initials = (name.slice(0, 2) || "CA").toUpperCase();

      const hard = Number(app.skill_match) || 0;
      const semantic = Number(app.similarity_score) || 0;
      const ats = Math.round(hard * 0.7 + semantic * 0.3);

      const total = weights.hard + weights.semantic + weights.ats || 1;
      const weightedScore = Math.round(
        (hard * weights.hard + semantic * weights.semantic + ats * weights.ats) /
          total,
      );

      const displayScore =
        app.final_score !== null && app.final_score !== undefined
          ? Math.round(Number(app.final_score))
          : weightedScore;

      // Always reflect actual persisted DB status (never fake "Shortlisted" client-side)
      const status = normalizePersistedStatus(
        overrides[app.application_id] || app.application_status,
      );
      const meetsCutoff =
        displayScore >= cutoff && app.verification_status === "completed";
      const nearCutoff = !meetsCutoff && displayScore >= cutoff - 8;

      return {
        id: app.application_id,
        name,
        initials,
        email,
        role: app.job_title || "Applicant",
        jobId: String(app.job_id),
        hard,
        semantic,
        ats,
        verification_score: app.verification_score,
        final_score: app.final_score,
        verification_status: app.verification_status || "not_available",
        matched: Array.isArray(app.matched_skills) ? app.matched_skills : [],
        missing: Array.isArray(app.missing_skills) ? app.missing_skills : [],
        score: displayScore,
        status,
        meetsCutoff,
        nearCutoff,
        overridden: Boolean(overrides[app.application_id]),
        createdAt: app.created_at,
        resumeFilename: app.resume_filename,
      };
    });
  }, [applications, weights, cutoff, overrides]);

  const handleUpdateStatus = async (appId, newStatus) => {
    if (pendingStatusIds[appId]) return;

    const previousOverride = overrides[appId];
    // Optimistic update
    setOverrides((o) => ({ ...o, [appId]: newStatus }));
    setPendingStatusIds((p) => ({ ...p, [appId]: true }));
    setStatusFeedback(null);

    try {
      const token = localStorage.getItem("access_token");
      const response = await fetch(apiUrl(`/api/admin/applications/${appId}/status`), {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ status: newStatus }),
      });

      if (!response.ok) {
        let errorDetail = `Failed to update status (${response.status})`;
        try {
          const errData = await response.json();
          if (errData && errData.detail) errorDetail = errData.detail;
        } catch {
          // ignore json parse error
        }
        throw new Error(errorDetail);
      }

      const respData = await response.json().catch(() => ({}));
      const confirmedStatus = normalizePersistedStatus(respData?.status || newStatus);
      setApplications((prev) =>
        prev.map((app) =>
          app.application_id === appId
            ? { ...app, application_status: confirmedStatus }
            : app,
        ),
      );
      setSelected((prev) =>
        prev && prev.id === appId ? { ...prev, status: confirmedStatus } : prev,
      );

      setStatusFeedback({
        type: "success",
        message: `Candidate status updated to ${confirmedStatus}.`,
      });
    } catch (err) {
      console.error("Failed to update status on server:", err);
      // Rollback to previous state
      setOverrides((o) => {
        const next = { ...o };
        if (previousOverride !== undefined) {
          next[appId] = previousOverride;
        } else {
          delete next[appId];
        }
        return next;
      });
      setStatusFeedback({
        type: "error",
        message: `Status update failed: ${err.message || "Network error"}. Reverted to previous status.`,
      });
    } finally {
      setPendingStatusIds((p) => {
        const next = { ...p };
        delete next[appId];
        return next;
      });
    }
  };

  const handleExportShortlisted = async () => {
    if (exportingExcel) return;
    try {
      setExportingExcel(true);
      setStatusFeedback(null);

      const token = localStorage.getItem("access_token");
      if (!token) {
        setStatusFeedback({
          type: "error",
          message: "Authentication required. Please log in again.",
        });
        return;
      }

      const params = new URLSearchParams();
      if (jobId !== "all") {
        params.set("job_id", String(jobId));
      }
      if (query.trim()) {
        params.set("q", query.trim());
      }
      const queryString = params.toString();
      const endpoint = `/api/admin/applications/export/shortlisted${queryString ? `?${queryString}` : ""}`;

      const resp = await fetch(apiUrl(endpoint), {
        headers: { Authorization: `Bearer ${token}` },
      });

      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(
          parseFastApiDetail(errData, `Failed to export shortlisted candidates (${resp.status})`),
        );
      }

      const blob = await resp.blob();
      const disposition = resp.headers.get("Content-Disposition") || "";
      const filenameMatch = disposition.match(/filename="?([^";]+)"?/i);
      const fallbackName = `Shortlisted_Candidates_${new Date().toISOString().slice(0, 10)}.xlsx`;
      const filename = filenameMatch?.[1] || fallbackName;
      const countHeader = resp.headers.get("X-Shortlisted-Count");
      const exportedCount = countHeader !== null ? Number(countHeader) : null;

      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);

      if (exportedCount === 0) {
        setStatusFeedback({
          type: "success",
          message: `No shortlisted candidates matched the current filters. Downloaded empty Excel template "${filename}".`,
        });
      } else {
        const countText =
          Number.isFinite(exportedCount) && exportedCount > 0
            ? `${exportedCount} shortlisted candidate${exportedCount === 1 ? "" : "s"}`
            : "shortlisted candidates";
        setStatusFeedback({
          type: "success",
          message: `Exported ${countText} to "${filename}".`,
        });
      }
    } catch (err) {
      setStatusFeedback({
        type: "error",
        message: err.message || "Failed to export shortlisted candidates.",
      });
    } finally {
      setExportingExcel(false);
    }
  };

  const filtered = useMemo(
    () =>
      candidates
        .filter((c) => jobId === "all" || c.jobId === jobId)
        .filter((c) => filter === "All" || c.status === filter)
        .filter(
          (c) =>
            !query.trim() ||
            [c.name, c.email, c.role, ...c.matched, ...c.missing]
              .join(" ")
              .toLowerCase()
              .includes(query.toLowerCase()),
        )
        .sort((a, b) => b.score - a.score),
    [candidates, jobId, filter, query],
  );

  const shortlisted = candidates.filter(
    (c) => c.status === "Shortlisted",
  ).length;

  const recommendedCount = candidates.filter(
    (c) => c.status === "Pending" && c.meetsCutoff,
  ).length;

  const uniqueCandidatesCount = new Set(
    candidates.map((c) => c.email.toLowerCase()),
  ).size;

  const verifiedCount = candidates.filter(
    (c) =>
      c.verification_status === "completed" ||
      (c.verification_score !== null && c.verification_score !== undefined),
  ).length;

  const avg =
    candidates.length > 0
      ? Math.round(
          candidates.reduce((n, c) => n + c.hard, 0) / candidates.length,
        )
      : 0;

  const reset = () => {
    setWeights({ hard: 85, semantic: 80, ats: 65 });
    setCutoff(75);
    setOverrides({});
  };

  const activeJobsCount = useMemo(
    () => jobs.filter((j) => Boolean(j.is_active)).length,
    [jobs],
  );
  const pausedJobsCount = jobs.length - activeJobsCount;

  const filteredJobs = useMemo(() => {
    if (jobStatusFilter === "active") return jobs.filter((j) => Boolean(j.is_active));
    if (jobStatusFilter === "paused") return jobs.filter((j) => !j.is_active);
    return jobs;
  }, [jobs, jobStatusFilter]);

  const openCreateJobModal = () => {
    setEditingJob(null);
    setJobForm(INITIAL_JOB_FORM);
    setJobFormErrors({});
    setJobFormErrorBanner("");
    setJobModalOpen(true);
  };

  const openEditJobModal = (job) => {
    setEditingJob(job);
    setJobForm({
      title: job.title || "",
      description: job.description || "",
      required_skills: job.required_skills || "",
      location: job.location || "",
    });
    setJobFormErrors({});
    setJobFormErrorBanner("");
    setJobModalOpen(true);
  };

  const closeJobModal = () => {
    if (jobSubmitting) return;
    setJobModalOpen(false);
    setEditingJob(null);
    setJobForm(INITIAL_JOB_FORM);
    setJobFormErrors({});
    setJobFormErrorBanner("");
  };

  const handleJobFormChange = (e) => {
    const { name, value } = e.target;
    setJobForm((prev) => ({ ...prev, [name]: value }));
    if (jobFormErrors[name]) {
      setJobFormErrors((prev) => {
        const next = { ...prev };
        delete next[name];
        return next;
      });
    }
  };

  const validateJobForm = () => {
    const errs = {};
    const title = jobForm.title.trim();
    const desc = jobForm.description.trim();
    const skills = jobForm.required_skills.trim();
    const loc = jobForm.location.trim();

    if (!title) {
      errs.title = "Job title is required.";
    } else if (title.length > 200) {
      errs.title = "Job title must not exceed 200 characters.";
    }

    if (!desc) {
      errs.description = "Job description is required.";
    } else if (desc.length > 15000) {
      errs.description = "Job description must not exceed 15,000 characters.";
    }

    if (!skills) {
      errs.required_skills = "Required skills cannot be empty (use comma-separated values).";
    } else if (skills.length > 2000) {
      errs.required_skills = "Required skills must not exceed 2,000 characters.";
    }

    if (loc.length > 200) {
      errs.location = "Location must not exceed 200 characters.";
    }

    return errs;
  };

  const handleJobSubmit = async (e) => {
    e.preventDefault();
    if (jobSubmitting) return;

    setJobFormErrorBanner("");
    const validationErrors = validateJobForm();
    if (Object.keys(validationErrors).length > 0) {
      setJobFormErrors(validationErrors);
      setJobFormErrorBanner("Please fix the highlighted job fields before submitting.");
      return;
    }

    setJobSubmitting(true);
    try {
      const token = localStorage.getItem("access_token");
      const payload = {
        title: jobForm.title.trim(),
        description: jobForm.description.trim(),
        required_skills: jobForm.required_skills.trim(),
        location: jobForm.location.trim() || null,
      };

      const isEdit = Boolean(editingJob);
      const endpoint = isEdit ? `/api/admin/jobs/${editingJob.id}` : "/api/admin/jobs";
      const method = isEdit ? "PUT" : "POST";

      const response = await fetch(apiUrl(endpoint), {
        method,
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(payload),
      });

      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(parseFastApiDetail(data, `Failed to ${isEdit ? "update" : "create"} job.`));
      }

      setJobModalOpen(false);
      setEditingJob(null);
      setJobForm(INITIAL_JOB_FORM);
      setJobFormErrors({});
      setJobFeedback({
        type: "success",
        message: isEdit
          ? `Job "${payload.title}" updated successfully.`
          : `Job "${payload.title}" created and published successfully.`,
      });

      await fetchJobs();
      if (isEdit) {
        await fetchApplications();
      }
    } catch (err) {
      setJobFormErrorBanner(err.message || "Unable to save job posting.");
    } finally {
      setJobSubmitting(false);
    }
  };

  const handleConfirmJobAction = async () => {
    if (!jobActionConfirm || jobActionSubmitting) return;

    const { action, job } = jobActionConfirm;
    setJobActionSubmitting(true);
    setJobFeedback(null);

    try {
      const token = localStorage.getItem("access_token");
      let response;

      if (action === "deactivate") {
        response = await fetch(apiUrl(`/api/admin/jobs/${job.id}`), {
          method: "DELETE",
          headers: { Authorization: `Bearer ${token}` },
        });
      } else {
        response = await fetch(apiUrl(`/api/admin/jobs/${job.id}`), {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ is_active: action === "publish" }),
        });
      }

      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(parseFastApiDetail(data, `Could not ${action} job posting.`));
      }

      setJobFeedback({
        type: "success",
        message:
          action === "deactivate"
            ? `Job "${job.title}" deactivated cleanly. Existing applications and resumes remain preserved.`
            : action === "pause"
              ? `Job "${job.title}" paused and hidden from new candidate submissions.`
              : `Job "${job.title}" published and active for candidate applications.`,
      });
      setJobActionConfirm(null);
      await fetchJobs();
      await fetchApplications();
    } catch (err) {
      setJobFeedback({
        type: "error",
        message: err.message || "Job status update failed.",
      });
      setJobActionConfirm(null);
    } finally {
      setJobActionSubmitting(false);
    }
  };

  return (
    <div className="admin-shell">
      <header className="admin-topbar">
        <div className="admin-brand">
          <div className="admin-brand-mark">
            <Sparkles size={19} />
          </div>
          <div>
            <div className="admin-brand-title">
              AI Resume Skill Gap Analyzer <span>ADMIN</span>
            </div>
            <small>Enterprise Talent Intelligence & Screening</small>
          </div>
        </div>

        <nav className="admin-nav">
          {NAV.map(([id, Icon, label]) => (
            <button
              key={id}
              className={tab === id ? "active" : ""}
              onClick={() => setTab(id)}
            >
              <Icon size={15} />
              {label}
            </button>
          ))}
        </nav>

        <div className="admin-account">
          <span className="admin-account-dot">
            <ShieldCheck size={15} />
          </span>
          <span>Company Admin</span>
          <button title="Logout" onClick={onLogout}>
            <LogOut size={16} />
          </button>
        </div>
      </header>

      <main className="admin-main">
        <aside className="admin-sidebar">
          <section className="admin-panel">
            <div className="admin-panel-heading">
              <h3>
                <Building2 size={15} /> Job Posting & Configs
              </h3>
              <button
                type="button"
                className="admin-reset"
                onClick={() => {
                  setTab("jobs");
                  openCreateJobModal();
                }}
                title="Create New Job"
              >
                <Plus size={12} /> New
              </button>
            </div>

            <div className="admin-job-list">
              {jobsLoading && <p>Loading jobs...</p>}

              {jobsError && <p style={{ color: "red" }}>{jobsError}</p>}

              {!jobsLoading && !jobsError && (
                <>
                  <button
                    className={`admin-job ${jobId === "all" ? "selected" : ""}`}
                    onClick={() => setJobId("all")}
                  >
                    <span>
                      <b>All Jobs</b>
                      <small>{activeJobsCount} Active · {jobs.length} Total</small>
                    </span>
                    <ChevronRight size={16} />
                  </button>

                  {jobs.map((job) => (
                    <button
                      key={job.id}
                      onClick={() => setJobId(String(job.id))}
                      className={`admin-job ${
                        jobId === String(job.id) ? "selected" : ""
                      }`}
                    >
                      <span>
                        <b>
                          {job.title}
                          {!job.is_active && (
                            <span className="admin-sidebar-paused">Paused</span>
                          )}
                        </b>
                        <small>
                          {job.applicants ?? 0} Applicants ·{" "}
                          {job.location || "Location not specified"}
                        </small>
                      </span>
                      <ChevronRight size={16} />
                    </button>
                  ))}

                  {jobs.length === 0 && <p>No jobs found.</p>}
                </>
              )}
            </div>
          </section>

          <section className="admin-panel weight-panel">
            <div className="admin-panel-heading">
              <h3>
                <SlidersHorizontal size={15} /> Scoring Weight Config
              </h3>
              <button className="admin-reset" onClick={reset}>
                <RotateCcw size={12} /> Reset
              </button>
            </div>

            {[
              ["hard", "Hard Skills Match"],
              ["semantic", "Semantic Similarity"],
              ["ats", "ATS Check (Priorities)"],
            ].map(([key, label]) => (
              <div className="admin-slider-row" key={key}>
                <div>
                  <label>{label}</label>
                  <strong>{weights[key]}%</strong>
                </div>
                <input
                  type="range"
                  min="20"
                  max="100"
                  value={weights[key]}
                  onChange={(e) =>
                    setWeights((w) => ({
                      ...w,
                      [key]: Number(e.target.value),
                    }))
                  }
                />
              </div>
            ))}

            <div className="admin-cutoff">
              <div>
                <label htmlFor="admin-cutoff">Set Cut-Off Score</label>
                <div className="admin-number">
                  <input
                    id="admin-cutoff"
                    type="number"
                    min="40"
                    max="98"
                    value={cutoff}
                    onChange={(e) =>
                      setCutoff(
                        Math.min(
                          98,
                          Math.max(40, Number(e.target.value) || 40),
                        ),
                      )
                    }
                  />
                  <span>%</span>
                </div>
              </div>
              <p>
                Candidates scoring <b>≥{cutoff}%</b> with verified quiz
                qualification are flagged as Recommended for shortlisting.
              </p>
            </div>
          </section>
        </aside>

        <section className="admin-content">
          <div className="admin-page-heading">
            <div>
              <p className="admin-eyebrow">RESUME INSIGHTS · SCREENING</p>
              <h1>{NAV.find((n) => n[0] === tab)?.[2]}</h1>
              <p>
                Monitor candidate quality and manage your screening pipeline.
              </p>
            </div>
            <div className="admin-live">
              <i /> Screening policy active
            </div>
          </div>

          <div className="admin-kpis">
            <article className="admin-kpi kpi-green">
              <div>
                <span>Total Applications</span>
                <Users size={17} />
              </div>
              <strong>{candidates.length}</strong>
              <small>{uniqueCandidatesCount} Unique Candidate{uniqueCandidatesCount === 1 ? "" : "s"}</small>
            </article>

            <article className="admin-kpi">
              <div>
                <span>Shortlisted Candidates</span>
                <UserPlus size={17} />
              </div>
              <strong>{shortlisted}</strong>
              <small>
                {recommendedCount > 0
                  ? `${recommendedCount} pending meet ≥${cutoff}% cut-off`
                  : `Persisted shortlist · ≥${cutoff}% cut-off`}
              </small>
            </article>

            <article className="admin-kpi">
              <div>
                <span>Avg. Match Score</span>
                <BarChart3 size={17} />
              </div>
              <strong>{avg}%</strong>
              <small>Across active applications</small>
            </article>

            <article className="admin-kpi">
              <div>
                <span>Verified Candidates</span>
                <CheckCircle2 size={17} />
              </div>
              <strong>{verifiedCount}</strong>
              <small>Completed skill verification</small>
            </article>
          </div>

          {tab === "configs" && (
            <div className="admin-policy">
              <Settings size={18} />
              <div>
                <b>Active Screening Policy & Auto-Quiz Triggers</b>
                <p>
                  Candidates meeting the{" "}
                  <strong>{cutoff}% ATS threshold</strong> receive a 5-question
                  technical validation assessment.
                </p>
              </div>
              <span>Auto-Pipeline Active</span>
            </div>
          )}

          {tab === "jobs" ? (
            <section className="admin-panel admin-jobs-section" aria-label="Job Management">
              <div className="admin-jobs-topbar">
                <div>
                  <h2>Job Management</h2>
                  <p>
                    Create, update, publish, or pause open roles. Existing candidate applications and resumes stay preserved.
                  </p>
                </div>
                <button
                  type="button"
                  className="admin-create-job-btn"
                  onClick={openCreateJobModal}
                >
                  <Plus size={15} /> Create New Job
                </button>
              </div>

              <div className="admin-jobs-summary">
                <div className="admin-jobs-stat">
                  <span>Total Jobs</span>
                  <strong>{jobs.length}</strong>
                </div>
                <div className="admin-jobs-stat active">
                  <span>Active Jobs</span>
                  <strong>{activeJobsCount}</strong>
                </div>
                <div className="admin-jobs-stat paused">
                  <span>Paused Jobs</span>
                  <strong>{pausedJobsCount}</strong>
                </div>

                <div className="admin-jobs-filters" role="tablist" aria-label="Filter jobs by status">
                  {[
                    ["all", `All Jobs (${jobs.length})`],
                    ["active", `Active (${activeJobsCount})`],
                    ["paused", `Paused (${pausedJobsCount})`],
                  ].map(([id, label]) => (
                    <button
                      key={id}
                      type="button"
                      role="tab"
                      aria-selected={jobStatusFilter === id}
                      className={jobStatusFilter === id ? "active" : ""}
                      onClick={() => setJobStatusFilter(id)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>

              {jobFeedback && (
                <div className={`admin-feedback-banner ${jobFeedback.type}`} role="status">
                  <span>{jobFeedback.message}</span>
                  <button type="button" onClick={() => setJobFeedback(null)} aria-label="Dismiss job notification">
                    ×
                  </button>
                </div>
              )}

              {jobsError && (
                <div className="admin-feedback-banner error" role="alert">
                  <span>{jobsError}</span>
                </div>
              )}

              {jobsLoading ? (
                <div className="admin-jobs-empty">Loading company jobs...</div>
              ) : filteredJobs.length === 0 ? (
                <div className="admin-jobs-empty">
                  <p>
                    {jobs.length === 0
                      ? "No jobs posted yet. Create your first job posting to start receiving candidate applications."
                      : `No ${jobStatusFilter} jobs match this filter.`}
                  </p>
                  {jobs.length === 0 && (
                    <button
                      type="button"
                      className="admin-create-job-btn"
                      onClick={openCreateJobModal}
                    >
                      <Plus size={15} /> Create New Job
                    </button>
                  )}
                </div>
              ) : (
                <div className="admin-jobs-grid">
                  {filteredJobs.map((job) => (
                    <article className="admin-job-card" key={job.id}>
                      <div className="admin-job-card-head">
                        <div>
                          <div className="admin-job-title-row">
                            <h3>{job.title}</h3>
                            <span
                              className={`admin-job-badge ${
                                job.is_active ? "active" : "paused"
                              }`}
                            >
                              {job.is_active ? "Active" : "Paused"}
                            </span>
                          </div>
                          <small className="admin-job-meta">
                            {job.location || "Location not specified"} ·{" "}
                            {job.applicants ?? 0} Applicant{(job.applicants ?? 0) === 1 ? "" : "s"}
                          </small>
                        </div>

                        <button
                          type="button"
                          className="admin-job-applicants-btn"
                          onClick={() => {
                            setJobId(String(job.id));
                            setTab("leaderboard");
                          }}
                        >
                          <Users size={13} /> View Applicants ({job.applicants ?? 0})
                        </button>
                      </div>

                      <p className="admin-job-desc">{job.description}</p>

                      <div className="admin-job-skills">
                        {String(job.required_skills || "")
                          .split(",")
                          .map((s) => s.trim())
                          .filter(Boolean)
                          .map((skill) => (
                            <span key={skill}>{skill}</span>
                          ))}
                      </div>

                      <div className="admin-job-actions">
                        <button
                          type="button"
                          className="admin-job-btn edit"
                          onClick={() => openEditJobModal(job)}
                        >
                          <Pencil size={13} /> Edit
                        </button>

                        {job.is_active ? (
                          <>
                            <button
                              type="button"
                              className="admin-job-btn pause"
                              onClick={() => setJobActionConfirm({ action: "pause", job })}
                            >
                              <PauseCircle size={13} /> Pause
                            </button>
                            <button
                              type="button"
                              className="admin-job-btn deactivate"
                              onClick={() => setJobActionConfirm({ action: "deactivate", job })}
                            >
                              <Trash2 size={13} /> Deactivate
                            </button>
                          </>
                        ) : (
                          <button
                            type="button"
                            className="admin-job-btn publish"
                            onClick={() => setJobActionConfirm({ action: "publish", job })}
                          >
                            <PlayCircle size={13} /> Publish
                          </button>
                        )}
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </section>
          ) : tab === "analytics" ? (
            <div className="admin-panel admin-analytics">
              <div className="admin-section-title">
                <div>
                  <h2>Candidate Performance Analytics</h2>
                  <p>Distribution based on submitted candidate applications</p>
                </div>
              </div>

              <div className="admin-chart-grid">
                <div className="admin-chart-card">
                  <h3>Screening Status</h3>
                  {["Shortlisted", "Pending", "Rejected"].map((s) => {
                    const count = candidates.filter(
                      (c) => c.status === s,
                    ).length;

                    return (
                      <div className="admin-bar-row" key={s}>
                        <span>{s}</span>
                        <div>
                          <i
                            style={{
                              width: `${(count / (candidates.length || 1)) * 100}%`,
                            }}
                          />
                        </div>
                        <b>{count}</b>
                      </div>
                    );
                  })}
                </div>

                <div className="admin-chart-card">
                  <h3>Score Overview</h3>
                  {candidates.map((c) => (
                    <div className="admin-score-row" key={c.id}>
                      <span>{c.name}</span>
                      <div>
                        <i style={{ width: `${c.score}%` }} />
                      </div>
                      <b>{c.score}%</b>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <div className="admin-panel admin-leaderboard">
              <div className="admin-table-head">
                <div>
                  <h2>
                    {tab === "configs"
                      ? "Candidate Screening Preview"
                      : "Candidate Leaderboard"}
                    <span>{filtered.length} Shown</span>
                  </h2>
                  <p>
                    Rankings update automatically when scoring weights or
                    cut-off change.
                  </p>
                </div>

                <div className="admin-controls">
                  <label className="admin-search">
                    <Search size={15} />
                    <input
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      placeholder="Search candidate, role, or skill..."
                    />
                  </label>

                  <label className="admin-filter">
                    <Filter size={14} />
                    <select
                      aria-label="Filter candidates by status"
                      value={filter}
                      onChange={(e) => setFilter(e.target.value)}
                    >
                      <option>All</option>
                      <option>Shortlisted</option>
                      <option>Pending</option>
                      <option>Rejected</option>
                    </select>
                  </label>

                  <button
                    type="button"
                    className="admin-export-btn"
                    onClick={handleExportShortlisted}
                    disabled={exportingExcel}
                    title="Download shortlisted candidates as an Excel (.xlsx) workbook"
                  >
                    <Download size={14} />
                    <span>
                      {exportingExcel
                        ? "Exporting..."
                        : "Export Shortlisted Candidates (Excel)"}
                    </span>
                  </button>
                </div>
              </div>

              {statusFeedback && (
                <div className={`admin-feedback-banner ${statusFeedback.type}`}>
                  <span>{statusFeedback.message}</span>
                  <button onClick={() => setStatusFeedback(null)}>×</button>
                </div>
              )}

              <div className="admin-table-wrap">
                <table className="admin-table">
                  <thead>
                    <tr>
                      <th>Candidate Name</th>
                      <th>Applied Role</th>
                      <th>ATS Match Score</th>
                      <th>Quiz Status</th>
                      <th>Missing Key Skills</th>
                      <th>Status</th>
                      <th>Action</th>
                    </tr>
                  </thead>

                  <tbody>
                    {appsLoading ? (
                      <tr>
                        <td colSpan="7" className="admin-empty">
                          Loading candidate applications...
                        </td>
                      </tr>
                    ) : appsError ? (
                      <tr>
                        <td colSpan="7" className="admin-error-cell">
                          {appsError}
                        </td>
                      </tr>
                    ) : applications.length === 0 ? (
                      <tr>
                        <td colSpan="7" className="admin-empty">
                          No candidate applications submitted yet.
                        </td>
                      </tr>
                    ) : filtered.length === 0 ? (
                      <tr>
                        <td colSpan="7" className="admin-empty">
                          No candidates match the current filter criteria.
                        </td>
                      </tr>
                    ) : (
                      filtered.map((c) => (
                        <tr key={c.id}>
                          <td>
                            <div className="admin-candidate">
                              <span>{c.initials}</span>
                              <div>
                                <b>{c.name}</b>
                                <small>{c.email}</small>
                              </div>
                            </div>
                          </td>

                          <td>{c.role}</td>

                          <td>
                            <b
                              className={`admin-score ${
                                c.score >= cutoff
                                  ? "good"
                                  : c.score >= cutoff - 8
                                    ? "warn"
                                    : "bad"
                              }`}
                            >
                              {c.score}%
                            </b>
                          </td>

                          <td>
                            <span
                              className={
                                c.verification_status === "completed"
                                  ? "quiz-good"
                                  : "quiz-low"
                              }
                            >
                              {c.verification_status === "completed"
                                ? `${c.final_score !== null && c.final_score !== undefined ? c.final_score + "% " : ""}Verified`
                                : c.verification_status === "pending"
                                  ? "Pending Quiz"
                                  : "Not Required"}
                            </span>
                          </td>

                          <td>
                            <div className="admin-skills">
                              {c.missing.map((s) => (
                                <span key={s}>{s}</span>
                              ))}
                            </div>
                          </td>

                          <td>
                            <span
                              className={`admin-status ${c.status
                                .toLowerCase()
                                .replace(" ", "-")}`}
                            >
                              {c.status}
                              {c.overridden ? " · Manual" : ""}
                            </span>
                            {c.status === "Pending" && (c.meetsCutoff || c.nearCutoff) && (
                              <span
                                className={`admin-cutoff-hint ${c.meetsCutoff ? "recommended" : "review"}`}
                                title={
                                  c.meetsCutoff
                                    ? `Meets ≥${cutoff}% verified cut-off (click Audit -> Shortlist to confirm)`
                                    : `Near cut-off (within 8% of ${cutoff}%)`
                                }
                              >
                                {c.meetsCutoff ? "Meets Cut-Off" : "Near Cut-Off"}
                              </span>
                            )}
                          </td>

                          <td>
                            <button
                              className="admin-view"
                              onClick={() => setSelected(c)}
                            >
                              <Eye size={14} /> Audit
                            </button>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </section>
      </main>

      {selected && (
        <div
          className="admin-drawer-backdrop"
          onClick={() => setSelected(null)}
        >
          <aside className="admin-drawer" onClick={(e) => e.stopPropagation()}>
            <div className="admin-drawer-head">
              <div>
                <span className="admin-avatar">{selected.initials}</span>
                <div>
                  <h2>{selected.name}</h2>
                  <p>
                    {selected.role} · {selected.email}
                  </p>
                </div>
              </div>
              <button onClick={() => setSelected(null)}>
                <X size={18} />
              </button>
            </div>

            {statusFeedback && (
              <div style={{ padding: "0 1.25rem 0.5rem" }}>
                <div className={`admin-feedback-banner ${statusFeedback.type}`} style={{ margin: 0 }}>
                  <span>{statusFeedback.message}</span>
                  <button onClick={() => setStatusFeedback(null)}>×</button>
                </div>
              </div>
            )}

            <div className="admin-drawer-metrics">
              <div>
                <small>ATS Match</small>
                <b>{selected.hard}%</b>
              </div>
              <div>
                <small>Skill Quiz</small>
                <b>
                  {selected.verification_score !== null && selected.verification_score !== undefined
                    ? `${selected.verification_score}%`
                    : "—"}
                </b>
              </div>
              <div>
                <small>Final Score</small>
                <b>
                  {selected.final_score !== null && selected.final_score !== undefined
                    ? `${selected.final_score}%`
                    : "—"}
                </b>
              </div>
            </div>

            <section className="admin-audit-section">
              <h3>
                <FileText size={14} /> Skill Match Audit
              </h3>
              <div className="admin-audit-box">
                <label>Matched Skills</label>
                <div className="admin-audit-tags">
                  {selected.matched.length > 0 ? (
                    selected.matched.map((s) => (
                      <span className="matched" key={s}>
                        {s}
                      </span>
                    ))
                  ) : (
                    <span className="rd-muted">No skills matched</span>
                  )}
                </div>

                <label>Missing Skills</label>
                <div className="admin-audit-tags">
                  {selected.missing.length > 0 ? (
                    selected.missing.map((s) => (
                      <span className="missing" key={s}>
                        {s}
                      </span>
                    ))
                  ) : (
                    <span className="rd-muted">None</span>
                  )}
                </div>
              </div>
            </section>

            <section className="admin-audit-section">
              <h3>
                <CheckCircle2 size={14} /> Technical Verification Status
              </h3>
              <div className="admin-audit-list">
                <div className={selected.verification_status === "completed" ? "passed" : "failed"}>
                  <span>
                    <b>[Verification Status]</b>{" "}
                    {selected.verification_status === "completed"
                      ? `Candidate completed skill quiz (Verified Final: ${selected.final_score ?? "—"}%)`
                      : selected.verification_status === "pending"
                        ? "Verification questions assigned · Awaiting candidate submission"
                        : "No verification quiz required for this role"}
                  </span>
                  <strong>
                    {selected.verification_status === "completed"
                      ? "VERIFIED"
                      : selected.verification_status === "pending"
                        ? "PENDING"
                        : "N/A"}
                  </strong>
                </div>
              </div>
            </section>

            {selected.resumeFilename && (
              <div style={{ padding: "0 1.25rem 1rem" }}>
                <button
                  type="button"
                  disabled={downloadingAppId === selected.id}
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: "6px",
                    background: downloadingAppId === selected.id ? "#e2e8f0" : "#f1f5f9",
                    border: "1px solid #cbd5e1",
                    borderRadius: "6px",
                    padding: "6px 12px",
                    fontSize: "0.82rem",
                    color: downloadingAppId === selected.id ? "#94a3b8" : "#0f172a",
                    cursor: downloadingAppId === selected.id ? "not-allowed" : "pointer",
                    fontWeight: 500,
                  }}
                  onClick={async () => {
                    try {
                      setDownloadingAppId(selected.id);
                      setStatusFeedback(null);
                      const token = localStorage.getItem("access_token");
                      if (!token) {
                        setStatusFeedback({
                          type: "error",
                          message: "Authentication required. Please log in again.",
                        });
                        return;
                      }
                      const resp = await fetch(apiUrl(`/api/admin/applications/${selected.id}/resume`), {
                        headers: { Authorization: `Bearer ${token}` },
                      });
                      if (!resp.ok) {
                        let errMsg = "Resume file could not be downloaded.";
                        try {
                          const errJson = await resp.json();
                          if (errJson.detail) errMsg = errJson.detail;
                        } catch {
                          // fallback to default message when response is not JSON
                        }
                        setStatusFeedback({
                          type: "error",
                          message: errMsg,
                        });
                        return;
                      }
                      const blob = await resp.blob();
                      const url = window.URL.createObjectURL(blob);
                      const a = document.createElement("a");
                      a.href = url;
                      a.download = selected.resumeFilename;
                      document.body.appendChild(a);
                      a.click();
                      a.remove();
                      window.URL.revokeObjectURL(url);
                      setStatusFeedback({
                        type: "success",
                        message: `Resume "${selected.resumeFilename}" downloaded successfully.`,
                      });
                    } catch (err) {
                      console.error("Download error:", err);
                      setStatusFeedback({
                        type: "error",
                        message: "Failed to download resume due to a network error.",
                      });
                    } finally {
                      setDownloadingAppId(null);
                    }
                  }}
                >
                  <FileText size={14} /> {downloadingAppId === selected.id ? "Downloading..." : `Download Resume (${selected.resumeFilename})`}
                </button>
              </div>
            )}

            <div className="admin-manual">
              <p>Manual screening decision</p>
              {confirmRejectId === selected.id ? (
                <div className="admin-confirm-box">
                  <span>Confirm candidate rejection?</span>
                  <button
                    className="admin-confirm-yes"
                    disabled={Boolean(pendingStatusIds[selected.id])}
                    onClick={() => {
                      setConfirmRejectId(null);
                      handleUpdateStatus(selected.id, "Rejected");
                    }}
                  >
                    Yes, Reject
                  </button>
                  <button
                    className="admin-confirm-cancel"
                    onClick={() => setConfirmRejectId(null)}
                  >
                    Cancel
                  </button>
                </div>
              ) : (
                <div>
                  <button
                    className="admin-shortlist"
                    disabled={Boolean(pendingStatusIds[selected.id])}
                    onClick={() => {
                      handleUpdateStatus(selected.id, "Shortlisted");
                    }}
                  >
                    <CheckCircle2 size={15} />{" "}
                    {pendingStatusIds[selected.id] ? "Updating..." : "Shortlist"}
                  </button>

                  <button
                    className="admin-reject"
                    disabled={Boolean(pendingStatusIds[selected.id])}
                    onClick={() => {
                      setConfirmRejectId(selected.id);
                    }}
                  >
                    <X size={15} /> Reject
                  </button>
                </div>
              )}
            </div>
          </aside>
        </div>
      )}

      {jobModalOpen && (
        <div className="admin-drawer-backdrop" onClick={closeJobModal}>
          <div
            className="admin-job-modal"
            role="dialog"
            aria-label={editingJob ? "Edit Job Posting" : "Create New Job"}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="admin-job-modal-head">
              <div>
                <h2>{editingJob ? "Edit Job Posting" : "Create New Job"}</h2>
                <p>
                  {editingJob
                    ? "Update job details cleanly. Existing candidate applications remain intact."
                    : "Publish a new job role for candidates to match and apply against."}
                </p>
              </div>
              <button type="button" onClick={closeJobModal} aria-label="Close job form">
                <X size={18} />
              </button>
            </div>

            {jobFormErrorBanner && (
              <div className="admin-feedback-banner error" role="alert">
                <span>{jobFormErrorBanner}</span>
              </div>
            )}

            <form onSubmit={handleJobSubmit} className="admin-job-form" noValidate>
              <div className="admin-job-field">
                <label htmlFor="job-form-title">Job Title *</label>
                <input
                  id="job-form-title"
                  type="text"
                  name="title"
                  maxLength={200}
                  placeholder="e.g., Senior Backend Python Engineer"
                  value={jobForm.title}
                  onChange={handleJobFormChange}
                />
                {jobFormErrors.title && (
                  <span className="admin-field-error">{jobFormErrors.title}</span>
                )}
              </div>

              <div className="admin-job-field">
                <label htmlFor="job-form-location">Location (Optional)</label>
                <input
                  id="job-form-location"
                  type="text"
                  name="location"
                  maxLength={200}
                  placeholder="e.g., Remote or Bengaluru, India"
                  value={jobForm.location}
                  onChange={handleJobFormChange}
                />
                {jobFormErrors.location && (
                  <span className="admin-field-error">{jobFormErrors.location}</span>
                )}
              </div>

              <div className="admin-job-field">
                <label htmlFor="job-form-skills">Required Skills * (comma-separated)</label>
                <input
                  id="job-form-skills"
                  type="text"
                  name="required_skills"
                  maxLength={2000}
                  placeholder="Python, FastAPI, SQL, Docker, Git"
                  value={jobForm.required_skills}
                  onChange={handleJobFormChange}
                />
                {jobFormErrors.required_skills && (
                  <span className="admin-field-error">{jobFormErrors.required_skills}</span>
                )}
              </div>

              <div className="admin-job-field">
                <label htmlFor="job-form-description">Job Description *</label>
                <textarea
                  id="job-form-description"
                  name="description"
                  rows={5}
                  maxLength={15000}
                  placeholder="Describe core responsibilities and qualifications. Optional: include a 'Preferred:' section for nice-to-have skills."
                  value={jobForm.description}
                  onChange={handleJobFormChange}
                />
                {jobFormErrors.description && (
                  <span className="admin-field-error">{jobFormErrors.description}</span>
                )}
              </div>

              <div className="admin-job-modal-actions">
                <button
                  type="button"
                  className="admin-job-btn secondary"
                  disabled={jobSubmitting}
                  onClick={closeJobModal}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="admin-create-job-btn"
                  disabled={jobSubmitting}
                >
                  {jobSubmitting
                    ? editingJob
                      ? "Saving..."
                      : "Creating..."
                    : editingJob
                      ? "Save Changes"
                      : "Create Job"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {jobActionConfirm && (
        <div
          className="admin-drawer-backdrop"
          onClick={() => !jobActionSubmitting && setJobActionConfirm(null)}
        >
          <div
            className="admin-job-modal admin-job-modal-sm"
            role="dialog"
            aria-label="Confirm Job Status Change"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="admin-job-modal-head">
              <div>
                <h2>
                  {jobActionConfirm.action === "deactivate"
                    ? "Confirm Job Deactivation"
                    : jobActionConfirm.action === "pause"
                      ? "Confirm Pause Job"
                      : "Confirm Publish Job"}
                </h2>
              </div>
              <button
                type="button"
                disabled={jobActionSubmitting}
                onClick={() => setJobActionConfirm(null)}
                aria-label="Cancel status change"
              >
                <X size={18} />
              </button>
            </div>

            <p className="admin-job-confirm-copy">
              {jobActionConfirm.action === "deactivate" ? (
                <>
                  Deactivate <strong>{jobActionConfirm.job.title}</strong>? This performs a safe soft deactivation: the job will be hidden from new candidate submissions while preserving all existing applications, scores, and resumes.
                </>
              ) : jobActionConfirm.action === "pause" ? (
                <>
                  Pause <strong>{jobActionConfirm.job.title}</strong>? Candidates will no longer see or apply to this job until published again.
                </>
              ) : (
                <>
                  Publish <strong>{jobActionConfirm.job.title}</strong>? This job will become active and visible to candidates for resume matching.
                </>
              )}
            </p>

            <div className="admin-job-modal-actions">
              <button
                type="button"
                className="admin-job-btn secondary"
                disabled={jobActionSubmitting}
                onClick={() => setJobActionConfirm(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className={`admin-job-btn ${
                  jobActionConfirm.action === "publish" ? "publish" : "deactivate"
                }`}
                disabled={jobActionSubmitting}
                onClick={handleConfirmJobAction}
              >
                {jobActionSubmitting
                  ? "Updating..."
                  : jobActionConfirm.action === "deactivate"
                    ? "Yes, Deactivate Job"
                    : jobActionConfirm.action === "pause"
                      ? "Yes, Pause Job"
                      : "Yes, Publish Job"}
              </button>
            </div>
          </div>
        </div>
      )}

      <footer className="admin-footer">
        AI RESUME SKILL GAP ANALYZER <span>·</span> ADMIN SCREENING CONSOLE
      </footer>
    </div>
  );
}
