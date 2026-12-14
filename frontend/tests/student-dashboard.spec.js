import { Buffer } from "node:buffer";
import { test, expect } from "@playwright/test";

const STUDENT_USER = {
  id: 1,
  email: "student@example.com",
  role: "student",
  is_active: true,
};

const MOCK_JOBS = [
  {
    id: 4,
    title: "Frontend Developer",
    description: "Build accessible web applications with React and TypeScript.",
    required_skills: "HTML, CSS, JavaScript, React, TypeScript",
    preferred_skills: "Accessibility, Testing Library",
    company_name: "Northstar Labs",
    location: "Remote",
  },
  {
    id: 9,
    title: "Backend Python Engineer",
    description: "Build REST APIs with FastAPI, SQL, and Docker.",
    required_skills: "Python, FastAPI, SQL, Docker",
    company_name: "Harbor Systems",
    location: "Bengaluru",
  },
];

const MOCK_HISTORY_LIST = [
  {
    id: 501,
    resume_filename: "alex_resume.pdf",
    job_title: "Backend Python Engineer",
    match_score: 33.33,
    similarity_score: 68,
    overall_score: 72.9,
    ml_predicted_score: 71,
    verification_score: 85,
    final_score: 77.6,
    created_at: "2026-12-02T10:00:00+00:00",
  },
];

const MOCK_HISTORY_DETAIL = {
  ...MOCK_HISTORY_LIST[0],
  report_data: {
    resume_skills: ["Python", "SQL"],
    jd_skills: ["Python", "SQL", "FastAPI", "Docker", "Git", "Linux"],
    matched_skills: ["Python", "SQL"],
    missing_skills: ["FastAPI", "Docker", "Git", "Linux"],
    skills_to_improve: [
      { skill: "FastAPI", priority: "High" },
      { skill: "Docker", priority: "Medium" },
    ],
    suggestions: ["Consider learning required skill Docker to better match the job requirements."],
    expected_questions: [],
  },
};

const MOCK_APPLICATIONS = [{
  application_id: 801,
  job_id: 9,
  job_title: "Backend Python Engineer",
  company_name: "Harbor Systems",
  application_status: "pending",
  applied_date: "2026-12-02T10:00:00+00:00",
  linked_analysis_id: 501,
  resume_filename: "alex_resume.pdf",
  match_score: 33.33,
  verification_score: 85,
  final_score: 77.6,
}];

async function mountStudentDashboard(
  page,
  {
    jobs = MOCK_JOBS,
    history = MOCK_HISTORY_LIST,
    detail = MOCK_HISTORY_DETAIL,
    applications = MOCK_APPLICATIONS,
    analyzeResponse = null,
  } = {},
) {
  const consoleErrors = [];
  const pageErrors = [];
  const currentApplications = [...applications];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => {
    pageErrors.push(String(err));
  });

  await page.addInitScript(() => {
    localStorage.setItem("access_token", "mock-student-jwt");
    localStorage.setItem("user_role", "student");
    localStorage.setItem("user_id", "1");
  });

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(STUDENT_USER) });
  });

  await page.route("**/api/student/jobs", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(jobs) });
  });

  await page.route("**/api/student/applications", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(currentApplications) });
  });

  await page.route("**/api/history", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(history) });
  });

  await page.route("**/api/history/*", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(detail) });
  });

  if (analyzeResponse) {
    await page.route("**/api/analyze", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(analyzeResponse),
      });
    });
  }

  await page.route("https://fonts.googleapis.com/**", async (route) => {
    await route.fulfill({ status: 200, contentType: "text/css", body: "" });
  });
  await page.route("https://fonts.gstatic.com/**", async (route) => {
    await route.fulfill({ status: 200, body: "" });
  });
  await page.route("https://accounts.google.com/**", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/javascript", body: "" });
  });

  await page.goto("/");
  return { consoleErrors, pageErrors, currentApplications };
}

