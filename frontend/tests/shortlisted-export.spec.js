import { Buffer } from "node:buffer";
import { test, expect } from "@playwright/test";

const COMPANY_USER = {
  id: 7,
  email: "hr@approved.example",
  role: "company",
  is_active: true,
  verification_status: "approved",
  company_name: "Acme Recruiting",
};

const SAMPLE_JOBS = [
  {
    id: 10,
    title: "Backend Engineer",
    description: "Build FastAPI services",
    required_skills: "Python, FastAPI, SQL",
    location: "Remote",
    is_active: true,
    created_at: "2026-12-01T10:00:00+00:00",
    applicants: 2,
  },
  {
    id: 11,
    title: "ML Engineer",
    description: "Build ML models",
    required_skills: "Python, PyTorch",
    location: "Hybrid",
    is_active: true,
    created_at: "2026-12-01T11:00:00+00:00",
    applicants: 1,
  },
];

const SAMPLE_APPLICATIONS = [
  {
    application_id: 101,
    job_id: 10,
    job_title: "Backend Engineer",
    student_email: "alice.dev@example.com",
    resume_filename: "alice.pdf",
    skill_match: 88,
    similarity_score: 82,
    verification_score: 90,
    final_score: 87,
    verification_status: "completed",
    application_status: "Shortlisted",
    matched_skills: ["Python", "FastAPI"],
    missing_skills: ["SQL"],
    created_at: "2026-12-02T09:00:00+00:00",
  },
  {
    application_id: 102,
    job_id: 11,
    job_title: "ML Engineer",
    student_email: "bob.ml@example.com",
    resume_filename: "bob.pdf",
    skill_match: 92,
    similarity_score: 85,
    verification_score: 84,
    final_score: 89,
    verification_status: "completed",
    application_status: "Shortlisted",
    matched_skills: ["Python", "PyTorch"],
    missing_skills: [],
    created_at: "2026-12-02T09:15:00+00:00",
  },
];

async function setupDashboard(page, exportHandler) {
  await page.addInitScript(() => {
    localStorage.setItem("access_token", "mock-company-jwt");
    localStorage.setItem("user_role", "company");
    localStorage.setItem("user_id", "7");
  });

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(COMPANY_USER),
    });
  });

  await page.route("**/api/admin/jobs", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(SAMPLE_JOBS),
    });
  });

  await page.route("**/api/admin/applications", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(SAMPLE_APPLICATIONS),
    });
  });

  await page.route("**/api/admin/jobs/*/applications", async (route) => {
    const parts = route.request().url().split("/");
    const targetJobId = Number(parts[parts.length - 2]);
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(SAMPLE_APPLICATIONS.filter((a) => a.job_id === targetJobId)),
    });
  });

  await page.route("**/api/admin/applications/export/shortlisted*", exportHandler);

  await page.goto("/");
}

test("Export Shortlisted Candidates (Excel) button passes active job_id and search filters and downloads workbook", async ({
  page,
}) => {
  const exportRequests = [];
  await setupDashboard(page, async (route) => {
    const req = route.request();
    exportRequests.push({
      url: req.url(),
      auth: req.headers().authorization,
    });
    await route.fulfill({
      status: 200,
      headers: {
        "Content-Type":
          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "Content-Disposition": 'attachment; filename="Shortlisted_Candidates_2026-12-02.xlsx"',
        "X-Shortlisted-Count": "1",
      },
      body: Buffer.from("PK\x03\x04mock-xlsx-payload"),
    });
  });

  const exportBtn = page.getByRole("button", {
    name: /Export Shortlisted Candidates \(Excel\)/i,
  });
  await expect(exportBtn).toBeVisible();

  // Select a specific job role from sidebar and enter a search term
  await page.getByRole("button", { name: /Backend Engineer/i }).first().click();
  await page.getByPlaceholder("Search candidate, role, or skill...").fill("alice");

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    exportBtn.click(),
  ]);

  expect(download.suggestedFilename()).toBe("Shortlisted_Candidates_2026-12-02.xlsx");
  expect(exportRequests).toHaveLength(1);
  expect(exportRequests[0].auth).toBe("Bearer mock-company-jwt");
  const reqUrl = new URL(exportRequests[0].url);
  expect(reqUrl.searchParams.get("job_id")).toBe("10");
  expect(reqUrl.searchParams.get("q")).toBe("alice");

  await expect(
    page.getByText(/Exported 1 shortlisted candidate to "Shortlisted_Candidates_2026-12-02\.xlsx"/i),
  ).toBeVisible();
});

