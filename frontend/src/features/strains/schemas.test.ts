import { describe, expect, it } from 'vitest'
import { canManageStrains, emptyRestriction, restrictionSchema } from './schemas'

// #65: who manages strains, every role and none; a technician handles vials but not strains.
describe('canManageStrains', () => {
  it.each([
    ['viewer', false],
    ['technician', false],
    ['curator', true],
    ['manager', true],
    [undefined, false],
  ] as const)('a %s manages strains: %s', (role, expected) => {
    expect(canManageStrains(role)).toBe(expected)
  })
})

// The fields each kind of restriction needs, with the text beside the field (#182).
const issues = (changes: Partial<typeof emptyRestriction>) => {
  const parsed = restrictionSchema.safeParse({ ...emptyRestriction, ...changes })
  return parsed.success ? [] : parsed.error.issues.map((issue) => [issue.path.join('.'), issue.message])
}

describe('restrictionSchema', () => {
  it('takes a RAT with its list entry', () => {
    expect(issues({ kind: 'cz_rat', reference: 'annex-2 I.II 3' })).toEqual([])
  })

  it('asks a list entry of every kind but a GMO', () => {
    expect(issues({ kind: 'cz_vrat' })).toEqual([['reference', 'Enter the list entry']])
  })

  it('asks a dual-use item for its act', () => {
    expect(issues({ kind: 'dual_use', reference: '1C351.c' })).toEqual([['act', 'Enter the act Annex I was read in']])
  })

  it('asks a GMO for its category and the GMO of the lab, not a list entry', () => {
    expect(issues({ kind: 'gmo' })).toEqual([
      ['gmo_category', 'Choose the category'],
      ['gmo', "Choose the GMO from the lab's list"],
    ])
    expect(issues({ kind: 'gmo', gmo: 'a1b2', gmo_category: '2' })).toEqual([])
  })
})
