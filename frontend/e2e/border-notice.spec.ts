import { expect, test } from '@playwright/test'
import { riskGroupBasis, runId, signedInAs, username, watchCsp } from './support.js'

// #172, act 281/2002 Sb., § 14(5), § 17b(1): a RAT deposited from abroad owes a notice to SÚJB
// within 5 days after it came. The lab's manager receives a Clostridium perfringens strain sent
// from Austria (made through the API with e2e-user's session, the strain this run's own by a
// run-unique name), finds the notice owed on Home with its last day, opens the deposit and
// records the day and the reference there; then it waits no more.

const RUN = runId()
const NAME = `Clostridium perfringens from Austria ${RUN}`

test('a manager finds the notice to SÚJB a RAT from abroad owes on Home and records it on the deposit', async ({ browser }) => {
  const context = await browser.newContext({ storageState: signedInAs(username) })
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
        const created: { public_id: string } = await response.json()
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
        sent_from: 'AT',
        stated_restrictions: [],
        condition: 'intact',
        name_as_received: name,
        terms: { mta: null, abs_scope: 'unknown', uses: uses.map((use) => ({ use, decision: 'on_request' })) },
      })
      await send(`deposits/${deposit.public_id}/start-check/`, {})
      const taxa = await read<{ results: { public_id: string; name: string }[] }>('/api/v1/taxa/?search=perfringens')
      await send(`deposits/${deposit.public_id}/accept/`, {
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
      const last = new Date(`${today}T12:00:00Z`)
      last.setUTCDate(last.getUTCDate() + 5)
      return { lab, deposit: deposit.public_id, today, last: last.toISOString().slice(0, 10) }
    },
    { name: NAME, basis: riskGroupBasis },
  )

  // Home lists the notice owed with its last day, and opens the deposit.
  await page.goto('/')
  const owed = page.getByRole('region', { name: /^Border crossings to notify to SÚJB/ })
  const item = owed.getByRole('listitem').filter({ hasText: NAME })
  await expect(item).toContainText(`Came from AT on ${made.today}: notify SÚJB by ${made.last}`)
  await item.getByRole('link', { name: NAME, exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`/labs/${made.lab}/deposits/${made.deposit}`))

  const section = page.getByRole('region', { name: 'Border crossing' })
  await expect(section).toContainText(`Owed: the notice to SÚJB that the material came from Austria, by ${made.last}`)
  await section.getByRole('button', { name: 'Record the notice to SÚJB' }).click()
  const record = page.getByRole('dialog', { name: 'Record the notice to SÚJB' })
  await record.getByRole('textbox', { name: 'Reference' }).fill(`SUJB-${RUN}/2026 (invented example)`)
  await record.getByRole('button', { name: 'Record the notice' }).click()
  await expect(record).toBeHidden()
  await expect(section).toContainText(`SÚJB was told on ${made.today}, reference SUJB-${RUN}/2026 (invented example)`)
  await expect(section.getByRole('button')).toHaveCount(0)

  // Recorded: it waits no more.
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 2, name: /^Waiting for you/ })).toBeVisible()
  await expect(page.getByRole('link', { name: NAME, exact: true })).toHaveCount(0)
  expect(violations()).toEqual([])
  await context.close()
})
