import { type Page, expect, test } from '@playwright/test'
import {
  RUN,
  Walk,
  acceptedStrain,
  api,
  batchOf,
  field,
  labId,
  openLab,
  openWaiting,
  passAll,
  release,
  requestFor,
  rows,
  searchStrain,
  setupAs,
  supplyStrain,
} from './walk.js'

// A manager of Bacteriology and of Regulated agents (seed_dev): people, rights, the VRAT access
// list and the lab's legal texts. dev-no-lab is a user in no lab, reg-technician works in Regulated agents,
// reg-deputy is its second manager, who confirms a location grant reg-manager proposed (#267).
const BAC = 'Bacteriology'
const REG = 'Regulated agents'
const COLLEAGUE = 'dev-no-lab'
const manager = (id: string, task: string) => ({ id, role: 'manager' as const, task })

/** Puts the colleague into the lab with the role, or out of it (null), before a task. */
async function membership(page: Page, lab: string, username: string, role: string | null) {
  const member = rows(await api(page, lab, 'members/?limit=200')).find((m) => m.username === username)
  if (member !== undefined) await api(page, lab, `members/${field(member, 'public_id')}/`, undefined, 'DELETE')
  if (role !== null) await api(page, lab, 'members/', { username, role })
}

/** Takes the location grant of a member of Regulated agents away, and proposes it again when asked, before a task. */
async function grant(page: Page, lab: string, username: string, propose: boolean) {
  const current = rows(await api(page, lab, 'location-grants/')).find((g) => g.username === username)
  if (current !== undefined) await api(page, lab, `location-grants/${field(current, 'public_id')}/revoke/`, { reason: 'Reset before a walkthrough.' })
  if (!propose) return
  const member = rows(await api(page, lab, 'members/?limit=200')).find((m) => m.username === username)
  await api(page, lab, 'location-grants/', { member: field(member, 'public_id'), reason: 'Set up before a walkthrough.' })
}

/** A second manager confirms the member's proposed grant (#267), before a task. */
async function confirmGrant(page: Page, lab: string, username: string) {
  const current = rows(await api(page, lab, 'location-grants/')).find((g) => g.username === username)
  await api(page, lab, `location-grants/${field(current, 'public_id')}/confirm/`, { reason: 'Set up before a walkthrough.' })
}

/** Takes a member of Regulated agents off its VRAT access list (#167), before a task. */
async function offVratList(page: Page, lab: string, username: string) {
  const open = rows(await api(page, lab, 'vrat-access/')).filter((e) => e.username === username && e.ended_at === null)
  for (const entry of open) await api(page, lab, `vrat-access/${field(entry, 'public_id')}/end/`, { reason: 'Reset before a walkthrough.' })
}

async function prepare(
  browser: Parameters<typeof setupAs>[0],
  user: 'bac-manager' | 'reg-manager' | 'reg-deputy',
  lab: string,
  step: (page: Page, lab: string) => Promise<void>,
) {
  const setup = await setupAs(browser, user)
  await step(setup.page, await labId(setup.page, lab))
  await setup.close()
}

test('M1 add a new colleague as a technician', async ({ browser }, info) => {
  await prepare(browser, 'bac-manager', BAC, (page, lab) => membership(page, lab, COLLEAGUE, null))
  const w = await Walk.as(browser, info, 'bac-manager', manager('M1', 'Add a new colleague as a technician'))
  await w.start()
  await openLab(w, BAC)
  const form = w.page.getByRole('form', { name: 'Add a member' })
  await w.type(form.getByRole('textbox', { name: 'Username' }), COLLEAGUE)
  await w.choose(form.getByRole('combobox', { name: 'Role', exact: true }), 'Technician')
  await w.click(form.getByRole('button', { name: 'Add member' }))
  await expect(w.page.getByRole('table', { name: 'Members' }).getByRole('row', { name: new RegExp(`^${COLLEAGUE} .*Technician`) })).toBeVisible()
  w.note('The username must be known exactly: there is no search of users, and a new person needs an account from an administrator first')
  await w.done()
})

