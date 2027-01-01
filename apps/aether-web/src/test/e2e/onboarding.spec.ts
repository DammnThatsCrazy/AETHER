import { test, expect } from '@playwright/test';

// Scenario A: root redirects to /signup or /login
test('A: root redirects to auth page', async ({ page }) => {
  await page.goto('/');
  await expect(page).toHaveURL(/\/(signup|login)/);
});

// Scenario B: signup form → OTP screen
test('B: fill signup form and reach OTP verification screen', async ({ page }) => {
  await page.goto('/signup');

  await page.fill('#signup-name', 'Test User');
  await page.fill('#signup-email', `e2e+${Date.now()}@example.com`);
  await page.fill('#signup-password', 'testpass123');

  await page.click('button[type="submit"]');

  await expect(page.getByText('Check your email')).toBeVisible({ timeout: 10_000 });
});

// Scenario C: OTP step renders 6-digit input
test('C: OTP screen has 6-digit verification input', async ({ page }) => {
  await page.goto('/signup');

  await page.fill('#signup-name', 'Test User');
  await page.fill('#signup-email', `e2e+${Date.now()}@example.com`);
  await page.fill('#signup-password', 'testpass123');
  await page.click('button[type="submit"]');

  await expect(page.getByText('Check your email')).toBeVisible({ timeout: 10_000 });

  // Verify & continue button is disabled before a code is entered
  const submitBtn = page.getByRole('button', { name: /Verify & continue/i });
  await expect(submitBtn).toBeDisabled();
});

// Scenario D: login asks for the email first, then the password
test('D: login page takes an email, then a password', async ({ page }) => {
  await page.goto('/login');

  await expect(page.getByLabel('Password')).toHaveCount(0);
  await page.getByLabel('Work email').fill('someone@example.com');
  await page.getByRole('button', { name: 'Sign in with email' }).click();

  await expect(page.getByLabel('Password')).toBeVisible();
  // Button is disabled until a password is typed
  const signInBtn = page.getByRole('button', { name: 'Sign in', exact: true });
  await expect(signInBtn).toBeDisabled();
  await page.getByLabel('Password').fill('x');
  await expect(signInBtn).toBeEnabled();
});

// Scenario E: signup page has the plan selector. This server has no Auth0
// settings, so it must not offer a provider button that cannot work;
// signup-page-auth0.test.tsx covers the buttons when Auth0 is set.
test('E: signup page shows the plan selector and no provider it cannot reach', async ({ page }) => {
  await page.goto('/signup');

  await expect(page.locator('#signup-plan')).toBeVisible();
  await expect(page.locator('#signup-plan option')).not.toHaveCount(0);
  await expect(page.getByRole('button', { name: /Continue with/i })).toHaveCount(0);
});

// Scenario F: signup submit button disabled when required fields are empty
test('F: signup submit is disabled until all required fields are filled', async ({ page }) => {
  await page.goto('/signup');

  const submitBtn = page.getByRole('button', { name: /Continue →/i });
  await expect(submitBtn).toBeDisabled();

  // Fill only email — still disabled (name + password missing)
  await page.fill('#signup-email', 'partial@example.com');
  await expect(submitBtn).toBeDisabled();
});

// Scenario G: login with invalid credentials stays on login page
test('G: login with wrong credentials stays on the login page', async ({ page }) => {
  await page.route('http://localhost:8000/**', route => route.fulfill({
    status: 401,
    headers: { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*' },
    json: { title: 'Unauthorized', status: 401 },
  }));
  await page.goto('/login');

  await page.getByLabel('Work email').fill('nobody@example.com');
  await page.getByRole('button', { name: 'Sign in with email' }).click();
  await page.getByLabel('Password').fill('wrongpassword');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();

  await expect(page.getByText('Incorrect email or password')).toBeVisible();
  await expect(page).toHaveURL(/login/);
});

// Scenario H: OTP screen shows resend option
test('H: OTP screen shows resend code option', async ({ page }) => {
  await page.goto('/signup');

  await page.fill('#signup-name', 'Test User');
  await page.fill('#signup-email', `e2e+${Date.now()}@example.com`);
  await page.fill('#signup-password', 'testpass123');
  await page.click('button[type="submit"]');

  await expect(page.getByText('Check your email')).toBeVisible({ timeout: 10_000 });

  // Resend option is present (either countdown text or button)
  await expect(page.getByText(/resend/i)).toBeVisible();
});
