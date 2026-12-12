import { expect, type Page, test } from '@playwright/test'
import { axe, runId, signedInAs, username, watchCsp } from './support.js'

// #330, act 281/2002 Sb., § 14a(6): everyone with access to a highly risky agent (VRAT) is trained
// every year. The manager (e2e-user) is refused putting e2e-curator on the VRAT access list for
// want of a training, records one, puts the curator on the list of E2E workplace (#329), ends the
// access and withdraws the training as recorded in error. Only e2e-curator's entries and trainings
// change: vrat-access.spec.ts works on e2e-technician, and a11y.spec.ts reads both lists cut to its
// own user, so the three may run side by side. No e2e spec handles a VRAT strain (seed_e2e's E2E
// lab holds only an ended permit), so the curator's access touches no other spec.

test.use({ storageState: signedInAs(username), viewport: { width: 1280, height: 900 } })

const RUN = runId()
const PERSON = 'e2e-curator'
const prague = (date: Date) => date.toLocaleDateString('sv', { timeZone: 'Europe/Prague' })

/** The last day a training of `day` counts: the same date a year later, 29 February to 28 (#330). */
function countsThrough(day: string) {
  const [year = '', month = '', date = ''] = day.split('-')
  return `${Number(year) + 1}-${month}-${month === '02' && date === '29' ? '28' : date}`
}

async function openLab(page: Page) {
  await page.goto('/labs')
  await page
    .getByRole('row', { name: /E2E lab/ })
    .getByRole('link', { name: 'E2E lab' })
    .click()
  await expect(page.getByRole('heading', { level: 1, name: 'E2E lab' })).toBeVisible()
}

/** A run that failed half way may have left the person on the list or trained: undo both first. */
async function untrained(page: Page, person: string) {
  await page.evaluate(async (who) => {
    await fetch('/api/v1/auth/csrf/')
    const token = decodeURIComponent(/(?:^|; )(?:__Host-)?csrftoken=([^;]+)/.exec(document.cookie)?.[1] ?? '')
    const lab = location.pathname.split('/')[2] ?? ''
    const headers = { 'Content-Type': 'application/json', 'X-CSRFToken': token }
    const post = async (path: string) => {
      const response = await fetch(`/api/v1/labs/${lab}/${path}`, {
        method: 'POST',
        headers,
        body: JSON.stringify({ reason: 'Reset before an end to end run.' }),
      })
      if (!response.ok) throw new Error(`${path}: ${response.status}`)
    }
    const entries: { public_id: string; username: string; ended_at: string | null }[] = await (
      await fetch(`/api/v1/labs/${lab}/vrat-access/`, { headers })
    ).json()
    for (const entry of entries.filter((e) => e.username === who && e.ended_at === null)) await post(`vrat-access/${entry.public_id}/end/`)
    // Only VRAT trainings: the GMO training seed_e2e gives the curator (#354) is what
    // gmo-diary.spec.ts writes under.
    const trainings: { public_id: string; username: string; kind: string; withdrawn_at: string | null }[] = await (
      await fetch(`/api/v1/labs/${lab}/trainings/`, { headers })
    ).json()
    for (const training of trainings.filter((t) => t.username === who && t.kind === 'vrat_security' && t.withdrawn_at === null))
      await post(`trainings/${training.public_id}/withdraw/`)
  }, person)
}

test('a member goes on the VRAT access list of a workplace only with a security training from the last year', async ({ page }) => {
  const violations = await watchCsp(page)
  await openLab(page)
  await untrained(page, PERSON)
  await page.reload()
  const access = page.getByRole('region', { name: 'VRAT access list' })
  const put = access.getByRole('form', { name: 'Put a member on the VRAT access list' })

  // No training: refused on the field, with what to do.
  await put.getByRole('textbox', { name: 'Username' }).fill(PERSON)
  await put.getByRole('combobox', { name: 'Workplace' }).selectOption({ label: 'E2E workplace' })
  await put.getByRole('textbox', { name: 'Reason' }).fill(`Handles the suite's VRAT (${RUN}).`)
  await put.getByRole('button', { name: 'Put on the list' }).click()
  await expect(put.getByRole('textbox', { name: 'Username' })).toHaveAccessibleDescription(
    'An active member of this lab This member has no VRAT security training from the last year: record it first',
  )

  // The training, recorded today: it counts through the same date next year.
  const trainings = page.getByRole('region', { name: 'Trainings' })
  const record = trainings.getByRole('form', { name: 'Record a training' })
  const today = prague(new Date())
  await record.getByRole('textbox', { name: 'Username' }).fill(PERSON)
  await expect(record.getByRole('combobox', { name: 'About' })).toHaveValue('vrat_security')
  await expect(record.getByLabel('Trained on')).toHaveValue(today)
  await record.getByRole('textbox', { name: 'Topic' }).fill(`Handling VRAT in the BSL-3 suite (${RUN})`)
  await record.getByRole('textbox', { name: 'Trainer' }).fill('E2E safety officer (invented example)')
  await record.getByRole('button', { name: 'Record the training' }).click()
  await expect(record.getByText(`Recorded a training of ${PERSON}.`)).toBeVisible()
  const row = trainings.getByRole('table', { name: "Trainings of the lab's people" }).getByRole('row', { name: new RegExp(`\\(${RUN}\\)`) })
  await expect(row).toContainText('Security of highly risky agents (VRAT)')
  await expect(row).toContainText(today)
  await expect(row).toContainText(countsThrough(today))
  await expect(row).toContainText('E2E safety officer (invented example)')
  expect(await axe(page, 'main')).toEqual([])

  // Now the same entry goes on the list of the workplace.
  await put.getByRole('button', { name: 'Put on the list' }).click()
  await expect(put.getByText(`Put ${PERSON} on the VRAT access list.`)).toBeVisible()
  const entry = access.getByRole('table', { name: 'People with VRAT access' }).getByRole('row', { name: new RegExp(`^E2E workplace ${PERSON} `) })
  await expect(entry).toContainText('E2E workplace')
  await expect(entry).toContainText(`Handles the suite's VRAT (${RUN}).`)

  // Off the list, then the training withdrawn as recorded in error: it stays with the reason.
  await access.getByRole('button', { name: `End VRAT access of ${PERSON}` }).click()
  const end = page.getByRole('dialog', { name: `End VRAT access of ${PERSON}` })
  await end.getByRole('textbox', { name: 'Reason' }).fill(`The run is over (${RUN}).`)
  await end.getByRole('button', { name: 'End access' }).click()
  await expect(end).toBeHidden()
  await row.getByRole('button', { name: `Withdraw the training of ${PERSON} on ${today}` }).click()
  const withdraw = page.getByRole('dialog', { name: `Withdraw the training of ${PERSON}` })
  await withdraw.getByRole('textbox', { name: 'Reason' }).fill(`Recorded for an end to end run (${RUN}).`)
  await withdraw.getByRole('button', { name: 'Withdraw' }).click()
  await expect(withdraw).toBeHidden()
  await expect(row).toContainText(`withdrawn: Recorded for an end to end run (${RUN}).`)
  await expect(row.getByRole('button')).toHaveCount(0)
  expect(await axe(page, 'main')).toEqual([])
  expect(violations()).toEqual([])
})
