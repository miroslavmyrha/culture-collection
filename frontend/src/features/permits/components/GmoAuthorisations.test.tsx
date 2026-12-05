import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { components } from '@/api/schema'
import { mockApi } from '@/test/mockApi'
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
})
