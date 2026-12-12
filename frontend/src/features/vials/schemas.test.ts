import { describe, expect, it } from 'vitest'
import type { components } from '@/api/schema'
import { makeBatch, makeCheck, makeDestruction, makePassage, makeUnitRow } from '@/test/factories'
import {
  batchStatusReason,
  boxChoices,
  boxOption,
  canHandleVials,
  canRecordLossReport,
  destructionRules,
  destructionState,
  checkDetails,
  emptyCheck,
  formatValue,
  kindsText,
  lossMustBeReported,
  mayHold,
  mayRelease,
  notPassed,
  passageTree,
  sourceLabel,
  strainMaterialDestroyed,
} from './schemas'

const none = { identity: null, purity: null, viability: null } as const

describe('the release rule as the screen reads it (ADR 0008, D16)', () => {
  it.each([
    [none, ['identity', 'purity', 'viability']],
    [{ identity: 'pass', purity: 'reduced', viability: 'pass' }, []],
    [{ identity: 'pass', purity: 'fail', viability: 'pass' }, ['purity']],
    [{ identity: null, purity: 'pass', viability: 'fail' }, ['identity', 'viability']],
  ] as const)('%o has not passed %o', (latest, missing) => {
    expect(notPassed(makeBatch({ latest_checks: latest }))).toEqual(missing)
  })

  it('names one, two or three kinds', () => {
    expect(kindsText(['purity'])).toBe('purity')
    expect(kindsText(['identity', 'viability'])).toBe('identity and viability')
    expect(kindsText(['identity', 'purity', 'viability'])).toBe('identity, purity and viability')
    expect(kindsText([])).toBe('')
  })

  it('says why a batch is not released', () => {
    expect(batchStatusReason(makeBatch({ latest_checks: none }))).toBe('Waiting for a passed identity, purity and viability check.')
    expect(batchStatusReason(makeBatch({ latest_checks: { identity: 'pass', purity: 'pass', viability: 'reduced' } }))).toBe(
      'All checks passed. A curator releases it.',
    )
    expect(batchStatusReason(makeBatch({ status: 'on_hold', status_reason: 'A doubt.' }))).toBe('A doubt.')
  })

  it.each([
    ['pending_check', true, true, true],
    ['pending_check', false, false, true],
    ['on_hold', true, true, false],
    ['on_hold', false, false, false],
    ['released', true, false, true],
    ['exhausted', true, false, false],
  ] as const)('a %s batch, checks passed %s: release %s, hold %s', (status, passed, release, hold) => {
    const latest = passed ? ({ identity: 'pass', purity: 'pass', viability: 'pass' } as const) : none
    const batch = makeBatch({ status, latest_checks: latest })
    expect(mayRelease(batch)).toBe(release)
    expect(mayHold(batch)).toBe(hold)
  })
})

describe('a check as it reads', () => {
  it('drops the trailing zeros of a stored decimal', () => {
    expect(formatValue('250000000.0000')).toBe('250000000')
    expect(formatValue('12.5000')).toBe('12.5')
    expect(formatValue('100')).toBe('100')
    expect(formatValue('0.0000')).toBe('0')
  })

  it('reads method, value, vial, stage and person in one line', () => {
    expect(
      checkDetails(
        makeCheck({ method: 'other', method_detail: 'Flow cytometry', value: '87.5000', unit: 'percent', vial_label: 'MYC 42 / 1 / 2', stage: 'periodic' }),
      ),
    ).toBe('Other (Flow cytometry), 87.5 %, vial MYC 42 / 1 / 2, periodic, by technician')
    expect(checkDetails(makeCheck())).toBe('Growth after revival, after preservation, by technician')
  })

  it('starts a new check with the first kind still waiting, after preservation when none exists', () => {
    expect(emptyCheck(makeBatch({ latest_checks: none }))).toMatchObject({
      kind: 'identity',
      stage: 'after_preservation',
      method: 'morphology',
      result: 'pass',
    })
    expect(emptyCheck(makeBatch({ latest_checks: { identity: 'pass', purity: null, viability: 'pass' } }))).toMatchObject({
      kind: 'purity',
      stage: 'periodic',
      method: 'streak_plate',
    })
    expect(emptyCheck(makeBatch({ latest_checks: { identity: 'pass', purity: 'pass', viability: 'pass' } }))).toMatchObject({
      kind: 'viability',
      method: 'growth',
    })
  })
})

/** A tree as nested [number, children] pairs. */
const shape = (nodes: ReturnType<typeof passageTree>): unknown[] => nodes.map((n) => [n.passage.number, shape(n.children)])

describe('the passages as a tree from the deposit (#19)', () => {
  const zero = makePassage({ number: 0 })
  const one = makePassage({ number: 1, source_kind: 'passage', source_passage: zero.public_id, parent: zero.public_id })
  const two = makePassage({ number: 2, source_kind: 'passage', source_passage: zero.public_id, parent: zero.public_id })
  const revived = makePassage({ number: 3, source_kind: 'vial', parent: one.public_id, source_vial_label: 'MYC 42 / 1 / 4' })

  it('hangs each passage under its parent, in the order of the list', () => {
    expect(shape(passageTree([zero, one, two, revived]))).toEqual([
      [
        0,
        [
          [1, [[3, []]]],
          [2, []],
        ],
      ],
    ])
  })

  it('keeps a passage whose parent is not in the list as a root of its own, dropping none', () => {
    expect(shape(passageTree([one, revived]))).toEqual([[1, [[3, []]]]])
    expect(shape(passageTree([revived]))).toEqual([[3, []]])
    expect(shape(passageTree([]))).toEqual([])
  })

  it('says where each passage came from', () => {
    const all = [zero, one, two, revived]
    expect(all.map((p) => sourceLabel(p, all))).toEqual([
      'As received',
      'Subculture of passage 0',
      'Subculture of passage 0',
      'Revived from vial MYC 42 / 1 / 4',
    ])
  })
})

