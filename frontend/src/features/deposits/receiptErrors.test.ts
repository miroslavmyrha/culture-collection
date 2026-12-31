import { describe, expect, it } from 'vitest'
import { ApiError } from '@/lib/api'
import { statementRefusal } from './receiptErrors'
import { type StatedRestriction, statedBody } from './schemas'

const VRAT: StatedRestriction = { kind: 'cz_vrat', reference: 'annex-1 I.II 2' }
const PEST: StatedRestriction = { kind: 'quarantine_pest', reference: 'B.2.2' }

const refused = (code: string, attr: string, status = 422) =>
  new ApiError(status, { type: 'about:blank', title: 'Refused', status, detail: 'internal words', code, errors: [{ attr, code, detail: 'internal words' }] })

describe('statementRefusal', () => {
  it.each([
    ['lab_authorisation_required', 'kind', 'stated', /no valid SÚJB permit/, 'stated', /no valid ÚKZÚZ permit/],
    [
      'agent_not_covered',
      'reference',
      'vrat_entry',
      /No valid SÚJB permit .* covers this agent/,
      'quarantine_entry',
      /No valid ÚKZÚZ permit .* covers this pest/,
    ],
    ['agent_entry_required', 'reference', 'vrat_entry', /annex-1 I\.II 2/, 'quarantine_entry', /B\.2\.2/],
    ['entry_of_another_kind', 'reference', 'vrat_entry', /not a VRAT/, 'quarantine_entry', /not list a quarantine pest/],
  ])('puts %s on the field of the refused agent, in its kind’s words', (code, name, vratField, vratWords, pestField, pestWords) => {
    const both = [VRAT, PEST]
    const first = statementRefusal(refused(code, `stated_restrictions.0.${name}`), both)
    const second = statementRefusal(refused(code, `stated_restrictions.1.${name}`), both)
    expect(first).toEqual({ field: vratField, message: expect.stringMatching(vratWords) })
    expect(second).toEqual({ field: pestField, message: expect.stringMatching(pestWords) })
  })

  it.each([
    ['another field', refused('invalid', 'name_as_received', 400)],
    ['an agent that was not sent', refused('agent_not_covered', 'stated_restrictions.1.reference')],
    ['a code it does not know', refused('toString', 'stated_restrictions.0.kind')],
    ['no answer', new Error('offline')],
  ])('leaves %s to the form', (_, error) => {
    expect(statementRefusal(error, [VRAT])).toBeUndefined()
  })
})

describe('statedBody', () => {
  const typed = { vrat_entry: 'annex-1 I.II 2', quarantine_entry: 'B.2.2' }
  it.each([
    ['none', []],
    ['cz_vrat', [VRAT]],
    ['quarantine_pest', [PEST]],
    ['both', [VRAT, PEST]],
  ] as const)('sends for %s only the entries of the chosen kinds', (stated, body) => {
    expect(statedBody({ stated, ...typed })).toEqual(body)
  })
})
