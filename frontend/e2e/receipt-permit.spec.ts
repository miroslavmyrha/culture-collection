import { type Browser, expect, type Page, test } from '@playwright/test'
import { axe, runId, signedInAs, username, watchCsp } from './support.js'

// The lab's permit at the receipt of a deposit (#455) against the real API. seed_e2e gives "E2E solo
// lab", whose one member is the e2e user (its manager), a valid invented SÚJB permit for VRAT that
// covers one agent, Vibrio cholerae (annex-1 I.II 20 of decree 474/2002 Sb.), no permit for
// quarantine pests, and the depositor "E2E Depositor". Nothing is deleted, so each test names its
// deposit by the run and finds only its own.

const RUN = runId()

async function receiveForm(browser: Browser) {
  const context = await browser.newContext({ storageState: signedInAs(username), viewport: { width: 1280, height: 900 } })
  const page = await context.newPage()
  await page.goto('/labs')
  await page
    .getByRole('row', { name: /E2E solo lab/ })
    .getByRole('link', { name: 'E2E solo lab' })
    .click()
  await expect(page.getByRole('heading', { level: 1, name: 'E2E solo lab' })).toBeVisible()
  const lab = new URL(page.url()).pathname
  await page.goto(`${lab}/deposits/new`)
  const form = page.getByRole('form', { name: 'Receive a deposit' })
  await expect(form).toBeVisible()
  return { page, form, lab, close: () => context.close() }
}

/** Everything the form asks but what the depositor states. */
async function fill(page: Page, name: string) {
  const form = page.getByRole('form', { name: 'Receive a deposit' })
  const depositor = form.getByRole('combobox', { name: 'Depositor' })
  await depositor.fill('E2E Dep')
  await expect(page.getByRole('option', { name: /E2E Depositor/ })).toBeVisible()
  await depositor.press('ArrowDown')
  await depositor.press('Enter')
  await expect(depositor).toHaveValue('E2E Depositor, Example University')
  await form.getByRole('combobox', { name: 'Sent from' }).selectOption('CZ')
  await form.getByRole('textbox', { name: 'Name as received' }).fill(name)
  const uses = form.getByRole('group', { name: 'Uses' }).getByRole('combobox')
  await expect(uses).toHaveCount(8)
  for (const use of await uses.all()) await use.selectOption('on_request')
  await form.getByRole('combobox', { name: 'ABS scope' }).selectOption('unknown')
}

/** How many deposits of this name the lab holds, as the list's API counts them. */
const received = (page: Page, lab: string, name: string) =>
  page.evaluate(
    async (url) => {
      const body: { count: number } = await (await fetch(url)).json()
      return body.count
    },
    `/api/v1${lab}/deposits/?search=${encodeURIComponent(name)}`,
  )

test('a VRAT the lab permit covers is received, and the check starts from what the depositor stated', async ({ browser }) => {
  const { page, form, close } = await receiveForm(browser)
  const violations = await watchCsp(page)
  const name = `Vibrio cholerae stated ${RUN}`
  await fill(page, name)
  await form.getByRole('combobox', { name: 'VRAT or quarantine pest' }).selectOption('cz_vrat')
  await form.getByRole('textbox', { name: 'VRAT list entry' }).fill('annex-1 I.II 20')
  expect(await axe(page, 'main')).toEqual([])
  await form.getByRole('button', { name: 'Record the deposit' }).click()

  await expect(page.getByRole('heading', { level: 1, name: `Deposit ${name}` })).toBeVisible()
  await expect(page.getByText(/^Highly risky agent \(VRAT\): annex-1 I\.II 20 \S/)).toBeVisible()
  await page.getByRole('button', { name: 'Start checking' }).click()
  const restriction = page.getByRole('form', { name: 'Accept the deposit' }).getByRole('group', { name: 'Restriction 1' })
  await expect(restriction.getByRole('combobox', { name: 'Kind' })).toHaveValue('cz_vrat')
  await expect(restriction.getByRole('textbox', { name: 'List entry' })).toHaveValue('annex-1 I.II 20')
  expect(await axe(page, 'main')).toEqual([])
  expect(violations()).toEqual([])
  await close()
})

test('a VRAT the lab permit does not cover is refused at the receipt on its entry, and nothing is recorded', async ({ browser }) => {
  const { page, form, lab, close } = await receiveForm(browser)
  const name = `Brucella abortus stated ${RUN}`
  await fill(page, name)
  await form.getByRole('combobox', { name: 'VRAT or quarantine pest' }).selectOption('cz_vrat')
  const entry = form.getByRole('textbox', { name: 'VRAT list entry' })
  await entry.fill('annex-1 I.II 2')
  await form.getByRole('button', { name: 'Record the deposit' }).click()
  await expect(entry).toHaveAttribute('aria-invalid', 'true')
  await expect(entry).toHaveAccessibleDescription(/No valid SÚJB permit of this lab covers this agent\./)
  await expect(entry).toBeFocused()
  expect(await received(page, lab, name)).toBe(0)
  await close()
})

test('a quarantine pest is refused at the receipt while the lab holds no ÚKZÚZ permit, and nothing is recorded', async ({ browser }) => {
  const { page, form, lab, close } = await receiveForm(browser)
  const name = `Fusarium circinatum stated ${RUN}`
  await fill(page, name)
  const states = form.getByRole('combobox', { name: 'VRAT or quarantine pest' })
  await states.selectOption('quarantine_pest')
  await form.getByRole('textbox', { name: 'Quarantine pest list entry' }).fill('B.2.2')
  await form.getByRole('button', { name: 'Record the deposit' }).click()
  await expect(states).toHaveAttribute('aria-invalid', 'true')
  await expect(states).toHaveAccessibleDescription(/no valid ÚKZÚZ permit for quarantine pests/)
  await expect(states).toBeFocused()
  expect(await received(page, lab, name)).toBe(0)
  await close()
})
