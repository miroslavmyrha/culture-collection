import { describe, expect, it } from 'vitest'
import { makeRegisterLine, makeRegisterSheet } from '@/test/factories'
import { correctionState, nextToSign, type RegisterLine } from './schemas'

const measured = makeRegisterSheet({ counted: false, unit: 'mg', unit_label: 'mg' })
const counted = makeRegisterSheet()
const signed = { signed_by: 'keeper', signed_at: '2026-11-30T10:00:00Z' }
const opening = makeRegisterLine({ number: 1, stock: '1.000', ...signed })
const issue = makeRegisterLine({ number: 2, kind: 'issue', stock: null })
const receipt = makeRegisterLine({ number: 3, kind: 'receipt', stock: null })
const secondIssue = makeRegisterLine({ number: 4, kind: 'issue', stock: null })
const correction = makeRegisterLine({ number: 5, kind: 'correction', received: '0.500', stock: '1.500', corrects: 1 })
const afterIssue = [opening, issue, receipt, secondIssue]

function sign(line: RegisterLine): RegisterLine {
  return { ...line, ...signed }
}

describe('a measured sheet whose first unsigned line is an issue (#521)', () => {
  it('offers a receipt of a signed line, however many unsigned lines follow the issue', () => {
    for (const lines of [[opening, issue], afterIssue]) {
      const state = correctionState(measured, lines)
      expect(state).toMatchObject({ offered: true, receivesOnly: true, lines: [opening] })
      expect(state.reason).toContain('less than line 2 issues')
      expect(nextToSign(measured, lines)).toBe(issue)
    }
  })

  it('signs the correction before the issue, and offers the next one only after that', () => {
    const waiting = [...afterIssue, correction]
    expect(nextToSign(measured, waiting)).toBe(correction)
    expect(correctionState(measured, waiting)).toMatchObject({
      offered: false,
      reason: 'Sign the correction on line 5 first: another one builds on its stock.',
    })
    const done = [...afterIssue, sign(correction)]
    expect(nextToSign(measured, done)).toBe(issue)
    expect(correctionState(measured, done)).toMatchObject({ offered: true, receivesOnly: true })
  })

  it('signs a correction without a stock, written before #521, in its turn', () => {
    const old = makeRegisterLine({ number: 3, kind: 'correction', received: '0.100', stock: null, corrects: 1 })
    expect(nextToSign(measured, [opening, issue, old])).toBe(issue)
    expect(correctionState(measured, [opening, issue, old]).offered).toBe(true)
  })
})

it('offers no correction on a measured sheet whose first unsigned line is no issue', () => {
  const lines = [opening, sign(issue), receipt, secondIssue]
  const state = correctionState(measured, lines)
  expect(state.offered).toBe(false)
  expect(state.reason).toContain('once every line of this sheet is signed')
  expect(nextToSign(measured, lines)).toBe(receipt)
})

it('offers any correction below signed lines, and on a counted sheet always', () => {
  expect(correctionState(measured, [opening])).toEqual({ offered: true, receivesOnly: false, lines: [opening], reason: undefined })
  expect(correctionState(counted, afterIssue)).toEqual({ offered: true, receivesOnly: false, lines: afterIssue, reason: undefined })
  expect(nextToSign(counted, [...afterIssue, correction])).toBe(issue)
})

describe('a closed sheet (#526)', () => {
  const closed = { ...measured, closed_at: '2026-12-30T10:00:00Z' }

  it('offers a receipt past an unsigned issue, one at a time, as an open one does', () => {
    for (const lines of [afterIssue, [...afterIssue, correction], [...afterIssue, sign(correction)]]) {
      expect(correctionState(closed, lines)).toEqual(correctionState(measured, lines))
    }
    expect(correctionState(closed, afterIssue)).toMatchObject({ offered: true, receivesOnly: true })
  })

  it('offers no other correction', () => {
    const none = { offered: false, reason: undefined }
    expect(correctionState(closed, [opening])).toMatchObject(none)
    expect(correctionState(closed, [opening, sign(issue), receipt, secondIssue])).toMatchObject(none)
    expect(correctionState({ ...counted, closed_at: closed.closed_at }, afterIssue)).toMatchObject(none)
  })
})
