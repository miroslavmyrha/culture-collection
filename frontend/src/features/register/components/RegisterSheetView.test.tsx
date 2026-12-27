import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { allowConsole } from '@/test/console'
import { makeRegisterLine, makeRegisterSheet, page } from '@/test/factories'
import { holdApi, mockApi, mockApiError } from '@/test/mockApi'
import { renderWithProviders } from '@/test/render'
import { RegisterSheetView } from './RegisterSheetView'
import { RegisterSheets } from './RegisterSheets'

const LAB = '00000000-0000-4000-8000-00000000000a'
const SHEETS = '/api/v1/labs/{lab_public_id}/register-sheets/'
const LINES = '/api/v1/labs/{lab_public_id}/register-lines/'
const SIGN = '/api/v1/labs/{lab_public_id}/register-lines/{public_id}/sign/'

describe('RegisterSheets', () => {
  it('lists each sheet with its book, agent, workplace, stock and lines to sign', async () => {
    const sheet = makeRegisterSheet({ unsigned: 2 })
    const measured = makeRegisterSheet({
      book: 'cz_rat',
      ordinal: 3,
      unit: 'mg',
      unit_label: 'mg',
      stock: null,
      workplace: 'Suite B',
      closed_at: '2026-12-01T10:00:00Z',
    })
    mockApi('get', SHEETS, page([sheet, measured]))
    await renderWithProviders(<RegisterSheets labId={LAB} />)
    const table = await screen.findByRole('table', { name: 'Register sheets' })
    const rows = within(table).getAllByRole('row').slice(1)
    expect(
      rows.map((row) =>
        within(row)
          .getAllByRole('cell')
          .map((cell) => cell.textContent),
      ),
    ).toEqual([
      ['VRAT', '1', 'Fictivibrio exempli (invented)', 'BSL-3 suite', '2 ampule', '2'],
      ['RAT', '3', 'Fictivibrio exempli (invented) (closed)', 'Suite B', 'Not given yet', '0'],
    ])
    const first = rows[0]
    if (!first) throw new Error('no first row')
    expect(within(first).getByRole('link', { name: 'Fictivibrio exempli (invented)' })).toHaveAttribute('href', `/labs/${LAB}/register/${sheet.public_id}`)
    expect(screen.queryByRole('button', { name: 'Open sheets for the agents held' })).toBeNull()
  })

  it('offers a keeper to open the sheets, and says what it opened', async () => {
    mockApi('get', SHEETS, page([makeRegisterSheet({ can_sign: true })]))
    mockApi('post', '/api/v1/labs/{lab_public_id}/register-sheets/open/', { opened: 0 })
    await renderWithProviders(<RegisterSheets labId={LAB} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Open sheets for the agents held' }))
    expect(await screen.findByText('Every agent the lab holds has its sheet.')).toBeInTheDocument()
  })
})

describe('RegisterSheetView', () => {
  const sheet = makeRegisterSheet({ can_sign: true, unsigned: 1 })
  const opening = makeRegisterLine({ signed_by: 'keeper', signed_at: '2026-11-30T10:00:00Z' })
  const receipt = makeRegisterLine({
    number: 2,
    kind: 'receipt',
    received: '2.000',
    stock: '2.000',
    vials: 2,
    note: 'Preserved as batch 1 of passage 0',
  })

  it('shows the head and the columns of Annex 3, and a keeper signs the next line', async () => {
    mockApi('get', SHEETS, page([sheet]))
    mockApi('get', LINES, page([opening, receipt]))
    const signing = holdApi('post', SIGN)
    await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={sheet.public_id} />)
    const table = await screen.findByRole('table', { name: 'Register lines' })
    const cells = within(table)
      .getAllByRole('row')
      .slice(1)
      .map((row) =>
        within(row)
          .getAllByRole('cell')
          .map((cell) => cell.textContent),
      )
    expect(cells).toEqual([
      ['1', '2026-11-30', 'Opening stock', '', '', '0', '', '', 'keeper, 2026-11-30', 'Opening stock'],
      ['2', '2026-11-30', 'Receipt', '2', '', '2', '', '', 'Not signed', 'Preserved as batch 1 of passage 0'],
    ])
    expect(screen.getByRole('link', { name: 'Download the sheet as CSV' })).toHaveAttribute(
      'href',
      `${window.location.origin}/api/v1/labs/${LAB}/register-sheets/${sheet.public_id}/export/`,
    )
    await userEvent.click(screen.getByRole('button', { name: 'Sign line 2' }))
    const dialog = screen.getByRole('dialog', { name: 'Sign line 2' })
    expect(within(dialog).queryByRole('textbox')).toBeNull()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Sign' }))
    await vi.waitFor(() => expect(signing.calls).toHaveLength(1))
    expect(signing.calls[0]?.body).toEqual({})
    mockApi('get', LINES, page([opening, { ...receipt, signed_by: 'keeper', signed_at: '2026-11-30T11:00:00Z' }]))
    signing.release(200, { ...receipt, signed_by: 'keeper' })
    expect(await screen.findByText('Every line is signed.')).toBeInTheDocument()
  })

  it('asks the quantity of a measured unit, and says when the second factor is needed again', async () => {
    allowConsole(/403/)
    const measured = makeRegisterSheet({ can_sign: true, counted: false, unit: 'mg', unit_label: 'mg', stock: null })
    mockApi('get', SHEETS, page([measured]))
    mockApi('get', LINES, page([makeRegisterLine({ stock: null })]))
    mockApiError('post', SIGN, 403, {
      type: 'about:blank',
      title: 'Forbidden',
      status: 403,
      code: 'step_up_required',
      detail: 'Confirm with your second factor first.',
    })
    await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={measured.public_id} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Sign line 1' }))
    const dialog = screen.getByRole('dialog', { name: 'Sign line 1' })
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Quantity in mg' }), '1.5')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Sign' }))
    expect(
      await within(dialog).findByText('Signing the register asks your second factor again. Confirm it on the Security page of your account, then sign.'),
    ).toBeInTheDocument()
  })

  it('signs a correction of a measured unit without asking a quantity', async () => {
    const measured = makeRegisterSheet({ can_sign: true, counted: false, unit: 'mg', unit_label: 'mg', stock: '1.500' })
    const signedOpening = makeRegisterLine({ stock: '1.500', signed_by: 'keeper', signed_at: '2026-11-30T10:00:00Z' })
    const correction = makeRegisterLine({ number: 2, kind: 'correction', received: '0.100', stock: null, corrects: 1, note: 'Weighed again.' })
    mockApi('get', SHEETS, page([measured]))
    mockApi('get', LINES, page([signedOpening, correction]))
    const signing = holdApi('post', SIGN)
    await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={measured.public_id} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Sign line 2' }))
    const dialog = screen.getByRole('dialog', { name: 'Sign line 2' })
    expect(within(dialog).queryByRole('textbox')).toBeNull()
    expect(within(dialog).getByText(/Compare the correction with your paper book first\./)).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Sign' }))
    await vi.waitFor(() => expect(signing.calls).toHaveLength(1))
    expect(signing.calls[0]?.body).toEqual({})
    mockApi('get', LINES, page([signedOpening, { ...correction, stock: '1.600', signed_by: 'keeper', signed_at: '2026-11-30T11:00:00Z' }]))
    signing.release(200, { ...correction, stock: '1.600', signed_by: 'keeper' })
    expect(await screen.findByText('Every line is signed.')).toBeInTheDocument()
  })

  it('offers no signature to a reader who keeps no register', async () => {
    mockApi('get', SHEETS, page([makeRegisterSheet({ unsigned: 1 })]))
    mockApi('get', LINES, page([makeRegisterLine()]))
    await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={makeRegisterSheet().public_id} />)
    expect(await screen.findByText("This sheet is not in the lab's register.")).toBeInTheDocument()
  })
})
