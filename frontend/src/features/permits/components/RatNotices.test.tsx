import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { components } from '@/api/schema'
import { mockApi } from '@/test/mockApi'
import { renderWithProviders } from '@/test/render'
import { Designations, RatNotices } from './RatNotices'

const LAB_ID = '00000000-0000-4000-8000-00000000000a'
const NOTICES = '/api/v1/labs/{lab_public_id}/rat-notices/'
const DESIGNATIONS = '/api/v1/labs/{lab_public_id}/diagnostic-designations/'

type Notice = components['schemas']['RatNoticeOutput']

const notice = (fields: Partial<Notice>): Notice => ({
  public_id: '00000000-0000-4000-8000-0000000000c1',
  workplace: 'BSL-2 suite',
  reference: 'RAT/2026/7',
  notified_on: '2026-01-05',
  handled_from: '2026-01-18',
  standing: 'in_force',
  ended_on: null,
  end_reason: '',
  agents: [{ entry_code: 'annex-2 I.II 3', entry_name: 'Clostridium tetani' }],
  ...fields,
})

describe('RatNotices', () => {
  it('lists each notice with its workplace, its days, its agents and its status in words', async () => {
    mockApi('get', NOTICES, [
      notice({}),
      notice({
        public_id: '00000000-0000-4000-8000-0000000000c2',
        reference: 'RAT/2026/9',
        notified_on: '2026-06-10',
        handled_from: '2026-06-23',
        standing: 'waiting',
      }),
      notice({
        public_id: '00000000-0000-4000-8000-0000000000c3',
        reference: 'RAT/2025/1',
        standing: 'ended',
        ended_on: '2026-02-01',
        end_reason: 'Entered in error.',
      }),
    ])
    await renderWithProviders(<RatNotices labId={LAB_ID} />)
    const items = within(await screen.findByRole('list', { name: 'Notices of RAT to SÚJB' })).getAllByRole('listitem')
    expect(items.map((item) => item.textContent)).toEqual([
      'SÚJB RAT/2026/7 In forceBSL-2 suite, notified on 2026-01-05. Its agents are handled from 2026-01-18.Covers: annex-2 I.II 3 Clostridium tetani.',
      'SÚJB RAT/2026/9 Waiting for its 14 daysBSL-2 suite, notified on 2026-06-10. Its agents are handled from 2026-06-23.Covers: annex-2 I.II 3 Clostridium tetani.',
      'SÚJB RAT/2025/1 EndedBSL-2 suite, notified on 2026-01-05. Ended on 2026-02-01: Entered in error.Covers: annex-2 I.II 3 Clostridium tetani.',
    ])
  })

  it('says a RAT needs a notice when the lab has none', async () => {
    mockApi('get', NOTICES, [])
    await renderWithProviders(<RatNotices labId={LAB_ID} />)
    expect(await screen.findByText('The lab has no notice of a RAT on record: a RAT strain is accepted only after one.')).toBeInTheDocument()
  })
})

describe('Designations', () => {
  it('names the basis and the days of a designation', async () => {
    mockApi('get', DESIGNATIONS, [
      {
        public_id: '00000000-0000-4000-8000-0000000000d1',
        workplace: 'BSL-2 suite',
        basis: 'National reference laboratory',
        valid_from: '2026-01-01',
        ended_on: null,
        end_reason: '',
      },
    ])
    await renderWithProviders(<Designations labId={LAB_ID} />)
    const list = await screen.findByRole('list', { name: 'Designations as a reference or diagnostic laboratory' })
    expect(within(list).getByRole('listitem')).toHaveTextContent('BSL-2 suite: National reference laboratory, from 2026-01-01.')
  })

  it('says when the lab is not designated', async () => {
    mockApi('get', DESIGNATIONS, [])
    await renderWithProviders(<Designations labId={LAB_ID} />)
    expect(await screen.findByText('No workplace of the lab is designated a reference or diagnostic laboratory.')).toBeInTheDocument()
  })
})
