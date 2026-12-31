import { expect, test } from '@playwright/test'
import { axe, riskGroupBasis, runId, signedInAs, totp, totpSecret, watchCsp } from './support.js'

// The register book (#355) against the real API. seed_e2e gives "E2E lab" one workplace and makes
// e2e-curator its register keeper and the representative of its statutory body. The curator
// accepts a RAT strain and preserves vials, so the RAT book of the workplace exists; then, with
// the second factor fresh, records the book's opening page, signs it as a designated person and
// for the statutory body (each once per book: a later run sees them signed), and reads the opening
// page, the registered agents and the export link. Strains are never deleted, so each
// run adds its own (runId()); the opening page may be rewritten while the book is open.

const RUN = runId()
const NAME = `Clostridium perfringens book ${RUN}`

test('a register keeper records and signs the opening page of the workplace RAT book, also for the statutory body', async ({ browser }) => {
  const context = await browser.newContext({ storageState: signedInAs('e2e-curator'), viewport: { width: 1280, height: 900 } })
  const page = await context.newPage()
  const violations = await watchCsp(page)
  await page.goto('/labs')
  await page
    .getByRole('row', { name: /E2E lab/ })
    .getByRole('link', { name: 'E2E lab' })
    .click()
  await expect(page.getByRole('heading', { level: 1, name: 'E2E lab' })).toBeVisible()

  const made = await page.evaluate(
    async ({ name, basis }) => {
      await fetch('/api/v1/auth/csrf/')
      const token = decodeURIComponent(/(?:^|; )(?:__Host-)?csrftoken=([^;]+)/.exec(document.cookie)?.[1] ?? '')
      const lab = location.pathname.split('/')[2] ?? ''
      const headers = { 'Content-Type': 'application/json', 'X-CSRFToken': token }
      const send = async (path: string, body: unknown) => {
        const response = await fetch(`/api/v1/labs/${lab}/${path}`, { method: 'POST', headers, body: JSON.stringify(body) })
        if (!response.ok) throw new Error(`${path}: ${response.status} ${await response.text()}`)
        const created: { public_id: string; strain?: { public_id: string } | null } = await response.json()
        return created
      }
      const read = async <T>(url: string): Promise<T> => {
        const body: T = await (await fetch(url, { headers })).json()
        return body
      }
      const today = new Date().toLocaleDateString('sv', { timeZone: 'Europe/Prague' })
      const depositors = await read<{ results: { public_id: string }[] }>(`/api/v1/labs/${lab}/depositors/?search=E2E`)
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
      const deposit = await send('deposits/', {
        depositor: depositors.results[0]?.public_id,
        received_on: today,
        condition: 'intact',
        name_as_received: name,
        sent_from: 'CZ',
        stated_restrictions: [],
        terms: { mta: null, abs_scope: 'unknown', uses: uses.map((use) => ({ use, decision: 'on_request' })) },
      })
      await send(`deposits/${deposit.public_id}/start-check/`, {})
      const taxa = await read<{ results: { public_id: string; name: string }[] }>('/api/v1/taxa/?search=perfringens')
      const accepted = await send(`deposits/${deposit.public_id}/accept/`, {
        taxon: taxa.results.find((t) => t.name === 'Clostridium perfringens')?.public_id,
        identified_on: today,
        identification_method: 'MALDI-TOF MS',
        risk_group: 2,
        risk_group_basis: basis,
        animal_pathogenicity: 'unknown',
        plant_pathogenicity: 'unknown',
        isolation_source: '',
        country_of_origin: '',
        isolation_date: '',
        restrictions: [{ kind: 'cz_rat', reference: 'annex-2 I.II 2', act: '' }],
      })
      const strain = accepted.strain?.public_id ?? ''
      const passages = await read<{ results: { public_id: string }[] }>(`/api/v1/labs/${lab}/passages/?strain=${strain}`)
      await send('batches/', {
        passage: passages.results[0]?.public_id,
        method: 'cryo_minus80',
        purpose: 'seed',
        cryoprotectant: '10 % glycerol',
        preserved_on: today,
        vial_count: 2,
      })
      return { lab }
    },
    { name: NAME, basis: riskGroupBasis },
  )

  // Signing is a signature: the second factor again. The next step's code, which the window
  // takes and which this user has not used (a code is taken once).
  await page.goto('/account/security')
  const code = page.getByLabel('Code from your authenticator app')
  const fresh = page.getByRole('button', { name: 'New recovery codes' })
  await expect(code.or(fresh)).toBeVisible()
  // Signed in a while ago the page asks the factor again; just signed in, it is fresh still.
  if (await code.isVisible()) {
    await code.fill(totp(totpSecret, Date.now() + 30_000))
    await page.getByRole('button', { name: 'Continue' }).click()
    await expect(fresh).toBeVisible()
  }

  await page.goto(`/labs/${made.lab}/register`)
  await expect(page.getByRole('heading', { level: 1, name: 'Register of E2E lab' })).toBeVisible()
  const books = page.getByRole('table', { name: 'Register books' })
  const open = books
    .getByRole('row')
    .filter({ hasText: 'E2E workplace' })
    .filter({ hasText: /^RAT \d+/ })
    .filter({ hasText: /Open/ })
    .first()
  await open.getByRole('link').click()
  await expect(page.getByRole('heading', { level: 2, name: /RAT register book \d+ at E2E workplace/ })).toBeVisible()

  await page.getByRole('button', { name: 'Record the opening page' }).click()
  const opening = page.getByRole('dialog', { name: 'Record the opening page' })
  await opening.getByLabel('Holder (name)').fill(`Example Institute (invented) ${RUN}`)
  await opening.getByLabel('Seat').fill('Vzorová 12, 602 00 Brno')
  await opening.getByLabel('IČO').fill('00000001')
  await opening.getByRole('button', { name: 'Record the opening page' }).click()
  await expect(opening).toBeHidden()
  const page1 = page.getByRole('region', { name: 'Opening page' })
  await expect(page1).toContainText(`Example Institute (invented) ${RUN}`)

  // A designated person signs once per book: an earlier run may have signed this one.
  const sign = page.getByRole('button', { name: 'Sign as a designated person' })
  if (await sign.isVisible()) {
    await sign.click()
    const dialog = page.getByRole('dialog', { name: 'Sign the opening page' })
    await dialog.getByLabel('Your permanent address').fill('Dlouhá 1, 602 00 Brno')
    await dialog.getByRole('button', { name: 'Sign', exact: true }).click()
    await expect(dialog).toBeHidden()
  }
  await expect(sign).toBeHidden()
  await expect(page.getByRole('list', { name: 'Designated persons' })).toContainText('Klára (invented) Příkladná, Dlouhá 1, 602 00 Brno')
  // The statutory body signs once per book as well.
  const statutory = page.getByRole('button', { name: 'Sign for the statutory body' })
  if (await statutory.isVisible()) {
    await statutory.click()
    const dialog = page.getByRole('dialog', { name: 'Sign for the statutory body' })
    await dialog.getByLabel('Your permanent address').fill('Příkladná 3, 602 00 Brno')
    await dialog.getByRole('button', { name: 'Sign', exact: true }).click()
    await expect(dialog).toBeHidden()
  }
  await expect(statutory).toBeHidden()
  await expect(page1).toContainText('Klára (invented) Příkladná, Příkladná 3, 602 00 Brno, signed')
  await expect(page.getByRole('list', { name: 'Registered agents' })).toContainText('perfringens')
  await expect(page.getByRole('link', { name: 'Export the whole book (CSV)' })).toBeVisible()
  expect(await axe(page, 'main')).toEqual([])
  expect(violations()).toEqual([])
  await context.close()
})
