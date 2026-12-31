import { type Browser, expect, type Page, test } from '@playwright/test'
import { axe, runId, signedInAs, username, watchCsp } from './support.js'

// The lab's notice to SÚJB of the RAT it handles (#181) against the real API. seed_e2e records for
// "E2E lab" an invented notice made long ago for its workplace, naming Clostridium tetani
// (annex-2 I.II 3) and Clostridium perfringens (annex-2 I.II 2) of decree 474/2002 Sb. Staff record
// notices in the Django admin, so the permits screen reads them. A strain with a RAT the notice
// does not name (annex-2 I.I 1) is then refused at acceptance: the deposit stays in its check, so
// the test runs again on the same seed, each run with its own deposit (runId()).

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

test('a manager reads the notice to SÚJB of the RAT the lab handles at its workplace', async ({ browser }) => {
  const { page, close } = await as(browser, username)
  const violations = await watchCsp(page)
  await openLab(page)
  await page.getByRole('navigation', { name: 'Lab sections' }).getByRole('link', { name: 'Permits', exact: true }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Permits of E2E lab' })).toBeFocused()
  const notices = page.getByRole('list', { name: 'Notices of RAT to SÚJB' })
  const notice = notices.getByRole('listitem').filter({ hasText: 'SÚJB/RAT/2026/0042 (invented example)' })
  await expect(notice).toContainText('In force')
  await expect(notice).toContainText('E2E workplace, notified on 2026-01-05. Its agents are handled from 2026-01-19.')
  await expect(notice).toContainText(/Covers: annex-2 I\.II 3 .*; annex-2 I\.II 2 /)
  await expect(page.getByText('No workplace of the lab is designated a reference or diagnostic laboratory.')).toBeVisible()
  expect(await axe(page, 'main')).toEqual([])
  expect(violations()).toEqual([])
  await close()
})

test('a RAT the lab has not notified to SÚJB is refused at acceptance, and the deposit stays in its check', async ({ browser }) => {
  const { page, close } = await as(browser, username)
  await openLab(page)
  const name = `Bacillus subtilis with an unnotified RAT ${RUN}`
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
  await form.getByRole('combobox', { name: 'Risk group' }).selectOption('2')
  await form.getByRole('textbox', { name: 'Risk group basis' }).fill(BASIS)
  await form.getByRole('button', { name: 'Add a restriction' }).click()
  const restriction = form.getByRole('group', { name: 'Restriction 1' })
  await restriction.getByRole('combobox', { name: 'Kind' }).selectOption('cz_rat')
  const entry = restriction.getByRole('textbox', { name: 'List entry' })
  await entry.fill('annex-2 I.I 1')
  await form.getByRole('button', { name: 'Accept and add the strain' }).click()
  await expect(entry).toHaveAttribute('aria-invalid', 'true')
  await expect(entry).toHaveAccessibleDescription(
    /No notice of this lab to SÚJB, made at least 14 days ago, covers this agent\. Staff record the notice; until 14 days after it, the strain cannot be added with it\.$/,
  )
  await expect(entry).toBeFocused()
  await page.reload()
  await expect(page.getByText('Status: Checking.')).toBeVisible()
  await close()
})