test('M2 promote a technician to curator', async ({ browser }, info) => {
  await prepare(browser, 'bac-manager', BAC, (page, lab) => membership(page, lab, COLLEAGUE, 'technician'))
  const w = await Walk.as(browser, info, 'bac-manager', manager('M2', 'Promote a technician to curator'))
  await w.start()
  await openLab(w, BAC)
  await w.click(w.page.getByRole('button', { name: `Change role of ${COLLEAGUE}` }))
  const dialog = w.page.getByRole('dialog', { name: `Change the role of ${COLLEAGUE}` })
  await w.choose(dialog.getByRole('combobox', { name: 'Role', exact: true }), 'Curator')
  await w.click(dialog.getByRole('button', { name: 'Save role' }))
  await expect(w.page.getByRole('table', { name: 'Members' }).getByRole('row', { name: new RegExp(`^${COLLEAGUE} .*Curator`) })).toBeVisible()
  await w.done()
})

test('M3 remove a member who left', async ({ browser }, info) => {
  await prepare(browser, 'bac-manager', BAC, (page, lab) => membership(page, lab, COLLEAGUE, 'technician'))
  const w = await Walk.as(browser, info, 'bac-manager', manager('M3', 'Remove a member who left'))
  await w.start()
  await openLab(w, BAC)
  await w.click(w.page.getByRole('button', { name: `Remove ${COLLEAGUE}` }))
  await w.click(w.page.getByRole('alertdialog', { name: `Remove ${COLLEAGUE}?` }).getByRole('button', { name: 'Remove' }))
  await expect(w.page.getByRole('table', { name: 'Members' }).getByRole('row', { name: new RegExp(`^${COLLEAGUE} `) })).toHaveCount(0)
  await w.done()
})

test('M4 propose a colleague for the right to see regulated locations', async ({ browser }, info) => {
  await prepare(browser, 'reg-manager', REG, (page, lab) => grant(page, lab, 'reg-technician', false))
  const w = await Walk.as(browser, info, 'reg-manager', manager('M4', 'Propose a colleague for the regulated location right'))
  await w.start()
  await openLab(w, REG)
  await w.click(w.page.getByRole('button', { name: 'Propose regulated locations for reg-technician' }))
  const dialog = w.page.getByRole('dialog', { name: 'Propose that reg-technician see regulated locations' })
  await w.type(dialog.getByRole('textbox', { name: 'Reason' }), `Takes over the inventory of the locked freezer (${RUN}).`)
  await w.click(dialog.getByRole('button', { name: 'Propose' }))
  await expect(w.page.getByRole('table', { name: 'Members' }).getByRole('row', { name: /^reg-technician / })).toContainText('Awaits a second manager')
  await w.done()
})

test('M16 confirm the regulated location right another manager proposed', async ({ browser }, info) => {
  await prepare(browser, 'reg-manager', REG, (page, lab) => grant(page, lab, 'reg-technician', true))
  const w = await Walk.as(browser, info, 'reg-deputy', manager('M16', 'Confirm the regulated location right another manager proposed'))
  await w.start()
  await openLab(w, REG)
  await w.click(w.page.getByRole('button', { name: 'Confirm regulated locations for reg-technician' }))
  const dialog = w.page.getByRole('dialog', { name: 'Confirm that reg-technician may see regulated locations' })
  await w.type(dialog.getByRole('textbox', { name: 'Reason' }), `Checked the inventory plan (${RUN}).`)
  await w.click(dialog.getByRole('button', { name: 'Confirm' }))
  await expect(w.page.getByRole('table', { name: 'Members' }).getByRole('row', { name: /^reg-technician / })).toContainText('May see')
  await w.done()
})