test("Export handles empty shortlist (0 rows) and API error responses gracefully", async ({
  page,
}) => {
  let mode = "empty";
  await setupDashboard(page, async (route) => {
    if (mode === "empty") {
      await route.fulfill({
        status: 200,
        headers: {
          "Content-Type":
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          "Content-Disposition": 'attachment; filename="Shortlisted_Candidates_2026-12-02.xlsx"',
          "X-Shortlisted-Count": "0",
        },
        body: Buffer.from("PK\x03\x04empty-xlsx"),
      });
      return;
    }
    await route.fulfill({
      status: 403,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Not authorized to export candidates." }),
    });
  });

  const exportBtn = page.getByRole("button", {
    name: /Export Shortlisted Candidates \(Excel\)/i,
  });

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    exportBtn.click(),
  ]);
  expect(download.suggestedFilename()).toBe("Shortlisted_Candidates_2026-12-02.xlsx");
  await expect(
    page.getByText(/No shortlisted candidates matched the current filters/i),
  ).toBeVisible();

  mode = "error";
  await exportBtn.click();
  await expect(page.getByText("Not authorized to export candidates.")).toBeVisible();
});

test("Pending high-score candidate is shown as Pending with Meets Cut-Off hint rather than Shortlisted KPI", async ({
  page,
}) => {
  const mixedApps = [
    ...SAMPLE_APPLICATIONS.slice(0, 1),
    {
      application_id: 103,
      job_id: 10,
      job_title: "Backend Engineer",
      student_email: "carol.pending@example.com",
      resume_filename: "carol.pdf",
      skill_match: 95,
      similarity_score: 90,
      verification_score: 94,
      final_score: 93,
      verification_status: "completed",
      application_status: "pending",
      matched_skills: ["Python", "FastAPI", "SQL"],
      missing_skills: [],
      created_at: "2026-12-02T10:00:00+00:00",
    },
  ];

  await page.addInitScript(() => {
    localStorage.setItem("access_token", "mock-company-jwt");
    localStorage.setItem("user_role", "company");
    localStorage.setItem("user_id", "7");
  });
  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(COMPANY_USER),
    });
  });
  await page.route("**/api/admin/jobs", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(SAMPLE_JOBS),
    });
  });
  await page.route("**/api/admin/applications", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(mixedApps),
    });
  });

  await page.goto("/");

  // Only DB-shortlisted Alice (1) counts toward Shortlisted KPI, while Carol shows Pending + Meets Cut-Off
  const shortlistKpi = page.locator(".admin-kpi", { hasText: "Shortlisted Candidates" });
  await expect(shortlistKpi.locator("strong")).toHaveText("1");
  await expect(shortlistKpi).toContainText("1 pending meet");

  const carolRow = page.locator(".admin-table tbody tr", { hasText: "carol.pending@example.com" });
  await expect(carolRow).toContainText("Pending");
  await expect(carolRow).toContainText("Meets Cut-Off");

  // Filtering by Shortlisted excludes Carol until explicitly shortlisted
  await page.getByLabel("Filter candidates by status").selectOption("Shortlisted");
  await expect(page.locator(".admin-table tbody tr")).toHaveCount(1);
  await expect(page.locator(".admin-table tbody")).toContainText("alice.dev@example.com");
});
