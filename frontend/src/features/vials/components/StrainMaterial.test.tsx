import { screen, waitFor, within } from '@testing-library/react'
import type { QueryClient } from '@tanstack/react-query'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, describe, expect, it } from 'vitest'
import { allowConsole } from '@/test/console'
import {
  makeBatch,
  makeBoxGrid,
  makeMedium,
  makePassage,
  makeUnitRow,
  makeVial,
  mediumBrief,
  noGrowth,
  page,
  problem,
  validationProblem,
  type Growth,
} from '@/test/factories'
import { holdApi, mockApi, mockApiError, recordRequests } from '@/test/mockApi'
import { vialAction } from '@/test/actions'
import { renderWithProviders } from '@/test/render'
import { vialKeys } from '../api/keys'
import { LOSS_DUTY, type VialPage } from '../schemas'
import { StrainMaterial } from './StrainMaterial'
import { today as czechToday } from '@/lib/dates'

const LAB_ID = '00000000-0000-4000-8000-00000000000a'
const STRAIN_ID = '00000000-0000-4000-8000-0000000000d1'
const REVIVE = '/api/v1/labs/{lab_public_id}/vials/{public_id}/revive/'
const PASSAGES = '/api/v1/labs/{lab_public_id}/passages/'
const BATCHES = '/api/v1/labs/{lab_public_id}/batches/'
const VIALS = '/api/v1/labs/{lab_public_id}/vials/'
const UNITS = '/api/v1/labs/{lab_public_id}/storage-units/'
const MEDIA = '/api/v1/labs/{lab_public_id}/media/'
const REVEAL = '/api/v1/labs/{lab_public_id}/vials/{public_id}/reveal-location/'
const DESTRUCTIONS = '/api/v1/labs/{lab_public_id}/destructions/'

const zero = makePassage({ number: 0 })
const one = makePassage({ number: 1, source_kind: 'passage', source_passage: zero.public_id, parent: zero.public_id })
const lb = makeMedium({ name: 'LB' })
const r2a = makeMedium({ name: 'R2A' })
const old = makeMedium({ name: 'Old agar', retired_at: '2026-10-01T10:00:00Z' })
const lbGrowth: Growth = { medium: mediumBrief(lb), temperature_low_c: 28, temperature_high_c: 28, atmosphere: 'aerobic' }
const freezer = makeUnitRow({ name: 'Freezer A' })
const rack = makeUnitRow({ kind: 'rack', name: 'Rack 1', parent: freezer.public_id, max_risk_group: null })
const box = makeUnitRow({ kind: 'box', name: 'Box 1', parent: rack.public_id, rows: 3, cols: 4, max_risk_group: null })
const placed = makeVial({
  label: 'MYC 42 / 1 / 1',
  placed: true,
  location: { box: box.public_id, box_name: 'Box 1', path: ['Freezer A', 'Rack 1', 'Box 1'], row: 2, col: 3, label: 'B3' },
})
const loose = makeVial({ label: 'MYC 42 / 1 / 2' })
const consumed = makeVial({ label: 'MYC 42 / 1 / 3', status: 'consumed', status_changed_at: '2026-10-02T10:00:00Z' })

function mockMaterial(vials = [placed, loose, consumed]) {
  mockApi('get', PASSAGES, page([zero, one]))
  mockApi('get', BATCHES, page([makeBatch({ number: 1, vials_available: 2 })]))
  mockApi('get', VIALS, page(vials))
  mockApi('get', UNITS, [freezer, rack, box])
  mockApi('get', MEDIA, page([lb, r2a, old]))
  mockApi('get', DESTRUCTIONS, page([]))
}

// The Destruction section (#160) loads the strain's records with the tab.
beforeEach(() => void mockApi('get', DESTRUCTIONS, page([])))

/** Vials number `from` to `to` of a strain with 200 in batch 1 and the rest in batch 2. */
const many = (from: number, to: number) =>
  Array.from({ length: to - from + 1 }, (_, i) => makeVial({ label: `MYC 42 / ${from + i > 200 ? 2 : 1} / ${((from + i - 1) % 200) + 1}` }))

/** The tab as the page drives it: the page of the vials in the page's state (the URL there). */
function Material({
  canHandle,
  limit = 50,
  vial,
  strainGrowth = noGrowth(),
  materialDestroyed = false,
  kinds = [],
  lossReported = false,
  canReportLoss = false,
}: {
  canHandle: boolean
  limit?: number
  vial?: string
  strainGrowth?: Growth
  materialDestroyed?: boolean
  /** The strain's active restriction kinds. */
  kinds?: readonly string[]
  lossReported?: boolean
  canReportLoss?: boolean
}) {
  const [vialPage, setVialPage] = useState<VialPage>({ limit, offset: 0, batch: undefined, vial })
  return (
    <StrainMaterial
      labId={LAB_ID}
      strainId={STRAIN_ID}
      accession="MYC 42"
      canHandle={canHandle}
      canRelease={canHandle}
      materialDestroyed={materialDestroyed}
      restrictionKinds={kinds}
      canConfirmDestruction={false}
      lossReported={lossReported}
      canReportLoss={canReportLoss}
      strainGrowth={strainGrowth}
      vialPage={vialPage}
      onVialPage={(next) => setVialPage((current) => ({ ...current, ...next }))}
    />
  )
}

const render = (canHandle = true, limit = 50, strainGrowth: Growth = noGrowth(), materialDestroyed = false, kinds: readonly string[] = []) =>
  renderWithProviders(<Material canHandle={canHandle} limit={limit} strainGrowth={strainGrowth} materialDestroyed={materialDestroyed} kinds={kinds} />)

