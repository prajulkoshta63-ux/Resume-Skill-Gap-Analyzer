import { useState, useEffect, useCallback } from "react";
import "./PlatformAdminDashboard.css";
import { apiUrl } from "./apiConfig";
import {
  ShieldCheck,
  LogOut,
  Building2,
  Clock,
  CheckCircle2,
  XCircle,
  Eye,
  X,
  RefreshCw,
  Globe,
  Phone,
  User,
  Mail,
} from "lucide-react";

const TABS = [
  { id: "pending", label: "Pending Companies" },
  { id: "approved", label: "Approved Companies" },
  { id: "rejected", label: "Rejected Companies" },
  { id: "all", label: "All Companies" },
];

const formatDate = (isoString) => {
  if (!isoString) return "—";
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) return String(isoString);
  return parsed.toLocaleString();
};

export default function PlatformAdminDashboard({ userEmail, onLogout }) {
  const [activeTab, setActiveTab] = useState("pending");
  const [companies, setCompanies] = useState([]);
  const [counts, setCounts] = useState({
    total: 0,
    pending: 0,
    approved: 0,
    rejected: 0,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState(null);

  const [detailCompany, setDetailCompany] = useState(null);
  const [approveTarget, setApproveTarget] = useState(null);
  const [rejectTarget, setRejectTarget] = useState(null);
  const [rejectionReason, setRejectionReason] = useState("");
  const [rejectFormError, setRejectFormError] = useState("");
  const [submittingId, setSubmittingId] = useState(null);

  const fetchCompanies = useCallback(async (statusFilter = activeTab) => {
    setLoading(true);
    setError("");
    try {
      const token = localStorage.getItem("access_token");
      const resp = await fetch(
        apiUrl(`/api/superadmin/companies?status=${encodeURIComponent(statusFilter)}`),
        {
          headers: { Authorization: `Bearer ${token}` },
        }
      );
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || `Failed to load companies (${resp.status})`);
      }
      setCompanies(Array.isArray(data.companies) ? data.companies : []);
      if (data.counts) {
        setCounts(data.counts);
      }
    } catch (err) {
      setError(err.message || "Could not load company registrations.");
      setCompanies([]);
    } finally {
      setLoading(false);
    }
  }, [activeTab]);

  useEffect(() => {
    fetchCompanies(activeTab);
  }, [activeTab, fetchCompanies]);

  const handleConfirmApprove = async () => {
    if (!approveTarget || submittingId !== null) return;

    const targetId = approveTarget.company_id;
    setSubmittingId(targetId);
    setFeedback(null);

    try {
      const token = localStorage.getItem("access_token");
      const resp = await fetch(
        apiUrl(`/api/superadmin/companies/${targetId}/verification`),
        {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ status: "approved" }),
        }
      );
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || "Failed to approve company registration.");
      }

      setFeedback({
        type: "success",
        message: `${approveTarget.company_name} has been approved for recruiter dashboard access.`,
      });
      setApproveTarget(null);
      if (detailCompany?.company_id === targetId) {
        setDetailCompany(null);
      }
      await fetchCompanies(activeTab);
    } catch (err) {
      setFeedback({
        type: "error",
        message: err.message || "Could not approve company registration.",
      });
      setApproveTarget(null);
    } finally {
      setSubmittingId(null);
    }
  };

  const handleConfirmReject = async (e) => {
    e.preventDefault();
    if (!rejectTarget || submittingId !== null) return;

    const cleanReason = rejectionReason.trim();
    if (!cleanReason) {
      setRejectFormError("Please enter a rejection reason before submitting.");
      return;
    }

    const targetId = rejectTarget.company_id;
    setSubmittingId(targetId);
    setRejectFormError("");
    setFeedback(null);

    try {
      const token = localStorage.getItem("access_token");
      const resp = await fetch(
        apiUrl(`/api/superadmin/companies/${targetId}/verification`),
        {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            status: "rejected",
            rejection_reason: cleanReason,
          }),
        }
      );
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || "Failed to reject company registration.");
      }

      setFeedback({
        type: "success",
        message: `${rejectTarget.company_name} has been rejected.`,
      });
      setRejectTarget(null);
      setRejectionReason("");
      if (detailCompany?.company_id === targetId) {
        setDetailCompany(null);
      }
      await fetchCompanies(activeTab);
    } catch (err) {
      setRejectFormError(err.message || "Could not reject company registration.");
    } finally {
      setSubmittingId(null);
    }
  };

  return (
    <div className="sa-shell">
      <header className="sa-topbar">
        <div className="sa-brand">
          <div className="sa-brand-mark">
            <ShieldCheck size={19} />
          </div>
          <div>
            <div className="sa-brand-title">
              SkillGap<span>.AI</span> <em>PLATFORM SUPERADMIN</em>
            </div>
            <small>Company Verification &amp; Platform Governance</small>
          </div>
        </div>

        <div className="sa-account">
          <span className="sa-role-pill">
            <ShieldCheck size={14} /> {userEmail || "Superadmin"}
          </span>
          <button
            type="button"
            className="sa-logout-btn"
            title="Logout"
            onClick={onLogout}
          >
            <LogOut size={16} /> Logout
          </button>
        </div>
      </header>

      <main className="sa-main">
        <section className="sa-header-row">
          <div>
            <p className="sa-eyebrow">VERIFICATION QUEUE</p>
            <h1>Company Registration Approvals</h1>
            <p className="sa-subtitle">
              Review pending organization accounts before enabling recruiter screening access.
            </p>
          </div>
          <button
            type="button"
            className="sa-refresh-btn"
            onClick={() => fetchCompanies(activeTab)}
            disabled={loading}
          >
            <RefreshCw size={14} /> {loading ? "Refreshing..." : "Refresh"}
          </button>
        </section>

        <section className="sa-kpis" aria-label="Company Verification Overview">
          <article className="sa-kpi">
            <div>
              <span>Total Companies</span>
              <Building2 size={17} />
            </div>
            <strong>{counts.total}</strong>
            <small>Registered organizations</small>
          </article>

          <article className="sa-kpi kpi-pending">
            <div>
              <span>Pending Companies</span>
              <Clock size={17} />
            </div>
            <strong>{counts.pending}</strong>
            <small>Awaiting review</small>
          </article>

          <article className="sa-kpi kpi-approved">
            <div>
              <span>Approved Companies</span>
              <CheckCircle2 size={17} />
            </div>
            <strong>{counts.approved}</strong>
            <small>Verified recruiter access</small>
          </article>

          <article className="sa-kpi kpi-rejected">
            <div>
              <span>Rejected Companies</span>
              <XCircle size={17} />
            </div>
            <strong>{counts.rejected}</strong>
            <small>Access denied</small>
          </article>
        </section>

        {feedback && (
          <div className={`sa-banner ${feedback.type}`} role="status">
            <span>{feedback.message}</span>
            <button type="button" onClick={() => setFeedback(null)} aria-label="Dismiss notification">
              ✕
            </button>
          </div>
        )}

        {error && (
          <div className="sa-banner error" role="alert">
            <span>{error}</span>
          </div>
        )}

        <section className="sa-panel">
          <div className="sa-tabs" role="tablist" aria-label="Company Status Filters">
            {TABS.map((t) => (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={activeTab === t.id}
                className={`sa-tab ${activeTab === t.id ? "active" : ""}`}
                onClick={() => setActiveTab(t.id)}
              >
                {t.label}
                {t.id !== "all" && (
                  <span className="sa-tab-count">{counts[t.id] ?? 0}</span>
                )}
              </button>
            ))}
          </div>

          <div className="sa-table-wrap">
            <table className="sa-table">
              <thead>
                <tr>
                  <th>Company Name</th>
                  <th>Official Email</th>
                  <th>Contact Person</th>
                  <th>Status</th>
                  <th>Registration Date</th>
                  {activeTab === "approved" && (
                    <>
                      <th>Approval Date</th>
                      <th>Reviewed By</th>
                    </>
                  )}
                  {activeTab === "rejected" && (
                    <>
                      <th>Rejection Reason</th>
                      <th>Review Date</th>
                    </>
                  )}
                  {activeTab === "all" && <th>Review Date</th>}
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr>
                    <td colSpan="8" className="sa-empty">
                      Loading company registrations...
                    </td>
                  </tr>
                ) : companies.length === 0 ? (
                  <tr>
                    <td colSpan="8" className="sa-empty">
                      No {activeTab === "all" ? "" : activeTab} company registrations found.
                    </td>
                  </tr>
                ) : (
                  companies.map((c) => (
                    <tr key={c.company_id}>
                      <td>
                        <strong>{c.company_name}</strong>
                      </td>
                      <td>{c.official_email}</td>
                      <td>{c.contact_person || "—"}</td>
                      <td>
                        <span className={`sa-status-badge ${c.verification_status}`}>
                          {c.verification_status}
                        </span>
                      </td>
                      <td>{formatDate(c.registered_at)}</td>

                      {activeTab === "approved" && (
                        <>
                          <td>{formatDate(c.reviewed_at)}</td>
                          <td>{c.reviewed_by_email || (c.reviewed_by ? `Admin #${c.reviewed_by}` : "Legacy / CLI")}</td>
                        </>
                      )}

                      {activeTab === "rejected" && (
                        <>
                          <td className="sa-reason-cell">{c.rejection_reason || "—"}</td>
                          <td>{formatDate(c.reviewed_at)}</td>
                        </>
                      )}

                      {activeTab === "all" && <td>{formatDate(c.reviewed_at)}</td>}

                      <td>
                        <div className="sa-actions">
                          <button
                            type="button"
                            className="sa-btn-view"
                            onClick={() => setDetailCompany(c)}
                          >
                            <Eye size={14} /> View Details
                          </button>

                          {c.verification_status === "pending" && (
                            <>
                              <button
                                type="button"
                                className="sa-btn-approve"
                                disabled={submittingId !== null}
                                onClick={() => setApproveTarget(c)}
                              >
                                <CheckCircle2 size={14} /> Approve
                              </button>
                              <button
                                type="button"
                                className="sa-btn-reject"
                                disabled={submittingId !== null}
                                onClick={() => {
                                  setRejectTarget(c);
                                  setRejectionReason("");
                                  setRejectFormError("");
                                }}
                              >
                                <XCircle size={14} /> Reject
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      </main>

      {detailCompany && (
        <div
          className="sa-modal-backdrop"
          onClick={() => setDetailCompany(null)}
        >
          <div
            className="sa-modal"
            role="dialog"
            aria-label={`Company details for ${detailCompany.company_name}`}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="sa-modal-head">
              <div>
                <span className={`sa-status-badge ${detailCompany.verification_status}`}>
                  {detailCompany.verification_status}
                </span>
                <h2>{detailCompany.company_name}</h2>
              </div>
              <button
                type="button"
                className="sa-close-btn"
                onClick={() => setDetailCompany(null)}
                aria-label="Close details"
              >
                <X size={18} />
              </button>
            </div>

            <div className="sa-detail-grid">
              <div>
                <label><Mail size={13} /> Official Email</label>
                <p>{detailCompany.official_email}</p>
              </div>
              <div>
                <label><User size={13} /> Contact Person</label>
                <p>{detailCompany.contact_person || "—"}</p>
              </div>
              <div>
                <label><Phone size={13} /> Phone Number</label>
                <p>{detailCompany.phone_number || "—"}</p>
              </div>
              <div>
                <label><Globe size={13} /> Website</label>
                <p>
                  {detailCompany.website ? (
                    <a href={detailCompany.website} target="_blank" rel="noopener noreferrer">
                      {detailCompany.website}
                    </a>
                  ) : (
                    "—"
                  )}
                </p>
              </div>
              <div>
                <label>Registration Date</label>
                <p>{formatDate(detailCompany.registered_at)}</p>
              </div>
              <div>
                <label>Review Date</label>
                <p>{formatDate(detailCompany.reviewed_at)}</p>
              </div>
              {detailCompany.reviewed_by_email && (
                <div>
                  <label>Reviewed By</label>
                  <p>{detailCompany.reviewed_by_email}</p>
                </div>
              )}
              {detailCompany.rejection_reason && (
                <div className="sa-detail-full">
                  <label>Rejection Reason</label>
                  <p className="sa-reason-text">{detailCompany.rejection_reason}</p>
                </div>
              )}
            </div>

            {detailCompany.verification_status === "pending" && (
              <div className="sa-modal-actions">
                <button
                  type="button"
                  className="sa-btn-approve"
                  disabled={submittingId !== null}
                  onClick={() => setApproveTarget(detailCompany)}
                >
                  <CheckCircle2 size={15} /> Approve Company
                </button>
                <button
                  type="button"
                  className="sa-btn-reject"
                  disabled={submittingId !== null}
                  onClick={() => {
                    setRejectTarget(detailCompany);
                    setRejectionReason("");
                    setRejectFormError("");
                  }}
                >
                  <XCircle size={15} /> Reject Company
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {approveTarget && (
        <div className="sa-modal-backdrop" onClick={() => submittingId === null && setApproveTarget(null)}>
          <div
            className="sa-modal sa-modal-sm"
            role="dialog"
            aria-label="Confirm Company Approval"
            onClick={(e) => e.stopPropagation()}
          >
            <h3>Confirm Company Approval</h3>
            <p className="sa-modal-copy">
              Approve <strong>{approveTarget.company_name}</strong> ({approveTarget.official_email})?
              Once approved, this organization can sign in to the Company / Recruiter Dashboard.
            </p>
            <div className="sa-modal-actions">
              <button
                type="button"
                className="sa-btn-secondary"
                disabled={submittingId !== null}
                onClick={() => setApproveTarget(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="sa-btn-approve"
                disabled={submittingId !== null}
                onClick={handleConfirmApprove}
              >
                {submittingId === approveTarget.company_id ? "Approving..." : "Confirm Approve"}
              </button>
            </div>
          </div>
        </div>
      )}

      {rejectTarget && (
        <div className="sa-modal-backdrop" onClick={() => submittingId === null && setRejectTarget(null)}>
          <div
            className="sa-modal sa-modal-sm"
            role="dialog"
            aria-label="Reject Company Registration"
            onClick={(e) => e.stopPropagation()}
          >
            <h3>Reject Company Registration</h3>
            <p className="sa-modal-copy">
              Provide a clear rejection reason for <strong>{rejectTarget.company_name}</strong>:
            </p>
            <form onSubmit={handleConfirmReject}>
              <textarea
                id="rejection-reason-input"
                className="sa-textarea"
                rows={3}
                placeholder="Enter reason for rejection (e.g., Unable to verify official domain)"
                value={rejectionReason}
                onChange={(e) => {
                  setRejectionReason(e.target.value);
                  if (rejectFormError) setRejectFormError("");
                }}
              />
              {rejectFormError && (
                <p className="sa-form-error" role="alert">{rejectFormError}</p>
              )}
              <div className="sa-modal-actions">
                <button
                  type="button"
                  className="sa-btn-secondary"
                  disabled={submittingId !== null}
                  onClick={() => {
                    setRejectTarget(null);
                    setRejectionReason("");
                    setRejectFormError("");
                  }}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="sa-btn-reject"
                  disabled={submittingId !== null}
                >
                  {submittingId === rejectTarget.company_id ? "Rejecting..." : "Confirm Reject"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
