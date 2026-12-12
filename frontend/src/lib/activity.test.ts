import { describe, expect, it } from 'vitest'
import { moment } from './activity'

// Vitest runs in UTC (vitest.config.ts): these instants show the Prague time, not the machine's.
describe('moment (#337)', () => {
  it('writes a winter moment after 23:00 UTC as the next Prague day', () => {
    expect(moment('2026-12-02T23:03:00Z')).toBe('2026-12-03 00:03')
  })

  it('writes a summer moment two hours ahead of UTC', () => {
    expect(moment('2026-06-30T22:30:00Z')).toBe('2026-07-01 00:30')
  })
})