test.describe("Phase 1.1 — Student Dashboard Data & UI Polish", () => {
  test("Verifies honest KPI cards, compact Quick Analyze, search filtering, theme toggle, all 10 nav items, and zero console errors", async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = await mountStudentDashboard(page, {
      analyzeResponse: {
        history_id: 601,
        filename: "new_resume.pdf",
        match_score: 75,
        similarity_score: 65,
        ml_predicted_score: 70,
        matched_skills: ["HTML", "CSS", "JavaScript"],
        missing_skills: ["React"],
        required_skills: ["HTML", "CSS", "JavaScript", "React"],
        preferred_skills: [],
        skills_to_improve: [{ skill: "React", priority: "High" }],
        suggestions: ["Consider learning required skill React."],
        verification_questions: [],
      },
    });

    await expect(page.locator(".sd-shell")).toHaveAttribute("data-theme", "dark");
    await expect(page.locator(".sd-page-title")).toHaveText("Dashboard");

    // Verify all 6 honest KPI cards (33.3% match, 2 matched, 4 missing, 1 submission, Total Apps unavailable, 33% coverage)
    const kpiGrid = page.locator(".sd-kpi-grid");
    await expect(kpiGrid).toContainText("33.3%");
    await expect(kpiGrid).toContainText("2");
    await expect(kpiGrid).toContainText("4");
    await expect(kpiGrid).toContainText("Analysis Submissions");
    await expect(kpiGrid).toContainText("Total Applications");
    await expect(kpiGrid).toContainText("Submitted applications");
    await expect(kpiGrid).toContainText("1");
    await expect(kpiGrid).toContainText("33%");
    await expect(kpiGrid).toContainText("1 quiz verified");

    // Verify Skill Gap Summary & Continue Learning precede Recent Resume Analysis
    const panelHeadings = await page.locator(".sd-overview-grid .sd-panel-head h2").allTextContents();
    expect(panelHeadings[0]).toBe("Skill Gap Summary");
    expect(panelHeadings[1]).toBe("Continue Learning");

    // Verify compact Quick Analyze card works on Dashboard
    await expect(page.locator(".analysis-card")).toHaveClass(/sd-analyze-compact/);
    await page.getByPlaceholder("Filter recommended jobs...").fill("Backend");
    await expect(page.locator(".sd-overview-grid")).toContainText("1 matching active opening");

    // Theme toggle switches dark <-> light cleanly
    await page.getByRole("button", { name: "Switch to Light Mode" }).click();
    await expect(page.locator(".sd-shell")).toHaveAttribute("data-theme", "light");
    await page.getByRole("button", { name: "Switch to Dark Mode" }).click();
    await expect(page.locator(".sd-shell")).toHaveAttribute("data-theme", "dark");

    // Quick Analyze flow works right from Dashboard
    await page.locator("#resume-upload").setInputFiles({
      name: "new_resume.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from("%PDF-1.4 test resume"),
    });
    await page.locator(".job-select").selectOption("4");
    await page.getByRole("button", { name: /analyze resume/i }).click();
    await expect(page.locator(".rd-table")).toContainText("React");

    // Browse Jobs + Search + Job handoff to Analyze Resume
    await page.getByRole("tab", { name: "Browse Jobs" }).click();
    await expect(page.locator(".sd-page-title")).toHaveText("Browse Jobs");
    await page.getByPlaceholder("Search open jobs or skills...").fill("Frontend");
    await expect(page.locator(".sd-job-card")).toHaveCount(1);
    await page.locator(".sd-job-card").getByRole("button", { name: /Analyze Resume for This Job/i }).click();
    await expect(page.locator(".sd-page-title")).toHaveText("Analyze Resume");
    await expect(page.locator(".job-select")).toHaveValue("4");

    // My Applications uses actual application and linked score data
    await page.getByRole("tab", { name: "My Applications" }).click();
    await expect(page.locator(".sd-main")).toContainText("Harbor Systems");
    await expect(page.locator(".sd-main")).toContainText("pending");
    await expect(page.locator(".sd-main")).toContainText("77.6%");
    await page.getByPlaceholder("Filter applications by job, company, or status...").fill("Backend");
    await expect(page.locator(".sd-activity-row")).toHaveCount(1);

    // Skill Gap Analysis falls back to latest persisted history detail after selecting a new role clears active result
    await page.getByRole("tab", { name: "Skill Gap Analysis" }).click();
    await expect(page.locator(".rd-table")).toContainText("FastAPI");

    await page.getByRole("tab", { name: "Learning Roadmap" }).click();
    await expect(page.locator(".sd-main")).toContainText("59-Skill Learning Roadmap Catalog");
    await page.getByPlaceholder("Search 59 skill roadmaps...").fill("Docker");
    await expect(page.locator(".sd-catalog-item")).toHaveCount(1);

    await page.getByRole("tab", { name: "Quiz & Verify" }).click();
    await expect(page.locator(".sd-main")).toContainText("Skill Verification & Final Score");

    await page.getByRole("tab", { name: "Analysis History" }).click();
    await expect(page.locator(".history-record-card")).toHaveCount(1);

    await page.getByRole("tab", { name: "Profile" }).click();
    await expect(page.locator(".sd-main")).toContainText("student@example.com");

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test("Shows honest empty states when student has zero analyses and zero active jobs", async ({ page }) => {
    const { consoleErrors, pageErrors } = await mountStudentDashboard(page, {
      jobs: [],
      history: [],
      detail: null,
    });

    await expect(page.locator(".sd-kpi-grid")).toContainText("No resume analysis run yet");
    await expect(page.locator(".sd-kpi-grid")).toContainText("Submitted applications");
    await expect(page.locator(".sd-overview-grid")).toContainText("No resume analyses completed yet.");
    await expect(page.locator(".sd-overview-grid")).toContainText("No active job postings are currently available.");

    await page.getByRole("tab", { name: "Skill Gap Analysis" }).click();
    await expect(page.locator(".sd-main")).toContainText("No Skill Gap Report Available Yet");

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  for (const vp of [
    { name: "Desktop 1440x900", width: 1440, height: 900, drawerExpected: false },
    { name: "Laptop 1366x768", width: 1366, height: 768, drawerExpected: false },
    { name: "Tablet 768x1024", width: 768, height: 1024, drawerExpected: true },
    { name: "Mobile 390x844", width: 390, height: 844, drawerExpected: true },
  ]) {
    test(`Responsive layout check at ${vp.name} has zero horizontal overflow`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      const { consoleErrors, pageErrors } = await mountStudentDashboard(page);

      await expect(page.locator(".sd-kpi-grid")).toBeVisible();

      const overflow = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
      }));
      expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.innerWidth);

      if (vp.drawerExpected) {
        await page.getByRole("button", { name: "Open navigation menu" }).click();
        await expect(page.locator(".sd-sidebar")).toHaveClass(/open/);
        await page.getByRole("tab", { name: "Browse Jobs" }).click();
        await expect(page.locator(".sd-sidebar")).not.toHaveClass(/open/);
        await expect(page.locator(".sd-page-title")).toHaveText("Browse Jobs");
        await page.locator(".sd-topbar").getByRole("button", { name: "Logout" }).click();
        await expect(page.locator(".login-card")).toBeVisible();
      } else {
        await expect(page.locator(".sd-sidebar")).toBeVisible();
        await page.locator(".sd-sidebar").getByRole("button", { name: "Logout" }).click();
        await expect(page.locator(".login-card")).toBeVisible();
      }

      expect(consoleErrors).toEqual([]);
      expect(pageErrors).toEqual([]);
    });
  }
});