test('M5 revoke the regulated location right', async ({ browser }, info) => {
  await prepare(browser, 'reg-manager', REG, (page, lab) => grant(page, lab, 'reg-technician', true))
  await prepare(browser, 'reg-deputy', REG, (page, lab) => confirmGrant(page, lab, 'reg-technician'))
  const w = await Walk.as(browser, info, 'reg-manager', manager('M5', 'Revoke the regulated location right'))
  await w.start()
  await openLab(w, REG)
  await w.click(w.page.getByRole('button', { name: 'Revoke regulated locations for reg-technician' }))
  const dialog = w.page.getByRole('dialog', { name: /reg-technician/ })
  await w.type(dialog.getByRole('textbox', { name: 'Reason' }), 'The inventory is finished.')
  await w.click(dialog.getByRole('button', { name: 'Revoke' }))
  await expect(w.page.getByRole('table', { name: 'Members' }).getByRole('row', { name: /^reg-technician / })).toContainText('Hidden')
  await w.done()
})

test('M6 publish a new version of the MTA', async ({ browser }, info) => {
  const w = await Walk.as(browser, info, 'bac-manager', manager('M6', 'Publish a new version of the standard MTA'))
  await w.start()
  await openLab(w, BAC)
  await w.click(w.page.getByRole('navigation', { name: 'Lab sections' }).getByRole('link', { name: 'MTA templates' }))
  w.look()
  await w.click(w.page.getByRole('table', { name: 'MTA templates' }).getByRole('link').first())
  await w.click(w.page.getByRole('link', { name: /^Publish a new version of STD/ }))
  const form = w.page.getByRole('form', { name: 'Publish an MTA version' })
  const text = form.getByRole('textbox', { name: 'Text' })
  await expect(text).not.toHaveValue('')
  await w.click(text)
  await w.press('Control+End')
  await w.keys(`\n\nClause 9 (invented example, ${RUN}): the recipient names the collection in publications.`)
  await w.click(form.getByRole('button', { name: 'Publish the version' }))
  await expect(w.page.getByRole('heading', { level: 1, name: /^STD version \d+/ })).toBeVisible()
  await w.done()
})

test('M7 see how the lab stands: strains, vials, batches waiting', async ({ browser }, info) => {
  const w = await Walk.as(browser, info, 'bac-manager', manager('M7', 'See how the lab stands (strains, vials, batches waiting)'))
  await w.start()
  // The lab's card on Home (#69, #81): strains, batches by status, vials available and by state (managers), free places, open requests.
  const card = w.page.getByRole('region', { name: 'My labs' }).getByRole('article', { name: BAC })
  await w.read(card)
  await expect(card.getByRole('link', { name: /^Strains: \d+$/ })).toBeVisible()
  await expect(card).toContainText('Vials available')
  await expect(card).toContainText('Vials by state')
  await expect(card).toContainText('Free box positions')
  w.look()
  await w.shot('lab-card')
  // How many vials of each strain may go out: a column of the strain list (#13), and a filter for the strains that have any.
  await w.click(card.getByRole('link', { name: /^Strains: \d+$/ }))
  const strains = w.page.getByRole('table', { name: 'Strains' })
  await w.read(strains.getByRole('columnheader', { name: 'Available for distribution' }))
  const column = (await strains.getByRole('columnheader').allInnerTexts()).indexOf('Available for distribution')
  const lines = strains.getByRole('row')
  await expect(lines.nth(1).getByRole('cell').nth(column)).toHaveText(/^\d+$/)
  const before = await lines.count()
  await w.click(w.page.getByRole('form', { name: 'Filter strains' }).getByRole('checkbox', { name: 'Only with vials for distribution' }))
  await expect(w.page).toHaveURL(/distributable=true/)
  // The list reloads with the filter: wait until every figure shown is above 0 (and some row is shown).
  await expect(async () => {
    expect(await lines.count()).toBeGreaterThan(1)
    expect(await lines.count()).toBeLessThanOrEqual(before)
    for (const cell of await lines.locator('td:nth-child(' + (column + 1) + ')').allInnerTexts()) expect(Number(cell)).toBeGreaterThan(0)
  }).toPass()
  w.look()
  await w.shot('strains-with-vials')
  w.note(
    "The figures are of today: no trend. The vials left of each strain are the column of the strain list (#13), the lab's vials by state are on its card (#81)",
  )
  await w.done()
})

