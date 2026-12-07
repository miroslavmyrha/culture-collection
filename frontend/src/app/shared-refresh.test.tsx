import { screen, waitFor, within } from '@testing-library/react'
import userEvent, { type UserEvent } from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import { requestKeys } from '@/features/distribution/api/keys'
import { strainKeys } from '@/features/strains/api/keys'
import { vialKeys } from '@/features/vials/api/keys'
import {
  makeBatch,
  makeBoxGrid,
  makeDestruction,
  makeDeposit,
  makeLab,
  makeLocationGrant,
  makeMe,
  makeMedium,
  makeMyLab,
  makeMember,
  makePassage,
  makePreparation,
  makeStrain,
  makeStrainRow,
  makeTaxon,
  makeTerms,
  makeHistoryLine,
  makeUnit,
  makeUnitRow,
  makeVial,
  makeRequest,
  makeOverview,
  makeReveal,
  page,
} from '@/test/factories'
import { mockApi } from '@/test/mockApi'
import { vialAction } from '@/test/actions'
import { renderApp } from '@/test/render'

// Writes in one feature that change what another shows (lib/shared-keys.ts). Each case loads the
// other feature's data first, then writes, and counts the requests for that data after the write.

const LAB_ID = '00000000-0000-4000-8000-00000000000a'
const STRAIN_ID = '00000000-0000-4000-8000-0000000000d1'
const DEPOSIT_ID = '00000000-0000-4000-8000-0000000000d2'
const PASSAGES = '/api/v1/labs/{lab_public_id}/passages/'
const BATCHES = '/api/v1/labs/{lab_public_id}/batches/'
const VIALS = '/api/v1/labs/{lab_public_id}/vials/'
const UNITS = '/api/v1/labs/{lab_public_id}/storage-units/'
const UNIT = '/api/v1/labs/{lab_public_id}/storage-units/{public_id}/'
const STRAIN = '/api/v1/labs/{lab_public_id}/strains/{public_id}/'
const STRAINS = '/api/v1/labs/{lab_public_id}/strains/'
const BOX = '/api/v1/labs/{lab_public_id}/boxes/{public_id}/'
const GRANTS = '/api/v1/labs/{lab_public_id}/location-grants/'
const TERMS = '/api/v1/labs/{lab_public_id}/strains/{public_id}/terms/'
const HISTORY = '/api/v1/labs/{lab_public_id}/strains/{public_id}/history/'

// Invented taxa: the tests pair them with restrictions and risk groups.
const exempli = makeTaxon({ public_id: '00000000-0000-4000-8000-0000000000c1', name: 'Testella exempli' })
const mockia = makeTaxon({ public_id: '00000000-0000-4000-8000-0000000000c3', name: 'Mockia vulgaris' })
const GMO = {
  public_id: '00000000-0000-4000-8000-0000000000e1',
  kind: 'gmo' as const,
  reference: 'MŽP 2026/12',
  act: '',
  gmo_category: 2,
  created_at: '2026-02-01T10:00:00Z',
  ended_at: null,
  end_reason: '',
  end_proposal: null,
}
const PROPOSAL = { public_id: '00000000-0000-4000-8000-0000000000e9', reason: 'destroyed', proposed_at: '2026-10-19T10:00:00Z', confirm_refusal: null }
const regulated = makeStrain({ public_id: STRAIN_ID, accession_number: 'MYC 42', taxon: exempli, restriction_history: [GMO] })
/** A curator proposed to end it (#105): the manager confirms. */
const proposed = { ...regulated, restriction_history: [{ ...GMO, end_proposal: PROPOSAL }] }
const free = { ...regulated, restriction_history: [{ ...GMO, ended_at: '2026-10-20T10:00:00Z', end_reason: 'destroyed' }] }

const freezer = makeUnitRow({ public_id: '00000000-0000-4000-8000-0000000000f1', name: 'Freezer A' })
const box = makeUnitRow({
  public_id: '00000000-0000-4000-8000-0000000000f3',
  kind: 'box',
  name: 'Box 1',
  parent: freezer.public_id,
  rows: 9,
  cols: 9,
  max_risk_group: null,
})
const where = (freezerName: string) => ({ box: box.public_id, box_name: 'Box 1', path: [freezerName, 'Box 1'], row: 1, col: 1, label: 'A1' })
const VIAL_ID = '00000000-0000-4000-8000-0000000000b1'
const masked = makeVial({ public_id: VIAL_ID, label: 'MYC 42 / 1 / 1', placed: true, location_masked: true })
const located = (freezerName = 'Freezer A') => ({ ...masked, location_masked: false, location: where(freezerName) })

type Role = 'technician' | 'curator' | 'manager'

function signedIn(role: Role) {
  mockApi('get', '/api/v1/auth/me/', makeMe())
  mockApi('get', '/api/v1/labs/{public_id}/', makeLab({ public_id: LAB_ID, name: 'Mycology', my_role: role }))
}

