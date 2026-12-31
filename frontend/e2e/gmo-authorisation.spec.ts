import { type Browser, expect, type Page, test } from '@playwright/test'
import { axe, e2eGmo, runId, signedInAs, username, watchCsp } from './support.js'

// The lab's authorisation for contained use of GMOs (#182) against the real API. seed_e2e records
// for "E2E lab" an invented notification of category 1, filed on 2026-01-05 for its workplace,
// naming one GMO (support.e2eGmo). Staff record authorisations in the Django admin, so the permits
// screen reads them. The strain picks the GMO from the lab's list; given a category above the one
// the notification names, it is refused at acceptance: the deposit stays in its check, so the
// test runs again on the same seed, each run with its own deposit (runId()).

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

test('a manager reads the authorisation for contained use of the GMOs the lab handles at its workplace', async ({ browser }) => {
  const { page, close } = await as(browser, username)
  const violations = await watchCsp(page)
  await openLab(page)
  await page.getByRole('navigation', { name: 'Lab sections' }).getByRole('link', { name: 'Permits', exact: true }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Permits of E2E lab' })).toBeFocused()
  const authorisations = page.getByRole('list', { name: 'Authorisations for contained use of GMOs' })
  const notified = authorisations.getByRole('listitem').filter({ hasText: 'MŽP/GMO/2026/0042 (invented example)' })
  await expect(notified).toContainText('In force')
  await expect(notified).toContainText('Notification of risk category 1, E2E workplace, filed on 2026-01-05. It covers its GMOs from 2026-01-05.')
  await expect(notified).toContainText(`Covers: ${e2eGmo}, category 1.`)
  expect(await axe(page, 'main')).toEqual([])
  expect(violations()).toEqual([])
  await close()
})

test('a GMO above the category its authorisation names is refused at acceptance, and the deposit stays in its check', async ({ browser }) => {
  const { page, close } = await as(browser, username)
  await openLab(page)
  const name = `Bacillus subtilis with a GMO above its category ${RUN}`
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
  await restriction.getByRole('combobox', { name: 'Kind' }).selectOption('gmo')
  // #182: the GMO is picked from the lab's list; the lab's notification names it of category 1.
  const entry = restriction.getByRole('combobox', { name: 'GMO' })
  await expect(entry.getByRole('option', { name: e2eGmo })).toBeAttached()
  await entry.selectOption({ label: e2eGmo })
  await restriction.getByRole('combobox', { name: 'Contained use category' }).selectOption('2')
  await form.getByRole('button', { name: 'Accept and add the strain' }).click()
  await expect(entry).toHaveAttribute('aria-invalid', 'true')
  await expect(entry).toHaveAccessibleDescription(
    /No authorisation of this lab for contained use names this GMO of its category and covers it today\. Staff record the notification or permit; a category 2 notification covers its GMOs from its 45th day\.$/,
  )
  await expect(entry).toBeFocused()
  await page.reload()
  await expect(page.getByText('Status: Checking.')).toBeVisible()
  await close()
})