test('M8 review who revealed regulated locations this month', async ({ browser }, info) => {
  const w = await Walk.as(browser, info, 'reg-manager', manager('M8', 'Review who revealed regulated locations this month'))
  await w.start()
  await openLab(w, REG)
  // The reveal log for managers (#83). seed_dev records no reveal, so this month's answer is "nobody".
  await w.click(w.page.getByRole('navigation', { name: 'Lab sections' }).getByRole('link', { name: 'Reveals' }))
  await expect(w.page.getByRole('heading', { level: 1, name: /^Reveals of / })).toBeVisible()
  await w.click(w.page.getByRole('button', { name: 'This month' }))
  w.look()
  await expect(w.page.getByText('No reveal matches these filters.').or(w.page.getByRole('table'))).toBeVisible()
  await w.done()
})

test("M9 check the lab's permits and when they expire", async ({ browser }, info) => {
  const w = await Walk.as(browser, info, 'reg-manager', manager('M9', "Check the lab's permits and when they expire"))
  await w.start()
  await openLab(w, REG)
  // The permits screen for managers (#82). seed_dev: REG holds one SÚJB VRAT permit with no expiry.
  await w.click(w.page.getByRole('navigation', { name: 'Lab sections' }).getByRole('link', { name: 'Permits' }))
  w.look()
  await expect(w.page.getByRole('heading', { level: 1, name: /^Permits of / })).toBeVisible()
  await expect(w.page.getByRole('table', { name: 'Permits' }).getByRole('row', { name: /SÚJB\/DEV\/0001/ })).toBeVisible()
  // #170: the permit lists the agents it covers and the most of each the lab may hold.
  await expect(w.page.getByRole('list', { name: 'Agents of SÚJB/DEV/0001' }).getByRole('listitem')).toHaveCount(2)
  await expect(w.page.getByText(/permits? expires? soon\./)).toBeVisible()
  // #181: the lab's notice to SÚJB of the RAT it handles at its workplace, under the permits.
  const notices = w.page.getByRole('list', { name: 'Notices of RAT to SÚJB' })
  await w.read(notices)
  await expect(notices.getByRole('listitem').filter({ hasText: 'SÚJB/RAT/2026/0007' })).toContainText('BSL-3 suite')
  // #184: the lab's notice to the public health authority, up to risk group 3, for its workplace.
  const health = w.page.getByRole('list', { name: 'Notices to the public health authority' })
  await w.read(health)
  await expect(health.getByRole('listitem').filter({ hasText: 'KHS-JMK/2025/0119' })).toContainText('BSL-3 suite, notified on 2025-02-03, up to risk group 3.')
  // #182: the lab's authorisations for contained use of GMOs: REG holds no GMO and records none.
  const gmos = w.page.getByText('The lab has no GMO authorisation on record: a GMO strain is accepted only under one that names it.')
  await w.read(gmos)
  await expect(gmos).toBeVisible()
  await w.done()
})

test('M10 review who has access to the regulated lab and what they may see', async ({ browser }, info) => {
  const w = await Walk.as(browser, info, 'reg-manager', manager('M10', 'Review who has access to the regulated lab'))
  await w.start()
  await openLab(w, REG)
  await w.read(w.page.getByRole('table', { name: 'Members' }))
  await expect(w.page.getByRole('columnheader', { name: 'Regulated locations' })).toBeVisible()
  // Who has access to the VRAT agents themselves (#167, § 14a(4)): a list of its own, under the members.
  await w.read(w.page.getByRole('region', { name: 'VRAT access list' }))
  w.note('Names are empty for every seeded member: the table shows usernames only')
  await w.done()
})

