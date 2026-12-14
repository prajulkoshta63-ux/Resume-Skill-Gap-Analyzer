import { test, expect } from "@playwright/test";

test.describe("P0 Phase 1 — Company Registration & Verification UI", () => {
  test("Company / Recruiter tab replaces Admin, hides Google button, and shows Company Registration fields", async ({ page }) => {
    await page.goto("/");

    const roleTabs = page.getByRole("tablist", { name: "Account Type" });
    await expect(roleTabs.getByRole("button", { name: "Student" })).toBeVisible();
    await expect(roleTabs.getByRole("button", { name: "Company / Recruiter" })).toBeVisible();
    await expect(roleTabs.getByRole("button", { name: /^Admin$/i })).toHaveCount(0);

    // Switch to Company / Recruiter tab
    await roleTabs.getByRole("button", { name: "Company / Recruiter" }).click();
    await expect(page.locator("#google-signin-button")).toHaveCount(0);
    await expect(page.locator(".login-divider")).toHaveCount(0);

    // Open Company Registration form
    await page.getByRole("button", { name: "Register Company" }).click();
    await expect(page.locator("#company-name")).toBeVisible();
    await expect(page.locator("#contact-person")).toBeVisible();
    await expect(page.locator("#email")).toBeVisible();
    await expect(page.locator("#password")).toBeVisible();
    await expect(page.locator("#confirm-password")).toBeVisible();
    await expect(page.locator("#phone-number")).toBeVisible();
    await expect(page.locator("#company-website")).toBeVisible();
    await expect(page.getByRole("button", { name: "Register Company Account" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Back to Company / Recruiter Login" })).toBeVisible();
  });

  test("Company registration enforces field-level validation (required fields, mismatch, website)", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("button", { name: "Company / Recruiter" }).click();
    await page.getByRole("button", { name: "Register Company" }).click();

    // Submit empty form
    await page.getByRole("button", { name: "Register Company Account" }).click();
    await expect(page.locator(".error-badge")).toContainText("review the highlighted fields");
    await expect(page.locator(".field-error").nth(0)).toContainText("Company name is required");

    // Fill with password mismatch and invalid website
    await page.locator("#company-name").fill("Acme Recruiting");
    await page.locator("#contact-person").fill("Jordan Lee");
    await page.locator("#email").fill("hr@acmerecruit.example");
    await page.locator("#password").fill("StrongPass123!");
    await page.locator("#confirm-password").fill("DifferentPass123!");
    await page.locator("#company-website").fill("ftp://invalid.example");
    await page.getByRole("button", { name: "Register Company Account" }).click();

    await expect(page.locator(".login-card")).toContainText("Password and confirm password do not match.");
    await expect(page.locator(".login-card")).toContainText("Company website must start with http:// or https://.");
  });

  test("Successful Company registration displays pending notice and returns to Company Login without issuing token", async ({ page }) => {
    let capturedBody = null;
    await page.route("**/api/auth/company/register", async (route) => {
      capturedBody = route.request().postDataJSON();
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({
          message:
            "Company account registered and pending administrative verification. Recruiter dashboard access will be enabled once your account is approved.",
          user_id: 99,
          email: "hr@verifiedtech.example",
          role: "company",
          company_name: "VerifiedTech LLC",
          verification_status: "pending",
        }),
      });
    });

    await page.goto("/");
    await page.getByRole("button", { name: "Company / Recruiter" }).click();
    await page.getByRole("button", { name: "Register Company" }).click();

    await page.locator("#company-name").fill("VerifiedTech LLC");
    await page.locator("#contact-person").fill("Alex Morgan");
    await page.locator("#email").fill("hr@verifiedtech.example");
    await page.locator("#password").fill("SecurePass123!");
    await page.locator("#confirm-password").fill("SecurePass123!");
    await page.locator("#phone-number").fill("555-0199");
    await page.locator("#company-website").fill("https://verifiedtech.example");
    await page.getByRole("button", { name: "Register Company Account" }).click();

    await expect(page.locator(".success-badge")).toContainText("pending administrative verification");
    await expect(page.getByRole("button", { name: "Sign In as Company / Recruiter" })).toBeVisible();
    expect(capturedBody.role).toBeUndefined();
    expect(await page.evaluate(() => localStorage.getItem("access_token"))).toBeNull();
  });

  test("Pending company login shows pending-verification notice and blocks AdminDashboard", async ({ page }) => {
    await page.route("**/api/auth/login", async (route) => {
      await route.fulfill({
        status: 403,
        contentType: "application/json",
        body: JSON.stringify({
          detail:
            "Your company account is pending administrative verification. Recruiter dashboard access will be enabled once your account is approved.",
        }),
      });
    });

    await page.goto("/");
    await page.getByRole("button", { name: "Company / Recruiter" }).click();
    await page.locator("#email").fill("pending@corp.example");
    await page.locator("#password").fill("SecurePass123!");
    await page.getByRole("button", { name: "Sign In as Company / Recruiter" }).click();

    await expect(page.locator(".pending-badge")).toContainText("Pending Verification:");
    await expect(page.locator(".pending-badge")).toContainText("pending administrative verification");
    await expect(page.locator(".admin-shell")).toHaveCount(0);
  });

  test("Approved company login opens Company Dashboard cleanly", async ({ page }) => {
    await page.route("**/api/auth/login", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          access_token: "mock-approved-company-jwt",
          token_type: "bearer",
          role: "company",
          user_id: 7,
        }),
      });
    });

    await page.route("**/api/auth/me", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: 7,
          email: "hr@approved.example",
          role: "company",
          is_active: true,
          verification_status: "approved",
          company_name: "Approved Tech Corp",
        }),
      });
    });

    await page.route("**/api/admin/jobs", async (route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
    });

    await page.route("**/api/admin/applications", async (route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
    });

    await page.goto("/");
    await page.getByRole("button", { name: "Company / Recruiter" }).click();
    await page.locator("#email").fill("hr@approved.example");
    await page.locator("#password").fill("ApprovedPass123!");
    await page.getByRole("button", { name: "Sign In as Company / Recruiter" }).click();

    await expect(page.locator(".admin-shell")).toBeVisible();
  });

  test("Student registration and login remain functional", async ({ page }) => {
    await page.route("**/api/auth/student/register", async (route) => {
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({
          message: "Student account created successfully.",
          user_id: 42,
          email: "stud@example.com",
          role: "student",
        }),
      });
    });

    await page.route("**/api/auth/login", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          access_token: "mock-stud-jwt",
          token_type: "bearer",
          role: "student",
          user_id: 42,
        }),
      });
    });

    await page.route("**/api/auth/me", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: 42,
          email: "stud@example.com",
          role: "student",
          is_active: true,
        }),
      });
    });

    await page.route("**/api/student/jobs", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
    });

    await page.goto("/");
    await page.getByRole("button", { name: "Register" }).click();
    await expect(page.getByRole("button", { name: "Create Student Account" })).toBeVisible();

    await page.locator("#email").fill("stud@example.com");
    await page.locator("#password").fill("StudentPass123!");
    await page.getByRole("button", { name: "Create Student Account" }).click();

    await expect(page.locator(".success-badge")).toContainText("Student account created successfully");

    await page.locator("#password").fill("StudentPass123!");
    await page.getByRole("button", { name: "Sign In as Student" }).click();

    await expect(page.getByRole("button", { name: /analyze resume/i })).toBeVisible();
  });
});
