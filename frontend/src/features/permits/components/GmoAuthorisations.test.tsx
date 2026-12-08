import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { components } from '@/api/schema'
import { mockApi, mockApiError } from '@/test/mockApi'
import { renderWithProviders } from '@/test/render'
import { GmoAuthorisations } from './GmoAuthorisations'

const LAB_ID = '00000000-0000-4000-8000-00000000000a'
const AUTHORISATIONS = '/api/v1/labs/{lab_public_id}/gmo-authorisations/'

type Authorisation = components['schemas']['GmoAuthorisationOutput']

const notification = (fields: Partial<Authorisation>): Authorisation => ({
  public_id: '00000000-0000-4000-8000-0000000000e1',
  workplace: 'BSL-2 suite',
  kind: 'notification',
  category: 2,
  reference: 'GMO/2026/7',
  filed_on: '2026-01-05',
  consent_on: null,
  effective_on: null,
  expires_on: null,
  covers_from: '2026-02-18',
  last_day: null,
  standing: 'in_force',
  ended_on: null,
  end_reason: '',
  organisms: [{ name: 'E. coli K-12 pUC19-gfp', category: 2, added_on: '2026-01-05', risk_assessment: '' }],
  renewals: [],
  use_ended_on: null,
  final_report_due: null,
  final_report: null,
  ...fields,
})

