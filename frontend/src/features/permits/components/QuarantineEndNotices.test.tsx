import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { components } from '@/api/schema'
import { today } from '@/lib/dates'
import { allowConsole } from '@/test/console'
import { validationProblem } from '@/test/factories'
import { mockApi, mockApiError } from '@/test/mockApi'
import { renderWithProviders } from '@/test/render'
import { QuarantineEndNotices } from './QuarantineEndNotices'

const LAB_ID = '00000000-0000-4000-8000-00000000000a'
const DUE = '/api/v1/labs/{lab_public_id}/quarantine-end-notices/due/'
const LIST = '/api/v1/labs/{lab_public_id}/quarantine-end-notices/'
const RECORD = '/api/v1/labs/{lab_public_id}/quarantine-end-notices/record/'

type Due = components['schemas']['QuarantineEndDue']
type Notice = components['schemas']['QuarantineEndNoticeOutput']

const ending: Due = {
  occasion: 'authorisation_ends',
  authorisation: '00000000-0000-4000-8000-0000000000a1',
  permit_reference: 'ÚKZÚZ/2026/31',
  strain: null,
  strain_label: null,
  ends_on: '2027-03-31',
  notify_by: '2027-02-28',
}
const gone: Due = {
  ...ending,
  occasion: 'last_material',
  strain: '00000000-0000-4000-8000-0000000000b1',
  strain_label: 'MYC 42',
  ends_on: '2026-12-01',
  notify_by: '2026-12-01',
}
const recorded: Notice = {
  public_id: '00000000-0000-4000-8000-0000000000c1',
  occasion: 'last_material',
  authorisation: ending.authorisation,
  permit_reference: 'ÚKZÚZ/2026/31',
  strain: gone.strain,
  strain_label: 'MYC 41',
  notified_on: '2026-11-20',
  reference: 'KAR-2026/7',
  recorded_by_name: 'Martin Ukázkový',
  recorded_at: '2026-11-20T10:00:00Z',
}

describe('QuarantineEndNotices (#162)', () => {
  it('lists what ÚKZÚZ is owed, with its last day, and what was recorded, by name', async () => {
    mockApi('get', DUE, [ending, gone])
    mockApi('get', LIST, [
      recorded,
      {
        ...recorded,
        public_id: '00000000-0000-4000-8000-0000000000c2',
        occasion: 'authorisation_ends',
        strain: null,
        strain_label: null,
        reference: 'KAR-2025/3',
      },
    ])
    await renderWithProviders(<QuarantineEndNotices labId={LAB_ID} />)
    const owed = within(await screen.findByRole('list', { name: 'Notices owed to ÚKZÚZ' })).getAllByRole('listitem')
    expect(owed.map((i) => i.textContent)).toEqual([
      'The quarantine activity under ÚKZÚZ ÚKZÚZ/2026/31 ends on 2027-03-31: notify ÚKZÚZ at least a month before, by 2027-02-28. Record the notice',
      'The last material of MYC 42 was destroyed on 2026-12-01: notify ÚKZÚZ of the end of the activity with it (permit ÚKZÚZ/2026/31). Record the notice',
    ])
    expect(
      within(screen.getByRole('list', { name: 'Notices to ÚKZÚZ recorded' }))
        .getAllByRole('listitem')
        .map((i) => i.textContent),
    ).toEqual([
      'Last material of MYC 41: notified on 2026-11-20, ÚKZÚZ KAR-2026/7, recorded by Martin Ukázkový.',
      'End of the activity under ÚKZÚZ/2026/31: notified on 2026-11-20, ÚKZÚZ KAR-2025/3, recorded by Martin Ukázkový.',
    ])
  })

  it('says when nothing is owed', async () => {
    mockApi('get', DUE, [])
    mockApi('get', LIST, [])
    await renderWithProviders(<QuarantineEndNotices labId={LAB_ID} />)
    expect(await screen.findByText('No notice of an end is owed to ÚKZÚZ.')).toBeInTheDocument()
  })

  it('records a notice for the strain and refuses a reference without a number before sending', async () => {
    mockApi('get', DUE, [gone])
    mockApi('get', LIST, [])
    const calls = mockApi('post', RECORD, recorded)
    const user = userEvent.setup()
    await renderWithProviders(<QuarantineEndNotices labId={LAB_ID} />)
    await user.click(await screen.findByRole('button', { name: 'Record the notice' }))
    const dialog = await screen.findByRole('dialog', { name: 'Record the notice of the end to ÚKZÚZ' })
    expect(within(dialog).getByRole('textbox', { name: 'Notified on' })).toHaveValue(today())
    await user.type(within(dialog).getByRole('textbox', { name: 'ÚKZÚZ reference' }), 'Jana Nováková')
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'Sent by the data box.')
    await user.click(within(dialog).getByRole('button', { name: 'Record notice' }))
    expect(within(dialog).getByRole('textbox', { name: 'ÚKZÚZ reference' })).toHaveAccessibleDescription(
      "As ÚKZÚZ wrote it, with its number. Name no person. Give ÚKZÚZ's reference of the notice: it carries a number and names no person",
    )
    expect(calls).toHaveLength(0)
    await user.clear(within(dialog).getByRole('textbox', { name: 'ÚKZÚZ reference' }))
    await user.type(within(dialog).getByRole('textbox', { name: 'ÚKZÚZ reference' }), 'KAR-2026/8')
    await user.click(within(dialog).getByRole('button', { name: 'Record notice' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({
      authorisation: gone.authorisation,
      strain: gone.strain,
      notified_on: today(),
      reference: 'KAR-2026/8',
      reason: 'Sent by the data box.',
    })
  })

  it('puts the server refusal on its field', async () => {
    mockApi('get', DUE, [ending])
    mockApi('get', LIST, [])
    mockApiError('post', RECORD, 400, validationProblem([{ attr: 'notified_on', code: 'invalid', detail: 'This date is in the future.' }]))
    const user = userEvent.setup()
    await renderWithProviders(<QuarantineEndNotices labId={LAB_ID} />)
    await user.click(await screen.findByRole('button', { name: 'Record the notice' }))
    const dialog = await screen.findByRole('dialog', { name: 'Record the notice of the end to ÚKZÚZ' })
    await user.type(within(dialog).getByRole('textbox', { name: 'ÚKZÚZ reference' }), 'KAR-2026/9')
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'Sent.')
    await user.click(within(dialog).getByRole('button', { name: 'Record notice' }))
    await waitFor(() =>
      expect(within(dialog).getByRole('textbox', { name: 'Notified on' })).toHaveAccessibleDescription('YYYY-MM-DD This date is in the future.'),
    )
  })
  it.each([
    ['what is owed', DUE, LIST],
    ['what was recorded', LIST, DUE],
  ] as const)('shows loading, then a load error of %s with a retry that loads it', async (_, failing, working) => {
    allowConsole(/API error 500/)
    mockApi('get', working, [])
    mockApiError('get', failing, 500)
    await renderWithProviders(<QuarantineEndNotices labId={LAB_ID} />)
    expect(screen.getByText('Loading the notices…')).toBeInTheDocument()
    expect(await screen.findByText(/Could not load the notices/)).toBeInTheDocument()
    mockApi('get', failing, [])
    await userEvent.setup().click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('No notice of an end is owed to ÚKZÚZ.')).toBeInTheDocument()
  })
})
