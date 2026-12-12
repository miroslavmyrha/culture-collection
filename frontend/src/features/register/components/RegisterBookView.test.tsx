import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { allowConsole } from '@/test/console'
import { makeRegisterBook, page } from '@/test/factories'
import { mockApi, mockApiError } from '@/test/mockApi'
import { renderWithProviders } from '@/test/render'
import { RegisterBookView } from './RegisterBookView'
import { RegisterBooks } from './RegisterBooks'

const LAB = '00000000-0000-4000-8000-00000000000a'
const BOOKS = '/api/v1/labs/{lab_public_id}/register-books/'
const BOOK = '/api/v1/labs/{lab_public_id}/register-books/{public_id}/'

describe('RegisterBooks', () => {
  it('lists each book with its workplace, sheets and state, linked to its page', async () => {
    const open = makeRegisterBook()
    const closed = makeRegisterBook({ book: 'cz_rat', number: 2, closed_on: '2026-12-01', keep_until: '2036-12-01', opening_complete: true })
    mockApi('get', BOOKS, page([open, closed]))
    await renderWithProviders(<RegisterBooks labId={LAB} />)
    const table = await screen.findByRole('table', { name: 'Register books' })
    const rows = within(table).getAllByRole('row').slice(1)
    expect(
      rows.map((row) =>
        within(row)
          .getAllByRole('cell')
          .map((cell) => cell.textContent),
      ),
    ).toEqual([
      ['VRAT 1', 'BSL-3 suite', '1', 'Open, its opening page to complete'],
      ['RAT 2', 'BSL-3 suite', '1', 'Closed on 2026-12-01, kept until 2036-12-01'],
    ])
    expect(within(table).getByRole('link', { name: 'VRAT 1' })).toHaveAttribute('href', `/labs/${LAB}/register/books/${open.public_id}`)
  })

  it('says when there is no book yet', async () => {
    mockApi('get', BOOKS, page([]))
    await renderWithProviders(<RegisterBooks labId={LAB} />)
    expect(await screen.findByText('No book yet: a book opens with its first sheet.')).toBeInTheDocument()
  })
})

