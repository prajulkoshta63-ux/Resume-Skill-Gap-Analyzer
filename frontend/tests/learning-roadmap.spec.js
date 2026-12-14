import { test, expect } from "@playwright/test";

const MOCK_USER = {
  id: 1,
  email: "student@example.com",
  role: "student",
  is_active: true,
};

const MOCK_JOBS = [
  {
    id: 4,
    title: "Frontend Developer",
    description: "Build accessible and type-safe web interfaces.",
    required_skills: "HTML, CSS, JavaScript, React, TypeScript",
    location: "Remote",
  },
];

async function setupAuthenticatedAnalyzeMock(page, analyzeResponsePayload, verificationMock = null) {
  await page.addInitScript(() => {
    localStorage.setItem("access_token", "test-student-token");
    localStorage.setItem("user_role", "student");
    localStorage.setItem("user_id", "1");
  });

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(MOCK_USER),
    });
  });

  await page.route("**/api/student/jobs", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(MOCK_JOBS),
    });
  });

  await page.route("**/api/analyze", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(analyzeResponsePayload),
    });
  });

  if (verificationMock) {
    await page.route("**/api/history/*/verification", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(verificationMock),
      });
    });
  }

  await page.goto("/");
  await expect(page.locator(".job-select")).toBeVisible();

  await page.locator("#resume-upload").setInputFiles({
    name: "candidate-resume.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.4 sample resume"),
  });

  await page.locator(".job-select").selectOption("4");
  await page.getByRole("button", { name: /analyze resume/i }).click();
  await expect(page.locator(".rd-table-card")).toBeVisible();
}

