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

  it('puts an issue above the stock on the quantity field, in the server words', async () => {
    allowConsole(/422/)
    const detail = 'The sheet holds 1.500 mg: an issue takes no more than that.'
    const measured = makeRegisterSheet({ can_sign: true, counted: false, unit: 'mg', unit_label: 'mg', stock: '1.500' })
    const signedOpening = makeRegisterLine({ stock: '1.500', signed_by: 'keeper', signed_at: '2026-11-30T10:00:00Z' })
    const issue = makeRegisterLine({ number: 2, kind: 'issue', stock: null, vials: 1 })
    mockApi('get', SHEETS, page([measured]))
    mockApi('get', LINES, page([signedOpening, issue]))
    mockApiError('post', SIGN, 422, {
      type: 'about:blank',
      title: 'Unprocessable Entity',
      status: 422,
      code: 'invalid',
      detail,
      errors: [{ attr: 'quantity', code: 'invalid', detail }],
    })
    await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={measured.public_id} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Sign line 2' }))
    const dialog = screen.getByRole('dialog', { name: 'Sign line 2' })
    const input = within(dialog).getByRole('textbox', { name: 'Quantity in mg' })
    await userEvent.type(input, '5')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Sign' }))
    await vi.waitFor(() => expect(input).toHaveAccessibleDescription(detail))
    expect(input).toHaveAttribute('aria-invalid', 'true')
  })

  it('says why a measured sheet takes no correction while a line is unsigned, and offers it once all are', async () => {
    const waits = 'A correction is written once every line of this sheet is signed: in a measured unit it builds on the stock of the line above it.'
    const measured = makeRegisterSheet({ can_sign: true, counted: false, unit: 'mg', unit_label: 'mg', stock: '1.500' })
    const signedOpening = makeRegisterLine({ stock: '1.500', signed_by: 'keeper', signed_at: '2026-11-30T10:00:00Z' })
    const unsignedReceipt = makeRegisterLine({ number: 2, kind: 'receipt', stock: null, vials: 1 })
    mockApi('get', SHEETS, page([measured]))
    mockApi('get', LINES, page([signedOpening, unsignedReceipt]))
    const signing = holdApi('post', SIGN)
    await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={measured.public_id} />)
    expect(await screen.findByText(waits)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Write a correction' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Sign line 2' }))
    const dialog = screen.getByRole('dialog', { name: 'Sign line 2' })
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Quantity in mg' }), '0.5')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Sign' }))
    await vi.waitFor(() => expect(signing.calls).toHaveLength(1))
    const signed = { ...unsignedReceipt, received: '0.500', stock: '2.000', signed_by: 'keeper', signed_at: '2026-11-30T11:00:00Z' }
    mockApi('get', LINES, page([signedOpening, signed]))
    signing.release(200, signed)
    expect(await screen.findByRole('button', { name: 'Write a correction' })).toBeInTheDocument()
    expect(screen.queryByText(waits)).toBeNull()
  })

  it('past the one unsigned issue offers a correction that only receives, and signs it before the issue', async () => {
    const measured = makeRegisterSheet({ can_sign: true, counted: false, unit: 'mg', unit_label: 'mg', stock: '1.500' })
    const signedOpening = makeRegisterLine({ stock: '1.000', signed_by: 'keeper', signed_at: '2026-11-30T10:00:00Z' })
    const signedReceipt = makeRegisterLine({
      number: 2,
      kind: 'receipt',
      received: '0.500',
      stock: '1.500',
      vials: 2,
      signed_by: 'keeper',
      signed_at: '2026-11-30T10:00:00Z',
    })
    const issue = makeRegisterLine({ number: 3, kind: 'issue', stock: null, vials: 1 })
    mockApi('get', SHEETS, page([measured]))
    mockApi('get', LINES, page([signedOpening, signedReceipt, issue]))
    await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={measured.public_id} />)
    expect(
      await screen.findByText(
        'If the sheet holds less than line 3 issues, a line above it was given too little: a correction of that line, with what more was received, may come first and is signed before the issue.',
      ),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sign line 3' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Write a correction' }))
    const dialog = screen.getByRole('dialog', { name: 'Write a correction' })
    const direction = within(dialog).getByRole('combobox', { name: 'The lab' })
    expect(
      within(direction)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['received more'])
  })

  it('offers the correction written past an issue for signature before the issue', async () => {
    const measured = makeRegisterSheet({ can_sign: true, counted: false, unit: 'mg', unit_label: 'mg', stock: '1.500' })
    const signedOpening = makeRegisterLine({ stock: '1.500', signed_by: 'keeper', signed_at: '2026-11-30T10:00:00Z' })
    const issue = makeRegisterLine({ number: 2, kind: 'issue', stock: null, vials: 1 })
    const first = makeRegisterLine({ number: 3, kind: 'correction', received: '0.500', stock: '2.000', corrects: 1, note: 'Weighed again.' })
    mockApi('get', SHEETS, page([measured]))
    mockApi('get', LINES, page([signedOpening, issue, first]))
    await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={measured.public_id} />)
    expect(await screen.findByRole('button', { name: 'Sign line 3' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Sign line 2' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Write a correction' })).toBeNull()
  })

  it('offers a closed sheet the correction past an unsigned issue, and none without one', async () => {
    const closed = makeRegisterSheet({ can_sign: true, counted: false, unit: 'mg', unit_label: 'mg', stock: null, closed_at: '2026-12-30T10:00:00Z' })
    const signedOpening = makeRegisterLine({ stock: '1.000', signed_by: 'keeper', signed_at: '2026-11-30T10:00:00Z' })
    const issue = makeRegisterLine({ number: 2, kind: 'issue', stock: null, vials: 1 })
    mockApi('get', SHEETS, page([closed]))
    mockApi('get', LINES, page([signedOpening, issue]))
    const { unmount } = await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={closed.public_id} />)
    expect(await screen.findByRole('button', { name: 'Write a correction' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sign line 2' })).toBeInTheDocument()
    expect(screen.getByText(/^2026-12-30: .* new movements go on the agent's new sheet$/)).toBeInTheDocument()
    unmount()
    mockApi('get', LINES, page([signedOpening]))
    await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={closed.public_id} />)
    expect(await screen.findByText('Every line is signed.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Write a correction' })).toBeNull()
  })

  it('offers a correction on a counted sheet with lines unsigned', async () => {
    const counted = makeRegisterSheet({ can_sign: true })
    mockApi('get', SHEETS, page([counted]))
    mockApi('get', LINES, page([makeRegisterLine(), makeRegisterLine({ number: 2, kind: 'receipt', received: '2.000', stock: '2.000', vials: 2 })]))
    await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={counted.public_id} />)
    expect(await screen.findByRole('button', { name: 'Write a correction' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sign line 1' })).toBeInTheDocument()
  })

  it('offers no signature to a reader who keeps no register', async () => {
    mockApi('get', SHEETS, page([makeRegisterSheet({ unsigned: 1 })]))
    mockApi('get', LINES, page([makeRegisterLine()]))
    await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={makeRegisterSheet().public_id} />)
    expect(await screen.findByText("This sheet is not in the lab's register.")).toBeInTheDocument()
  })
})
