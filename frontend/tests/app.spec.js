import { Buffer } from "node:buffer";
import { test, expect } from "@playwright/test";

const MOCK_STUDENT = {
  id: 1,
  email: "student@example.com",
  role: "student",
  is_active: true,
};

const MOCK_JOBS = [
  {
    id: 1,
    title: "Python Developer",
    company_name: "Northstar Labs",
    description: "Python developer with SQL skills.",
    required_skills: "Python, SQL",
    location: "Remote",
  },
];

async function loginAsMockStudent(page, { onAnalyze } = {}) {
  await page.addInitScript(() => {
    localStorage.setItem("access_token", "mock-student-jwt");
    localStorage.setItem("user_role", "student");
    localStorage.setItem("user_id", "1");
  });

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(MOCK_STUDENT),
    });
  });

  await page.route("**/api/student/jobs", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(MOCK_JOBS),
    });
  });

  await page.route("**/api/student/applications", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([]),
    });
  });

  await page.route("**/api/history", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([]),
    });
  });

  if (onAnalyze) {
    await page.route("**/api/analyze", onAnalyze);
  }
}

test("homepage loads successfully", async ({ page }) => {
  await page.goto("/");

  await expect(page.locator("body")).toBeVisible();
  await expect(page.locator("body")).not.toBeEmpty();
  await expect(page.getByRole("button", { name: "Sign In as Student" })).toBeVisible();
  await expect(page.locator(".error-badge")).toHaveCount(0);
});

test("analyze without a resume keeps Analyze Resume disabled until resume and job are selected", async ({ page }) => {
  await loginAsMockStudent(page);
  await page.goto("/");

  const analyzeButton = page.locator(".analyze-btn");
  await expect(analyzeButton).toBeVisible();
  await expect(analyzeButton).toBeDisabled();

  // Selecting only a job without a resume still prevents submission
  await page.locator(".job-select").selectOption("1");
  await expect(analyzeButton).toBeDisabled();

  // Uploading a resume enables analysis submission
  await page.locator("#resume-upload").setInputFiles({
    name: "sample-resume.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.4 sample test resume"),
  });
  await expect(analyzeButton).toBeEnabled();
});

test("theme toggle changes the saved theme", async ({ page }) => {
  await loginAsMockStudent(page);
  await page.goto("/");

  const themeButton = page.getByRole("button", {
    name: /switch to (dark|light) mode/i,
  });

  await expect(themeButton).toBeVisible();

  const before = await page.evaluate(() =>
    localStorage.getItem("resume-analyzer-theme")
  );

  await themeButton.click();

  await expect
    .poll(() =>
      page.evaluate(() =>
        localStorage.getItem("resume-analyzer-theme")
      )
    )
    .not.toBe(before);
});

test("resume upload and analysis display results", async ({ page }) => {
  await loginAsMockStudent(page, {
    onAnalyze: async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          history_id: 901,
          filename: "sample-resume.pdf",
          match_score: 80,
          similarity_score: 70,
          overall_score: 77,
          ml_predicted_score: 75,
          resume_skills: ["Python"],
          jd_skills: ["Python", "SQL"],
          required_skills: ["Python", "SQL"],
          preferred_skills: [],
          matched_skills: ["Python"],
          missing_skills: ["SQL"],
          skills_to_improve: [{ skill: "SQL", priority: "High" }],
          suggestions: ["Consider learning required skill SQL."],
          expected_questions: [],
          verification_questions: [],
        }),
      });
    },
  });

  await page.goto("/");

  await page.locator("#resume-upload").setInputFiles({
    name: "sample-resume.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.4 sample test resume"),
  });

  await page.locator(".job-select").selectOption("1");

  await page.locator(".analyze-btn").click();

  await expect(
    page.getByRole("heading", { name: "Analysis Result" })
  ).toBeVisible();

  await expect(
    page.getByText("Analysis complete")
  ).toBeVisible();

  const metricsCard = page.locator(".rd-metrics-card");
  await expect(metricsCard).toContainText("80%");
  await expect(metricsCard).toContainText("70%");
  await expect(metricsCard).toContainText("75%");
});
