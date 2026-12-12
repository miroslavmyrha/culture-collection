import { expect, test } from '@playwright/test'
import { axe, runId, signedInAs, totp, totpSecret, watchCsp } from './support.js'

// The GMO operating diary (#183) against the real API. seed_e2e gives "E2E lab" a GMO
// notification for its workplace, opens its diary with the handling described and one signed
// inspection, and makes e2e-curator a register keeper. The curator writes an inspection of this
// run on the diary page, confirms the second factor again and signs every entry that waits. The
// diary is never closed here and entries are never deleted, so each run adds its own entry
// (runId()) and signs whatever waits.

const RUN = runId()
const CHECK = `Room check of run ${RUN}`

test('a member writes an inspection in the GMO diary, and the register keeper signs it', async ({ browser }) => {
  const context = await browser.newContext({ storageState: signedInAs('e2e-curator'), viewport: { width: 1280, height: 900 } })
  const page = await context.newPage()
  const violations = await watchCsp(page)

  // Signing is a signature: the second factor again, as on the register.
  await page.goto('/account/security')
  const code = page.getByLabel('Code from your authenticator app')
  const fresh = page.getByRole('button', { name: 'New recovery codes' })
  await expect(code.or(fresh)).toBeVisible()
  if (await code.isVisible()) {
    await code.fill(totp(totpSecret, Date.now() + 30_000))
    await page.getByRole('button', { name: 'Continue' }).click()
    await expect(fresh).toBeVisible()
  }

  await page.goto('/labs')
  await page
    .getByRole('row', { name: /E2E lab/ })
    .getByRole('link', { name: 'E2E lab' })
    .click()
  await page.getByRole('navigation', { name: 'Lab sections' }).getByRole('link', { name: 'GMO diaries', exact: true }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'GMO diaries of E2E lab' })).toBeFocused()
  await page
    .getByRole('table', { name: 'GMO diaries' })
    .getByRole('link', { name: /MŽP\/GMO\/2026\/0042/ })
    .click()
  await expect(page.getByRole('heading', { level: 1, name: 'GMO diary of E2E lab' })).toBeFocused()
  await expect(page.getByText('Cloning of a reporter gene in E. coli K-12, category 1 (invented example).')).toBeVisible()

  await page.getByRole('button', { name: 'Write an entry' }).click()
  const write = page.getByRole('dialog', { name: 'Write an entry' })
  await write.getByRole('textbox', { name: 'What happened' }).fill(CHECK)
  await write.getByRole('button', { name: 'Write the entry' }).click()
  // An inspection without its result is refused on the field.
  await expect(write.getByRole('textbox', { name: 'Result' })).toHaveAccessibleDescription("Give the inspection's result.")
  await write.getByRole('textbox', { name: 'Result' }).fill('Sealed and clean.')
  await write.getByRole('button', { name: 'Write the entry' }).click()
  await expect(write).toBeHidden()
  const entries = page.getByRole('table', { name: 'GMO diary entries' })
  await expect(entries.getByRole('row').filter({ hasText: CHECK })).toContainText('Result: Sealed and clean.')
  expect(await axe(page, 'main')).toEqual([])

  const sign = page.getByRole('button', { name: /^Sign entry \d+$/ })
  const done = page.getByText('Every entry is signed.')
  await expect(sign.or(done)).toBeVisible()
  while (await sign.isVisible()) {
    const label = (await sign.textContent()) ?? ''
    await sign.click()
    const dialog = page.getByRole('dialog', { name: label })
    await dialog.getByRole('button', { name: 'Sign', exact: true }).click()
    await expect(dialog).toBeHidden()
    await expect(page.getByRole('button', { name: label, exact: true })).toBeHidden()
    await expect(sign.or(done)).toBeVisible()
  }
  // The diary prints the names it kept when the entry was signed (seed_e2e names the curator).
  await expect(entries.getByRole('row').filter({ hasText: CHECK })).toContainText('Příkladná,')
  expect(violations()).toEqual([])
  await context.close()
})
