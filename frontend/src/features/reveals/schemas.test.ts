import { describe, expect, it } from 'vitest'
import { monthOf } from './schemas'

describe('monthOf (#337)', () => {
  it('takes the month of the Czech day: 23:30 UTC on 30 November is December in Prague', () => {
    expect(monthOf(new Date('2026-11-30T23:30:00Z'))).toEqual({ since: '2026-12-01', until: '2026-12-31' })
  })

  it('ends February on its last day', () => {
    expect(monthOf(new Date('2028-02-10T12:00:00Z'))).toEqual({ since: '2028-02-01', until: '2028-02-29' })
  })
})
