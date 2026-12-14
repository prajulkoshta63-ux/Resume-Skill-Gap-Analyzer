import { test, expect } from "@playwright/test";

test.describe("P0 Phase 2 — Platform Superadmin & Company Approval UI", () => {
  test("Superadmin login tab has no public registration or Google Sign-In", async ({ page }) => {
    await page.goto("/");

    const roleTabs = page.getByRole("tablist", { name: "Account Type" });
    await expect(roleTabs.getByRole("button", { name: "Superadmin" })).toBeVisible();
    await roleTabs.getByRole("button", { name: "Superadmin" }).click();

    await expect(page.getByRole("button", { name: "Sign In as Superadmin" })).toBeVisible();
    await expect(page.getByRole("button", { name: /register/i })).toHaveCount(0);
    await expect(page.locator("#google-signin-button")).toHaveCount(0);
    await expect(page.locator(".login-divider")).toHaveCount(0);
  });

  test("Superadmin login routes to PlatformAdminDashboard, supports View Details, Approve confirmation, Reject validation, and Refresh", async ({ page }) => {
    let companiesState = [
      {
        company_id: 11,
        company_name: "Pending Analytics Co",
        official_email: "hr@pendinganalytics.example",
        contact_person: "Taylor Kim",
        phone_number: "555-0144",
        website: "https://pendinganalytics.example",
        description: null,
        verification_status: "pending",
        registered_at: "2026-12-01T10:00:00+00:00",
        reviewed_at: null,
        reviewed_by: null,
        reviewed_by_email: null,
        rejection_reason: null,
      },
      {
        company_id: 12,
        company_name: "Pending Cloud Labs",
        official_email: "talent@cloudlabs.example",
        contact_person: "Sam Patel",
        phone_number: null,
        website: "https://cloudlabs.example",
        description: null,
        verification_status: "pending",
        registered_at: "2026-12-01T11:00:00+00:00",
        reviewed_at: null,
        reviewed_by: null,
        reviewed_by_email: null,
        rejection_reason: null,
      },
      {
        company_id: 10,
        company_name: "Existing Verified Inc",
        official_email: "recruiter@verifiedinc.example",
        contact_person: "Dana Cole",
        phone_number: null,
        website: null,
        description: null,
        verification_status: "approved",
        registered_at: "2026-11-15T09:00:00+00:00",
        reviewed_at: "2026-11-16T09:00:00+00:00",
        reviewed_by: 1,
        reviewed_by_email: "superadmin@platform.example",
        rejection_reason: null,
      },
    ];

    await page.route("**/api/auth/login", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          access_token: "mock-superadmin-jwt",
          token_type: "bearer",
          role: "superadmin",
          user_id: 1,
        }),
      });
    });

    await page.route("**/api/auth/me", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: 1,
          email: "superadmin@platform.example",
          role: "superadmin",
          is_active: true,
        }),
      });
    });

    await page.route("**/api/superadmin/companies*", async (route) => {
      const url = new URL(route.request().url());
      const statusParam = url.searchParams.get("status") || "pending";
      const counts = {
        total: companiesState.length,
        pending: companiesState.filter((c) => c.verification_status === "pending").length,
        approved: companiesState.filter((c) => c.verification_status === "approved").length,
        rejected: companiesState.filter((c) => c.verification_status === "rejected").length,
      };
      const filtered =
        statusParam === "all"
          ? companiesState
          : companiesState.filter((c) => c.verification_status === statusParam);

      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ counts, companies: filtered }),
      });
    });

    await page.route("**/api/superadmin/companies/*/verification", async (route) => {
      const urlParts = route.request().url().split("/");
      const companyId = Number(urlParts[urlParts.length - 2]);
      const body = route.request().postDataJSON();

      companiesState = companiesState.map((c) =>
        c.company_id === companyId
          ? {
              ...c,
              verification_status: body.status,
              reviewed_at: "2026-12-01T14:00:00+00:00",
              reviewed_by: 1,
              reviewed_by_email: "superadmin@platform.example",
              rejection_reason: body.status === "rejected" ? body.rejection_reason : null,
            }
          : c
      );

      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          message: `Company registration ${body.status} successfully.`,
          company_id: companyId,
          verification_status: body.status,
        }),
      });
    });

    // 1. Login as Superadmin
    await page.goto("/");
    await page.getByRole("button", { name: "Superadmin" }).click();
    await page.locator("#email").fill("superadmin@platform.example");
    await page.locator("#password").fill("SuperPass123!");
    await page.getByRole("button", { name: "Sign In as Superadmin" }).click();

    await expect(page.locator(".sa-shell")).toBeVisible();
    await expect(page.locator(".sa-brand-title")).toContainText("PLATFORM SUPERADMIN");
    await expect(page.locator(".sa-kpis")).toContainText("3");
    await expect(page.locator(".sa-table")).toContainText("Pending Analytics Co");

    // 2. View Details modal opens cleanly without candidate data
    const row1 = page.locator(".sa-table tbody tr", { hasText: "Pending Analytics Co" });
    await row1.getByRole("button", { name: /view details/i }).click();
    await expect(page.getByRole("dialog", { name: /Pending Analytics Co/i })).toContainText("https://pendinganalytics.example");
    await page.getByRole("button", { name: "Close details" }).click();

    // 3. Approve with confirmation -> refreshes pending list & KPI counts
    await row1.getByRole("button", { name: /^Approve$/i }).click();
    await expect(page.getByRole("dialog", { name: "Confirm Company Approval" })).toBeVisible();
    await page.getByRole("button", { name: "Confirm Approve" }).click();

    await expect(page.locator(".sa-banner.success")).toContainText("Pending Analytics Co has been approved");
    await expect(page.locator(".sa-table")).not.toContainText("Pending Analytics Co");

    // 4. Reject requires reason -> submits reason -> appears under Rejected tab
    const row2 = page.locator(".sa-table tbody tr", { hasText: "Pending Cloud Labs" });
    await row2.getByRole("button", { name: /^Reject$/i }).click();
    await page.getByRole("button", { name: "Confirm Reject" }).click();
    await expect(page.locator(".sa-form-error")).toContainText("Please enter a rejection reason");

    await page.locator("#rejection-reason-input").fill("Unverified corporate website");
    await page.getByRole("button", { name: "Confirm Reject" }).click();
    await expect(page.locator(".sa-banner.success")).toContainText("Pending Cloud Labs has been rejected");

    await page.getByRole("tab", { name: /Rejected Companies/i }).click();
    await expect(page.locator(".sa-table")).toContainText("Pending Cloud Labs");
    await expect(page.locator(".sa-table")).toContainText("Unverified corporate website");

    await page.getByRole("tab", { name: /Approved Companies/i }).click();
    await expect(page.locator(".sa-table")).toContainText("Pending Analytics Co");
    await expect(page.locator(".sa-table")).toContainText("superadmin@platform.example");
  });

  test("PlatformAdminDashboard displays clear error banner when API request fails", async ({ page }) => {
    await page.addInitScript(() => {
      localStorage.setItem("access_token", "mock-superadmin-jwt");
      localStorage.setItem("user_role", "superadmin");
      localStorage.setItem("user_id", "1");
    });

    await page.route("**/api/auth/me", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: 1,
          email: "superadmin@platform.example",
          role: "superadmin",
          is_active: true,
        }),
      });
    });

    await page.route("**/api/superadmin/companies*", async (route) => {
      await route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Failed to load verification queue." }),
      });
    });

    await page.goto("/");
    await expect(page.locator(".sa-banner.error")).toContainText("Failed to load verification queue.");
  });

  test("Rejected company login displays clear rejected banner and never enters AdminDashboard", async ({ page }) => {
    await page.route("**/api/auth/login", async (route) => {
      await route.fulfill({
        status: 403,
        contentType: "application/json",
        body: JSON.stringify({
          detail:
            "Your company registration was rejected and cannot access the recruiter dashboard. Reason: Domain mismatch",
        }),
      });
    });

    await page.goto("/");
    await page.getByRole("button", { name: "Company / Recruiter" }).click();
    await page.locator("#email").fill("rejected@corp.example");
    await page.locator("#password").fill("SecurePass123!");
    await page.getByRole("button", { name: "Sign In as Company / Recruiter" }).click();

    await expect(page.locator(".rejected-badge")).toContainText("Account Rejected:");
    await expect(page.locator(".rejected-badge")).toContainText("Domain mismatch");
    await expect(page.locator(".admin-shell")).toHaveCount(0);
  });
});
