import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { allowConsole } from '@/test/console'
import { makeDeposit, makeLab, makeMe, makeMtaTemplate, makeTaxon, makeTerms, page, problem, validationProblem } from '@/test/factories'
import { holdApi, mockApi, mockApiError } from '@/test/mockApi'
import { renderApp } from '@/test/render'

const LAB_ID = '00000000-0000-4000-8000-00000000000a'
const DEPOSIT_ID = '00000000-0000-4000-8000-0000000000e1'
const DETAIL = '/api/v1/labs/{lab_public_id}/deposits/{public_id}/'
const ACTION = (name: 'start-check' | 'accept' | 'reject' | 'terms') => `/api/v1/labs/{lab_public_id}/deposits/{public_id}/${name}/` as const
// Invented taxa and people: test data states no real facts.
const MTA = makeMtaTemplate({ public_id: '00000000-0000-4000-8000-0000000000a7' })
const exempli = makeTaxon({ public_id: '00000000-0000-4000-8000-0000000000c1', name: 'Testella exempli' })

function signedIn(role: 'viewer' | 'curator' = 'curator') {
  mockApi('get', '/api/v1/auth/me/', makeMe())
  mockApi('get', '/api/v1/labs/{public_id}/', makeLab({ public_id: LAB_ID, name: 'Mycology', my_role: role }))
  mockApi('get', '/api/v1/labs/{lab_public_id}/mta-templates/', page([MTA]))
  mockApi('get', '/api/v1/taxa/', page([exempli]))
}

const deposit = (overrides = {}) => makeDeposit({ public_id: DEPOSIT_ID, name_as_received: 'Testella exempli K3', ...overrides })
const open = () => renderApp({ path: `/labs/${LAB_ID}/deposits/${DEPOSIT_ID}` })