describe('GmoAuthorisations', () => {
  it('lists each authorisation with its kind, category, workplace, days, GMOs and status in words', async () => {
    mockApi('get', AUTHORISATIONS, [
      notification({
        organisms: [
          { name: 'E. coli K-12 pUC19-gfp', category: 2, added_on: '2026-01-05', risk_assessment: '' },
          { name: 'S. cerevisiae BY4741', category: 1, added_on: '2026-03-01', risk_assessment: 'RA/2026/3' },
        ],
      }),
      notification({
        public_id: '00000000-0000-4000-8000-0000000000e2',
        kind: 'permit',
        category: 3,
        reference: 'GMO/P/1',
        effective_on: '2025-01-10',
        expires_on: '2026-05-31',
        covers_from: '2025-01-10',
        last_day: null,
        standing: 'renewal_pending',
        organisms: [{ name: 'Lentiviral vector pLKO.1', category: 3, added_on: '2024-11-01', risk_assessment: '' }],
      }),
      notification({
        public_id: '00000000-0000-4000-8000-0000000000e3',
        reference: 'GMO/2025/1',
        standing: 'ended',
        ended_on: '2026-02-01',
        end_reason: 'Entered in error',
      }),
    ])
    await renderWithProviders(<GmoAuthorisations labId={LAB_ID} />)
    const items = within(await screen.findByRole('list', { name: 'Authorisations for contained use of GMOs' })).getAllByRole('listitem')
    expect(items.map((item) => item.textContent)).toEqual([
      'MŽP GMO/2026/7 In forceNotification of risk category 2, BSL-2 suite, filed on 2026-01-05. It covers its GMOs from 2026-02-18.Covers: E. coli K-12 pUC19-gfp, category 2; S. cerevisiae BY4741, category 1, by the risk assessment RA/2026/3 of 2026-03-01.',
      "MŽP GMO/P/1 In force while its renewal is decidedPermit of risk category 3, BSL-2 suite, filed on 2026-01-05. Its last day was 2026-05-31; a renewal asked for in time waits for the ministry's decision.Covers: Lentiviral vector pLKO.1, category 3.",
      'MŽP GMO/2025/1 EndedNotification of risk category 2, BSL-2 suite, filed on 2026-01-05. Ended on 2026-02-01: Entered in error.Covers: E. coli K-12 pUC19-gfp, category 2.',
    ])
  })

  it('names the last day of a permit in force', async () => {
    mockApi('get', AUTHORISATIONS, [notification({ kind: 'permit', category: 3, covers_from: '2025-01-10', last_day: '2030-01-09' })])
    await renderWithProviders(<GmoAuthorisations labId={LAB_ID} />)
    expect(await screen.findByRole('listitem')).toHaveTextContent('It covers its GMOs from 2025-01-10 to 2030-01-09.')
  })

  it('says a GMO needs an authorisation when the lab has none', async () => {
    mockApi('get', AUTHORISATIONS, [])
    await renderWithProviders(<GmoAuthorisations labId={LAB_ID} />)
    expect(await screen.findByText('The lab has no GMO authorisation on record: a GMO strain is accepted only under one that names it.')).toBeInTheDocument()
  })

  it('shows when the final report is due after the use ended, and records the day it was sent', async () => {
    const REPORT = '/api/v1/labs/{lab_public_id}/gmo-authorisations/{public_id}/final-report/'
    const ended = notification({ standing: 'ended', ended_on: '2026-01-10', use_ended_on: '2026-01-10', final_report_due: '2026-03-11' })
    mockApi('get', AUTHORISATIONS, [ended])
    const calls = mockApi(
      'post',
      REPORT,
      {
        ...ended,
        final_report: {
          public_id: '00000000-0000-4000-8000-0000000000f1',
          sent_on: '2026-02-01',
          reference: 'MŽP/77',
          recorded_by_name: 'Marie Příkladná',
          created_at: '2026-02-01T10:00:00Z',
        },
      },
      { status: 200 },
    )
    const user = userEvent.setup()
    await renderWithProviders(<GmoAuthorisations labId={LAB_ID} />)
    expect(
      await screen.findByText(
        /^Contained use ended on 2026-01-10: the final report to the ministry (is|was) due by 2026-03-11 \(act 78\/2004 Sb\., § 19 d\)\)\.$/,
      ),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Record the final report sent for MŽP GMO/2026/7' }))
    const form = await screen.findByRole('form', { name: 'Final report' })
    await user.clear(within(form).getByRole('textbox', { name: 'Sent on' }))
    await user.type(within(form).getByRole('textbox', { name: 'Sent on' }), '2026-02-01')
    await user.click(screen.getByRole('button', { name: 'Record report' }))
    expect(calls).toHaveLength(0)
    expect(within(form).getByRole('textbox', { name: 'Reference' })).toHaveAccessibleDescription(/Give the reference of the report/)
    await user.type(within(form).getByRole('textbox', { name: 'Reference' }), ' MŽP/77 ')
    await user.click(screen.getByRole('button', { name: 'Record report' }))
    await vi.waitFor(() => expect(calls[0]?.body).toEqual({ sent_on: '2026-02-01', reference: 'MŽP/77' }))
  })

  it('says a recorded report was sent and offers no button', async () => {
    mockApi('get', AUTHORISATIONS, [
      notification({
        standing: 'ended',
        use_ended_on: '2026-01-10',
        final_report_due: '2026-03-11',
        final_report: {
          public_id: '00000000-0000-4000-8000-0000000000f1',
          sent_on: '2026-02-01',
          reference: 'MŽP/77',
          recorded_by_name: 'Marie Příkladná',
          created_at: '2026-02-01T10:00:00Z',
        },
      }),
    ])
    await renderWithProviders(<GmoAuthorisations labId={LAB_ID} />)
    expect(await screen.findByText('Final report sent to the ministry on 2026-02-01, reference MŽP/77.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Record the final report/ })).not.toBeInTheDocument()
  })

  it('shows the refusal of a report recorded meanwhile in the dialog', async () => {
    const REPORT = '/api/v1/labs/{lab_public_id}/gmo-authorisations/{public_id}/final-report/'
    mockApi('get', AUTHORISATIONS, [notification({ standing: 'ended', use_ended_on: '2026-01-10', final_report_due: '2026-03-11' })])
    mockApiError('post', REPORT, 409, {
      type: 'about:blank',
      title: 'Conflict',
      status: 409,
      code: 'gmo_final_report_recorded',
      detail: 'x',
      errors: [{ attr: null, code: 'gmo_final_report_recorded', detail: 'x' }],
    })
    const user = userEvent.setup()
    await renderWithProviders(<GmoAuthorisations labId={LAB_ID} />)
    await user.click(await screen.findByRole('button', { name: 'Record the final report sent for MŽP GMO/2026/7' }))
    const form = await screen.findByRole('form', { name: 'Final report' })
    await user.type(within(form).getByRole('textbox', { name: 'Reference' }), 'MŽP/77')
    await user.click(screen.getByRole('button', { name: 'Record report' }))
    expect(await screen.findByText('The final report on this authorisation is recorded already. Reload to see it.')).toBeInTheDocument()
  })
})