describe('StrainMaterial', () => {
  it('asks for the passages, batches and vials of its own strain only (#65)', async () => {
    const passages = mockApi('get', PASSAGES, page([makePassage({ number: 0, strain: STRAIN_ID })]))
    const batches = mockApi('get', BATCHES, page([makeBatch({ number: 1, strain: STRAIN_ID, vials_available: 1 })]))
    const vials = mockApi('get', VIALS, page([loose]))
    mockApi('get', UNITS, [freezer, rack, box])
    mockApi('get', MEDIA, page([lb]))
    await render()
    await screen.findByRole('table', { name: 'Vials' })
    for (const calls of [passages, batches, vials]) {
      expect(calls.length).toBeGreaterThan(0)
      for (const call of calls) expect(call.url.searchParams.get('strain')).toBe(STRAIN_ID)
    }
  })

  it('shows the passages, the batches and where each vial is', async () => {
    mockMaterial()
    await render()
    const vials = await screen.findByRole('table', { name: 'Vials' })
    expect(
      within(vials)
        .getAllByRole('row')
        .slice(1)
        .map((row) => within(row).getAllByRole('cell')[2]?.textContent),
    ).toEqual(['Freezer A / Rack 1 / Box 1, B3', 'Not placed', 'Left the collection'])
    // The passages as a tree from the deposit: passage 1 nested under passage 0.
    const tree = screen.getByRole('list', { name: 'Passages from the deposit' })
    const root = within(tree).getByRole('listitem', { name: 'Passage 0' })
    expect(root).toHaveTextContent(/^Passage 0As receivedSubculture/)
    const grown = within(root).getByRole('list', { name: 'Grown from passage 0' })
    expect(within(grown).getByRole('listitem', { name: 'Passage 1' })).toHaveTextContent(/^Passage 1Subculture of passage 0Subculture$/)
    const batches = screen.getByRole('table', { name: 'Batches' })
    expect(within(batches).getAllByRole('row')[1]).toHaveTextContent(
      '10Frozen at -80 °C, 10 % glycerolDistribution stock2026-10-01Pending checkWaiting for a passed identity, purity and viability check.2 of 3Checks',
    )
    for (const name of ['Batches', 'Vials']) expect(screen.getByRole('region', { name: `${name} table` })).toHaveAttribute('tabindex', '0')
    // A consumed vial has no place and no next state: no actions. The others have one menu each.
    const last = within(vials).getAllByRole('row')[3]
    expect(last && within(last).queryAllByRole('button')).toEqual([])
    expect(last).toHaveTextContent(/None$/)
    expect(
      within(vials)
        .getAllByRole('button')
        .map((b) => b.getAttribute('aria-label')),
    ).toEqual(['Actions for vial MYC 42 / 1 / 1', 'Actions for vial MYC 42 / 1 / 2'])
    expect(screen.getByText('3 vials')).toBeInTheDocument()
  })

  it('pages the vials of a strain with more than 200, with the count of all of them (#72)', async () => {
    mockApi('get', PASSAGES, page([zero]))
    mockApi('get', BATCHES, page([makeBatch({ number: 1, vial_count_created: 200 }), makeBatch({ number: 2, vial_count_created: 30 })]))
    mockApi('get', UNITS, [freezer, rack, box])
    const first = mockApi('get', VIALS, page(many(1, 50), { count: 230 }))
    await render()
    const pager = await screen.findByRole('navigation', { name: 'Pages of the vials' })
    expect(screen.getByText('230 vials')).toBeInTheDocument()
    expect(pager).toHaveTextContent('1 to 50 of 230')
    expect(first[0]?.url.searchParams.get('limit')).toBe('50')
    expect(first[0]?.url.searchParams.get('offset')).toBe('0')
    // The last page: rows 201 to 230, batch 2 included, none dropped.
    const user = userEvent.setup()
    for (const offset of [50, 100, 150, 200]) {
      const next = holdApi('get', VIALS)
      await user.click(within(pager).getByRole('button', { name: 'Next' }))
      await waitFor(() => expect(next.calls).toHaveLength(1))
      expect(next.calls[0]?.url.searchParams.get('offset')).toBe(String(offset))
      next.release(200, page(many(offset + 1, Math.min(offset + 50, 230)), { count: 230 }))
      await waitFor(() => expect(pager).toHaveTextContent(`${offset + 1} to ${Math.min(offset + 50, 230)} of 230`))
    }
    const rows = within(screen.getByRole('table', { name: 'Vials' }))
      .getAllByRole('row')
      .slice(1)
    expect(rows).toHaveLength(30)
    expect(rows[29]).toHaveTextContent('MYC 42 / 2 / 30')
    expect(within(pager).getByRole('button', { name: 'Next' })).toHaveAttribute('aria-disabled', 'true')
  })

  it('narrows the vials to one batch, from the first page, and says how many there are in all', async () => {
    const two = makeBatch({ number: 2, vial_count_created: 30 })
    mockApi('get', PASSAGES, page([zero]))
    mockApi('get', BATCHES, page([makeBatch({ number: 1, vial_count_created: 200 }), two]))
    mockApi('get', UNITS, [freezer, rack, box])
    mockApi('get', VIALS, page([placed], { count: 230 }))
    await render()
    await screen.findByText('230 vials')
    const narrowed = mockApi('get', VIALS, page([loose], { count: 30 }))
    await userEvent.setup().selectOptions(screen.getByRole('combobox', { name: 'Batch' }), two.public_id)
    expect(await screen.findByText('30 vials of batch 2, of 230 in all.')).toBeInTheDocument()
    expect(narrowed[0]?.url.searchParams.get('batch')).toBe(two.public_id)
    expect(narrowed[0]?.url.searchParams.get('offset')).toBe('0')
    expect(screen.getByRole('combobox', { name: 'Batch' })).toHaveFocus()
  })

  it('shows only the vial a search opened, until Show every vial, which leaves the focus on the Vials heading (#76)', async () => {
    mockApi('get', PASSAGES, page([zero]))
    mockApi('get', BATCHES, page([makeBatch({ number: 1 })]))
    mockApi('get', UNITS, [freezer, rack, box])
    const narrowed = mockApi('get', VIALS, page([placed]))
    await renderWithProviders(<Material canHandle vial={placed.public_id} />)
    const vials = await screen.findByRole('table', { name: 'Vials' })
    expect(within(vials).getAllByRole('row')).toHaveLength(2)
    expect(narrowed[0]?.url.searchParams.get('vial')).toBe(placed.public_id)
    expect(screen.getByText('Only the vial you searched for.')).toBeInTheDocument()
    const every = mockApi('get', VIALS, page([placed, loose, consumed]))
    await userEvent.setup().click(screen.getByRole('button', { name: 'Show every vial' }))
    expect(await screen.findByText('3 vials')).toBeInTheDocument()
    expect(every[0]?.url.searchParams.has('vial')).toBe(false)
    expect(screen.queryByText('Only the vial you searched for.')).toBeNull()
    expect(screen.getByRole('heading', { level: 2, name: 'Vials' })).toHaveFocus()
  })

  it('offers no bench work to a viewer and loads no boxes for one', async () => {
    mockMaterial()
    const boxes = recordRequests('get', UNITS)
    await render(false)
    await screen.findByRole('table', { name: 'Vials' })
    expect(screen.queryByRole('button', { name: 'Preserve a batch' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Subculture|Move|Place|Change the state|Revive|Actions/ })).not.toBeInTheDocument()
    expect(screen.queryAllByRole('checkbox')).toEqual([])
    expect(boxes).toHaveLength(0)
  })

  it('places the chosen vials in no box into one box in one step and refreshes the strain and every box grid (#77)', async () => {
    const second = makeVial({ label: 'MYC 42 / 1 / 4' })
    mockMaterial([placed, loose, second, consumed])
    mockApi('get', '/api/v1/labs/{lab_public_id}/boxes/{public_id}/', makeBoxGrid({ public_id: box.public_id, rows: 3, cols: 4 }))
    const calls = mockApi('post', '/api/v1/labs/{lab_public_id}/boxes/{public_id}/place/', {
      vials: [
        { ...loose, placed: true },
        { ...second, placed: true },
      ],
    })
    const { client } = await render()
    const elsewhere = vialKeys.box(LAB_ID, '00000000-0000-4000-8000-0000000000b9')
    client.setQueryData(elsewhere, makeBoxGrid())
    const user = userEvent.setup()
    const vials = await screen.findByRole('table', { name: 'Vials' })
    // Only vials in no box and in the collection can be chosen.
    expect(
      within(vials)
        .getAllByRole('checkbox')
        .map((c) => c.closest('label')?.textContent),
    ).toEqual(['MYC 42 / 1 / 2', 'MYC 42 / 1 / 4'])
    const place = screen.getByRole('button', { name: 'Place in a box' })
    expect(place).toHaveAttribute('aria-disabled', 'true')
    expect(place).toHaveAccessibleDescription('Choose the vials in no box first.')
    await user.click(place)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await user.click(screen.getByRole('checkbox', { name: 'Every vial in no box on this page (2)' }))
    const open = screen.getByRole('button', { name: 'Place 2 vials in a box' })
    await user.click(open)
    const dialog = await screen.findByRole('dialog', { name: 'Place 2 vials in a box' })
    await user.selectOptions(await within(dialog).findByRole('combobox', { name: 'Box' }), box.public_id)
    await within(dialog).findByRole('grid', { name: 'Free positions of Freezer A / Rack 1 / Box 1' })
    await user.click(within(dialog).getByRole('button', { name: 'Place vials' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({
      placements: [
        { vial: loose.public_id, row: 1, col: 1 },
        { vial: second.public_id, row: 1, col: 2 },
      ],
    })
    expect(calls[0]?.url.pathname).toBe(`/api/v1/labs/${LAB_ID}/boxes/${box.public_id}/place/`)
    expect(client.getQueryState(elsewhere)?.isInvalidated).toBe(true)
    expect(document.activeElement).not.toBe(document.body)
  })

  it('says when there is nothing yet, and shows a failed load with a retry', async () => {
    allowConsole(/API error 500/)
    mockApi('get', PASSAGES, page([]))
    mockApi('get', BATCHES, page([]))
    mockApiError('get', VIALS, 500)
    await render(false)
    expect(await screen.findByText('No passage yet. A strain gets passage 0 when its deposit is accepted.')).toBeInTheDocument()
    expect(screen.getByText('No batch preserved yet.')).toBeInTheDocument()
    expect(await screen.findByText(/Could not load the vials/)).toBeInTheDocument()
    mockApi('get', VIALS, page([]))
    await userEvent.setup().click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('No vial yet.')).toBeInTheDocument()
  })

  it('preserves a batch into a box by keyboard and refreshes the lists', async () => {
    mockMaterial()
    const calls = mockApi('post', BATCHES, makeBatch({ number: 2 }))
    await render()
    const user = userEvent.setup()
    const trigger = await screen.findByRole('button', { name: 'Preserve a batch' })
    // #65: only the requests after the first load count as a refresh.
    await screen.findByRole('table', { name: 'Vials' })
    const reloads = recordRequests('get', BATCHES)
    trigger.focus()
    await user.keyboard('{Enter}')
    const dialog = await screen.findByRole('dialog', { name: 'Preserve a batch of MYC 42' })
    const passage = within(dialog).getByRole('combobox', { name: 'Passage' })
    await waitFor(() => expect(passage).toHaveFocus())
    expect(passage).toHaveValue(one.public_id) // the latest passage first
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Purpose' }), 'seed')
    await user.type(within(dialog).getByRole('textbox', { name: 'Protectant' }), ' 10 % glycerol ')
    await user.type(within(dialog).getByRole('textbox', { name: 'Number of vials' }), '5')
    const boxField = await within(dialog).findByRole('combobox', { name: 'Box' })
    expect(
      within(boxField)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['Do not place them yet', 'Freezer A / Rack 1 / Box 1, 12 free'])
    await user.selectOptions(boxField, box.public_id)
    await user.tab() // Cancel
    await user.tab()
    expect(within(dialog).getByRole('button', { name: 'Preserve batch' })).toHaveFocus()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({
      passage: one.public_id,
      method: 'cryo_minus80',
      purpose: 'seed',
      cryoprotectant: '10 % glycerol',
      preserved_on: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
      vial_count: 5,
      box: box.public_id,
      within_permit: false,
    })
    expect(calls[0]?.headers.get('X-CSRFToken')).toBeTruthy()
    await waitFor(() => expect(reloads.length).toBeGreaterThan(0))
    await waitFor(() => expect(trigger).toHaveFocus())
  })

  it('asks to confirm a permit quantity the app does not measure, then sends it with the batch (#170)', async () => {
    mockMaterial()
    const limit = 'The permit allows at most 0.5 g of B.2.2 held at one time, a quantity the app does not measure. Confirm the lab stays within it.'
    mockApiError('post', BATCHES, 422, {
      ...problem(422, { code: 'within_permit_unconfirmed', detail: limit }),
      errors: [{ attr: 'within_permit', code: 'within_permit_unconfirmed', detail: limit }],
    })
    await render()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Preserve a batch' }))
    const dialog = await screen.findByRole('dialog', { name: 'Preserve a batch of MYC 42' })
    expect(within(dialog).queryByRole('checkbox')).not.toBeInTheDocument()
    await user.type(within(dialog).getByRole('textbox', { name: 'Number of vials' }), '2')
    await user.click(within(dialog).getByRole('button', { name: 'Preserve batch' }))
    expect(await within(dialog).findByText(limit)).toBeInTheDocument()
    expect(within(dialog).getByText('Confirm the lab stays within its permit, then preserve again.')).toBeInTheDocument()
    const calls = mockApi('post', BATCHES, makeBatch({ number: 2 }))
    await user.click(within(dialog).getByRole('checkbox', { name: 'The lab stays within this quantity of its permit' }))
    await user.click(within(dialog).getByRole('button', { name: 'Preserve batch' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toMatchObject({ vial_count: 2, within_permit: true })
  })

  it.each([
    [
      'agent_not_covered',
      "No valid permit of the lab covers this strain's agent: nothing new is grown or preserved from it. Its vials are handed over to another holder or destroyed (act 281/2002 Sb., § 13 k)).",
    ],
    [
      'over_permit_quantity',
      'The lab would hold more vials of this agent than its permit allows at one time. Preserve fewer vials, or hand some over or destroy them first.',
    ],
  ])('says in its own words when the lab permit refuses a batch: %s (#170)', async (code, text) => {
    mockMaterial()
    mockApiError('post', BATCHES, 422, problem(422, { code, detail: 'server words' }))
    await render()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Preserve a batch' }))
    const dialog = await screen.findByRole('dialog', { name: 'Preserve a batch of MYC 42' })
    await user.type(within(dialog).getByRole('textbox', { name: 'Number of vials' }), '2')
    await user.click(within(dialog).getByRole('button', { name: 'Preserve batch' }))
    expect(await within(dialog).findByText(text)).toBeInTheDocument()
    expect(dialog).not.toHaveTextContent('server words')
  })

  it('checks the batch form before sending, and puts a full box on the box field', async () => {
    mockMaterial()
    mockApiError('post', BATCHES, 400, validationProblem([{ attr: 'box', code: 'box_full', detail: 'This box has 1 free positions, the batch 5 vials.' }]))
    const held = recordRequests('post', BATCHES)
    await render()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Preserve a batch' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Preserve batch' }))
    const count = within(dialog).getByRole('textbox', { name: 'Number of vials' })
    expect(count).toHaveAccessibleDescription('1 to 200 Enter how many vials')
    expect(count).toHaveFocus()
    expect(held).toHaveLength(0)
    await user.type(count, '201')
    await user.click(within(dialog).getByRole('button', { name: 'Preserve batch' }))
    expect(count).toHaveAccessibleDescription('1 to 200 A batch has 1 to 200 vials')
    await user.clear(count)
    await user.type(count, '5')
    await user.selectOptions(await within(dialog).findByRole('combobox', { name: 'Box' }), box.public_id)
    await user.click(within(dialog).getByRole('button', { name: 'Preserve batch' }))
    const boxField = within(dialog).getByRole('combobox', { name: 'Box' })
    await waitFor(() => expect(boxField).toHaveAccessibleDescription(/This box has 1 free positions, the batch 5 vials\.$/))
    expect(boxField).toHaveFocus()
    expect(dialog).toBeInTheDocument()
  })

  it('preserves nothing with the last valid vial count or date while the field shows an invalid one (#111)', async () => {
    mockMaterial()
    const calls = mockApi('post', BATCHES, makeBatch({ number: 2 }))
    await render()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Preserve a batch' }))
    const dialog = await screen.findByRole('dialog', { name: 'Preserve a batch of MYC 42' })
    const today = czechToday()
    const cases: readonly (readonly [string, string, readonly string[], RegExp])[] = [
      ['Number of vials', '5', ['5x', '0', '-1', '1,5', '201'], /Enter a whole number|A batch has 1 to 200 vials/],
      ['Preserved on', today, ['2026-13-45', '12.10.2026', '2999-01-01'], /Enter a date as YYYY-MM-DD|This date is in the future/],
    ]
    for (const [label, valid, invalid, message] of cases) {
      const input = within(dialog).getByRole('textbox', { name: label })
      await user.clear(input)
      await user.type(input, valid)
      for (const typed of invalid) {
        await user.clear(input)
        await user.type(input, typed)
        await user.click(within(dialog).getByRole('button', { name: 'Preserve batch' }))
        await waitFor(() => expect(input).toHaveAccessibleDescription(message))
        expect(input).toHaveValue(typed)
        expect(calls).toHaveLength(0)
      }
      await user.clear(input)
      await user.type(input, valid)
    }
  })

  it('moves a vial to a position chosen by box, row and column', async () => {
    mockMaterial()
    const calls = mockApi('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/place/', placed)
    await render()
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 1', 'Move')
    const dialog = await screen.findByRole('dialog', { name: 'Move vial MYC 42 / 1 / 1' })
    const boxField = await within(dialog).findByRole('combobox', { name: 'Box' })
    expect(boxField).toHaveValue(box.public_id) // where it is now
    const row = within(dialog).getByRole('combobox', { name: 'Row' })
    expect(row).toHaveValue('2')
    expect(
      within(row)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['Choose', 'A', 'B', 'C'])
    await user.selectOptions(row, '3')
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Column' }), '4')
    await user.click(within(dialog).getByRole('button', { name: 'Move vial' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({ box: box.public_id, row: 3, col: 4 })
  })

  // The box grids show where vials are: a write here may change any box (#64).
  it.each([
    ['move', 'Move vial MYC 42 / 1 / 1', 'Move vial', '/api/v1/labs/{lab_public_id}/vials/{public_id}/place/', 'Move'],
    ['state change', 'Change the state of vial MYC 42 / 1 / 1', 'Save state', '/api/v1/labs/{lab_public_id}/vials/{public_id}/status/', 'Change state'],
  ] as const)('a %s marks every box grid of the lab stale, not other strains', async (_, open, confirm, path, item) => {
    mockMaterial()
    mockApi('post', path, placed, { status: 200 })
    const { client } = await render()
    const here = vialKeys.box(LAB_ID, box.public_id)
    const elsewhere = vialKeys.box(LAB_ID, '00000000-0000-4000-8000-0000000000b9')
    const otherStrain = vialKeys.vialPage(LAB_ID, '00000000-0000-4000-8000-0000000000d9', { limit: 50, offset: 0, batch: undefined })
    client.setQueryData(here, makeBoxGrid())
    client.setQueryData(elsewhere, makeBoxGrid())
    client.setQueryData(otherStrain, page([]))
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 1', item)
    const dialog = await screen.findByRole('dialog', { name: open })
    if (confirm === 'Save state') {
      await user.selectOptions(within(dialog).getByRole('combobox', { name: 'New state' }), 'consumed')
      await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'used up')
    } else {
      await within(dialog).findByRole('combobox', { name: 'Box' })
      await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Row' }), '3')
    }
    await user.click(within(dialog).getByRole('button', { name: confirm }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(client.getQueryState(here)?.isInvalidated).toBe(true)
    expect(client.getQueryState(elsewhere)?.isInvalidated).toBe(true)
    expect(client.getQueryState(otherStrain)?.isInvalidated).toBe(false)
  })

  it('says the boxes did not load, in the place and the preserve dialogs, not that there are none', async () => {
    allowConsole(/API error 500/)
    mockApi('get', PASSAGES, page([zero, one]))
    mockApi('get', BATCHES, page([makeBatch({ number: 1, vials_available: 2 })]))
    mockApi('get', VIALS, page([placed, loose, consumed]))
    mockApiError('get', UNITS, 500)
    await render()
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 2', 'Place')
    const place = await screen.findByRole('dialog', { name: 'Place vial MYC 42 / 1 / 2' })
    expect(await within(place).findByText('Could not load the boxes. Close this dialog and try again.')).toBeInTheDocument()
    expect(within(place).queryByRole('combobox', { name: 'Box' })).not.toBeInTheDocument()
    expect(within(place).queryByText('Loading the boxes…')).not.toBeInTheDocument()
    await user.click(within(place).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(place).not.toBeInTheDocument())
    await user.click(screen.getByRole('button', { name: 'Preserve a batch' }))
    const preserve = await screen.findByRole('dialog', { name: 'Preserve a batch of MYC 42' })
    expect(within(preserve).getByText(/Could not load the boxes, so the vials cannot be placed now/)).toBeInTheDocument()
  })

  it('places a loose vial and says inside the dialog when the position is taken', async () => {
    mockMaterial()
    mockApiError('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/place/', 409, problem(409, { code: 'position_taken' }))
    await render()
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 2', 'Place')
    const dialog = await screen.findByRole('dialog', { name: 'Place vial MYC 42 / 1 / 2' })
    await user.click(within(dialog).getByRole('button', { name: 'Place vial' }))
    expect(within(dialog).getByRole('combobox', { name: 'Box' })).toHaveAccessibleDescription('Choose the box')
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Box' }), box.public_id)
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Row' }), '1')
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Column' }), '1')
    await user.click(within(dialog).getByRole('button', { name: 'Place vial' }))
    expect(await within(dialog).findByText('Another vial is in this position. Choose another one.')).toBeInTheDocument()
    expect(dialog).toHaveAccessibleDescription(/Another vial is in this position/)
  })

  it('changes a state along the allowed edges, with a reason', async () => {
    mockMaterial()
    const calls = mockApi('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/status/', { ...loose, status: 'quarantined' })
    await render()
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 2', 'Change state')
    const dialog = await screen.findByRole('dialog', { name: 'Change the state of vial MYC 42 / 1 / 2' })
    const state = within(dialog).getByRole('combobox', { name: 'New state' })
    expect(
      within(state)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['Quarantined', 'To destroy', 'Consumed', 'Lost', 'Entered in error'])
    await user.click(within(dialog).getByRole('button', { name: 'Save state' }))
    expect(within(dialog).getByRole('textbox', { name: 'Reason' })).toHaveAccessibleDescription('Stored for good with the change. Name no person. Say why')
    expect(calls).toHaveLength(0)
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'contamination suspected')
    await user.click(within(dialog).getByRole('button', { name: 'Save state' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({ status: 'quarantined', reason: 'contamination suspected' })
  })

  it('offers a found vial of a strain whose material was destroyed only "To destroy", and says why (#150)', async () => {
    const found = makeVial({ label: 'MYC 42 / 1 / 4', status: 'lost', status_changed_at: '2026-10-02T10:00:00Z' })
    mockMaterial([found])
    const calls = mockApi('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/status/', { ...found, status: 'to_destroy' })
    await render(true, 50, noGrowth(), true)
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 4', 'Change state')
    const dialog = await screen.findByRole('dialog', { name: 'Change the state of vial MYC 42 / 1 / 4' })
    expect(dialog).toHaveAccessibleDescription(/Now lost\. Its strain was deaccessioned and its material destroyed: a found vial goes to destruction\./)
    const state = within(dialog).getByRole('combobox', { name: 'New state' })
    expect(
      within(state)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['To destroy'])
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'Found behind the rack.')
    await user.click(within(dialog).getByRole('button', { name: 'Save state' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({ status: 'to_destroy', reason: 'Found behind the rack.' })
  })

  it('offers a found vial of a strain whose material was kept "Available" as before (#150)', async () => {
    mockMaterial([makeVial({ label: 'MYC 42 / 1 / 4', status: 'lost', status_changed_at: '2026-10-02T10:00:00Z' })])
    await render()
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 4', 'Change state')
    const dialog = await screen.findByRole('dialog', { name: 'Change the state of vial MYC 42 / 1 / 4' })
    expect(dialog).toHaveAccessibleDescription('Now lost. A vial that is consumed, lost or entered in error leaves its position.')
    const state = within(dialog).getByRole('combobox', { name: 'New state' })
    expect(
      within(state)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['Available'])
  })

  it.each([
    ['without restrictions', []],
    ['regulated', ['dual_use']],
  ])('offers a vial to destroy of a strain %s no state: a destruction record destroys it (#160)', async (_case, kinds) => {
    const marked = makeVial({ label: 'MYC 42 / 1 / 5', status: 'to_destroy', status_changed_at: '2026-10-02T10:00:00Z' })
    mockMaterial([marked, loose])
    await render(true, 50, noGrowth(), false, kinds)
    const user = userEvent.setup()
    // Its menu still places it, but has no state to change to.
    await user.click(await screen.findByRole('button', { name: 'Actions for vial MYC 42 / 1 / 5' }))
    expect((await screen.findAllByRole('menuitem')).map((item) => item.textContent)).toEqual(['Place'])
    await user.keyboard('{Escape}')
    await vialAction(user, 'MYC 42 / 1 / 2', 'Change state')
    const dialog = await screen.findByRole('dialog', { name: 'Change the state of vial MYC 42 / 1 / 2' })
    expect(dialog).toHaveAccessibleDescription(
      'Now available. A vial marked to destroy is destroyed with a destruction record, in the Destruction section of this tab. A vial that is consumed, lost or entered in error leaves its position.',
    )
    const state = within(dialog).getByRole('combobox', { name: 'New state' })
    expect(
      within(state)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['Quarantined', 'To destroy', 'Consumed', 'Lost', 'Entered in error'])
  })

  it.each([
    ['a VRAT or RAT strain, when Lost is chosen', true, 'lost', true],
    ['a VRAT or RAT strain, when another state is chosen', true, 'quarantined', false],
    ['a strain of another restriction or none', false, 'lost', false],
  ])('states the duty to report a loss to the police for %s (#159)', async (_case, lossReported, chosen, shown) => {
    mockMaterial([loose])
    await renderWithProviders(<Material canHandle lossReported={lossReported} kinds={lossReported ? ['cz_rat'] : []} />)
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 2', 'Change state')
    const dialog = await screen.findByRole('dialog', { name: 'Change the state of vial MYC 42 / 1 / 2' })
    const state = within(dialog).getByRole('combobox', { name: 'New state' })
    await user.selectOptions(state, chosen)
    expect(state).toHaveAccessibleDescription(shown ? LOSS_DUTY : '')
    expect(within(dialog).queryByText(/Act 281\/2002 Sb\., § 5\(5\)/) !== null).toBe(shown)
  })

  it('shows a lost VRAT or RAT vial as not reported, and a manager records the report (#159)', async () => {
    const due = makeVial({
      label: 'MYC 42 / 1 / 6',
      status: 'lost',
      status_changed_at: '2026-10-02T10:00:00.123456Z',
      police_report: { reported_on: null, reference: null },
    })
    const done = makeVial({
      label: 'MYC 42 / 1 / 7',
      status: 'lost',
      status_changed_at: '2026-10-01T10:00:00Z',
      police_report: { reported_on: '2026-10-01', reference: 'KRPB-1/TČ-2026' },
    })
    mockMaterial([due, done])
    const calls = mockApi('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/loss-report/', {
      ...due,
      police_report: { reported_on: '2026-10-02', reference: 'KRPB-2' },
    })
    await renderWithProviders(<Material canHandle lossReported kinds={['cz_rat']} canReportLoss />)
    const vials = await screen.findByRole('table', { name: 'Vials' })
    const [dueRow, doneRow] = within(vials).getAllByRole('row').slice(1)
    expect(dueRow).toHaveTextContent('LostNot reported to the police yet')
    expect(doneRow).toHaveTextContent('LostReported to the police on 2026-10-01, reference KRPB-1/TČ-2026')
    const user = userEvent.setup()
    // The reported loss offers no second record.
    await user.click(screen.getByRole('button', { name: 'Actions for vial MYC 42 / 1 / 7' }))
    expect((await screen.findAllByRole('menuitem')).map((item) => item.textContent)).toEqual(['Change state'])
    await user.keyboard('{Escape}')
    await user.click(screen.getByRole('button', { name: 'Actions for vial MYC 42 / 1 / 6' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Record the police report' }))
    const dialog = await screen.findByRole('dialog', { name: 'Record the police report of vial MYC 42 / 1 / 6' })
    expect(dialog).toHaveAccessibleDescription(/Act 281\/2002 Sb\., § 5\(5\)/)
    const day = within(dialog).getByRole('textbox', { name: 'Reported on' })
    await user.clear(day)
    await user.type(day, '2026-10-02')
    await user.click(within(dialog).getByRole('button', { name: 'Record report' }))
    // Reference and reason are required before anything is sent.
    expect(within(dialog).getByRole('textbox', { name: 'Police reference' })).toHaveAccessibleDescription(
      'As the police wrote it. Name no person. Give the reference the police gave the report',
    )
    expect(within(dialog).getByRole('textbox', { name: 'Reason' })).toHaveAccessibleDescription('Stored for good with the change. Name no person. Say why')
    expect(calls).toHaveLength(0)
    await user.type(within(dialog).getByRole('textbox', { name: 'Police reference' }), ' KRPB-2 ')
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'Reported at the station.')
    await user.click(within(dialog).getByRole('button', { name: 'Record report' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({
      lost_at: '2026-10-02T10:00:00.123456Z',
      reported_on: '2026-10-02',
      reference: 'KRPB-2',
      reason: 'Reported at the station.',
    })
  })

  it('shows the escape notice a lost VRAT vial owes and a manager records it (#184)', async () => {
    const due = makeVial({
      label: 'MYC 42 / 1 / 8',
      status: 'lost',
      status_changed_at: '2026-10-02T10:00:00.123456Z',
      escape_notices: [{ authority: 'sujb', notified_on: null, reference: null }],
    })
    mockMaterial([due])
    const calls = mockApi('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/escape-notice/', {
      ...due,
      escape_notices: [{ authority: 'sujb', notified_on: '2026-10-02', reference: 'SÚJB-ESC-1' }],
    })
    await renderWithProviders(<Material canHandle lossReported kinds={['cz_vrat']} canReportLoss />)
    const vials = await screen.findByRole('table', { name: 'Vials' })
    expect(within(vials).getAllByRole('row')[1]).toHaveTextContent('LostEscape not notified to SÚJB yet')
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Actions for vial MYC 42 / 1 / 8' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Record the escape notice to SÚJB' }))
    const dialog = await screen.findByRole('dialog', { name: 'Record the escape notice of vial MYC 42 / 1 / 8 to SÚJB' })
    expect(dialog).toHaveAccessibleDescription(/Act 281\/2002 Sb\., § 13 l\)/)
    const day = within(dialog).getByRole('textbox', { name: 'Notified on' })
    await user.clear(day)
    await user.type(day, '2026-10-02')
    await user.type(within(dialog).getByRole('textbox', { name: 'SÚJB reference' }), ' SÚJB-ESC-1 ')
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'Notified by the data box.')
    await user.click(within(dialog).getByRole('button', { name: 'Record notice' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({
      lost_at: '2026-10-02T10:00:00.123456Z',
      authority: 'sujb',
      notified_on: '2026-10-02',
      reference: 'SÚJB-ESC-1',
      reason: 'Notified by the data box.',
    })
  })

  it('offers the record of a police report to managers only (#159)', async () => {
    const due = makeVial({
      label: 'MYC 42 / 1 / 6',
      status: 'lost',
      status_changed_at: '2026-10-02T10:00:00Z',
      police_report: { reported_on: null, reference: null },
    })
    mockMaterial([due])
    await renderWithProviders(<Material canHandle lossReported kinds={['cz_rat']} />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Actions for vial MYC 42 / 1 / 6' }))
    expect((await screen.findAllByRole('menuitem')).map((item) => item.textContent)).toEqual(['Change state'])
  })

  it('names a loss found and lost again since the page loaded, inside the report dialog (#159)', async () => {
    const due = makeVial({
      label: 'MYC 42 / 1 / 6',
      status: 'lost',
      status_changed_at: '2026-10-02T10:00:00Z',
      police_report: { reported_on: null, reference: null },
    })
    mockMaterial([due])
    mockApiError('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/loss-report/', 409, problem(409, { code: 'loss_changed' }))
    await renderWithProviders(<Material canHandle lossReported kinds={['cz_rat']} canReportLoss />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Actions for vial MYC 42 / 1 / 6' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Record the police report' }))
    const dialog = await screen.findByRole('dialog', { name: 'Record the police report of vial MYC 42 / 1 / 6' })
    await user.type(within(dialog).getByRole('textbox', { name: 'Police reference' }), 'KRPB-2')
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'Reported.')
    await user.click(within(dialog).getByRole('button', { name: 'Record report' }))
    expect(
      await within(dialog).findByText('This vial was found and lost again since the page was loaded. Reload and record the report of the new loss.'),
    ).toBeInTheDocument()
  })

  it('offers no "entered in error" for a vial whose state changed before', async () => {
    mockMaterial([makeVial({ label: 'MYC 42 / 2 / 1', status_changed_at: '2026-10-02T10:00:00Z' })])
    await render()
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 2 / 1', 'Change state')
    const state = within(await screen.findByRole('dialog')).getByRole('combobox', { name: 'New state' })
    expect(within(state).queryByRole('option', { name: 'Entered in error' })).not.toBeInTheDocument()
  })

  it('revives a vial after a confirmation that names the cost', async () => {
    mockMaterial()
    const calls = mockApi('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/revive/', makePassage({ number: 2, source_kind: 'vial' }))
    await render()
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 2', 'Revive')
    const dialog = await screen.findByRole('alertdialog', { name: 'Revive vial MYC 42 / 1 / 2?' })
    expect(within(dialog).getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await user.click(within(dialog).getByRole('button', { name: 'Revive vial' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls).toHaveLength(1)
    expect(calls[0]?.body).toEqual({})
  })

  it('starts a revival from the growth conditions of the strain and sends none while they are unchanged (T6)', async () => {
    mockMaterial()
    const calls = mockApi('post', REVIVE, makePassage({ number: 2, source_kind: 'vial' }))
    await render(true, 50, lbGrowth)
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 2', 'Revive')
    const dialog = await screen.findByRole('alertdialog', { name: 'Revive vial MYC 42 / 1 / 2?' })
    await waitFor(() => expect(within(dialog).getByRole('combobox', { name: 'Medium' })).toHaveDisplayValue('LB'))
    expect(within(dialog).getByRole('textbox', { name: 'Temperature °C' })).toHaveValue('28')
    expect(within(dialog).getByRole('combobox', { name: 'Atmosphere' })).toHaveDisplayValue('Aerobic')
    await user.click(within(dialog).getByRole('button', { name: 'Revive vial' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({})
  })

  it('records the growth conditions a revival used when the person changes them (T6)', async () => {
    mockMaterial()
    const calls = mockApi('post', REVIVE, makePassage({ number: 2, source_kind: 'vial' }))
    await render(true, 50, lbGrowth)
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 2', 'Revive')
    const dialog = await screen.findByRole('alertdialog', { name: 'Revive vial MYC 42 / 1 / 2?' })
    await waitFor(() => expect(within(dialog).getByRole('combobox', { name: 'Medium' })).toHaveDisplayValue('LB'))
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Medium' }), 'R2A')
    await user.clear(within(dialog).getByRole('textbox', { name: 'Temperature °C' }))
    await user.type(within(dialog).getByRole('textbox', { name: 'Temperature °C' }), '30')
    await user.click(within(dialog).getByRole('button', { name: 'Revive vial' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({ growth: { medium: r2a.public_id, temperature_low_c: 30, temperature_high_c: null, atmosphere: 'aerobic' } })
  })

  it('keeps the dialog open and names the field when the server refuses the temperature', async () => {
    mockMaterial()
    mockApiError('post', REVIVE, 400, validationProblem([{ attr: 'temperature_low_c', code: 'invalid', detail: 'Use whole degrees.' }]))
    await render(true, 50, lbGrowth)
    const user = userEvent.setup()
    await vialAction(user, 'MYC 42 / 1 / 2', 'Revive')
    const dialog = await screen.findByRole('alertdialog', { name: 'Revive vial MYC 42 / 1 / 2?' })
    await waitFor(() => expect(within(dialog).getByRole('combobox', { name: 'Medium' })).toHaveDisplayValue('LB'))
    await user.clear(within(dialog).getByRole('textbox', { name: 'Temperature °C' }))
    await user.type(within(dialog).getByRole('textbox', { name: 'Temperature °C' }), '30')
    await user.click(within(dialog).getByRole('button', { name: 'Revive vial' }))
    await waitFor(() => expect(within(dialog).getByRole('textbox', { name: 'Temperature °C' })).toHaveAccessibleDescription(/Use whole degrees\.$/))
    expect(dialog).toBeInTheDocument()
  })

  it('shows what each passage was grown on, and nothing for a passage with none recorded (V9)', async () => {
    mockApi('get', PASSAGES, page([{ ...zero, growth: lbGrowth }, one]))
    mockApi('get', BATCHES, page([]))
    mockApi('get', VIALS, page([]))
    mockApi('get', UNITS, [])
    mockApi('get', MEDIA, page([lb]))
    await render()
    const root = await screen.findByRole('listitem', { name: 'Passage 0' })
    expect(within(root).getByText('Grown on: LB, 28 °C, Aerobic')).toBeInTheDocument()
    expect(within(root).getAllByText(/Grown on:/)).toHaveLength(1)
  })

  it('records a subculture of a passage', async () => {
    mockMaterial()
    const calls = mockApi('post', PASSAGES, makePassage({ number: 2, source_kind: 'passage' }))
    await render()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Subculture passage 1' }))
    const dialog = await screen.findByRole('dialog', { name: 'Subculture passage 1' })
    await user.click(within(dialog).getByRole('button', { name: 'Record subculture' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({ source_passage: one.public_id })
  })

  it("records a subculture on other conditions than the strain's when the person changes them", async () => {
    mockMaterial()
    const calls = mockApi('post', PASSAGES, makePassage({ number: 2, source_kind: 'passage' }))
    await render(true, 50, lbGrowth)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Subculture passage 1' }))
    const dialog = await screen.findByRole('dialog', { name: 'Subculture passage 1' })
    await waitFor(() => expect(within(dialog).getByRole('combobox', { name: 'Atmosphere' })).toHaveDisplayValue('Aerobic'))
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Atmosphere' }), 'Anaerobic')
    await user.click(within(dialog).getByRole('button', { name: 'Record subculture' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({
      source_passage: one.public_id,
      growth: { medium: lb.public_id, temperature_low_c: 28, temperature_high_c: null, atmosphere: 'anaerobic' },
    })
  })

  it('offers a retired medium only when the strain is on it', async () => {
    mockMaterial()
    await render(true, 50, { ...lbGrowth, medium: mediumBrief(old) })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Subculture passage 1' }))
    const dialog = await screen.findByRole('dialog', { name: 'Subculture passage 1' })
    await waitFor(() => expect(within(dialog).getByRole('combobox', { name: 'Medium' })).toHaveDisplayValue('Old agar (retired)'))
    expect(
      within(within(dialog).getByRole('combobox', { name: 'Medium' }))
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['No medium', 'LB', 'R2A', 'Old agar (retired)'])
  })
})

const answer = {
  location: { box: '00000000-0000-4000-8000-000000000b01', box_name: 'Box R', path: ['Freezer A', 'Rack 1', 'Box R'], row: 1, col: 2, label: 'A2' },
}
/** Mutations that still hold an answer, a revealed location among them. */
const revealed = (client: QueryClient) =>
  client
    .getMutationCache()
    .getAll()
    .filter((m) => m.state.data !== undefined)

describe('the location of a regulated strain', () => {
  const masked = makeVial({ label: 'MYC 7 / 1 / 1', placed: true, location_masked: true })

  it('is hidden without a way to reveal it for a reader without the grant', async () => {
    mockMaterial([masked])
    const reveals = recordRequests('post', REVEAL)
    await render()
    const vials = await screen.findByRole('table', { name: 'Vials' })
    const row = within(vials).getAllByRole('row')[1]
    expect(row && within(row).getAllByRole('cell')[2]).toHaveTextContent('Hidden: regulated strain')
    expect(screen.queryByRole('button', { name: /Reveal/ })).not.toBeInTheDocument()
    expect(reveals).toHaveLength(0)
  })

  it('is revealed on request for a holder, each time anew, and hidden again', async () => {
    mockMaterial([{ ...masked, can_reveal: true }])
    const held = holdApi('post', REVEAL)
    await render(false) // a viewer may hold the grant too
    const user = userEvent.setup()
    const button = await screen.findByRole('button', { name: 'Reveal the location of vial MYC 7 / 1 / 1' })
    await user.click(button)
    expect(button).toHaveAttribute('aria-disabled', 'true')
    await user.click(button) // pending: no second request
    expect(held.calls).toHaveLength(1)
    held.release(200, {
      location: { box: '00000000-0000-4000-8000-000000000b01', box_name: 'Box R', path: ['Freezer A', 'Rack 1', 'Box R'], row: 1, col: 2, label: 'A2' },
    })
    const text = await screen.findByText('Freezer A / Rack 1 / Box R, A2')
    expect(text).toHaveAttribute('aria-live', 'polite')
    expect(button).toHaveFocus()
    expect(button).toHaveAccessibleName('Hide the location of vial MYC 7 / 1 / 1')
    await user.click(button)
    expect(screen.queryByText(/Box R/)).not.toBeInTheDocument()
    expect(screen.getByText('Hidden: regulated strain')).toBeInTheDocument()
    await user.click(button)
    await screen.findByText('Freezer A / Rack 1 / Box R, A2')
    expect(held.calls).toHaveLength(2) // never from a cache
  })

  it('forgets a revealed location once the vial moved, and asks anew', async () => {
    const vial = { ...masked, can_reveal: true }
    mockMaterial([vial])
    const reveals = mockApi('post', REVEAL, answer, { status: 200 })
    mockApi('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/place/', vial, { status: 200 })
    await render()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Reveal the location of vial MYC 7 / 1 / 1' }))
    await screen.findByText('Freezer A / Rack 1 / Box R, A2')
    await vialAction(user, 'MYC 7 / 1 / 1', 'Move')
    const dialog = await screen.findByRole('dialog', { name: 'Move vial MYC 7 / 1 / 1' })
    await user.selectOptions(await within(dialog).findByRole('combobox', { name: 'Box' }), box.public_id)
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Row' }), '1')
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Column' }), '1')
    await user.click(within(dialog).getByRole('button', { name: 'Move vial' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    // The old answer is gone: the vial is hidden again and only a new reveal says where it is.
    const vials = screen.getByRole('table', { name: 'Vials' })
    expect(vials).not.toHaveTextContent('Box R')
    expect(within(vials).getByText('Hidden: regulated strain')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reveal the location of vial MYC 7 / 1 / 1' })).toBeInTheDocument()
    expect(reveals).toHaveLength(1)
  })

  it('keeps a revealed location while another vial moves', async () => {
    const vial = { ...masked, can_reveal: true }
    const other = makeVial({ label: 'MYC 7 / 1 / 2' })
    mockMaterial([vial, other])
    mockApi('post', REVEAL, answer, { status: 200 })
    mockApi('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/place/', other, { status: 200 })
    await render()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Reveal the location of vial MYC 7 / 1 / 1' }))
    await screen.findByText('Freezer A / Rack 1 / Box R, A2')
    await vialAction(user, 'MYC 7 / 1 / 2', 'Place')
    const dialog = await screen.findByRole('dialog', { name: 'Place vial MYC 7 / 1 / 2' })
    await user.selectOptions(await within(dialog).findByRole('combobox', { name: 'Box' }), box.public_id)
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Row' }), '1')
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Column' }), '1')
    await user.click(within(dialog).getByRole('button', { name: 'Place vial' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(screen.getByText('Freezer A / Rack 1 / Box R, A2')).toBeInTheDocument()
  })

  it('forgets a revealed location after a state change from elsewhere, and keeps the focus on the page', async () => {
    const vial = { ...masked, can_reveal: true }
    mockMaterial([vial])
    mockApi('post', REVEAL, answer, { status: 200 })
    const { client } = await render()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Reveal the location of vial MYC 7 / 1 / 1' }))
    await screen.findByText('Freezer A / Rack 1 / Box R, A2')
    mockApi('get', VIALS, page([{ ...vial, status: 'quarantined', status_changed_at: '2026-10-20T10:00:00Z' }]))
    await client.refetchQueries({ queryKey: vialKeys.vials(LAB_ID, STRAIN_ID) })
    await waitFor(() => expect(screen.queryByText(/Box R/)).not.toBeInTheDocument())
    expect(screen.getByRole('button', { name: 'Reveal the location of vial MYC 7 / 1 / 1' })).toBeInTheDocument()
    // The focused Hide button went with the old answer: focus goes to the section, not the body.
    await waitFor(() => expect(screen.getByRole('heading', { level: 2, name: 'Vials' })).toHaveFocus())
  })

  it('keeps no revealed location in the mutation cache after Hide or once the vial is gone', async () => {
    const vial = { ...masked, can_reveal: true }
    mockMaterial([vial])
    mockApi('post', REVEAL, answer, { status: 200 })
    const { client, unmount } = await render()
    const user = userEvent.setup()
    const button = await screen.findByRole('button', { name: 'Reveal the location of vial MYC 7 / 1 / 1' })
    await user.click(button)
    await screen.findByText('Freezer A / Rack 1 / Box R, A2')
    expect(revealed(client)).toHaveLength(1)
    await user.click(button) // Hide
    expect(revealed(client)).toHaveLength(0)
    await user.click(button)
    await screen.findByText('Freezer A / Rack 1 / Box R, A2')
    unmount()
    await waitFor(() => expect(client.getMutationCache().getAll()).toHaveLength(0))
  })

  it('says why when the grant was revoked meanwhile', async () => {
    mockMaterial([{ ...masked, can_reveal: true }])
    mockApiError('post', REVEAL, 403, problem(403, { code: 'location_grant_required' }))
    await render()
    await userEvent.setup().click(await screen.findByRole('button', { name: /Reveal the location/ }))
    expect(await screen.findByText("Only people the lab's managers named may see where regulated strains are.")).toBeInTheDocument()
  })
})

describe('moving a vial of a regulated strain', () => {
  it('shows nothing of where it is now: no box, row or column chosen, no position in the text', async () => {
    const masked = makeVial({ label: 'MYC 7 / 1 / 1', placed: true, location_masked: true })
    mockMaterial([masked])
    const calls = mockApi('post', '/api/v1/labs/{lab_public_id}/vials/{public_id}/place/', masked)
    await render()
    const user = userEvent.setup()
    await vialAction(user, 'MYC 7 / 1 / 1', 'Move')
    const dialog = await screen.findByRole('dialog', { name: 'Move vial MYC 7 / 1 / 1' })
    const boxField = await within(dialog).findByRole('combobox', { name: 'Box' })
    expect(boxField).toHaveValue('')
    expect(within(dialog).getByRole('combobox', { name: 'Row' })).toHaveValue('')
    expect(within(dialog).getByRole('combobox', { name: 'Column' })).toHaveValue('')
    // The box select lists every box; nothing else in the dialog names one or a position.
    expect(dialog).not.toHaveAccessibleDescription(/\b[A-I]\d\b|Box|from/)
    expect(within(dialog).getByRole('heading').textContent).toBe('Move vial MYC 7 / 1 / 1')
    await user.selectOptions(boxField, box.public_id)
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Row' }), '1')
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Column' }), '1')
    await user.click(within(dialog).getByRole('button', { name: 'Move vial' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({ box: box.public_id, row: 1, col: 1 })
    // The answer is masked too: the row still says hidden, not where the vial went.
    const vials = screen.getByRole('table', { name: 'Vials' })
    expect(vials).toHaveTextContent('Hidden: regulated strain')
    expect(vials).not.toHaveTextContent(/Box 1|A1/)
  })
})