test("opens unapplied job details (job 4), previews confirmation, submits analysis, and refreshes My Applications", async ({ page }) => {
  const { currentApplications, consoleErrors, pageErrors } = await mountStudentDashboard(page);
  let submittedPayload = null;

  await page.route("**/api/student/jobs/4/eligible-analyses", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        {
          id: 601,
          resume_filename: "frontend_cv.pdf",
          job_title: "Frontend Developer",
          match_score: 88.5,
          created_at: "2026-12-03T09:00:00+00:00",
        },
      ]),
    });
  });

  await page.route("**/api/student/jobs/4/apply", async (route) => {
    submittedPayload = route.request().postDataJSON();
    currentApplications.unshift({
      application_id: 902,
      job_id: 4,
      job_title: "Frontend Developer",
      company_name: "Northstar Labs",
      application_status: "pending",
      applied_date: "2026-12-04T10:00:00+00:00",
      linked_analysis_id: 601,
      resume_filename: "frontend_cv.pdf",
      match_score: 88.5,
      verification_score: null,
      final_score: null,
    });
    await route.fulfill({
      status: 201,
      contentType: "application/json",
      body: JSON.stringify({ message: "Job application submitted successfully.", application_id: 902 }),
    });
  });

  await page.getByRole("tab", { name: "Browse Jobs" }).click();

  // Already-applied Job 9 displays Applied badge; unapplied Job 4 does not
  const jobCards = page.locator(".sd-job-card");
  await expect(jobCards.nth(0)).toContainText("Frontend Developer");
  await expect(jobCards.nth(0)).not.toContainText("Applied ·");
  await expect(jobCards.nth(1)).toContainText("Backend Python Engineer");
  await expect(jobCards.nth(1)).toContainText("Applied · pending");

  // Open Job 4 details (genuinely unapplied)
  await jobCards.nth(0).getByRole("button", { name: /view job details/i }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Northstar Labs");
  await expect(dialog).toContainText("Frontend Developer");
  await expect(dialog).toContainText("Preferred skills");
  await expect(dialog).toContainText("Accessibility, Testing Library");

  await dialog.getByRole("button", { name: /apply now/i }).click();
  await dialog.getByLabel("Select an analysis for this job").selectOption("601");

  // Confirmation summary reflects selected job, company, and resume before final submission
  await expect(dialog.getByLabel("Application confirmation summary")).toContainText("Frontend Developer");
  await expect(dialog.getByLabel("Application confirmation summary")).toContainText("Northstar Labs");
  await expect(dialog.getByLabel("Application confirmation summary")).toContainText("frontend_cv.pdf");

  await dialog.getByRole("button", { name: "Submit application" }).click();
  await expect(dialog.getByRole("status")).toContainText("Application submitted successfully");
  expect(submittedPayload).toEqual({ analysis_history_id: 601 });

  // My Applications refreshes to include the newly submitted Job 4 application
  await dialog.getByRole("button", { name: "View My Applications" }).click();
  await expect(page.locator(".sd-page-title")).toHaveText("My Applications");
  await expect(page.locator(".sd-main")).toContainText("Northstar Labs");
  await expect(page.locator(".sd-main")).toContainText("Frontend Developer");
  await expect(page.locator(".sd-main")).toContainText("frontend_cv.pdf");

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test("blocks duplicate apply on already-applied job 9 and handles empty analyses, non-JSON error retry, and return path", async ({ page }) => {
  await mountStudentDashboard(page);

  await page.getByRole("tab", { name: "Browse Jobs" }).click();
  const jobCards = page.locator(".sd-job-card");

  // Already-applied Job 9 hides Apply Now button and explains status
  await jobCards.nth(1).getByRole("button", { name: /view job details/i }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Harbor Systems");
  await expect(dialog).toContainText("You have already applied for this job (pending).");
  await expect(dialog.getByRole("button", { name: /apply now/i })).toHaveCount(0);
  await dialog.getByRole("button", { name: "Close job details" }).click();

  // Job 4: non-JSON 502 error followed by retry returning empty eligible analyses
  let attempt = 0;
  await page.route("**/api/student/jobs/4/eligible-analyses", async (route) => {
    attempt += 1;
    if (attempt === 1) {
      await route.fulfill({ status: 502, contentType: "text/html", body: "<html><body>Bad Gateway</body></html>" });
    } else {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([]) });
    }
  });

  await jobCards.nth(0).getByRole("button", { name: /view job details/i }).click();
  await dialog.getByRole("button", { name: /apply now/i }).click();
  await expect(dialog.getByRole("alert")).toContainText("Could not load eligible analyses.");

  await dialog.getByRole("button", { name: "Retry loading analyses" }).click();
  await expect(dialog).toContainText("No eligible resume analysis found for Frontend Developer");
  await expect(dialog.getByRole("button", { name: /apply now/i })).toHaveCount(0);

  // Navigate to Analyze Resume preserving job 4, then return cleanly to Browse Jobs
  await dialog.getByRole("button", { name: /Analyze Resume for This Job/i }).click();
  await expect(page.locator(".sd-page-title")).toHaveText("Analyze Resume");
  await expect(page.locator(".job-select")).toHaveValue("4");
  await page.getByRole("button", { name: "Back to Browse Jobs" }).click();
  await expect(page.locator(".sd-page-title")).toHaveText("Browse Jobs");
});