/** The strain page's data. Returns the vial requests answered so far. */
function strainPage(strain = regulated, vial: ReturnType<typeof makeVial> = masked) {
  mockApi('get', STRAIN, strain)
  mockApi('get', PASSAGES, page([makePassage({ number: 0 })]))
  mockApi('get', BATCHES, page([makeBatch()]))
  mockApi('get', '/api/v1/labs/{lab_public_id}/destructions/', page([]))
  mockApi('get', TERMS, { deposit: null, versions: [makeTerms()] })
  mockApi('get', HISTORY, page([makeHistoryLine()]))
  return mockApi('get', VIALS, page([vial]))
}

// The strain page's tabs (#19): the vials are on Material, the restrictions on Overview.
const strainPath = `/labs/${LAB_ID}/strains/${STRAIN_ID}/material`
const toTab = (tab: 'overview' | 'material' | 'history') =>
  tab === 'overview'
    ? ({ to: '/labs/$labId/strains/$strainId', params: { labId: LAB_ID, strainId: STRAIN_ID } } as const)
    : ({ to: `/labs/$labId/strains/$strainId/${tab}`, params: { labId: LAB_ID, strainId: STRAIN_ID } } as const)
const vialRow = () => within(screen.getByRole('table', { name: 'Vials' })).getAllByRole('row')[1]

async function openStrainPage(role: Role, strain = regulated, vial: ReturnType<typeof makeVial> = masked) {
  signedIn(role)
  const first = strainPage(strain, vial)
  mockApi('get', UNITS, [freezer, box])
  const view = renderApp({ path: strainPath })
  await screen.findByRole('table', { name: 'Vials' })
  expect(first).toHaveLength(1)
  return { ...view, user: userEvent.setup() }
}

/** A strain's action: from the header's menu (Reclassify, Change risk group, Add a restriction), else a button. */
async function startAction(user: UserEvent, name: string) {
  if (['Reclassify', 'Change risk group', 'Add a restriction'].includes(name)) {
    await user.click(await screen.findByRole('button', { name: 'Actions for MYC 42' }))
    await user.click(await screen.findByRole('menuitem', { name }))
  } else if (name.startsWith('Change the state of vial ')) await vialAction(user, name.slice('Change the state of vial '.length), 'Change state')
  else await user.click(await screen.findByRole('button', { name }))
}

async function inDialog(user: UserEvent, name: string, title: string, fill: (dialog: HTMLElement) => Promise<void>, confirm: string) {
  await startAction(user, name)
  const dialog = await screen.findByRole('dialog', { name: title })
  await fill(dialog)
  await user.click(within(dialog).getByRole('button', { name: confirm }))
  await waitFor(() => expect(dialog).not.toBeInTheDocument())
}

const STRAIN_WRITES: [string, (user: UserEvent) => Promise<void>][] = [
  [
    'adding a restriction',
    async (user) => {
      mockApi('post', '/api/v1/labs/{lab_public_id}/strains/{public_id}/restrictions/', {
        ...regulated,
        restriction_history: [GMO, { ...GMO, public_id: '00000000-0000-4000-8000-0000000000e2', reference: 'MŽP 2026/13' }],
      })
      await inDialog(
        user,
        'Add a restriction',
        'Add a restriction to MYC 42',
        async (dialog) => {
          await user.type(within(dialog).getByRole('textbox', { name: 'List entry' }), 'MŽP 2026/13')
          await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'listed')
        },
        'Add restriction',
      )
    },
  ],
  [
    // The second of the two steps (#105): the page shows the proposal a curator made.
    'ending a restriction',
    async (user) => {
      mockApi('post', '/api/v1/labs/{lab_public_id}/strains/{public_id}/restrictions/{restriction_id}/end-proposal/confirm/', free)
      await startAction(user, 'Confirm the end of restriction MŽP 2026/12')
      const dialog = await screen.findByRole('alertdialog', { name: 'End the restriction MŽP 2026/12?' })
      await user.click(within(dialog).getByRole('button', { name: 'End restriction' }))
      await waitFor(() => expect(dialog).not.toBeInTheDocument())
    },
  ],
  [
    'changing the risk group',
    async (user) => {
      mockApi('post', '/api/v1/labs/{lab_public_id}/strains/{public_id}/risk-group/', { ...regulated, risk_group: 1 })
      await inDialog(
        user,
        'Change risk group',
        'Change the risk group of MYC 42',
        async (dialog) => {
          await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Risk group' }), '2')
          // #174: every risk group change states what the new group rests on.
          await user.type(within(dialog).getByRole('textbox', { name: 'Basis' }), 'NV 361/2007 Sb., Příloha 7')
          await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'reassessed')
        },
        'Save risk group',
      )
    },
  ],
  [
    'reclassifying',
    async (user) => {
      mockApi('get', '/api/v1/taxa/', page([mockia]))
      mockApi('post', '/api/v1/labs/{lab_public_id}/strains/{public_id}/reclassify/', { ...regulated, taxon: { ...mockia } })
      await inDialog(
        user,
        'Reclassify',
        'Reclassify MYC 42',
        async (dialog) => {
          await user.click(within(dialog).getByRole('combobox', { name: 'Taxon' }))
          await user.keyboard('vulg')
          await screen.findByRole('option', { name: /Mockia vulgaris/ })
          await user.keyboard('{ArrowDown}{Enter}')
          await user.type(within(dialog).getByRole('textbox', { name: 'Method' }), 'MALDI-TOF MS')
          await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'the sequence differs')
        },
        'Save identification',
      )
    },
  ],
]

