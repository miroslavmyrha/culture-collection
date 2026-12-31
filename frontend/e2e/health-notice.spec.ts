import { type Browser, expect, type Page, test } from '@playwright/test'
import { axe, runId, signedInAs, username, watchCsp } from './support.js'

// The lab's notice to the public health authority (#184, act 258/2000 Sb., § 41(1)) against the
// real API. seed_e2e records for "E2E lab" an invented notice made long ago for its workplace,
// covering risk groups up to 2. Staff record notices in the Django admin, so the permits screen
// reads them. A strain of risk group 3 is then refused at acceptance: the deposit stays in its
// check, so the test runs again on the same seed, each run with its own deposit (runId()).

const RUN = runId()
const BASIS = 'Seeded for the end-to-end tests (invented example).'

async function as(browser: Browser, user: string) {
  const context = await browser.newContext({ storageState: signedInAs(user), viewport: { width: 1280, height: 900 } })
  const page = await context.newPage()
  return { page, close: () => context.close() }
}

async function openLab(page: Page) {
  await page.goto('/labs')
  await page
    .getByRole('row', { name: /^E2E lab/ })
    .getByRole('link', { name: 'E2E lab', exact: true })
    .click()
  await expect(page.getByRole('heading', { level: 1, name: 'E2E lab' })).toBeVisible()
}

test("a manager reads the notice to the public health authority of the lab's workplace", async ({ browser }) => {
  const { page, close } = await as(browser, username)
  const violations = await watchCsp(page)
  await openLab(page)
  await page.getByRole('navigation', { name: 'Lab sections' }).getByRole('link', { name: 'Permits', exact: true }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Permits of E2E lab' })).toBeFocused()
  const notices = page.getByRole('list', { name: 'Notices to the public health authority' })
  const notice = notices.getByRole('listitem').filter({ hasText: 'KHS/E2E/2026/0001 (invented example)' })
  await expect(notice).toContainText('In force')
  await expect(notice).toContainText('E2E workplace, notified on 2026-01-05, up to risk group 2. Strains up to risk group 2 are used from 2026-02-04.')
  expect(await axe(page, 'main')).toEqual([])
  expect(violations()).toEqual([])
  await close()
})

test('a strain of a risk group the lab has not notified is refused at acceptance, and the deposit stays in its check', async ({ browser }) => {
  const { page, close } = await as(browser, username)
  await openLab(page)
  const name = `Bacillus subtilis of an unnotified group ${RUN}`
  // The deposit through the API in the page's own session: intake has its own tests.
  const deposit = await page.evaluate(async (asReceived) => {
    await fetch('/api/v1/auth/csrf/')
    const token = decodeURIComponent(/(?:^|; )(?:__Host-)?csrftoken=([^;]+)/.exec(document.cookie)?.[1] ?? '')
    const lab = location.pathname.split('/')[2] ?? ''
    const headers = { 'Content-Type': 'application/json', 'X-CSRFToken': token }
    const depositors: { results: { public_id: string }[] } = await (await fetch(`/api/v1/labs/${lab}/depositors/?search=E2E`)).json()
    const uses = [
      'research_noncommercial',
      'research_commercial',
      'teaching',
      'diagnostics',
      'production',
      'reference_qc',
      'patent_deposit_related',
      'redistribution',
    ]
    const body = {
      depositor: depositors.results[0]?.public_id,
      received_on: new Date().toLocaleDateString('sv', { timeZone: 'Europe/Prague' }),
      condition: 'intact',
      name_as_received: asReceived,
      sent_from: 'CZ',
      stated_restrictions: [],
      terms: { mta: null, abs_scope: 'unknown', uses: uses.map((use) => ({ use, decision: 'on_request' })) },
    }
    const created: { public_id: string } = await (await fetch(`/api/v1/labs/${lab}/deposits/`, { method: 'POST', headers, body: JSON.stringify(body) })).json()
    await fetch(`/api/v1/labs/${lab}/deposits/${created.public_id}/start-check/`, { method: 'POST', headers })
    return { lab, id: created.public_id }
  }, name)
  await page.goto(`/labs/${deposit.lab}/deposits/${deposit.id}`)
  const form = page.getByRole('form', { name: 'Accept the deposit' })
  const taxon = form.getByRole('combobox', { name: 'Taxon' })
  await taxon.fill('subtilis')
  await expect(page.getByRole('option', { name: /Bacillus subtilis/ })).toBeVisible()
  await taxon.press('ArrowDown')
  await taxon.press('Enter')
  await expect(taxon).toHaveValue(/^Bacillus subtilis/)
  await form.getByRole('textbox', { name: 'Identification method' }).fill('MALDI-TOF MS')
  const group = form.getByRole('combobox', { name: 'Risk group' })
  await group.selectOption('3')
  await form.getByRole('textbox', { name: 'Risk group basis' }).fill(BASIS)
  await form.getByRole('button', { name: 'Accept and add the strain' }).click()
  await expect(group).toHaveAttribute('aria-invalid', 'true')
  await expect(group).toHaveAccessibleDescription(
    /No notice of this lab to the public health authority, made at least 30 days ago, covers this risk group\. Staff record the notice; until 30 days after it, a strain of this group cannot be added\.$/,
  )
  await expect(group).toBeFocused()
  await page.reload()
  await expect(page.getByText('Status: Checking.')).toBeVisible()
  await close()
})
