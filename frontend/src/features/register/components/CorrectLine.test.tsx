import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { allowConsole } from '@/test/console'
import { makeRegisterLine, makeRegisterSheet, page } from '@/test/factories'
import { holdApi, mockApi, mockApiError } from '@/test/mockApi'
import { renderWithProviders } from '@/test/render'
import { RegisterSheetView } from './RegisterSheetView'

const LAB = '00000000-0000-4000-8000-00000000000a'
const SHEETS = '/api/v1/labs/{lab_public_id}/register-sheets/'
const LINES = '/api/v1/labs/{lab_public_id}/register-lines/'
const CORRECT = '/api/v1/labs/{lab_public_id}/register-lines/{public_id}/correct/'

const sheet = makeRegisterSheet({ can_sign: true })
const opening = makeRegisterLine({ signed_by: 'keeper', signed_at: '2026-11-30T10:00:00Z' })
const receipt = makeRegisterLine({
  number: 2,
  kind: 'receipt',
  received: '2.000',
  stock: '2.000',
  vials: 2,
  signed_by: 'keeper',
  signed_at: '2026-11-30T10:00:00Z',
})

async function openDialog() {
  mockApi('get', SHEETS, page([sheet]))
  mockApi('get', LINES, page([opening, receipt]))
  await renderWithProviders(<RegisterSheetView labId={LAB} sheetId={sheet.public_id} />)
  await userEvent.click(await screen.findByRole('button', { name: 'Write a correction' }))
  return screen.getByRole('dialog', { name: 'Write a correction' })
}

describe('CorrectLine', () => {
  it('writes a correction of the last line by default, naming what more the lab issued and why', async () => {
    const correcting = holdApi('post', CORRECT)
    const dialog = await openDialog()
    expect(within(dialog).getByRole('combobox', { name: 'Line it corrects' })).toHaveValue(receipt.public_id)
    await userEvent.selectOptions(within(dialog).getByRole('combobox', { name: 'The lab' }), 'issued')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Quantity in ampule' }), '1')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'What it corrects' }), ' One vial counted twice. ')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Write the correction' }))
    await vi.waitFor(() => expect(correcting.calls).toHaveLength(1))
    expect(correcting.calls[0]?.url.pathname).toBe(`/api/v1/labs/${LAB}/register-lines/${receipt.public_id}/correct/`)
    expect(correcting.calls[0]?.body).toEqual({ received: null, issued: '1', note: 'One vial counted twice.' })
    correcting.release(201, { ...receipt, number: 3, kind: 'correction', corrects: 2 })
    await vi.waitFor(() => expect(screen.queryByRole('dialog', { name: 'Write a correction' })).toBeNull())
  })

  it.each([
    ['note', 'What it corrects', 'Say what the correction corrects.'],
    ['received', 'Quantity in ampule', 'This unit counts whole pieces.'],
    ['issued', 'Quantity in ampule', 'The stock would fall below zero.'],
  ])('puts the refusal on %s on its field, in the server words', async (attr, field, detail) => {
    allowConsole(/422/)
    mockApiError('post', CORRECT, 422, {
      type: 'about:blank',
      title: 'Unprocessable Entity',
      status: 422,
      code: 'invalid',
      detail,
      errors: [{ attr, code: 'invalid', detail }],
    })
    const dialog = await openDialog()
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Quantity in ampule' }), '1')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Write the correction' }))
    const input = await within(dialog).findByRole('textbox', { name: field })
    await vi.waitFor(() => expect(input).toHaveAccessibleDescription(detail))
    expect(input).toHaveAttribute('aria-invalid', 'true')
  })

  it('puts a refusal while a line above is unsigned on the quantity field', async () => {
    allowConsole(/422/)
    const detail = 'Sign every line of this sheet first: in a measured unit a correction builds on the stock of the line above it.'
    mockApiError('post', CORRECT, 422, {
      type: 'about:blank',
      title: 'Unprocessable Entity',
      status: 422,
      code: 'earlier_line_unsigned',
      detail,
      errors: [{ attr: 'received', code: 'earlier_line_unsigned', detail }],
    })
    const dialog = await openDialog()
    const input = within(dialog).getByRole('textbox', { name: 'Quantity in ampule' })
    await userEvent.type(input, '1')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Write the correction' }))
    await vi.waitFor(() => expect(input).toHaveAccessibleDescription(detail))
    expect(input).toHaveAttribute('aria-invalid', 'true')
  })

  it('says why a keeper may not write it when the server refuses the whole correction', async () => {
    allowConsole(/403/)
    mockApiError('post', CORRECT, 403, { type: 'about:blank', title: 'Forbidden', status: 403, code: 'not_a_register_keeper', detail: 'x' })
    const dialog = await openDialog()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Write the correction' }))
    expect(
      await within(dialog).findByText('Only a register keeper of the lab signs or corrects its register. Staff designate the keepers.'),
    ).toBeInTheDocument()
  })
})