test('M12 put a colleague on the VRAT access list and print it for SÚJB', async ({ browser }, info) => {
  await prepare(browser, 'reg-manager', REG, (page, lab) => offVratList(page, lab, 'reg-technician'))
  const w = await Walk.as(browser, info, 'reg-manager', manager('M12', 'Put a colleague on the VRAT access list and print it'))
  await w.start()
  await openLab(w, REG)
  const section = w.page.getByRole('region', { name: 'VRAT access list' })
  const form = section.getByRole('form', { name: 'Put a member on the VRAT access list' })
  await w.type(form.getByRole('textbox', { name: 'Username' }), 'reg-technician')
  // Each workplace keeps its own list (#329): seed_dev gives REG the BSL-3 suite.
  await w.choose(form.getByRole('combobox', { name: 'Workplace' }), 'BSL-3 suite')
  await w.type(form.getByRole('textbox', { name: 'Reason' }), `Takes over the work in the BSL-3 suite (${RUN}).`)
  await w.click(form.getByRole('button', { name: 'Put on the list' }))
  await expect(section.getByRole('table', { name: 'People with VRAT access' }).getByRole('row', { name: /^BSL-3 suite reg-technician / })).toBeVisible()
  await w.click(section.getByRole('link', { name: 'Print the VRAT access list' }))
  await expect(w.page.getByRole('heading', { level: 1, name: /^VRAT access list of / })).toBeVisible()
  // seed_dev: REG holds one SÚJB VRAT permit with no expiry, which the printed list names.
  await expect(w.page.locator('main dl')).toContainText('SÚJB/DEV/0001')
  w.look()
  await w.shot('vrat-access-list')
  w.note("The printed list is the browser's print of the page: no PDF of its own, no signature line")
  await w.done()
})

test('M11 approve a request for a regulated strain', async ({ browser }, info) => {
  // A Clostridium perfringens strain (annex 7 entry 1.55, group 2, and a RAT of decree 474/2002
  // Sb.), released stock, and a request of the seeded requester with its MTA accepted: only a
  // manager may approve it.
  const setup = await setupAs(browser, 'bac-curator')
  const lab = await labId(setup.page, BAC)
  const strain = await supplyStrain(
    setup.page,
    lab,
    `Clostridium perfringens supply ${RUN}`,
    'Clostridium perfringens',
    [{ kind: 'cz_rat', reference: 'annex-2 I.II 2', act: '' }],
    4,
    2,
  )
  const made = await batchOf(setup.page, lab, strain.passage, 4)
  await setup.close()
  const bench = await setupAs(browser, 'bac-technician')
  await passAll(bench.page, lab, made.id, made.vials[0]?.id ?? '')
  await bench.close()
  const curator = await setupAs(browser, 'bac-curator')
  await release(curator.page, lab, made.id)
  const request = await requestFor(curator.page, lab, strain.id, 2, `Growth curves, walkthrough ${RUN}.`)
  await curator.close()

  const w = await Walk.as(browser, info, 'bac-manager', manager('M11', 'Approve a request for a regulated strain'))
  await w.start()
  // The request waits on Home, flagged for a manager (#69).
  await openWaiting(w, 'Requests to decide', `Request ${request.number}, Example Institute of Microbiology`)
  await w.read(w.page.getByRole('list', { name: 'Needs a manager’s approval' }))
  await w.click(w.page.getByRole('button', { name: 'Approve and reserve the vials' }))
  await w.keys('The requester notified SÚJB of this agent under § 17a (walkthrough example).')
  await w.click(w.page.getByRole('dialog').getByRole('button', { name: 'Approve and reserve' }))
  const reserved = w.page.getByRole('table', { name: 'Strains' }).getByRole('row').nth(1).getByRole('cell').nth(4)
  await expect(reserved).toHaveText(new RegExp(`^${strain.number} / 1 / \\d+; ${strain.number} / 1 / \\d+$`))
  w.look()
  await w.shot('approved')
  w.note('The finding says that the strain is regulated, not which permits were checked: the reason repeats what the manager looked up elsewhere')
  await w.done()
})

