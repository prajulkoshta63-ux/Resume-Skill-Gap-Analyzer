import { test, expect } from "@playwright/test";

const COMPANY_USER = {
  id: 7,
  email: "hr@approved.example",
  role: "company",
  is_active: true,
  verification_status: "approved",
  company_name: "Acme Recruiting",
};

async function openCompanyDashboard(page, initialJobs = [], initialApplications = []) {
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

  let jobsStore = initialJobs.map((j) => ({ ...j }));
  const appsStore = initialApplications.map((a) => ({ ...a }));

  await page.route("**/api/admin/jobs", async (route) => {
    const method = route.request().method();
    if (method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(jobsStore),
      });
      return;
    }
    if (method === "POST") {
      const body = route.request().postDataJSON();
      const created = {
        id: jobsStore.length > 0 ? Math.max(...jobsStore.map((x) => x.id)) + 1 : 101,
        title: body.title,
        description: body.description,
        required_skills: body.required_skills,
        location: body.location || null,
        is_active: true,
        created_at: "2026-12-01T15:00:00+00:00",
        applicants: 0,
      };
      jobsStore = [created, ...jobsStore];
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ message: "Job created successfully.", ...created }),
      });
    }
  });

  await page.route("**/api/admin/jobs/**", async (route) => {
    const url = route.request().url();
    const method = route.request().method();

    if (url.endsWith("/applications")) {
      const parts = url.split("/");
      const targetJobId = Number(parts[parts.length - 2]);
      const matching = appsStore.filter((a) => a.job_id === targetJobId);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(matching),
      });
      return;
    }

    const jobId = Number(url.split("/").pop());
    const idx = jobsStore.findIndex((j) => j.id === jobId);
    if (idx === -1) {
      await route.fulfill({ status: 404, body: JSON.stringify({ detail: "Job not found." }) });
      return;
    }

    if (method === "PUT") {
      const body = route.request().postDataJSON();
      jobsStore[idx] = { ...jobsStore[idx], ...body };
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ message: "Job updated successfully.", ...jobsStore[idx] }),
      });
      return;
    }

    if (method === "DELETE") {
      jobsStore[idx] = { ...jobsStore[idx], is_active: false };
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ message: "Job deactivated successfully." }),
      });
    }
  });

  await page.route("**/api/admin/applications", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(appsStore),
    });
  });

  await page.route("**/api/admin/applications/*/status", async (route) => {
    const body = route.request().postDataJSON();
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ status: body.status }),
    });
  });

  await page.goto("/");
  await expect(page.locator(".admin-shell")).toBeVisible();
}

