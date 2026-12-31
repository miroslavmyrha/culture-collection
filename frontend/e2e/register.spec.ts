import { expect, test } from '@playwright/test'
import { axe, riskGroupBasis, runId, signedInAs, totp, totpSecret, watchCsp } from './support.js'

// The VRAT and RAT register (#171) against the real API. seed_e2e gives "E2E lab" one workplace
// and makes e2e-curator its register keeper. The curator accepts a Clostridium perfringens strain
// (a RAT of decree 474/2002 Sb., annex 2) and preserves two vials through the API: the app writes
// the receipt on the agent's sheet itself. The curator then confirms the second factor again and
// signs every line the sheet holds unsigned, in order. Strains are never deleted and the sheet is
// the agent's, so each run adds its own strain and signs whatever waits (runId()).

const RUN = runId()
const NAME = `Clostridium perfringens register ${RUN}`

test('a movement writes its line on the agent sheet, and the register keeper signs it', async ({ browser }) => {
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

  await page.goto(`/labs/${made.lab}`)
  await page.getByRole('navigation', { name: 'Lab sections' }).getByRole('link', { name: 'Register', exact: true }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Register of E2E lab' })).toBeFocused()
  const sheets = page.getByRole('table', { name: 'Register sheets' })
  const row = sheets.getByRole('row').filter({ hasText: 'RAT' }).filter({ hasText: 'E2E workplace' }).filter({ hasText: 'perfringens' }).first()
  await row.getByRole('link').click()
  const lines = page.getByRole('table', { name: 'Register lines' })
  await expect(lines.getByRole('row').filter({ hasText: `Preserved as batch 1 of passage 0` }).last()).toContainText('Receipt')
  expect(await axe(page, 'main')).toEqual([])

  // Sign what waits, in order: earlier runs and other specs write on this sheet too.
  const sign = page.getByRole('button', { name: /^Sign line \d+$/ })
  const done = page.getByText('Every line is signed.')
  await expect(sign.or(done)).toBeVisible()
  while (await sign.isVisible()) {
    const label = (await sign.textContent()) ?? ''
    await sign.click()
    const dialog = page.getByRole('dialog', { name: label })
    await dialog.getByRole('button', { name: 'Sign', exact: true }).click()
    await expect(dialog).toBeHidden()
    await expect(page.getByRole('button', { name: label, exact: true })).toBeHidden()
    // The next line's button, or none: the lines read again after each signature.
    await expect(sign.or(done)).toBeVisible()
  }
  await expect(page.getByText('Every line is signed.')).toBeVisible()
  await expect(lines.getByRole('row').last()).toContainText('Klára (invented) Příkladná,') // the signer's kept name (#351)
  expect(violations()).toEqual([])
  await context.close()
})
