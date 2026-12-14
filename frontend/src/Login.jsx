import { useState, useEffect, useMemo, useCallback } from "react";
import "./Login.css";
import { apiUrl } from "./apiConfig";

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const GOOGLE_CLIENT_ID = (import.meta.env.VITE_GOOGLE_CLIENT_ID || "").trim();
const IS_GOOGLE_SIGNIN_ENABLED =
  Boolean(GOOGLE_CLIENT_ID) &&
  !GOOGLE_CLIENT_ID.startsWith("your-google-oauth-client-id");

const parseApiError = (data, fallback = "Something went wrong. Please try again.") => {
  if (!data) return fallback;
  if (typeof data.detail === "string" && data.detail.trim()) {
    return data.detail;
  }
  if (Array.isArray(data.detail) && data.detail.length > 0) {
    return data.detail
      .map((item) => String(item?.msg || "").replace(/^Value error,\s*/i, "").trim())
      .filter(Boolean)
      .join(" ");
  }
  return fallback;
};

const INITIAL_FORM = {
  email: "",
  password: "",
  confirmPassword: "",
  companyName: "",
  contactPerson: "",
  phoneNumber: "",
  website: "",
};

const Login = ({ onLoginSuccess, initialNotice = "" }) => {
  const [role, setRole] = useState("student");
  const [mode, setMode] = useState("login");

  const [formData, setFormData] = useState(INITIAL_FORM);
  const [fieldErrors, setFieldErrors] = useState({});
  const [error, setError] = useState("");
  const [pendingNotice, setPendingNotice] = useState("");
  const [rejectedNotice, setRejectedNotice] = useState("");
  const [success, setSuccess] = useState("");
  const [loading, setLoading] = useState(false);

  const noticeFromProp = useMemo(() => {
    if (!initialNotice) return { pending: "", rejected: "" };
    const lower = initialNotice.toLowerCase();
    if (lower.includes("rejected") || lower.includes("not approved")) {
      return { pending: "", rejected: initialNotice };
    }
    return { pending: initialNotice, rejected: "" };
  }, [initialNotice]);

  const activePendingNotice = pendingNotice || noticeFromProp.pending;
  const activeRejectedNotice = rejectedNotice || noticeFromProp.rejected;

  const handleChange = (e) => {
    const { name, value } = e.target;
    setFormData((prev) => ({
      ...prev,
      [name]: value,
    }));
    if (fieldErrors[name]) {
      setFieldErrors((prev) => {
        const next = { ...prev };
        delete next[name];
        return next;
      });
    }
  };

  const resetMessages = () => {
    setError("");
    setPendingNotice("");
    setRejectedNotice("");
    setSuccess("");
    setFieldErrors({});
  };

  const handleRoleChange = (newRole) => {
    setRole(newRole);
    setMode("login");
    resetMessages();
  };

  const handleModeChange = (nextMode) => {
    setMode(nextMode);
    resetMessages();
  };

  const validateForm = () => {
    const errors = {};
    const emailTrimmed = formData.email.trim();

    if (!emailTrimmed || !EMAIL_PATTERN.test(emailTrimmed)) {
      errors.email =
        role === "company" && mode === "register"
          ? "Please enter a valid official email address."
          : "Please enter a valid email address.";
    }

    if (mode === "register") {
      if (!formData.password || formData.password.length < 8 || formData.password.length > 128) {
        errors.password = "Password must be between 8 and 128 characters.";
      }
    } else if (!formData.password) {
      errors.password = "Please enter your password.";
    }

    if (role === "company" && mode === "register") {
      if (formData.companyName.trim().length < 2) {
        errors.companyName = "Company name is required (minimum 2 characters).";
      }
      if (formData.contactPerson.trim().length < 2) {
        errors.contactPerson = "Contact person name is required (minimum 2 characters).";
      }
      if (!formData.confirmPassword) {
        errors.confirmPassword = "Please confirm your password.";
      } else if (formData.password !== formData.confirmPassword) {
        errors.confirmPassword = "Password and confirm password do not match.";
      }
      const site = formData.website.trim();
      if (site && !/^https?:\/\//i.test(site)) {
        errors.website = "Company website must start with http:// or https://.";
      }
    }

    return errors;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    resetMessages();

    const validationErrors = validateForm();
    if (Object.keys(validationErrors).length > 0) {
      setFieldErrors(validationErrors);
      setError("Please review the highlighted fields below.");
      return;
    }

    setLoading(true);

    try {
      const isRegistering = mode === "register";

      let endpoint = "/api/auth/login";
      let requestBody;

      if (isRegistering && role === "company") {
        endpoint = "/api/auth/company/register";
        requestBody = {
          company_name: formData.companyName.trim(),
          email: formData.email.trim(),
          password: formData.password,
          confirm_password: formData.confirmPassword,
          contact_person: formData.contactPerson.trim(),
          phone_number: formData.phoneNumber.trim() || null,
          website: formData.website.trim() || null,
        };
      } else if (isRegistering) {
        endpoint = "/api/auth/student/register";
        requestBody = {
          email: formData.email.trim(),
          password: formData.password,
        };
      } else {
        requestBody = {
          email: formData.email.trim(),
          password: formData.password,
          role: role,
        };
      }

      const response = await fetch(apiUrl(endpoint), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(requestBody),
      });

      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        const msg = parseApiError(data);
        if (response.status === 403) {
          const lower = msg.toLowerCase();
          if (lower.includes("rejected") || lower.includes("not approved")) {
            setRejectedNotice(msg);
            return;
          }
          if (lower.includes("pending")) {
            setPendingNotice(msg);
            return;
          }
        }
        throw new Error(msg);
      }

      if (isRegistering && role === "company") {
        setSuccess(
          data.message ||
            "Company account registered and pending administrative verification. Please sign in once your account is approved."
        );
        setMode("login");
        setFormData((prev) => ({
          ...INITIAL_FORM,
          email: prev.email.trim(),
        }));
      } else if (isRegistering) {
        setSuccess("Student account created successfully. Please login.");
        setMode("login");
        setFormData((prev) => ({
          ...INITIAL_FORM,
          email: prev.email.trim(),
        }));
      } else {
        localStorage.setItem("access_token", data.access_token);
        localStorage.setItem("user_role", data.role);
        localStorage.setItem("user_id", data.user_id);

        if (onLoginSuccess) {
          onLoginSuccess(data);
        }
      }
    } catch (err) {
      setError(err.message || "Unable to connect to the server.");
    } finally {
      setLoading(false);
    }
  };

  const handleGoogleCredential = useCallback(async (googleResponse) => {
    if (!googleResponse?.credential) {
      setError("Google Sign-In failed. Please try again.");
      return;
    }

    resetMessages();
    setLoading(true);

    try {
      const response = await fetch(apiUrl("/api/auth/google"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          credential: googleResponse.credential,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Google Sign-In failed.");
      }

      localStorage.setItem("access_token", data.access_token);
      localStorage.setItem("user_role", data.role);
      localStorage.setItem("user_id", data.user_id);

      if (onLoginSuccess) {
        onLoginSuccess(data);
      }
    } catch (err) {
      setError(err.message || "Unable to connect to the server.");
    } finally {
      setLoading(false);
    }
  }, [onLoginSuccess]);

  useEffect(() => {
    if (role !== "student" || mode !== "login" || !IS_GOOGLE_SIGNIN_ENABLED) {
      return;
    }

    const renderGoogleButton = () => {
      if (!window.google?.accounts?.id) {
        setError("Google Sign-In could not be loaded.");
        return;
      }

      const container = document.getElementById("google-signin-button");
      if (!container) return;

      container.innerHTML = "";

      window.google.accounts.id.initialize({
        client_id: GOOGLE_CLIENT_ID,
        callback: handleGoogleCredential,
      });

      window.google.accounts.id.renderButton(container, {
        theme: "outline",
        size: "large",
        text: "continue_with",
        shape: "rectangular",
        width: 320,
      });
    };

    let script = document.querySelector(
      'script[src="https://accounts.google.com/gsi/client"]'
    );

    if (window.google?.accounts?.id) {
      renderGoogleButton();
    } else if (!script) {
      script = document.createElement("script");
      script.src = "https://accounts.google.com/gsi/client";
      script.async = true;
      script.defer = true;
      script.addEventListener("load", renderGoogleButton, { once: true });
      document.head.appendChild(script);
    } else {
      script.addEventListener("load", renderGoogleButton, { once: true });
    }

    return () => {
      script?.removeEventListener("load", renderGoogleButton);
    };
  }, [role, mode, handleGoogleCredential]);

  const headerDescription =
    role === "superadmin"
      ? "Platform Superadmin sign in to review and verify company accounts."
      : role === "company"
        ? mode === "register"
          ? "Register your company account. Accounts remain pending until verified by an administrator."
          : "Sign in to access your Company / Recruiter screening dashboard."
        : mode === "register"
          ? "Create your student account."
          : "Welcome Back! Sign in to continue your career journey.";

  return (
    <div className="login-container">
      <div className="login-card">
        <div className="login-header">
          <h2>
            SkillGap<span>.AI</span>
          </h2>
          <p>{headerDescription}</p>
        </div>

        <div className="role-selection" role="tablist" aria-label="Account Type">
          <button
            type="button"
            className={role === "student" ? "role-btn active" : "role-btn"}
            onClick={() => handleRoleChange("student")}
          >
            Student
          </button>

          <button
            type="button"
            className={role === "company" ? "role-btn active" : "role-btn"}
            onClick={() => handleRoleChange("company")}
          >
            Company / Recruiter
          </button>

          <button
            type="button"
            className={role === "superadmin" ? "role-btn active" : "role-btn"}
            onClick={() => handleRoleChange("superadmin")}
          >
            Superadmin
          </button>
        </div>

        {activePendingNotice && (
          <div className="pending-badge" role="status">
            <strong>Pending Verification:</strong> {activePendingNotice}
          </div>
        )}

        {activeRejectedNotice && (
          <div className="rejected-badge" role="alert">
            <strong>Account Rejected:</strong> {activeRejectedNotice}
          </div>
        )}

        {error && (
          <div className="error-badge" role="alert">
            {error}
          </div>
        )}

        {success && (
          <div className="success-badge" role="status">
            {success}
          </div>
        )}

        <form onSubmit={handleSubmit} className="login-form" noValidate>
          {role === "company" && mode === "register" && (
            <>
              <div className="form-group">
                <label htmlFor="company-name">Company Name *</label>
                <input
                  id="company-name"
                  type="text"
                  name="companyName"
                  placeholder="Enter your company name"
                  value={formData.companyName}
                  onChange={handleChange}
                  required
                />
                {fieldErrors.companyName && (
                  <span className="field-error">{fieldErrors.companyName}</span>
                )}
              </div>

              <div className="form-group">
                <label htmlFor="contact-person">Contact Person Name *</label>
                <input
                  id="contact-person"
                  type="text"
                  name="contactPerson"
                  placeholder="Full name of primary recruiter or contact"
                  value={formData.contactPerson}
                  onChange={handleChange}
                  required
                />
                {fieldErrors.contactPerson && (
                  <span className="field-error">{fieldErrors.contactPerson}</span>
                )}
              </div>
            </>
          )}

          <div className="form-group">
            <label htmlFor="email">
              {role === "company" && mode === "register"
                ? "Official Email *"
                : "Email Address"}
            </label>
            <input
              id="email"
              type="email"
              name="email"
              placeholder={
                role === "company"
                  ? "Enter your official work email"
                  : "Enter your email"
              }
              value={formData.email}
              onChange={handleChange}
              required
            />
            {fieldErrors.email && (
              <span className="field-error">{fieldErrors.email}</span>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="password">
              {mode === "register" ? "Password * (min. 8 characters)" : "Password"}
            </label>
            <input
              id="password"
              type="password"
              name="password"
              placeholder="Enter your password"
              value={formData.password}
              onChange={handleChange}
              minLength={mode === "register" ? 8 : undefined}
              required
            />
            {fieldErrors.password && (
              <span className="field-error">{fieldErrors.password}</span>
            )}
          </div>

          {role === "company" && mode === "register" && (
            <>
              <div className="form-group">
                <label htmlFor="confirm-password">Confirm Password *</label>
                <input
                  id="confirm-password"
                  type="password"
                  name="confirmPassword"
                  placeholder="Re-enter your password"
                  value={formData.confirmPassword}
                  onChange={handleChange}
                  required
                />
                {fieldErrors.confirmPassword && (
                  <span className="field-error">{fieldErrors.confirmPassword}</span>
                )}
              </div>

              <div className="form-group">
                <label htmlFor="phone-number">Phone Number (Optional)</label>
                <input
                  id="phone-number"
                  type="tel"
                  name="phoneNumber"
                  placeholder="Optional contact phone number"
                  value={formData.phoneNumber}
                  onChange={handleChange}
                />
              </div>

              <div className="form-group">
                <label htmlFor="company-website">Company Website (Optional)</label>
                <input
                  id="company-website"
                  type="url"
                  name="website"
                  placeholder="https://yourcompany.com"
                  value={formData.website}
                  onChange={handleChange}
                />
                {fieldErrors.website && (
                  <span className="field-error">{fieldErrors.website}</span>
                )}
              </div>
            </>
          )}

          <button
            type="submit"
            className="login-btn"
            disabled={loading}
          >
            {loading
              ? "Please wait..."
              : mode === "register"
                ? role === "company"
                  ? "Register Company Account"
                  : "Create Student Account"
                : `Sign In as ${
                    role === "superadmin"
                      ? "Superadmin"
                      : role === "company"
                        ? "Company / Recruiter"
                        : "Student"
                  }`}
          </button>
        </form>

        {role !== "superadmin" && (
          <div className="auth-mode-switch">
            {mode === "login" ? (
              <p className="auth-switch-copy">
                {role === "company"
                  ? "New organization? "
                  : "Don't have an account? "}
                <button
                  type="button"
                  className="auth-link-btn"
                  onClick={() => handleModeChange("register")}
                >
                  {role === "company" ? "Register Company" : "Register"}
                </button>
              </p>
            ) : (
              <button
                type="button"
                className="auth-link-btn"
                onClick={() => handleModeChange("login")}
              >
                {role === "company"
                  ? "Back to Company / Recruiter Login"
                  : "Back to Login"}
              </button>
            )}
          </div>
        )}

        {role === "student" && mode === "login" && IS_GOOGLE_SIGNIN_ENABLED && (
          <>
            <div className="login-divider">
              <span>OR</span>
            </div>

            <div
              id="google-signin-button"
              className="google-signin-container"
            ></div>
          </>
        )}
      </div>
    </div>
  );
};

export default Login;