test.describe("P0 Phase 3 — Company Job Management UI", () => {
  test("Empty job list displays empty state and Create validation blocks invalid inputs", async ({ page }) => {
    await openCompanyDashboard(page, [], []);

    await page.getByRole("button", { name: "Job Management" }).click();
    const section = page.locator(".admin-jobs-section");
    await expect(section).toContainText("No jobs posted yet");

    // Open Create modal and test client-side validation
    await section.getByRole("button", { name: /Create New Job/i }).first().click();
    const modal = page.getByRole("dialog", { name: "Create New Job" });
    await expect(modal).toBeVisible();

    await modal.getByRole("button", { name: "Create Job" }).click();
    await expect(modal).toContainText("Job title is required.");
    await expect(modal).toContainText("Job description is required.");
    await expect(modal).toContainText("Required skills cannot be empty");

    // Create valid job
    await modal.locator("#job-form-title").fill("Platform Backend Engineer");
    await modal.locator("#job-form-location").fill("Remote");
    await modal.locator("#job-form-skills").fill("Python, FastAPI, SQL");
    await modal.locator("#job-form-description").fill("Build resilient FastAPI services.");
    await modal.getByRole("button", { name: "Create Job" }).click();

    await expect(section).toContainText("created and published successfully");
    await expect(section).toContainText("Platform Backend Engineer");
    await expect(section.locator(".admin-jobs-summary")).toContainText("Total Jobs1");
    await expect(section.locator(".admin-jobs-summary")).toContainText("Active Jobs1");
  });

  test("Full lifecycle: list, filter, edit prefill/save, pause, publish, soft deactivate, and applicant screening navigation", async ({ page }) => {
    const seededJobs = [
      {
        id: 10,
        title: "Senior Python Engineer",
        description: "Build backend microservices.",
        required_skills: "Python, FastAPI, SQL",
        location: "Bengaluru",
        is_active: true,
        created_at: "2026-12-01T10:00:00+00:00",
        applicants: 1,
      },
      {
        id: 11,
        title: "Legacy Frontend Dev",
        description: "Maintain React UI.",
        required_skills: "React, TypeScript",
        location: "Remote",
        is_active: false,
        created_at: "2026-11-20T10:00:00+00:00",
        applicants: 0,
      },
    ];

    const seededApps = [
      {
        application_id: 501,
        job_id: 10,
        job_title: "Senior Python Engineer",
        student_email: "alice.dev@example.com",
        resume_filename: "alice_resume.pdf",
        skill_match: 88,
        similarity_score: 84,
        ml_predicted_score: 86,
        verification_score: 90,
        final_score: 88,
        verification_status: "completed",
        application_status: "pending",
        matched_skills: ["python", "sql"],
        missing_skills: ["fastapi"],
        created_at: "2026-12-01T11:00:00+00:00",
      },
    ];

    await openCompanyDashboard(page, seededJobs, seededApps);
    await page.getByRole("button", { name: "Job Management" }).click();

    const section = page.locator(".admin-jobs-section");
    await expect(section).toContainText("Senior Python Engineer");
    await expect(section).toContainText("Legacy Frontend Dev");

    // 1. Filter tabs (Active / Paused / All Jobs)
    await section.getByRole("tab", { name: /Active/i }).click();
    await expect(section).toContainText("Senior Python Engineer");
    await expect(section).not.toContainText("Legacy Frontend Dev");

    await section.getByRole("tab", { name: /Paused/i }).click();
    await expect(section).toContainText("Legacy Frontend Dev");
    await expect(section).not.toContainText("Senior Python Engineer");

    await section.getByRole("tab", { name: /All Jobs/i }).click();

    // 2. Edit job (prefilled + update)
    const activeCard = section.locator(".admin-job-card", { hasText: "Senior Python Engineer" });
    await activeCard.getByRole("button", { name: /^Edit$/i }).click();
    const editModal = page.getByRole("dialog", { name: "Edit Job Posting" });
    await expect(editModal.locator("#job-form-title")).toHaveValue("Senior Python Engineer");
    await expect(editModal.locator("#job-form-location")).toHaveValue("Bengaluru");
    await expect(editModal.locator("#job-form-skills")).toHaveValue("Python, FastAPI, SQL");
    await editModal.locator("#job-form-title").fill("Staff Python Engineer");
    await editModal.getByRole("button", { name: "Save Changes" }).click();

    await expect(section).toContainText("Staff Python Engineer");
    await expect(section).toContainText('Job "Staff Python Engineer" updated successfully');

    // 3. Publish paused job
    const pausedCard = section.locator(".admin-job-card", { hasText: "Legacy Frontend Dev" });
    await pausedCard.getByRole("button", { name: /^Publish$/i }).click();
    await page.getByRole("button", { name: "Yes, Publish Job" }).click();
    await expect(pausedCard.locator(".admin-job-badge")).toContainText("Active");

    // 4. Pause active job
    await pausedCard.getByRole("button", { name: /^Pause$/i }).click();
    await page.getByRole("button", { name: "Yes, Pause Job" }).click();
    await expect(pausedCard.locator(".admin-job-badge")).toContainText("Paused");

    // 5. Soft Deactivate with confirmation preserving applications
    const staffCard = section.locator(".admin-job-card", { hasText: "Staff Python Engineer" });
    await staffCard.getByRole("button", { name: /^Deactivate$/i }).click();
    const confirmDlg = page.getByRole("dialog", { name: "Confirm Job Status Change" });
    await expect(confirmDlg).toContainText("soft deactivation");
    await expect(confirmDlg).toContainText("preserving all existing applications");
    await confirmDlg.getByRole("button", { name: "Yes, Deactivate Job" }).click();
    await expect(staffCard.locator(".admin-job-badge")).toContainText("Paused");

    // 6. Jump to applicants & verify screening (Audit + Shortlist) stays intact
    await staffCard.getByRole("button", { name: /View Applicants \(1\)/i }).click();
    await expect(page.locator(".admin-table")).toContainText("alice.dev@example.com");
    await page.locator(".admin-table").getByRole("button", { name: /Audit/i }).click();
    await expect(page.locator(".admin-drawer")).toBeVisible();
    await page.locator(".admin-drawer").getByRole("button", { name: /Shortlist/i }).click();
    await expect(page.locator(".admin-drawer")).toContainText("Candidate status updated to Shortlisted");
  });

  test("Job Management handles API load errors cleanly without crashing dashboard", async ({ page }) => {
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
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Database unavailable while loading jobs." }),
      });
    });

    await page.route("**/api/admin/applications", async (route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
    });

    await page.goto("/");
    await page.getByRole("button", { name: "Job Management" }).click();
    await expect(page.locator(".admin-jobs-section .admin-feedback-banner.error")).toContainText(
      "Database unavailable while loading jobs."
    );
  });
});
