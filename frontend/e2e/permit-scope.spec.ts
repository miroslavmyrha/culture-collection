import { type Browser, expect, type Page, test } from '@playwright/test'
import { axe, runId, signedInAs, username, watchCsp } from './support.js'

// What a lab permit covers (#170) against the real API. seed_e2e gives "E2E solo lab", whose one
// member is the e2e user (its manager), an invented SÚJB permit for VRAT, valid, that covers one
// agent: Vibrio cholerae (annex-1 I.II 20 of decree 474/2002 Sb.), ten ampoules at one time. Staff
// record a permit's agents in the Django admin, so the screen reads them. A Brucella abortus
// strain (annex-1 I.II 2) is then refused at acceptance for want of cover: the deposit stays in
// its check, so the test runs again on the same seed, each run with its own deposit (runId()).

const RUN = runId()
const BASIS = 'Seeded for the end-to-end tests (invented example).'

async function as(browser: Browser, user: string) {
  const context = await browser.newContext({ storageState: signedInAs(user), viewport: { width: 1280, height: 900 } })
  const page = await context.newPage()
  return { page, close: () => context.close() }
}

async function openSoloLab(page: Page) {
  await page.goto('/labs')
  await page
    .getByRole('row', { name: /E2E solo lab/ })
    .getByRole('link', { name: 'E2E solo lab' })
    .click()
  await expect(page.getByRole('heading', { level: 1, name: 'E2E solo lab' })).toBeVisible()
}

test('a manager reads the agents a lab permit covers and the most of each the lab may hold', async ({ browser }) => {
  const { page, close } = await as(browser, username)
  const violations = await watchCsp(page)
  await openSoloLab(page)
  await page.getByRole('navigation', { name: 'Lab sections' }).getByRole('link', { name: 'Permits', exact: true }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Permits of E2E solo lab' })).toBeFocused()
  const row = page.getByRole('table', { name: 'Permits', exact: true }).getByRole('row', { name: /SÚJB\/DEV\/E2E\/2/ })
  await expect(row).toContainText('Valid')
  const agents = row.getByRole('list', { name: 'Agents of SÚJB/DEV/E2E/2 (invented example)' })
  await expect(agents.getByRole('listitem')).toHaveText([
    /^annex-1 I\.II 20 .*: at most 10 ampule held at one time, counted against the vials the lab holds\.$/,
  ])
  expect(await axe(page, 'main')).toEqual([])
  expect(violations()).toEqual([])
  await close()
})

test('a VRAT strain whose agent the lab permit does not cover is refused at acceptance, and the deposit stays in its check', async ({ browser }) => {
  const { page, close } = await as(browser, username)
  await openSoloLab(page)
  const name = `Brucella abortus outside the permit ${RUN}`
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
  await taxon.fill('abortus')
  await expect(page.getByRole('option', { name: /Brucella abortus/ })).toBeVisible()
  await taxon.press('ArrowDown')
  await taxon.press('Enter')
  await expect(taxon).toHaveValue(/^Brucella abortus/)
  await form.getByRole('textbox', { name: 'Identification method' }).fill('MALDI-TOF MS')
  await form.getByRole('combobox', { name: 'Risk group' }).selectOption('2')
  await form.getByRole('textbox', { name: 'Risk group basis' }).fill(BASIS)
  await form.getByRole('button', { name: 'Add a restriction' }).click()
  const restriction = form.getByRole('group', { name: 'Restriction 1' })
  await restriction.getByRole('combobox', { name: 'Kind' }).selectOption('cz_vrat')
  const entry = restriction.getByRole('textbox', { name: 'List entry' })
  await entry.fill('annex-1 I.II 2')
  await form.getByRole('button', { name: 'Accept and add the strain' }).click()
  await expect(entry).toHaveAttribute('aria-invalid', 'true')
  await expect(entry).toHaveAccessibleDescription(
    /No valid SÚJB permit of this lab covers this agent\. A permit covers the agents staff recorded with it; until one covers this entry, the strain cannot be added with it\.$/,
  )
  await expect(entry).toBeFocused()
  await page.reload()
  await expect(page.getByText('Status: Checking.')).toBeVisible()
  await close()
})