test('M13 confirm a lower risk group a curator proposed', async ({ browser }, info) => {
  // The second person of #174: the curator raised the strain to group 2 and proposed group 1.
  const name = `Bacillus subtilis lower ${RUN}`
  const setup = await setupAs(browser, 'bac-curator')
  const lab = await labId(setup.page, BAC)
  const made = await acceptedStrain(setup.page, lab, name, 'Bacillus subtilis')
  await api(setup.page, lab, `strains/${made.id}/risk-group/`, {
    risk_group: 2,
    basis: 'NV 361/2007 Sb., Příloha 7, část A, tabulka č. 1 (invented example).',
    reason: 'Reassessed at intake (invented example).',
  })
  await api(setup.page, lab, `strains/${made.id}/risk-group-proposal/`, {
    risk_group: 1,
    basis: 'NV 361/2007 Sb., Příloha 7: the agent is in none of the groups 2 to 4.',
    reason: 'Reassessed against the annex in force.',
  })
  await setup.close()

  const w = await Walk.as(browser, info, 'bac-manager', manager('M13', 'Confirm a lower risk group a curator proposed'))
  await w.start()
  await searchStrain(w, name, new RegExp(`^BAC \\d+, BAC, Active\\. .*${name}`))
  const proposed = w.page.getByRole('region', { name: 'Proposed risk group' })
  await expect(proposed).toContainText('Waiting for your confirmation.')
  await w.read(proposed)
  await w.click(proposed.getByRole('button', { name: 'Confirm the lower risk group' }))
  const dialog = w.page.getByRole('alertdialog', { name: 'Lower the risk group to 1?' })
  await w.read(dialog)
  await w.click(dialog.getByRole('button', { name: 'Lower the risk group' }))
  await expect(w.page.getByRole('list', { name: 'Biosafety and status' }).getByText('Risk group 1')).toBeVisible()
  await expect(w.page.getByRole('region', { name: 'Proposed risk group' })).toHaveCount(0)
  w.note('The confirmation names what the lower group changes (box cap, containment, shipment class) and the basis the proposer gave', '#174')
  await w.done()
})

test('M14 check where the record and the official lists disagree', async ({ browser }, info) => {
  const w = await Walk.as(browser, info, 'reg-manager', manager('M14', 'Check where the record and the official lists disagree'))
  await w.start()
  await openLab(w, REG)
  // The classification check for managers (#169): computed at every read, never stored.
  await w.click(w.page.getByRole('navigation', { name: 'Lab sections' }).getByRole('link', { name: 'Classification' }))
  await expect(w.page.getByRole('heading', { level: 1, name: /^Classification of / })).toBeVisible()
  w.look()
  await expect(
    w.page.getByText('No strain of this lab disagrees with the official lists.').or(w.page.getByRole('table', { name: 'Classification check' })),
  ).toBeVisible()
  w.note('A line is a question, not a fault: the taxon may be wrong, and an agent annex 7 does not list is not thereby group 1', '#169')
  await w.done()
})

test('M15 see why a quarantine pest cannot go to a laboratory without an isolation facility', async ({ browser }, info) => {
  const w = await Walk.as(browser, info, 'myc-manager', manager('M15', 'See why a request for a quarantine pest cannot be approved'))
  await w.start()
  // seed_dev (#221): Fusarium circinatum, a Union quarantine pest (entry B.2.2), asked for by a
  // laboratory with an endorsed Letter of Authority and no recorded isolation facility. No
  // manager overrides it (R-DIST-16); the same pest went out to a station that has one.
  const item = w.page.getByRole('region', { name: /^Requests to decide \(\d+\)$/ }).getByRole('link', { name: /, Example Garden Laboratory$/ })
  await w.read(item)
  await w.click(item)
  const blocks = w.page.getByRole('list', { name: 'Blocks the approval' })
  await w.read(blocks)
  await expect(blocks).toContainText('is a quarantine pest: the requester shows no authorisation of an isolation facility')
  await expect(w.page.getByRole('button', { name: 'Approve and reserve the vials' })).toHaveCount(0)
  await w.done()
})