describe('RegisterBookView', () => {
  it('shows the opening page, the designated persons and the agents, and offers a reader no action', async () => {
    const book = makeRegisterBook({
      holder_name: 'Example Institute',
      holder_ico: '00000001',
      statutory_name: 'Jana Vzorová',
      statutory_address: 'Příkladná 3',
      statutory_signed_at: '2026-12-06T09:00:00Z',
      keepers: [{ public_id: '00000000-0000-4000-8000-0000000000b1', name: 'Klára Příkladná', address: 'Dlouhá 1', signed_at: '2026-12-05T10:00:00Z' }],
    })
    mockApi('get', BOOK, book)
    await renderWithProviders(<RegisterBookView labId={LAB} bookId={book.public_id} />)
    expect(await screen.findByRole('heading', { name: 'VRAT register book 1 at BSL-3 suite' })).toBeInTheDocument()
    const opening = screen.getByRole('region', { name: 'Opening page' })
    expect(within(opening).getByText('Example Institute')).toBeInTheDocument()
    expect(within(opening).getByText('Jana Vzorová, Příkladná 3, signed 2026-12-06')).toBeInTheDocument()
    expect(within(opening).getAllByText('Not recorded').length).toBeGreaterThan(0)
    expect(within(opening).getByText('Klára Příkladná, Dlouhá 1, signed 2026-12-05')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '1. Fictivibrio exempli (invented)' })).toHaveAttribute(
      'href',
      `/labs/${LAB}/register/${book.sheets[0]?.public_id}`,
    )
    expect(screen.queryByRole('button', { name: 'Close the book' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Sign for the statutory body' })).toBeNull()
    expect(screen.getByRole('link', { name: 'Export the whole book (CSV)' })).toHaveAttribute(
      'href',
      `${window.location.origin}/api/v1/labs/${LAB}/register-books/${book.public_id}/export/`,
    )
  })

  it('warns when the VRAT permit ended, and offers a keeper the handover of a closed book only', async () => {
    const book = makeRegisterBook({
      can_sign: true,
      handover_due: true,
      closed_on: '2026-12-01',
      closed_by_name: 'Klára Příkladná',
      close_reason: 'Permit ended.',
      keep_until: '2036-12-01',
    })
    mockApi('get', BOOK, book)
    await renderWithProviders(<RegisterBookView labId={LAB} bookId={book.public_id} />)
    expect(await screen.findByText(/no longer holds a valid VRAT permit/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Record the handover to SÚJB' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close the book' })).toBeNull()
  })

  it('a keeper signs the opening page with an address, and a refusal shows on the field', async () => {
    allowConsole(/400|422|Bad Request|Unprocessable/)
    const book = makeRegisterBook({ can_sign: true })
    mockApi('get', BOOK, book)
    const refused = mockApiError('post', '/api/v1/labs/{lab_public_id}/register-books/{public_id}/sign/', 422, {
      type: 'about:blank',
      title: 'Unprocessable',
      status: 422,
      detail: 'Give your permanent address.',
      code: 'invalid',
      errors: [{ attr: 'address', code: 'invalid', detail: 'Give your permanent address.' }],
    })
    await renderWithProviders(<RegisterBookView labId={LAB} bookId={book.public_id} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Sign as a designated person' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Your permanent address' }), ' ')
    await userEvent.click(screen.getByRole('button', { name: 'Sign' }))
    expect(await screen.findByText('Give your permanent address.')).toBeInTheDocument()
    expect(refused[0]?.body).toEqual({ address: ' ' })
  })

  it('a keeper records the opening page, and a name missing shows its text', async () => {
    allowConsole(/422|Unprocessable/)
    const book = makeRegisterBook({ can_sign: true })
    mockApi('get', BOOK, book)
    mockApiError('post', '/api/v1/labs/{lab_public_id}/register-books/{public_id}/opening/', 422, {
      type: 'about:blank',
      title: 'Unprocessable',
      status: 422,
      detail: 'x',
      code: 'name_missing',
    })
    await renderWithProviders(<RegisterBookView labId={LAB} bookId={book.public_id} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Record the opening page' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Holder (name)' }), 'Example')
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Record the opening page' }))
    expect(await screen.findByText(/an administrator records them first/)).toBeInTheDocument()
  })

  it('a keeper closes the book with a day and a reason', async () => {
    const book = makeRegisterBook({ can_sign: true })
    mockApi('get', BOOK, book)
    const closed = mockApi('post', '/api/v1/labs/{lab_public_id}/register-books/{public_id}/close/', { ...book, closed_on: '2026-12-07' })
    await renderWithProviders(<RegisterBookView labId={LAB} bookId={book.public_id} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Close the book' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Why the book closes' }), 'Permit ended.')
    await userEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Close the book' }))
    await vi.waitFor(() => expect(closed).toHaveLength(1))
    expect(closed[0]?.body).toMatchObject({ reason: 'Permit ended.' })
  })
})

describe('RegisterBookView statutory', () => {
  it('a statutory representative who is no keeper signs for the statutory body with an address', async () => {
    const book = makeRegisterBook({ can_sign_statutory: true })
    mockApi('get', BOOK, book)
    const signed = mockApi('post', '/api/v1/labs/{lab_public_id}/register-books/{public_id}/statutory-sign/', {
      ...book,
      statutory_name: 'Jana Vzorová',
      statutory_address: 'Příkladná 3',
      statutory_signed_at: '2026-12-07T09:00:00Z',
    })
    await renderWithProviders(<RegisterBookView labId={LAB} bookId={book.public_id} />)
    expect(within(await screen.findByRole('region', { name: 'Opening page' })).getByText('Not signed')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Record the opening page' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Sign for the statutory body' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Your permanent address' }), 'Příkladná 3')
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Sign' }))
    await vi.waitFor(() => expect(signed).toHaveLength(1))
    expect(signed[0]?.body).toEqual({ address: 'Příkladná 3' })
  })

  it('offers no statutory signature once the book is signed for the statutory body', async () => {
    const book = makeRegisterBook({
      can_sign_statutory: true,
      statutory_name: 'Jana Vzorová',
      statutory_address: 'Příkladná 3',
      statutory_signed_at: '2026-12-06T09:00:00Z',
    })
    mockApi('get', BOOK, book)
    await renderWithProviders(<RegisterBookView labId={LAB} bookId={book.public_id} />)
    expect(await screen.findByText('Jana Vzorová, Příkladná 3, signed 2026-12-06')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Sign for the statutory body' })).toBeNull()
  })
})

describe('RegisterBookView signed', () => {
  it('offers no second signature to a keeper who signed', async () => {
    const book = makeRegisterBook({ can_sign: true, signed_by_reader: true })
    mockApi('get', BOOK, book)
    await renderWithProviders(<RegisterBookView labId={LAB} bookId={book.public_id} />)
    expect(await screen.findByRole('button', { name: 'Record the opening page' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Sign as a designated person' })).toBeNull()
  })
})