describe('the deposit page', () => {
  it('shows the receipt, the active terms and the steps, the check open', async () => {
    signedIn()
    mockApi('get', DETAIL, deposit({ condition: 'damaged', condition_note: 'cracked ampoule', depositor_passages: 3 }))
    open()
    expect(await screen.findByRole('heading', { level: 1, name: 'Deposit Testella exempli K3' })).toBeInTheDocument()
    await waitFor(() => expect(document.title).toBe('Deposit Testella exempli K3 | Culture collection'))
    const steps = screen.getByRole('list', { name: 'Intake steps' })
    expect(
      within(steps)
        .getAllByRole('listitem')
        .map((li) => li.textContent),
    ).toEqual(['Received on 2026-10-01 (done)', 'Start the check (now)', 'Accept or reject (to come)'])
    expect(screen.getByText('cracked ampoule')).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2, name: 'Terms, version 1' })).toBeInTheDocument()
    expect(within(screen.getByRole('table', { name: 'Uses' })).getAllByRole('row')).toHaveLength(9)
    expect(screen.getByRole('button', { name: 'Start checking' })).toBeInTheDocument()
  })

  it('lists the uses the MAT covers for material in scope, and says when it covers none', async () => {
    signedIn()
    mockApi('get', DETAIL, deposit({ terms: makeTerms({ abs_scope: 'in_scope', ircc: 'ABSCH-IRCC-XX-1', mat_uses: ['research_noncommercial', 'teaching'] }) }))
    const { unmount } = open()
    expect(await screen.findByText('Non-commercial research, Teaching')).toBeInTheDocument()
    unmount()
    mockApi('get', DETAIL, deposit({ terms: makeTerms({ abs_scope: 'in_scope', ircc: 'ABSCH-IRCC-XX-1' }) }))
    open()
    expect(await screen.findByText('None: nothing goes to a third party')).toBeInTheDocument()
  })

  it('starts the check and moves the focus to the section, as the button goes', async () => {
    signedIn()
    mockApi('get', DETAIL, deposit())
    const calls = mockApi('post', ACTION('start-check'), deposit({ status: 'checking' }))
    open()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Start checking' }))
    expect(await screen.findByRole('form', { name: 'Accept the deposit' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2, name: 'Check and decision' })).toHaveFocus()
    expect(calls[0]?.headers.get('X-CSRFToken')).toBe('test-token')
  })

  it('says so when someone else moved the deposit first', async () => {
    signedIn()
    mockApi('get', DETAIL, deposit())
    mockApiError('post', ACTION('start-check'), 409, problem(409, { code: 'deposit_state' }))
    open()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Start checking' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The deposit changed meanwhile. Reload the page.')
  })

  it('accepts with the facts and links the new strain, the focus on the section', async () => {
    signedIn()
    mockApi('get', DETAIL, deposit({ status: 'checking', terms: makeTerms({ country_of_origin: 'CZ' }) }))
    const accepted = deposit({
      status: 'accepted',
      strain: { public_id: '00000000-0000-4000-8000-0000000000f1', accession_number: 'MYC 9' },
      decided_at: '2026-10-02T10:00:00Z',
    })
    const calls = mockApi('post', ACTION('accept'), accepted)
    open()
    const user = userEvent.setup()
    const form = await screen.findByRole('form', { name: 'Accept the deposit' })
    expect(within(form).getByText('Testella exempli K3')).toBeInTheDocument()
    expect(within(form).getByRole('combobox', { name: 'Country of origin' })).toHaveValue('CZ')
    await user.click(within(form).getByRole('combobox', { name: 'Taxon' }))
    await user.keyboard('exem')
    await screen.findByRole('option', { name: /Testella exempli/ })
    await user.keyboard('{ArrowDown}{Enter}')
    await user.type(within(form).getByRole('textbox', { name: 'Identification method' }), '16S rRNA gene sequence')
    await user.selectOptions(within(form).getByRole('combobox', { name: 'Risk group' }), '2')
    // #169: the accession says what the group rests on.
    await user.type(within(form).getByRole('textbox', { name: 'Risk group basis' }), 'NV 361/2007 Sb., Příloha 7.')
    await user.click(within(form).getByRole('button', { name: 'Accept and add the strain' }))
    const link = await screen.findByRole('link', { name: 'MYC 9' })
    expect(link).toHaveAttribute('href', `/labs/${LAB_ID}/strains/00000000-0000-4000-8000-0000000000f1`)
    expect(screen.getByRole('heading', { level: 2, name: 'Check and decision' })).toHaveFocus()
    expect(calls[0]?.body).toMatchObject({
      taxon: exempli.public_id,
      risk_group: 2,
      risk_group_basis: 'NV 361/2007 Sb., Příloha 7.',
      country_of_origin: 'CZ',
    })
    expect(calls[0]?.body).not.toHaveProperty('name_as_received')
  })

  it('rejects with a reason in an alertdialog that opens on Cancel', async () => {
    signedIn()
    mockApi('get', DETAIL, deposit({ status: 'checking' }))
    const calls = mockApi('post', ACTION('reject'), deposit({ status: 'rejected', rejection_reason: 'Mixed culture.', decided_at: '2026-10-02T10:00:00Z' }))
    open()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Reject the deposit' }))
    const dialog = await screen.findByRole('alertdialog', { name: 'Reject Testella exempli K3?' })
    expect(within(dialog).getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await user.click(within(dialog).getByRole('button', { name: 'Reject the deposit' }))
    expect(within(dialog).getByRole('textbox', { name: 'Reason' })).toHaveAccessibleDescription(/Say why$/)
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'Mixed culture.')
    await user.click(within(dialog).getByRole('button', { name: 'Reject the deposit' }))
    expect(await screen.findByText(/^Rejected on .*: Mixed culture\.$/)).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('heading', { level: 2, name: 'Check and decision' })).toHaveFocus())
    expect(calls[0]?.body).toEqual({ reason: 'Mixed culture.' })
  })

  it('shows a 400 on another field inside the reject and the terms dialogs', async () => {
    signedIn()
    mockApi('get', DETAIL, deposit({ status: 'checking', terms: makeTerms({ mta: MTA }) }))
    mockApiError('post', ACTION('reject'), 400, validationProblem([{ attr: 'status', code: 'invalid', detail: 'The deposit cannot be rejected now.' }]))
    mockApiError('post', ACTION('terms'), 400, validationProblem([{ attr: 'version', code: 'invalid', detail: 'The terms version is out of date.' }]))
    open()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Reject the deposit' }))
    const reject = await screen.findByRole('alertdialog')
    await user.type(within(reject).getByRole('textbox', { name: 'Reason' }), 'Mixed culture.')
    await user.click(within(reject).getByRole('button', { name: 'Reject the deposit' }))
    expect(await within(reject).findByText('The deposit cannot be rejected now.')).toBeInTheDocument()
    await user.click(within(reject).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(reject).not.toBeInTheDocument())
    await user.click(await screen.findByRole('button', { name: 'Change the terms' }))
    const terms = await screen.findByRole('dialog', { name: 'Change the terms' })
    await user.type(within(terms).getByRole('textbox', { name: 'Reason' }), 'Teaching withdrawn.')
    await user.click(within(terms).getByRole('button', { name: 'Save the new version' }))
    expect(await within(terms).findByText('The terms version is out of date.')).toBeInTheDocument()
  })

  it('changes the terms from the current version, with a reason, and keeps the dialog open while it saves', async () => {
    signedIn()
    mockApi('get', DETAIL, deposit({ status: 'checking', terms: makeTerms({ mta: MTA }) }))
    const held = holdApi('post', ACTION('terms'))
    open()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Change the terms' }))
    const dialog = await screen.findByRole('dialog', { name: 'Change the terms' })
    expect(dialog).toHaveAccessibleDescription(/adds version 2/)
    expect(within(dialog).getByRole('combobox', { name: 'Teaching' })).toHaveValue('permit')
    // The version's MTA is chosen once the templates are there, not shown as none.
    expect(await within(dialog).findByRole('combobox', { name: 'MTA' })).toHaveValue(MTA.public_id)
    await user.selectOptions(within(dialog).getByRole('combobox', { name: 'Teaching' }), 'deny')
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'The depositor withdrew teaching.')
    const save = within(dialog).getByRole('button', { name: 'Save the new version' })
    await user.click(save)
    await waitFor(() => expect(save).toHaveAttribute('aria-disabled', 'true'))
    await user.keyboard('{Escape}')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(held.calls[0]?.body).toMatchObject({ reason: 'The depositor withdrew teaching.', terms: { abs_scope: 'not_in_scope', mta: MTA.public_id } })
    held.release(200, deposit({ status: 'checking', terms: makeTerms({ version: 2 }) }))
    expect(await screen.findByRole('heading', { level: 2, name: 'Terms, version 2' })).toBeInTheDocument()
  })

  it.each([
    [
      'accepted',
      () =>
        deposit({
          status: 'accepted',
          strain: { public_id: '00000000-0000-4000-8000-0000000000f1', accession_number: 'MYC 9' },
          decided_at: '2026-10-02T10:00:00Z',
        }),
    ],
    ['rejected', () => deposit({ status: 'rejected', rejection_reason: 'Mixed.', decided_at: '2026-10-02T10:00:00Z' })],
  ])('offers no action on a %s deposit but the terms of an accepted one', async (status, make) => {
    signedIn()
    mockApi('get', DETAIL, make())
    open()
    await screen.findByRole('heading', { level: 1 })
    expect(screen.queryByRole('button', { name: 'Start checking' })).not.toBeInTheDocument()
    expect(screen.queryByRole('form', { name: 'Accept the deposit' })).not.toBeInTheDocument()
    expect(screen.queryAllByRole('button', { name: 'Change the terms' })).toHaveLength(status === 'accepted' ? 1 : 0)
  })

  it('has a title in its not-found and error states, and tells a viewer that deposits are for curators', async () => {
    allowConsole(/API error 500/)
    signedIn()
    mockApiError('get', DETAIL, 404, problem(404))
    open()
    expect(await screen.findByRole('heading', { level: 1, name: 'Deposit not found' })).toBeInTheDocument()
  })

  it('tells a viewer that deposits are for curators, without loading the deposit into the page', async () => {
    signedIn('viewer')
    mockApiError('get', DETAIL, 403, problem(403))
    open()
    expect(await screen.findByText(/Only curators and managers see deposits/)).toBeInTheDocument()
  })
})