test("clears applications, job modal, and filters completely upon logout", async ({ page }) => {
  await mountStudentDashboard(page);

  await page.getByRole("tab", { name: "Browse Jobs" }).click();
  await page.getByLabel("Filter jobs by location").selectOption("Bengaluru");
  await expect(page.locator(".sd-job-card")).toHaveCount(1);

  await page.route("**/api/auth/login", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ access_token: "second-student-jwt", role: "student" }),
    });
  });

  // Subsequent student has zero applications
  await page.unroute("**/api/student/applications");
  await page.route("**/api/student/applications", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([]) });
  });
  await page.unroute("**/api/auth/me");
  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ id: 2, email: "second@example.com", role: "student", is_active: true }),
    });
  });

  await page.locator(".sd-sidebar").getByRole("button", { name: "Logout" }).click();
  await expect(page.locator(".login-card")).toBeVisible();

  await page.locator("#email").fill("second@example.com");
  await page.locator("#password").fill("Password123!");
  await page.locator(".login-card button[type='submit']").click();

  await expect(page.locator(".sd-page-title")).toHaveText("Dashboard");
  await expect(page.locator(".sd-kpi-grid")).toContainText("Submitted applications");
  await page.getByRole("tab", { name: "My Applications" }).click();
  await expect(page.locator(".sd-main")).toContainText("You have not applied to any jobs yet.");
  await expect(page.locator(".sd-main")).not.toContainText("Harbor Systems");

  await page.getByRole("tab", { name: "Browse Jobs" }).click();
  await expect(page.getByLabel("Filter jobs by location")).toHaveValue("");
  await expect(page.locator(".sd-job-card")).toHaveCount(2);
});