// The vials to pull of a request (#143) lie under the box grids: what changes a grid changes them.
const pulled = (requestId = '00000000-0000-4000-8000-0000000000a9') => vialKeys.request(LAB_ID, requestId)

// A request page lists the vials to pull while vials are reserved (#143): none, unless a case says.
beforeEach(() => {
  mockApi('get', '/api/v1/labs/{lab_public_id}/requests/{public_id}/vials/', [])
})

describe('a write refreshes the data other features show', () => {
  it.each(STRAIN_WRITES.filter(([name]) => name !== 'ending a restriction'))(
    "%s on the strain page refetches the strain's material and marks the lab's box grids stale",
    async (_, write) => {
      const { client, user } = await openStrainPage('manager')
      const grid = vialKeys.box(LAB_ID, box.public_id)
      client.setQueryData(grid, makeBoxGrid({ public_id: box.public_id }))
      client.setQueryData(pulled(), [masked])
      const vials = mockApi('get', VIALS, page([masked]))
      const passages = mockApi('get', PASSAGES, page([makePassage({ number: 0 })]))
      await write(user)
      // The dialog closes only once the material is fresh: the requests are already made.
      expect(vials).toHaveLength(1)
      expect(passages).toHaveLength(1)
      expect(client.getQueryState(grid)?.isInvalidated).toBe(true)
      // A vial placed, moved or masked: a request's vials to pull show it (#143).
      expect(client.getQueryState(pulled())?.isInvalidated).toBe(true)
    },
  )

  it("ending a restriction on Overview marks the strain's material and the box grids stale", async () => {
    const { client, router, user } = await openStrainPage('manager', proposed)
    const grid = vialKeys.box(LAB_ID, box.public_id)
    client.setQueryData(grid, makeBoxGrid({ public_id: box.public_id }))
    // A restriction ends from its row on Overview, where the material is not on screen.
    await router.navigate(toTab('overview'))
    await screen.findByRole('table', { name: 'Current restrictions' })
    const vials = mockApi('get', VIALS, page([masked]))
    const write = STRAIN_WRITES.find(([name]) => name === 'ending a restriction')
    await write?.[1](user)
    expect(vials).toHaveLength(0)
    expect(client.getQueryState(grid)?.isInvalidated).toBe(true)
    // Within the stale time: only the invalidation makes Material ask again when it opens.
    await router.navigate(toTab('material'))
    await waitFor(() => expect(vials).toHaveLength(1))
  })

  it('retiring a medium marks the strain and its material stale, since both show the medium', async () => {
    const lb = makeMedium({ name: 'LB' })
    const { client, router, user } = await openStrainPage('manager')
    expect(client.getQueryState(strainKeys.detail(LAB_ID, STRAIN_ID))?.isInvalidated).toBe(false)
    mockApi('get', '/api/v1/labs/{lab_public_id}/media/', page([lb]))
    await router.navigate({ to: '/labs/$labId/media', params: { labId: LAB_ID } })
    mockApi('post', '/api/v1/labs/{lab_public_id}/media/{public_id}/retire/', { ...lb, retired_at: '2026-10-02T10:00:00Z' })
    await user.click(await screen.findByRole('button', { name: 'Retire medium LB' }))
    const dialog = await screen.findByRole('alertdialog', { name: 'Retire LB?' })
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'replaced')
    await user.click(within(dialog).getByRole('button', { name: 'Retire medium' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(client.getQueryState(strainKeys.detail(LAB_ID, STRAIN_ID))?.isInvalidated).toBe(true)
    expect(client.getQueryState(vialKeys.passages(LAB_ID, STRAIN_ID))?.isInvalidated).toBe(true)
  })

  it("a strain write refreshes the strain's history on screen", async () => {
    signedIn('manager')
    strainPage(free)
    renderApp({ path: `/labs/${LAB_ID}/strains/${STRAIN_ID}/history` })
    await screen.findByRole('list', { name: 'History, newest first' })
    const history = mockApi('get', HISTORY, page([makeHistoryLine({ summary: 'changed the risk group of MYC 42' })]))
    const write = STRAIN_WRITES.find(([name]) => name === 'changing the risk group')
    await write?.[1](userEvent.setup())
    expect(history).toHaveLength(1)
    expect(await screen.findByText('changed the risk group of MYC 42')).toBeInTheDocument()
  })

  it("a vial write refreshes the strain's history, asked again when its tab opens", async () => {
    const { router, user } = await openStrainPage('technician', free, makeVial({ public_id: VIAL_ID, label: 'MYC 42 / 1 / 1' }))
    await router.navigate(toTab('history'))
    await screen.findByRole('list', { name: 'History, newest first' })
    await router.navigate(toTab('material'))
    await screen.findByRole('table', { name: 'Vials' })
    mockApi('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/status/', makeVial({ public_id: VIAL_ID, status: 'lost' }))
    const history = mockApi('get', HISTORY, page([makeHistoryLine({ summary: 'set vial MYC 42 / 1 / 1 to lost' })]))
    await inDialog(
      user,
      'Change the state of vial MYC 42 / 1 / 1',
      'Change the state of vial MYC 42 / 1 / 1',
      async (dialog) => {
        await user.selectOptions(within(dialog).getByRole('combobox', { name: 'New state' }), 'lost')
        await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'not in its place')
      },
      'Save state',
    )
    // Within the stale time: only the invalidation makes the tab ask again.
    await router.navigate(toTab('history'))
    expect(await screen.findByText('set vial MYC 42 / 1 / 1 to lost')).toBeInTheDocument()
    expect(history).toHaveLength(1)
  })

  it("a new terms version of the deposit refreshes its strain's terms and history", async () => {
    signedIn('curator')
    strainPage(free)
    const { client, router } = renderApp({ path: `/labs/${LAB_ID}/strains/${STRAIN_ID}/history` })
    await screen.findByRole('list', { name: 'History, newest first' })
    await router.navigate({ to: '/labs/$labId/strains/$strainId/terms', params: { labId: LAB_ID, strainId: STRAIN_ID } })
    await screen.findByRole('article', { name: 'Version 1' })
    const deposit = makeDeposit({ public_id: DEPOSIT_ID, status: 'accepted', strain: { public_id: STRAIN_ID, accession_number: 'MYC 42' } })
    mockApi('get', '/api/v1/labs/{lab_public_id}/deposits/{public_id}/', deposit)
    mockApi('get', '/api/v1/labs/{lab_public_id}/mta-templates/', page([]))
    await router.navigate({ to: '/labs/$labId/deposits/$depositId', params: { labId: LAB_ID, depositId: DEPOSIT_ID } })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Change the terms' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'The depositor withdrew teaching.')
    const replaced = mockApi('post', '/api/v1/labs/{lab_public_id}/deposits/{public_id}/terms/', deposit)
    const terms = mockApi('get', TERMS, { deposit: DEPOSIT_ID, versions: [makeTerms({ version: 2 }), makeTerms({ is_active: false })] })
    await user.click(within(dialog).getByRole('button', { name: 'Save the new version' }))
    await waitFor(() => expect(replaced).toHaveLength(1))
    expect(client.getQueryState(['strains', LAB_ID, 'terms', STRAIN_ID])?.isInvalidated).toBe(true)
    expect(client.getQueryState(['vials', LAB_ID, 'strain', STRAIN_ID, 'history', { limit: 25, offset: 0 }])?.isInvalidated).toBe(true)
    await router.navigate({ to: '/labs/$labId/strains/$strainId/terms', params: { labId: LAB_ID, strainId: STRAIN_ID } })
    expect(await screen.findByRole('article', { name: 'Version 2' })).toBeInTheDocument()
    expect(terms).toHaveLength(1)
  })

  it("ending a restriction shows the vial's location and the box grid's vial without a reload", async () => {
    const { router, user } = await openStrainPage('manager', proposed)
    expect(vialRow()).toHaveTextContent('Hidden: regulated strain')
    // The box grid as a reader saw it a moment ago: masked, and still fresh in the cache.
    signedIn('manager')
    mockApi('get', UNIT, makeUnit({ ...box }))
    mockApi('get', BOX, makeBoxGrid({ public_id: box.public_id, positions: [{ row: 1, col: 1, label: 'A1', masked: true, vial: null }] }))
    await router.navigate({ to: '/labs/$labId/storage/$unitId', params: { labId: LAB_ID, unitId: box.public_id } })
    expect(await screen.findByText('Position A1: a vial of a regulated strain. Which one is hidden.')).toBeInTheDocument()
    // The restriction ends from its row on Overview; the vial shows on Material.
    await router.navigate(toTab('overview'))
    await screen.findByRole('table', { name: 'Current restrictions' })

    const vials = mockApi('get', VIALS, page([located()]))
    await STRAIN_WRITES.find(([name]) => name === 'ending a restriction')?.[1](user)
    await router.navigate(toTab('material'))
    await waitFor(() => expect(vialRow()).toHaveTextContent('Freezer A / Box 1, A1'))
    expect(vials).toHaveLength(1)

    const grids = mockApi(
      'get',
      BOX,
      makeBoxGrid({
        public_id: box.public_id,
        positions: [
          {
            row: 1,
            col: 1,
            label: 'A1',
            masked: false,
            vial: {
              public_id: VIAL_ID,
              label: 'MYC 42 / 1 / 1',
              status: 'available',
              barcode: null,
              strain: STRAIN_ID,
              accession_number: 'MYC 42',
              taxon_name: 'Testella exempli',
            },
          },
        ],
      }),
    )
    await router.navigate({ to: '/labs/$labId/storage/$unitId', params: { labId: LAB_ID, unitId: box.public_id } })
    await waitFor(() => expect(grids).toHaveLength(1))
    expect(await screen.findByText(/Position A1: MYC 42 \/ 1 \/ 1, Testella exempli, available\./)).toBeInTheDocument()
  })

  it("adding a restriction hides a vial's location without a reload", async () => {
    const { user } = await openStrainPage('manager', free, located())
    expect(vialRow()).toHaveTextContent('Freezer A / Box 1, A1')
    const vials = mockApi('get', VIALS, page([masked]))
    mockApi('post', '/api/v1/labs/{lab_public_id}/strains/{public_id}/restrictions/', regulated)
    await inDialog(
      user,
      'Add a restriction',
      'Add a restriction to MYC 42',
      async (dialog) => {
        await user.type(within(dialog).getByRole('textbox', { name: 'List entry' }), 'MŽP 2026/12')
        await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'listed')
      },
      'Add restriction',
    )
    expect(vials).toHaveLength(1)
    expect(vialRow()).toHaveTextContent('Hidden: regulated strain')
    expect(vialRow()).not.toHaveTextContent('Box 1')
  })

  it("reads the storage tree and the vials' box choices from one entry", async () => {
    signedIn('technician')
    const units = mockApi('get', UNITS, [freezer, box])
    const { router } = renderApp({ path: `/labs/${LAB_ID}/storage` })
    await screen.findByRole('tree', { name: 'Storage of Mycology' })
    strainPage(free, makeVial({ label: 'MYC 42 / 1 / 2' }))
    await router.navigate(toTab('material'))
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 2', 'Place')
    const dialog = await screen.findByRole('dialog')
    const choices = await within(dialog).findByRole('combobox', { name: 'Box' })
    expect(
      within(choices)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['Choose', 'Freezer A / Box 1, 81 free'])
    expect(units).toHaveLength(1)
  })

  it("a storage write refreshes the vials' box choices and their locations", async () => {
    const { router, user } = await openStrainPage('manager', free, located())
    expect(vialRow()).toHaveTextContent('Freezer A / Box 1, A1')
    mockApi('get', UNIT, makeUnit({ ...freezer, children: [] }))
    await router.navigate({ to: '/labs/$labId/storage/$unitId', params: { labId: LAB_ID, unitId: freezer.public_id } })
    const renamed = { ...freezer, name: 'Freezer B' }
    mockApi('post', '/api/v1/labs/{lab_public_id}/storage-units/{public_id}/edit/', makeUnit({ ...renamed }))
    const units = mockApi('get', UNITS, [renamed, box])
    const vials = mockApi('get', VIALS, page([located('Freezer B')]))
    await inDialog(
      user,
      'Change',
      'Change Freezer A',
      async (dialog) => {
        const name = within(dialog).getByRole('textbox', { name: 'Name' })
        await user.clear(name)
        await user.type(name, 'Freezer B')
      },
      'Save',
    )
    await router.navigate(toTab('material'))
    await waitFor(() => expect(vialRow()).toHaveTextContent('Freezer B / Box 1, A1'))
    expect(vials).toHaveLength(1)
    await vialAction(user, 'MYC 42 / 1 / 1', 'Move')
    const choices = await within(await screen.findByRole('dialog')).findByRole('combobox', { name: 'Box' })
    expect(
      within(choices)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['Choose', 'Freezer B / Box 1, 81 free'])
    expect(units).toHaveLength(1)
  })

  // Mine to revoke, or a colleague's proposal to confirm (#267): either write refreshes the
  // lab's material, which says whether my vials offer a reveal.
  it.each([
    ['revoking my own', 'alice', true, false, 'Revoke regulated locations for alice', 'revoke', 'Revoke'],
    ["confirming a colleague's", 'bob', false, false, 'Confirm regulated locations for bob', 'confirm', 'Confirm'],
  ] as const)('%s location grant on the lab page refreshes whether my vials offer a reveal', async (_, holder, before, after, button, step, verb) => {
    const { router, user } = await openStrainPage('manager', regulated, { ...masked, can_reveal: before })
    expect(within(vialRow() ?? document.body).queryAllByRole('button', { name: /Reveal the location/ })).toHaveLength(before ? 1 : 0)
    const member = makeMember({ username: holder, role: 'manager' })
    mockApi('get', '/api/v1/labs/{lab_public_id}/members/', page([member]))
    const asProposal = holder === 'bob'
    const grant = makeLocationGrant({
      member: member.public_id,
      username: holder,
      ...(asProposal ? { confirmed_by: null, confirmed_at: null, may_confirm: true } : {}),
    })
    mockApi('get', GRANTS, [grant])
    mockApi('get', '/api/v1/labs/{lab_public_id}/vrat-access/', [])
    mockApi('get', '/api/v1/labs/{lab_public_id}/trainings/', []) // #330: the trainings on the lab page
    mockApi('get', '/api/v1/labs/{lab_public_id}/storage-units/workplaces/', []) // #329: the workplaces of the lists
    await router.navigate({ to: '/labs/$labId', params: { labId: LAB_ID } })
    await screen.findByRole('table', { name: 'Members' })
    if (step === 'confirm')
      mockApi('post', '/api/v1/labs/{lab_public_id}/location-grants/{public_id}/confirm/', {
        ...grant,
        confirmed_by: 'alice',
        confirmed_at: '2026-10-02T09:00:00Z',
      })
    else mockApi('post', '/api/v1/labs/{lab_public_id}/location-grants/{public_id}/revoke/', undefined)
    await user.click(await screen.findByRole('button', { name: button }))
    const dialog = await screen.findByRole('dialog')
    // The answers after the write, registered only now: the grants loaded above stay as they were.
    mockApi('get', GRANTS, step === 'confirm' ? [{ ...grant, confirmed_by: 'alice', confirmed_at: '2026-10-02T09:00:00Z', may_confirm: false }] : [])
    const vials = mockApi('get', VIALS, page([{ ...masked, can_reveal: after }]))
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'keeps the register')
    await user.click(within(dialog).getByRole('button', { name: verb }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    await router.navigate(toTab('material'))
    await waitFor(() => expect(vials).toHaveLength(1))
    await waitFor(() => expect(within(vialRow() ?? document.body).queryAllByRole('button', { name: /Reveal the location/ })).toHaveLength(after ? 1 : 0))
  })

  it("a reveal on the strain page refreshes the lab's reveal log (#83)", async () => {
    signedIn('manager')
    const REVEALS = '/api/v1/labs/{public_id}/reveals/'
    const before = mockApi('get', REVEALS, page([]))
    const { router } = renderApp({ path: `/labs/${LAB_ID}/reveals` })
    expect(await screen.findByText('Nobody has revealed where a regulated vial of this lab is stored.')).toBeInTheDocument()
    expect(before).toHaveLength(1)
    strainPage(regulated, { ...masked, can_reveal: true })
    mockApi('get', UNITS, [freezer, box])
    await router.navigate({ to: '/labs/$labId/strains/$strainId/material', params: { labId: LAB_ID, strainId: STRAIN_ID } })
    const user = userEvent.setup()
    mockApi('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/reveal-location/', { location: where('Freezer A') }, { status: 200 })
    await user.click(await screen.findByRole('button', { name: 'Reveal the location of vial MYC 42 / 1 / 1' }))
    await screen.findByText('Freezer A / Box 1, A1')
    // The answer after the reveal, registered only now: the log loaded above stays as it was.
    const after = mockApi('get', REVEALS, page([makeReveal({ vial_label: 'MYC 42 / 1 / 1', strain: STRAIN_ID })]))
    await router.navigate({ to: '/labs/$labId/reveals', params: { labId: LAB_ID } })
    await waitFor(() => expect(after).toHaveLength(1))
    expect(await screen.findByRole('link', { name: 'MYC 42 / 1 / 1' })).toBeInTheDocument()
  })

  it("accepting a deposit refreshes the lab's strain lists", async () => {
    signedIn('curator')
    mockApi('get', STRAINS, page([]))
    const { router } = renderApp({ path: `/labs/${LAB_ID}/strains` })
    expect(await screen.findByText('The lab has no strains yet.')).toBeInTheDocument()
    const deposit = makeDeposit({ public_id: DEPOSIT_ID, name_as_received: 'T. exempli T1', status: 'checking' })
    mockApi('get', '/api/v1/labs/{lab_public_id}/deposits/{public_id}/', deposit)
    mockApi('get', '/api/v1/taxa/', page([exempli]))
    await router.navigate({ to: '/labs/$labId/deposits/$depositId', params: { labId: LAB_ID, depositId: DEPOSIT_ID } })
    const form = await screen.findByRole('form', { name: 'Accept the deposit' })
    const user = userEvent.setup()
    await user.click(within(form).getByRole('combobox', { name: 'Taxon' }))
    await user.keyboard('exem')
    await screen.findByRole('option', { name: /Testella exempli/ })
    await user.keyboard('{ArrowDown}{Enter}')
    await user.type(within(form).getByRole('textbox', { name: 'Identification method' }), '16S rRNA gene sequence')
    await user.selectOptions(within(form).getByRole('combobox', { name: 'Risk group' }), '1')
    await user.type(within(form).getByRole('textbox', { name: 'Risk group basis' }), 'NV 361/2007 Sb., Příloha 7.')
    const accepted = mockApi('post', '/api/v1/labs/{lab_public_id}/deposits/{public_id}/accept/', {
      ...deposit,
      status: 'accepted',
      strain: { public_id: STRAIN_ID, accession_number: 'MYC 42' },
    })
    const strains = mockApi('get', STRAINS, page([makeStrainRow({ public_id: STRAIN_ID, accession_number: 'MYC 42' })]))
    await user.click(within(form).getByRole('button', { name: 'Accept and add the strain' }))
    await waitFor(() => expect(accepted).toHaveLength(1))
    await router.navigate({ to: '/labs/$labId/strains', params: { labId: LAB_ID } })
    expect(await screen.findByRole('link', { name: 'MYC 42' })).toBeInTheDocument()
    expect(strains).toHaveLength(1)
  })

  it.each([
    ['approving', 'Approve and reserve the vials', 'Approve and reserve', 'approve', 'reserved'],
    ['cancelling', 'Cancel the request', 'Cancel the request', 'cancel', 'available'],
    ['shipping', 'Ship the vials', 'Ship', 'ship', 'distributed'],
  ] as const)('%s a request refreshes the vials the strain page shows', async (_, trigger, confirm, action, status) => {
    const { client, router, user } = await openStrainPage('curator', free, located())
    // Another request's vials to pull (#143): its vials may be the ones reserved or freed.
    client.setQueryData(pulled(), [located()])
    const REQUEST_ID = '00000000-0000-4000-8000-0000000000a1'
    const request = makeRequest({ public_id: REQUEST_ID, number: '2026/7', status: action === 'approve' ? 'submitted' : 'approved' })
    mockApi('get', '/api/v1/labs/{lab_public_id}/requests/{public_id}/', request)
    await router.navigate({ to: '/labs/$labId/requests/$requestId', params: { labId: LAB_ID, requestId: REQUEST_ID } })
    await user.click(await screen.findByRole('button', { name: trigger }))
    const dialog = await screen.findByRole(action === 'cancel' ? 'alertdialog' : 'dialog')
    if (action === 'cancel') await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'withdrawn')
    if (action === 'ship') {
      await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Basis of the classification' }), 'exempt_non_pathogenic')
      await user.type(within(dialog).getByRole('textbox', { name: 'Responsible person' }), 'Jan Odpovědný')
      await user.type(within(dialog).getByRole('textbox', { name: 'Phone of the responsible person' }), '+420 555 000 111')
      await user.type(within(dialog).getByRole('textbox', { name: 'Carrier' }), 'Example Courier')
    }
    const after = { approve: 'approved', cancel: 'cancelled', ship: 'shipped' } as const
    const done = mockApi('post', `/api/v1/labs/{lab_public_id}/requests/{public_id}/${action}/`, { ...request, status: after[action] })
    const vials = strainPage(free, { ...located(), status })
    await user.click(within(dialog).getByRole('button', { name: confirm }))
    await waitFor(() => expect(done).toHaveLength(1))
    await waitFor(() => expect(client.getQueryState(pulled())?.isInvalidated).toBe(true))
    await router.navigate(toTab('material'))
    // Within the stale time: only an invalidation makes the page ask again.
    await waitFor(() => expect(vials).toHaveLength(1))
  })

  it('confirming a prepared shipment refreshes the vials the strain page shows (#89)', async () => {
    const { router, user } = await openStrainPage('manager', free, located())
    const REQUEST_ID = '00000000-0000-4000-8000-0000000000a1'
    const request = makeRequest({
      public_id: REQUEST_ID,
      number: '2026/7',
      status: 'awaiting_confirmation',
      regulated: true,
      preparations: [makePreparation({ public_id: '00000000-0000-4000-8000-0000000000f2' })],
    })
    mockApi('get', '/api/v1/labs/{lab_public_id}/requests/{public_id}/', request)
    await router.navigate({ to: '/labs/$labId/requests/$requestId', params: { labId: LAB_ID, requestId: REQUEST_ID } })
    await user.click(await screen.findByRole('button', { name: 'Confirm the shipment' }))
    const dialog = await screen.findByRole('alertdialog')
    const done = mockApi('post', '/api/v1/labs/{lab_public_id}/requests/{public_id}/confirm-shipment/', { ...request, status: 'shipped' })
    const vials = strainPage(free, { ...located(), status: 'distributed' })
    await user.click(within(dialog).getByRole('button', { name: 'Confirm and ship' }))
    await waitFor(() => expect(done).toHaveLength(1))
    await router.navigate(toTab('material'))
    await waitFor(() => expect(vials).toHaveLength(1))
  })

  // What waits on Home and the counts on the lab tabs (#69): a deposit or a request that moves
  // refreshes them, so the tab shows the new count without a reload.
  it('starting the check of a deposit refreshes the counts of the lab tabs', async () => {
    signedIn('curator')
    const DEPOSIT = '/api/v1/labs/{lab_public_id}/deposits/{public_id}/'
    const deposit = makeDeposit({ public_id: DEPOSIT_ID, name_as_received: 'T. exempli T2', status: 'received' })
    mockApi('get', DEPOSIT, deposit)
    const before = mockApi('get', '/api/v1/me/overview/', makeOverview({ labs: [makeMyLab({ public_id: LAB_ID, role: 'curator', deposits_to_check: 2 })] }))
    renderApp({ path: `/labs/${LAB_ID}/deposits/${DEPOSIT_ID}` })
    const nav = await screen.findByRole('navigation', { name: 'Lab sections' })
    expect(await within(nav).findByRole('link', { name: 'Deposits, 2 to check' })).toBeInTheDocument()
    expect(before).toHaveLength(1)
    const started = mockApi('post', '/api/v1/labs/{lab_public_id}/deposits/{public_id}/start-check/', { ...deposit, status: 'checking' })
    const after = mockApi('get', '/api/v1/me/overview/', makeOverview({ labs: [makeMyLab({ public_id: LAB_ID, role: 'curator', deposits_to_check: 1 })] }))
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Start checking' }))
    await waitFor(() => expect(started).toHaveLength(1))
    // Within the stale time: only an invalidation makes the tabs ask again.
    expect(await within(nav).findByRole('link', { name: 'Deposits, 1 to check' })).toBeInTheDocument()
    expect(after).toHaveLength(1)
  })

  it('approving a request refreshes the counts of the lab tabs', async () => {
    signedIn('curator')
    const REQUEST_ID = '00000000-0000-4000-8000-0000000000a1'
    const request = makeRequest({ public_id: REQUEST_ID, number: '2026/7', status: 'submitted' })
    mockApi('get', '/api/v1/labs/{lab_public_id}/requests/{public_id}/', request)
    mockApi('get', '/api/v1/me/overview/', makeOverview({ labs: [makeMyLab({ public_id: LAB_ID, role: 'curator', requests_to_decide: 1 })] }))
    renderApp({ path: `/labs/${LAB_ID}/requests/${REQUEST_ID}` })
    const nav = await screen.findByRole('navigation', { name: 'Lab sections' })
    expect(await within(nav).findByRole('link', { name: 'Requests, 1 to decide' })).toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Approve and reserve the vials' }))
    const dialog = await screen.findByRole('dialog')
    const done = mockApi('post', '/api/v1/labs/{lab_public_id}/requests/{public_id}/approve/', { ...request, status: 'approved' })
    const after = mockApi('get', '/api/v1/me/overview/', makeOverview({ labs: [makeMyLab({ public_id: LAB_ID, role: 'curator', requests_to_decide: 0 })] }))
    await user.click(within(dialog).getByRole('button', { name: 'Approve and reserve' }))
    await waitFor(() => expect(done).toHaveLength(1))
    expect(await within(nav).findByRole('link', { name: 'Requests' })).toBeInTheDocument()
    expect(after).toHaveLength(1)
  })

  it("deaccessioning a strain refreshes its material and marks the lab's requests, box grids and what waits stale (#20)", async () => {
    const plain = { ...regulated, restriction_history: [], regulated: false }
    const { client, user } = await openStrainPage('curator', plain)
    const grid = vialKeys.box(LAB_ID, box.public_id)
    const requests = [...requestKeys.lists(LAB_ID), { limit: 20, offset: 0 }]
    client.setQueryData(grid, makeBoxGrid({ public_id: box.public_id }))
    client.setQueryData(requests, page([makeRequest()]))
    const waiting = mockApi('get', '/api/v1/me/overview/', makeOverview())
    const vials = mockApi('get', VIALS, page([{ ...masked, status: 'to_destroy' }]))
    mockApi('post', '/api/v1/labs/{lab_public_id}/strains/{public_id}/deaccession/', {
      ...plain,
      status: 'deaccessioned',
      deaccession: { deaccessioned_at: '2026-10-21T10:00:00Z', cause: 'non_viable', reason: 'no growth', final_use: '' },
    })
    await user.click(await screen.findByRole('button', { name: 'Actions for MYC 42' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Deaccession' }))
    const dialog = await screen.findByRole('alertdialog', { name: 'Deaccession MYC 42?' })
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Cause' }), 'No longer grows')
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'no growth')
    // Counted from here: on a busy machine the first load of the counts can arrive after the
    // recorder was set up, and it is not what this test is about (#60).
    const waitingBefore = waiting.length
    await user.click(within(dialog).getByRole('button', { name: 'Deaccession' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    // The dialog closes only once the material on screen is fresh.
    expect(vials).toHaveLength(1)
    expect(client.getQueryState(grid)?.isInvalidated).toBe(true)
    expect(client.getQueryState(requests)?.isInvalidated).toBe(true)
    // The lab tabs show what waits (their counts): asked again, once.
    expect(waiting.length - waitingBefore).toBe(1)
  })

  it("recording a destruction refreshes the strain's vials and marks the box grids and what waits stale (#160)", async () => {
    const plain = { ...regulated, restriction_history: [], restrictions: [], regulated: false }
    const marked = { ...masked, status: 'to_destroy' as const, status_changed_at: '2026-10-21T10:00:00Z' }
    const { client, user } = await openStrainPage('technician', plain, marked)
    const grid = vialKeys.box(LAB_ID, box.public_id)
    client.setQueryData(grid, makeBoxGrid({ public_id: box.public_id }))
    const waiting = mockApi('get', '/api/v1/me/overview/', makeOverview())
    const vials = mockApi('get', VIALS, page([{ ...marked, status: 'destroyed' }]))
    mockApi('post', '/api/v1/labs/{lab_public_id}/destructions/', makeDestruction())
    await user.click(await screen.findByRole('button', { name: 'Record a destruction' }))
    const dialog = await screen.findByRole('dialog', { name: 'Record a destruction' })
    await user.type(await within(dialog).findByRole('textbox', { name: 'Reason' }), 'Contaminated.')
    const waitingBefore = waiting.length
    const vialsBefore = vials.length
    await user.click(within(dialog).getByRole('button', { name: 'Record and destroy' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    // The dialog closes only once the vials on screen are fresh (the page and the dialog's list).
    expect(vials.length - vialsBefore).toBeGreaterThan(0)
    expect(client.getQueryState(grid)?.isInvalidated).toBe(true)
    // Home's groups (vials to destroy, destructions to confirm): asked again, once.
    expect(waiting.length - waitingBefore).toBe(1)
  })
})