test('M17 read the register of the regulated agents and download a sheet', async ({ browser }, info) => {
  // #171: a Clostridium perfringens strain (a RAT of decree 474/2002 Sb.) preserved into a batch:
  // the app writes the receipt on the agent's sheet of the lab's one workplace itself.
  const setup = await setupAs(browser, 'bac-curator')
  const lab = await labId(setup.page, BAC)
  const strain = await supplyStrain(
    setup.page,
    lab,
    `Clostridium perfringens register ${RUN}`,
    'Clostridium perfringens',
    [{ kind: 'cz_rat', reference: 'annex-2 I.II 2', act: '' }],
    4,
    2,
  )
  await batchOf(setup.page, lab, strain.passage, 4)
  await setup.close()

  const w = await Walk.as(browser, info, 'bac-manager', manager('M17', 'Read the register of the regulated agents and download a sheet'))
  await w.start()
  await openLab(w, BAC)
  await w.click(w.page.getByRole('navigation', { name: 'Lab sections' }).getByRole('link', { name: 'Register', exact: true }))
  await expect(w.page.getByRole('heading', { level: 1, name: /^Register of / })).toBeVisible()
  const sheets = w.page.getByRole('table', { name: 'Register sheets' })
  await w.read(sheets)
  await w.click(sheets.getByRole('row').filter({ hasText: 'RAT' }).filter({ hasText: 'Bacteriology suite' }).first().getByRole('link'))
  const lines = w.page.getByRole('table', { name: 'Register lines' })
  await w.read(lines)
  await expect(lines.getByRole('row').filter({ hasText: 'Receipt' }).last()).toContainText('Preserved as batch')
  await expect(w.page.getByRole('link', { name: 'Download the sheet as CSV' })).toBeVisible()
  // A manager reads the register; bac-curator keeps it and signs its lines.
  await expect(w.page.getByRole('button', { name: /^Sign line/ })).toHaveCount(0)
  // #355: the sheet's book, its opening page and the whole book as CSV.
  await w.click(w.page.getByRole('link', { name: 'All sheets of the register' }))
  const books = w.page.getByRole('table', { name: 'Register books' })
  await w.read(books)
  await w.click(
    books
      .getByRole('row')
      .filter({ hasText: 'Bacteriology suite' })
      .filter({ hasText: /^RAT \d+/ })
      .first()
      .getByRole('link'),
  )
  await w.read(w.page.getByRole('region', { name: 'Opening page' }))
  await expect(w.page.getByRole('link', { name: 'Export the whole book (CSV)' })).toBeVisible()
  await expect(w.page.getByRole('button', { name: 'Close the book' })).toHaveCount(0)
  w.note('The sheet and the whole book are read on screen and downloaded as CSV: no printed page in the layout of the SÚJB forms yet')
  await w.done()
})

test('M18 read the operating diary of a GMO authorisation', async ({ browser }, info) => {
  // #183: seed_dev gives BAC a GMO notification for its suite and opens its diary, the handling
  // described and one inspection signed by bac-curator, its register keeper.
  const w = await Walk.as(browser, info, 'bac-manager', manager('M18', 'Read the operating diary of a GMO authorisation'))
  await w.start()
  await openLab(w, BAC)
  await w.click(w.page.getByRole('navigation', { name: 'Lab sections' }).getByRole('link', { name: 'GMO diaries', exact: true }))
  await expect(w.page.getByRole('heading', { level: 1, name: /^GMO diaries of / })).toBeVisible()
  const diaries = w.page.getByRole('table', { name: 'GMO diaries' })
  await w.read(diaries)
  await w.click(diaries.getByRole('link', { name: /MŽP\/DEV\/GMO\/0001/ }))
  const entries = w.page.getByRole('table', { name: 'GMO diary entries' })
  await w.read(entries)
  await expect(entries.getByRole('row').filter({ hasText: 'Inspection or check' }).first()).toContainText('Result: Sealed and clean.')
  // A manager reads and writes the diary; bac-curator keeps the register and signs its entries.
  await expect(w.page.getByRole('button', { name: /^Sign entry/ })).toHaveCount(0)
  await expect(w.page.getByRole('button', { name: 'Print the diary' })).toBeVisible()
  await w.done()
})