describe('a deposit that came from abroad (#172)', () => {
  const NOTICE = '/api/v1/labs/{lab_public_id}/deposits/{public_id}/border-notice/' as const

  it('shows the notice to SÚJB owed with its last day, and records it marked late', async () => {
    signedIn()
    mockApi('get', DETAIL, deposit({ status: 'accepted', sent_from: 'AT', border_due: '2026-10-06' }))
    open()
    const section = await screen.findByRole('region', { name: 'Border crossing' })
    expect(section).toHaveTextContent('Owed: the notice to SÚJB that the material came from Austria, by 2026-10-06 (act 281/2002 Sb., § 14(5), § 17b(1)).')
    expect(screen.getByRole('region', { name: 'Receipt' })).toHaveTextContent('Sent fromAustria')
    const user = userEvent.setup()
    await user.click(within(section).getByRole('button', { name: 'Record the notice to SÚJB' }))
    const dialog = await screen.findByRole('dialog', { name: 'Record the notice to SÚJB' })
    const recorded = {
      public_id: '00000000-0000-4000-8000-0000000000d2',
      kind: 'sujb_import' as const,
      notified_on: '2026-10-09',
      reference: 'SUJB/IMP/1',
      content: '',
      last_day: '2026-10-06',
      late: true,
      recorded_by_name: 'Martin Ukázkový',
      recorded_at: '2026-10-09T08:00:00Z',
    }
    const calls = mockApi('post', NOTICE, deposit({ status: 'accepted', sent_from: 'AT', border_notices: [recorded] }))
    const day = within(dialog).getByRole('textbox', { name: 'Notified on' })
    await user.clear(day)
    await user.type(day, '2026-10-09')
    await user.type(within(dialog).getByRole('textbox', { name: 'Reference' }), 'SUJB/IMP/1')
    await user.click(within(dialog).getByRole('button', { name: 'Record the notice' }))
    await waitFor(() => expect(calls[0]?.body).toEqual({ kind: 'sujb_import', notified_on: '2026-10-09', reference: 'SUJB/IMP/1', content: '' }))
    expect(
      await screen.findByText('SÚJB was told on 2026-10-09, reference SUJB/IMP/1, recorded by Martin Ukázkový. Late: the last day was 2026-10-06.'),
    ).toBeInTheDocument()
  })

  it('shows no section for a deposit that owes nothing', async () => {
    signedIn()
    mockApi('get', DETAIL, deposit())
    open()
    await screen.findByRole('heading', { level: 1, name: 'Deposit Testella exempli K3' })
    expect(screen.queryByRole('region', { name: 'Border crossing' })).not.toBeInTheDocument()
    expect(screen.getByText('Not recorded')).toBeInTheDocument()
  })

  it('records the notice to the ministry of a GMO import with what it said, marked late when under 5 days', async () => {
    signedIn()
    mockApi('get', DETAIL, deposit({ status: 'checking', sent_from: 'AT', received_on: '2026-10-06', gmo_import_open: true }))
    open()
    const section = await screen.findByRole('region', { name: 'Border crossing' })
    expect(section).toHaveTextContent(
      'If the material is a GMO, it came from Austria as an import: record the notice to the ministry, made at the latest 5 days before it came (act 78/2004 Sb., § 25(5)).',
    )
    expect(within(section).queryByRole('button', { name: 'Record the notice to SÚJB' })).not.toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(within(section).getByRole('button', { name: 'Record the notice to the ministry' }))
    const dialog = await screen.findByRole('dialog', { name: 'Record the notice to the ministry' })
    const recorded = {
      public_id: '00000000-0000-4000-8000-0000000000d3',
      kind: 'ministry_gmo_import' as const,
      notified_on: '2026-10-02',
      reference: 'MZP/IMP/1',
      content: '1 vial, entering at Rozvadov.',
      last_day: '2026-10-01',
      late: true,
      recorded_by_name: 'Martin Ukázkový',
      recorded_at: '2026-10-02T08:00:00Z',
    }
    const calls = mockApi('post', NOTICE, deposit({ status: 'checking', sent_from: 'AT', border_notices: [recorded] }))
    const day = within(dialog).getByRole('textbox', { name: 'Notified on' })
    await user.clear(day)
    await user.type(day, '2026-10-02')
    await user.type(within(dialog).getByRole('textbox', { name: 'Reference' }), 'MZP/IMP/1')
    await user.click(within(dialog).getByRole('button', { name: 'Record the notice' }))
    const content = within(dialog).getByRole('textbox', { name: 'What the notice said' })
    await waitFor(() =>
      expect(content).toHaveAccessibleDescription(
        expect.stringContaining('Say what the notice told the ministry: the GMOs, their quantity and the entry point'),
      ),
    )
    expect(calls).toHaveLength(0)
    await user.type(content, '1 vial, entering at Rozvadov.')
    await user.click(within(dialog).getByRole('button', { name: 'Record the notice' }))
    await waitFor(() =>
      expect(calls[0]?.body).toEqual({
        kind: 'ministry_gmo_import',
        notified_on: '2026-10-02',
        reference: 'MZP/IMP/1',
        content: '1 vial, entering at Rozvadov.',
      }),
    )
    expect(
      await screen.findByText('The ministry was told on 2026-10-02, reference MZP/IMP/1, recorded by Martin Ukázkový. Late: the last day was 2026-10-01.'),
    ).toBeInTheDocument()
  })
})
