import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { allowConsole } from '@/test/console'
import { makeGmoDiary, makeGmoDiaryEntry, page } from '@/test/factories'
import { holdApi, mockApi, mockApiError } from '@/test/mockApi'
import { renderWithProviders } from '@/test/render'
import { GmoDiaries } from './GmoDiaries'
import { GmoDiaryView } from './GmoDiaryView'

const LAB = '00000000-0000-4000-8000-00000000000a'
const DIARIES = '/api/v1/labs/{lab_public_id}/gmo-diaries/'
const ENTRIES = '/api/v1/labs/{lab_public_id}/gmo-diary-entries/'
const SIGN = '/api/v1/labs/{lab_public_id}/gmo-diary-entries/{public_id}/sign/'
const MEMBERS = '/api/v1/labs/{lab_public_id}/members/'

const cellsOf = (table: HTMLElement) =>
  within(table)
    .getAllByRole('row')
    .slice(1)
    .map((row) =>
      within(row)
        .getAllByRole('cell')
        .map((cell) => cell.textContent),
    )

describe('GmoDiaries', () => {
  it('lists each diary with its authorisation, workplace, entries and state', async () => {
    const open = makeGmoDiary()
    const closed = makeGmoDiary({ reference: 'MZP/2020/1', closed_on: '2026-03-02', keep_until: '2031-03-02', unsigned: 0 })
    const bare = makeGmoDiary({ reference: 'MZP/2026/9', description: '', described_by_name: '' })
    mockApi('get', DIARIES, page([open, closed, bare]))
    await renderWithProviders(<GmoDiaries labId={LAB} />)
    const table = await screen.findByRole('table', { name: 'GMO diaries' })
    expect(cellsOf(table)).toEqual([
      ['MZP/2026/7', '2', 'BSL-2 suite', '2', '1', 'Open'],
      ['MZP/2020/1', '2', 'BSL-2 suite', '2', '0', 'Closed 2026-03-02, kept until 2031-03-02'],
      ['MZP/2026/9', '2', 'BSL-2 suite', '2', '1', 'Open, the handling not described yet'],
    ])
    expect(within(table).getByRole('link', { name: 'MZP/2026/7' })).toHaveAttribute('href', `/labs/${LAB}/gmo-diaries/${open.public_id}`)
  })

  it('says when there is no diary yet', async () => {
    mockApi('get', DIARIES, page([]))
    await renderWithProviders(<GmoDiaries labId={LAB} />)
    expect(await screen.findByText('No GMO diary yet: a diary opens with the first movement of a GMO an authorisation of the lab names.')).toBeInTheDocument()
  })
})

