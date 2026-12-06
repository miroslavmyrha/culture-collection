import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { components } from '@/api/schema'
import { mockApi } from '@/test/mockApi'
import { renderWithProviders } from '@/test/render'
import { HealthNotices } from './HealthNotices'

const LAB_ID = '00000000-0000-4000-8000-00000000000a'
const NOTICES = '/api/v1/labs/{lab_public_id}/health-notices/'

type Notice = components['schemas']['HealthNoticeOutput']

const notice = (fields: Partial<Notice>): Notice => ({
  public_id: '00000000-0000-4000-8000-0000000000d1',
  workplace: 'BSL-2 suite',
  authority: 'KHS Jihomoravského kraje',
  reference: 'KHS/2026/7',
  notified_on: '2026-01-05',
  highest_group: 2,
  used_from: '2026-02-04',
  standing: 'in_force',
  ended_on: null,
  end_reason: '',
  ...fields,
})

describe('HealthNotices (#184)', () => {
  it('lists each notice with its authority, workplace, group, days and status in words', async () => {
    mockApi('get', NOTICES, [
      notice({}),
      notice({
        public_id: '00000000-0000-4000-8000-0000000000d2',
        reference: 'KHS/2026/9',
        highest_group: 3,
        notified_on: '2026-06-10',
        used_from: '2026-07-10',
        standing: 'waiting',
      }),
      notice({
        public_id: '00000000-0000-4000-8000-0000000000d3',
        reference: 'KHS/2025/1',
        standing: 'ended',
        ended_on: '2026-02-01',
        end_reason: 'Entered in error',
      }),
    ])
    await renderWithProviders(<HealthNotices labId={LAB_ID} />)
    const items = within(await screen.findByRole('list', { name: 'Notices to the public health authority' })).getAllByRole('listitem')
    expect(items.map((item) => item.textContent)).toEqual([
      'KHS Jihomoravského kraje KHS/2026/7 In forceBSL-2 suite, notified on 2026-01-05, up to risk group 2. Strains up to risk group 2 are used from 2026-02-04.',
      'KHS Jihomoravského kraje KHS/2026/9 Waiting for its 30 daysBSL-2 suite, notified on 2026-06-10, up to risk group 3. Strains up to risk group 3 are used from 2026-07-10.',
      'KHS Jihomoravského kraje KHS/2025/1 EndedBSL-2 suite, notified on 2026-01-05, up to risk group 2. Ended on 2026-02-01: Entered in error.',
    ])
  })

  it('says a strain of group 2 to 4 needs a notice when the lab has none', async () => {
    mockApi('get', NOTICES, [])
    await renderWithProviders(<HealthNotices labId={LAB_ID} />)
    expect(
      await screen.findByText('The lab has no notice to the public health authority on record: a strain of risk group 2 to 4 is accepted only after one.'),
    ).toBeInTheDocument()
  })
})