test.describe("Learning Roadmap UI & Historical Fallback Regression", () => {
  test("Root-level skills, Improve/Learn navigation, Show All Suggestions, and Verify via Quiz work end-to-end", async ({ page }) => {
    await setupAuthenticatedAnalyzeMock(
      page,
      {
        history_id: 101,
        match_score: 60,
        similarity_score: 72,
        ml_predicted_score: 68,
        matched_skills: ["JavaScript", "HTML"],
        missing_skills: ["TypeScript", "SQL"],
        required_skills: ["JavaScript", "HTML", "TypeScript", "SQL"],
        preferred_skills: [],
        skills_to_improve: [
          { skill: "TypeScript", priority: "High" },
          { skill: "SQL", priority: "Medium" },
        ],
        suggestions: [
          "Consider learning TypeScript to better match the job requirements.",
          "Consider learning SQL to strengthen data querying skills.",
        ],
        verification_questions: [
          "What is the difference between let, const and var in JavaScript?",
        ],
      },
      {
        verification_score: 90,
        final_score: 74.4,
        results: {
          "What is the difference between let, const and var in JavaScript?": {
            status: "Correct",
            score: 90,
            feedback: "Great explanation of block vs function scope and const reassignment.",
          },
        },
      },
    );

    // Table shows root-level matched and missing skills
    const table = page.locator(".rd-table");
    await expect(table).toContainText("JavaScript");
    await expect(table).toContainText("TypeScript");
    await expect(table).toContainText("SQL");

    // Click Improve / Learn on TypeScript row
    const tsRow = page.locator(".rd-table tbody tr", { hasText: "TypeScript" });
    await tsRow.getByRole("button", { name: /improve \/ learn/i }).click();

    const suggestionsSection = page.locator("#resume-suggestions");
    await expect(suggestionsSection).toContainText("Learning Roadmap: TypeScript");
    await expect(suggestionsSection).toContainText("Accelerated Learning Track Active:");
    await expect(suggestionsSection).toContainText("Satisfied");
    await expect(suggestionsSection).toContainText(
      "Consider learning TypeScript to better match the job requirements.",
    );

    // Verify TypeScript Stage 3 & honest bullet updates
    await suggestionsSection.getByRole("button", { name: /Stage 3/i }).click();
    await expect(suggestionsSection).toContainText("standard function component props typing");
    await expect(suggestionsSection).toContainText("React.FC is optional");
    await expect(suggestionsSection).toContainText(
      "Built a strictly typed TypeScript API client with Zod runtime validation",
    );
    await expect(suggestionsSection).not.toContainText("accelerating team velocity");

    // Switch missing skill via quick-switch button
    await suggestionsSection.getByRole("button", { name: /Learn SQL/i }).click();
    await expect(suggestionsSection).toContainText("Learning Roadmap: SQL");

    // Click Show All Suggestions restores original flat suggestion list
    await suggestionsSection.getByRole("button", { name: /Show All Suggestions/i }).click();
    await expect(suggestionsSection).toContainText("Resume Suggestions");
    await expect(suggestionsSection).toContainText(
      "Consider learning TypeScript to better match the job requirements.",
    );
    await expect(suggestionsSection).toContainText(
      "Consider learning SQL to strengthen data querying skills.",
    );

    // Existing Verify via Quiz flow remains fully functional
    const jsRow = page.locator(".rd-table tbody tr", { hasText: "JavaScript" });
    await jsRow.getByRole("button", { name: /verify via quiz/i }).click();

    const qaSection = page.locator("#knowledge-check-section");
    await expect(qaSection).toContainText(
      "What is the difference between let, const and var in JavaScript?",
    );
    await qaSection.locator("textarea").fill(
      "let and const are block-scoped while var is function-scoped. const prevents reassignment.",
    );
    await qaSection.getByRole("button", { name: /Evaluate Answers/i }).click();

    await expect(page.locator(".rd-formula-card")).toContainText("74.4%");
    await expect(qaSection).toContainText("Answers evaluated and verified by server successfully.");
  });

  test("Nested historical report_data matchedSkills/missingSkills fallback works (JavaScript prerequisite satisfied)", async ({ page }) => {
    await setupAuthenticatedAnalyzeMock(page, {
      history_id: 202,
      match_score: 50,
      similarity_score: 60,
      ml_predicted_score: 55,
      report_data: {
        matched_skills: ["JavaScript"],
        missing_skills: ["TypeScript"],
        required_skills: ["JavaScript", "TypeScript"],
        preferred_skills: [],
        suggestions: ["Consider learning TypeScript to match required skills."],
      },
    });

    const table = page.locator(".rd-table");
    await expect(table).toContainText("JavaScript");
    await expect(table).toContainText("TypeScript");

    const tsRow = page.locator(".rd-table tbody tr", { hasText: "TypeScript" });
    await tsRow.getByRole("button", { name: /improve \/ learn/i }).click();

    const suggestionsSection = page.locator("#resume-suggestions");
    await expect(suggestionsSection).toContainText("Learning Roadmap: TypeScript");
    await expect(suggestionsSection).toContainText("Accelerated Learning Track Active:");
    await expect(suggestionsSection).toContainText("Satisfied");
  });

  test("Nested historical report_data correctly flags unsatisfied JavaScript prerequisite for TypeScript", async ({ page }) => {
    await setupAuthenticatedAnalyzeMock(page, {
      history_id: 203,
      match_score: 40,
      similarity_score: 55,
      ml_predicted_score: 50,
      report_data: {
        matched_skills: ["Python"],
        missing_skills: ["TypeScript"],
        required_skills: ["Python", "TypeScript"],
        preferred_skills: [],
        suggestions: ["Consider learning TypeScript."],
      },
    });

    const tsRow = page.locator(".rd-table tbody tr", { hasText: "TypeScript" });
    await tsRow.getByRole("button", { name: /improve \/ learn/i }).click();

    const suggestionsSection = page.locator("#resume-suggestions");
    await expect(suggestionsSection).toContainText("Learning Roadmap: TypeScript");
    await expect(suggestionsSection).toContainText("Recommended Prior");
    await expect(suggestionsSection).not.toContainText("Accelerated Learning Track Active:");
  });

  test("Empty root arrays take precedence over stale nested report_data arrays", async ({ page }) => {
    await setupAuthenticatedAnalyzeMock(page, {
      history_id: 204,
      match_score: 0,
      similarity_score: 10,
      ml_predicted_score: 5,
      matched_skills: [],
      missing_skills: [],
      report_data: {
        matched_skills: ["JavaScript"],
        missing_skills: ["TypeScript"],
        suggestions: ["Flat fallback suggestion remains visible."],
      },
    });

    await expect(page.locator(".rd-table")).toContainText("No skill data extracted.");
    await expect(page.locator("#resume-suggestions")).toContainText(
      "Flat fallback suggestion remains visible.",
    );
  });

  test("Root-level skills_to_improve sets table and roadmap priority accurately", async ({ page }) => {
    await setupAuthenticatedAnalyzeMock(page, {
      history_id: 205,
      match_score: 50,
      similarity_score: 60,
      ml_predicted_score: 55,
      matched_skills: ["JavaScript"],
      missing_skills: ["TypeScript"],
      skills_to_improve: [{ skill: "TypeScript", priority: "Low" }],
      suggestions: ["Consider learning TypeScript."],
    });

    const tsRow = page.locator(".rd-table tbody tr", { hasText: "TypeScript" });
    await expect(tsRow).toContainText("Low");
    await tsRow.getByRole("button", { name: /improve \/ learn/i }).click();

    const suggestionsSection = page.locator("#resume-suggestions");
    await expect(suggestionsSection).toContainText("Learning Roadmap: TypeScript");
    await expect(suggestionsSection).toContainText("Gap Priority: Low");
  });

  test("Nested report_data.skills_to_improve fallback sets historical priority and preserves Show All Suggestions", async ({ page }) => {
    await setupAuthenticatedAnalyzeMock(page, {
      history_id: 206,
      match_score: 50,
      similarity_score: 60,
      ml_predicted_score: 55,
      report_data: {
        matched_skills: ["JavaScript"],
        missing_skills: ["TypeScript"],
        skills_to_improve: [{ skill: "TypeScript", priority: "Medium" }],
        suggestions: ["Consider learning TypeScript."],
      },
    });

    const tsRow = page.locator(".rd-table tbody tr", { hasText: "TypeScript" });
    await expect(tsRow).toContainText("Medium");
    await tsRow.getByRole("button", { name: /improve \/ learn/i }).click();

    const suggestionsSection = page.locator("#resume-suggestions");
    await expect(suggestionsSection).toContainText("Learning Roadmap: TypeScript");
    await expect(suggestionsSection).toContainText("Gap Priority: Medium");

    await suggestionsSection.getByRole("button", { name: /Show All Suggestions/i }).click();
    await expect(suggestionsSection).toContainText("Resume Suggestions");
    await expect(suggestionsSection).toContainText("Consider learning TypeScript.");
  });

  test("Explicit empty root skills_to_improve array overrides nested report_data.skills_to_improve", async ({ page }) => {
    await setupAuthenticatedAnalyzeMock(page, {
      history_id: 207,
      match_score: 50,
      similarity_score: 60,
      ml_predicted_score: 55,
      matched_skills: ["JavaScript"],
      missing_skills: ["TypeScript"],
      skills_to_improve: [],
      report_data: {
        matched_skills: ["JavaScript"],
        missing_skills: ["TypeScript"],
        skills_to_improve: [{ skill: "TypeScript", priority: "Low" }],
        suggestions: ["Consider learning TypeScript."],
      },
    });

    const tsRow = page.locator(".rd-table tbody tr", { hasText: "TypeScript" });
    await expect(tsRow).toContainText("—");
    await expect(tsRow).not.toContainText("Low");
  });

  test("Missing skills_to_improve in both root and report_data defaults gracefully", async ({ page }) => {
    await setupAuthenticatedAnalyzeMock(page, {
      history_id: 208,
      match_score: 50,
      similarity_score: 60,
      ml_predicted_score: 55,
      report_data: {
        matched_skills: ["JavaScript"],
        missing_skills: ["TypeScript"],
        suggestions: ["Consider learning TypeScript."],
      },
    });

    const tsRow = page.locator(".rd-table tbody tr", { hasText: "TypeScript" });
    await expect(tsRow).toContainText("—");
    await tsRow.getByRole("button", { name: /improve \/ learn/i }).click();

    const suggestionsSection = page.locator("#resume-suggestions");
    await expect(suggestionsSection).toContainText("Learning Roadmap: TypeScript");
    await expect(suggestionsSection).toContainText("Gap Priority: High");
  });

  test("Fixed mappings (APIs, AI, Deep Learning, Express, Responsive Design) & description skills open their own roadmaps", async ({ page }) => {
    await setupAuthenticatedAnalyzeMock(page, {
      history_id: 301,
      match_score: 40,
      similarity_score: 50,
      ml_predicted_score: 48,
      matched_skills: ["Python", "JavaScript", "CSS", "Node.js"],
      missing_skills: [
        "APIs",
        "Artificial Intelligence",
        "Deep Learning",
        "Express",
        "Responsive Design",
        "Backend Development",
        "Frontend Development",
      ],
      required_skills: [
        "Python",
        "JavaScript",
        "APIs",
        "Artificial Intelligence",
        "Deep Learning",
        "Express",
        "Responsive Design",
        "Backend Development",
        "Frontend Development",
      ],
      skills_to_improve: [
        { skill: "APIs", priority: "High" },
        { skill: "Artificial Intelligence", priority: "High" },
        { skill: "Deep Learning", priority: "High" },
        { skill: "Express", priority: "Medium" },
        { skill: "Responsive Design", priority: "Medium" },
        { skill: "Backend Development", priority: "High" },
        { skill: "Frontend Development", priority: "Medium" },
      ],
      suggestions: [],
    });

    const cases = [
      { row: "APIs", heading: "Learning Roadmap: APIs" },
      { row: "Artificial Intelligence", heading: "Learning Roadmap: Artificial Intelligence" },
      { row: "Deep Learning", heading: "Learning Roadmap: Deep Learning" },
      { row: "Express", heading: "Learning Roadmap: Express" },
      { row: "Responsive Design", heading: "Learning Roadmap: Responsive Design" },
      { row: "Backend Development", heading: "Learning Roadmap: Backend Development" },
      { row: "Frontend Development", heading: "Learning Roadmap: Frontend Development" },
    ];

    const suggestionsSection = page.locator("#resume-suggestions");
    for (const c of cases) {
      const targetRow = page.locator(".rd-table tbody tr", { hasText: new RegExp(`^\\s*${c.row}`) }).first();
      await targetRow.getByRole("button", { name: /improve \/ learn/i }).click();
      await expect(suggestionsSection).toContainText(c.heading);
      await expect(suggestionsSection).not.toContainText("General Learning Fallback");
    }
  });

  test("Unknown future skill renders clear general fallback guidance without misrouting and switches cleanly", async ({ page }) => {
    await setupAuthenticatedAnalyzeMock(page, {
      history_id: 302,
      match_score: 65,
      similarity_score: 70,
      ml_predicted_score: 66,
      matched_skills: ["JavaScript", "React"],
      missing_skills: ["GraphQL", "Express"],
      required_skills: ["JavaScript", "React", "GraphQL", "Express"],
      skills_to_improve: [
        { skill: "GraphQL", priority: "High" },
        { skill: "Express", priority: "Medium" },
      ],
      suggestions: [],
    });

    const graphqlRow = page.locator(".rd-table tbody tr", { hasText: "GraphQL" });
    await graphqlRow.getByRole("button", { name: /improve \/ learn/i }).click();

    const suggestionsSection = page.locator("#resume-suggestions");
    await expect(suggestionsSection).toContainText("General Learning Fallback (No Dedicated Roadmap)");
    await expect(suggestionsSection).toContainText("Suggested Learning Path: GraphQL");
    await expect(suggestionsSection).not.toContainText("Learning Roadmap:");

    // Switch cleanly from unknown fallback to a dedicated roadmap skill
    const expressRow = page.locator(".rd-table tbody tr", { hasText: "Express" });
    await expressRow.getByRole("button", { name: /improve \/ learn/i }).click();
    await expect(suggestionsSection).toContainText("Learning Roadmap: Express");
    await expect(suggestionsSection).not.toContainText("General Learning Fallback");

    // Return to Show All Suggestions
    await suggestionsSection.getByRole("button", { name: /Show All Suggestions/i }).click();
    await expect(suggestionsSection).toContainText("Resume Suggestions");
  });
});