const left = (final_use: string) => ({ status: 'deaccessioned' as const, deaccession: { final_use } })

describe('a deaccession that destroyed the material (#150)', () => {
  it('is every final use but collection and storage, and none', () => {
    expect(strainMaterialDestroyed(left(''))).toBe(true)
    expect(strainMaterialDestroyed(left('destruction'))).toBe(true)
    expect(strainMaterialDestroyed(left('collection'))).toBe(false)
    expect(strainMaterialDestroyed(left('storage'))).toBe(false)
  })

  it('is no strain still in the collection', () => {
    expect(strainMaterialDestroyed({ status: 'active', deaccession: null })).toBe(false)
    expect(strainMaterialDestroyed({ status: 'restricted', deaccession: null })).toBe(false)
  })
})

describe('the boxes a vial may go into (#80)', () => {
  it('names each active box by its path with its free positions, the counts as the server sent them', () => {
    const freezer = makeUnitRow({ name: 'Freezer A' })
    const box = makeUnitRow({ kind: 'box', name: 'Box 1', parent: freezer.public_id, rows: 9, cols: 9, counts: { boxes: 0, vials: 5, free_positions: 76 } })
    const off = makeUnitRow({ kind: 'box', name: 'Box 2', parent: freezer.public_id, rows: 9, cols: 9, status: 'out_of_service', path_active: false })
    const choices = boxChoices([freezer, box, off])
    expect(choices).toEqual([{ public_id: box.public_id, label: 'Freezer A / Box 1', rows: 9, cols: 9, free: 76 }])
    expect(choices.map(boxOption)).toEqual([{ value: box.public_id, label: 'Freezer A / Box 1, 76 free' }])
  })
})

describe('the loss of a VRAT or RAT vial (#159, act 281/2002 Sb., § 5(5))', () => {
  const kinds: components['schemas']['RestrictionKind'][] = ['cz_vrat', 'cz_rat', 'dual_use', 'quarantine_pest', 'gmo']
  it.each(kinds)('a strain with an active %s restriction owes a report when a vial is lost: only VRAT and RAT', (kind) => {
    expect(lossMustBeReported({ restrictions: [{ kind }] })).toBe(kind === 'cz_vrat' || kind === 'cz_rat')
  })

  it('a strain without restrictions owes none, and one with several owes it when one is VRAT or RAT', () => {
    expect(lossMustBeReported({ restrictions: [] })).toBe(false)
    expect(lossMustBeReported({ restrictions: [{ kind: 'gmo' }, { kind: 'cz_rat' }] })).toBe(true)
  })

  it('only managers record the report', () => {
    const roles = [undefined, 'viewer', 'technician', 'curator', 'manager'] as const
    expect(roles.map((role) => canRecordLossReport(role))).toEqual([false, false, false, false, true])
  })
})

describe('destructionRules (#160)', () => {
  it.each([
    [[], { confirmation: false, verification: false, witness: false, inactivatedBeforeHandover: false, declaredMethod: false }],
    [['cz_vrat'], { confirmation: true, verification: true, witness: true, inactivatedBeforeHandover: true, declaredMethod: false }],
    // A RAT goes to an outside firm only inactivated in the lab, as a VRAT, and names no witness.
    [['cz_rat'], { confirmation: true, verification: true, witness: false, inactivatedBeforeHandover: true, declaredMethod: false }],
    [['dual_use'], { confirmation: true, verification: true, witness: false, inactivatedBeforeHandover: false, declaredMethod: false }],
    [['quarantine_pest'], { confirmation: true, verification: true, witness: false, inactivatedBeforeHandover: false, declaredMethod: true }],
    [['gmo'], { confirmation: true, verification: true, witness: false, inactivatedBeforeHandover: false, declaredMethod: false }],
  ])('asks %j for its rules', (kinds, rules) => {
    expect(destructionRules(kinds)).toEqual(rules)
  })
})

// #65: who handles vials, every role and none (the API refuses the rest; the page offers nothing).
describe('canHandleVials', () => {
  it.each([
    ['viewer', false],
    ['technician', true],
    ['curator', true],
    ['manager', true],
    [undefined, false],
  ] as const)('a %s handles vials: %s', (role, expected) => {
    expect(canHandleVials(role)).toBe(expected)
  })
})

// #351: a destruction record shows the names it keeps, which outlast an erasure; a record made
// before #351 by a person without a name shows the username it points to.
describe('destructionState names', () => {
  it('names the recorder and the confirmer as the record keeps them', () => {
    const record = makeDestruction({ recorded_by: 'erased-1', recorded_by_name: 'Tomáš Vzorový', confirmed_by: 'mgr', confirmed_by_name: 'Martin Ukázkový' })
    expect(destructionState(record)).toBe('Destroyed. Recorded by Tomáš Vzorový, confirmed by Martin Ukázkový')
  })

  it('falls back to the username when no name was kept', () => {
    expect(destructionState(makeDestruction({ recorded_by: 'tech', confirmed_by: null }))).toBe('Destroyed. Recorded by tech')
  })
})