test("reconciles server 409 duplicate application and supports mobile Browse Jobs text search at 390x844", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { currentApplications, consoleErrors, pageErrors } = await mountStudentDashboard(page);

  await page.getByRole("button", { name: "Open navigation menu" }).click();
  await page.getByRole("tab", { name: "Browse Jobs" }).click();

  // Topbar search is hidden at 390px, so inline Browse Jobs search keeps filtering functional on mobile
  await page.getByPlaceholder("Search jobs, company, or skills...").fill("Northstar");
  await expect(page.locator(".sd-job-card")).toHaveCount(1);
  await expect(page.locator(".sd-job-card")).toContainText("Frontend Developer");

  await page.route("**/api/student/jobs/4/eligible-analyses", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        {
          id: 601,
          resume_filename: "frontend_cv.pdf",
          job_title: "Frontend Developer",
          match_score: 88.5,
          created_at: "2026-12-03T09:00:00+00:00",
        },
      ]),
    });
  });

  await page.route("**/api/student/jobs/4/apply", async (route) => {
    currentApplications.unshift({
      application_id: 905,
      job_id: 4,
      job_title: "Frontend Developer",
      company_name: "Northstar Labs",
      application_status: "pending",
      applied_date: "2026-12-04T10:05:00+00:00",
      linked_analysis_id: 601,
      resume_filename: "frontend_cv.pdf",
      match_score: 88.5,
      verification_score: null,
      final_score: null,
    });
    await route.fulfill({
      status: 409,
      contentType: "application/json",
      body: JSON.stringify({ detail: "You have already applied for this job." }),
    });
  });

  await page.locator(".sd-job-card").first().getByRole("button", { name: /view job details/i }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: /apply now/i }).click();
  await dialog.getByLabel("Select an analysis for this job").selectOption("601");
  await dialog.getByRole("button", { name: "Submit application" }).click();

  await expect(dialog.getByRole("alert")).toContainText("You have already applied for this job.");
  await expect(dialog.getByRole("button", { name: /apply now/i })).toHaveCount(0);
  await dialog.getByRole("button", { name: "Close job details" }).click();
  await expect(page.locator(".sd-job-card").first()).toContainText("Applied · pending");

  expect(consoleErrors.filter((msg) => !msg.includes("409 (Conflict)"))).toEqual([]);
  expect(pageErrors).toEqual([]);
});