describe('GmoDiaryView', () => {
  const diary = makeGmoDiary({ can_sign: true })
  const accession = makeGmoDiaryEntry({ signed_by_name: 'Klára Klíčová', signed_at: '2026-12-01T10:00:00Z' })
  const inspection = makeGmoDiaryEntry({
    number: 2,
    kind: 'inspection',
    entered_on: '2026-12-02',
    text: 'Room check.',
    result: 'Sealed.',
    strain: null,
    gmo: null,
    vials: null,
    received: null,
  })

  it('shows the head and the entries, and a keeper signs the next entry', async () => {
    mockApi('get', DIARIES, page([diary]))
    mockApi('get', ENTRIES, page([accession, inspection]))
    const signing = holdApi('post', SIGN)
    await renderWithProviders(<GmoDiaryView labId={LAB} diaryId={diary.public_id} />)
    const table = await screen.findByRole('table', { name: 'GMO diary entries' })
    expect(cellsOf(table)).toEqual([
      ['1', '2026-12-01', 'Movement of material', 'Accessioned as MYC 1 (MYC 1, E. coli K-12 pUC19 (invented))', 'Tomáš Vzorový', 'Klára Klíčová, 2026-12-01'],
      ['2', '2026-12-02', 'Inspection or check', 'Room check.Result: Sealed.', 'Tomáš Vzorový', 'Not signed'],
    ])
    expect(screen.getByText('Cloning in E. coli K-12 (invented).')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Sign entry 2' }))
    const dialog = screen.getByRole('dialog', { name: 'Sign entry 2' })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Sign' }))
    await vi.waitFor(() => expect(signing.calls).toHaveLength(1))
    mockApi('get', ENTRIES, page([accession, { ...inspection, signed_by_name: 'Klára Klíčová', signed_at: '2026-12-02T11:00:00Z' }]))
    signing.release(200, { ...inspection, signed_by_name: 'Klára Klíčová', signed_at: '2026-12-02T11:00:00Z' })
    expect(await screen.findByText('Every entry is signed.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Close the diary' })).toBeInTheDocument()
  })

  it('narrows the entries to a period for printing', async () => {
    mockApi('get', DIARIES, page([diary]))
    mockApi('get', ENTRIES, page([accession, inspection]))
    await renderWithProviders(<GmoDiaryView labId={LAB} diaryId={diary.public_id} />)
    const table = await screen.findByRole('table', { name: 'GMO diary entries' })
    await userEvent.type(screen.getByLabelText('Entries from'), '2026-12-02')
    expect(cellsOf(table).map((row) => row[0])).toEqual(['2'])
  })

  it('says when signing needs the second factor again', async () => {
    allowConsole(/403/)
    mockApi('get', DIARIES, page([diary]))
    mockApi('get', ENTRIES, page([inspection]))
    mockApiError('post', SIGN, 403, {
      type: 'about:blank',
      title: 'Forbidden',
      status: 403,
      code: 'step_up_required',
      detail: 'Confirm with your second factor first.',
    })
    await renderWithProviders(<GmoDiaryView labId={LAB} diaryId={diary.public_id} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Sign entry 2' }))
    const dialog = screen.getByRole('dialog', { name: 'Sign entry 2' })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Sign' }))
    expect(
      await within(dialog).findByText('Signing the diary asks your second factor again. Confirm it on the Security page of your account, then sign.'),
    ).toBeInTheDocument()
  })

  it('writes an inspection and puts a refusal on its field', async () => {
    allowConsole(/422/)
    mockApi('get', DIARIES, page([{ ...diary, can_sign: false }]))
    mockApi('get', ENTRIES, page([accession]))
    mockApiError('post', ENTRIES, 422, {
      type: 'about:blank',
      title: 'Unprocessable',
      status: 422,
      code: 'invalid',
      detail: "Give the inspection's result.",
      errors: [{ attr: 'result', code: 'invalid', detail: "Give the inspection's result." }],
    })
    await renderWithProviders(<GmoDiaryView labId={LAB} diaryId={diary.public_id} />)
    expect(screen.queryByRole('button', { name: /Sign entry/ })).toBeNull()
    await userEvent.click(await screen.findByRole('button', { name: 'Write an entry' }))
    const dialog = screen.getByRole('dialog', { name: 'Write an entry' })
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'What happened' }), 'Room check.')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Write the entry' }))
    expect(await within(dialog).findByText("Give the inspection's result.")).toBeInTheDocument()
    expect(within(dialog).getByRole('textbox', { name: 'Result' })).toHaveAccessibleDescription("Give the inspection's result.")
  })

  it('sends a deviation with its reason and day', async () => {
    mockApi('get', DIARIES, page([diary]))
    mockApi('get', ENTRIES, page([accession]))
    const writing = holdApi('post', ENTRIES)
    await renderWithProviders(<GmoDiaryView labId={LAB} diaryId={diary.public_id} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Write an entry' }))
    const dialog = screen.getByRole('dialog', { name: 'Write an entry' })
    await userEvent.selectOptions(within(dialog).getByRole('combobox', { name: 'Kind' }), 'deviation')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'What happened' }), 'Grown at 30 °C.')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Why the handling deviated' }), 'The incubator failed.')
    const day = within(dialog).getByLabelText('Day it was decided or happened')
    await userEvent.clear(day)
    await userEvent.type(day, '2026-12-01')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Write the entry' }))
    await vi.waitFor(() => expect(writing.calls).toHaveLength(1))
    expect(writing.calls[0]?.body).toEqual({
      diary: diary.public_id,
      kind: 'deviation',
      text: 'Grown at 30 °C.',
      result: '',
      reason: 'The incubator failed.',
      occurred_on: '2026-12-01',
    })
  })

  it('writes a correction naming the entry and the member who decided it', async () => {
    mockApi('get', DIARIES, page([diary]))
    mockApi('get', ENTRIES, page([accession, inspection]))
    mockApi(
      'get',
      MEMBERS,
      page([
        {
          public_id: '00000000-0000-4000-8000-0000000000m1',
          username: 'e2e-manager',
          first_name: '',
          last_name: '',
          role: 'manager',
          created_at: '2026-01-01T00:00:00Z',
        },
      ]),
    )
    const correcting = holdApi('post', '/api/v1/labs/{lab_public_id}/gmo-diary-entries/{public_id}/correct/')
    await renderWithProviders(<GmoDiaryView labId={LAB} diaryId={diary.public_id} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Write a correction' }))
    const dialog = screen.getByRole('dialog', { name: 'Write a correction' })
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'What the entry should say' }), 'Room check, door sealed.')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Why it is corrected' }), 'The door was left out.')
    await within(dialog).findByRole('option', { name: 'e2e-manager' })
    await userEvent.selectOptions(within(dialog).getByRole('combobox', { name: 'Decided by' }), 'e2e-manager')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Write the correction' }))
    await vi.waitFor(() => expect(correcting.calls).toHaveLength(1))
    expect(correcting.calls[0]?.body).toEqual({
      text: 'Room check, door sealed.',
      reason: 'The door was left out.',
      decided_by: '00000000-0000-4000-8000-0000000000m1',
    })
  })

  it('shows a closed diary with its report and keep-until day, and offers no writing', async () => {
    const closed = makeGmoDiary({
      can_sign: true,
      closed_on: '2026-03-02',
      closed_by_name: 'Klára Klíčová',
      final_report: 'ZZ/1',
      assessment: 'Positive.',
      keep_until: '2031-03-02',
      unsigned: 0,
    })
    mockApi('get', DIARIES, page([closed]))
    mockApi('get', ENTRIES, page([accession]))
    await renderWithProviders(<GmoDiaryView labId={LAB} diaryId={closed.public_id} />)
    expect(await screen.findByText('2026-03-02 by Klára Klíčová with the final report ZZ/1: Positive.')).toBeInTheDocument()
    expect(screen.getByText('2031-03-02')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Write an entry' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Close the diary' })).toBeNull()
  })
})
