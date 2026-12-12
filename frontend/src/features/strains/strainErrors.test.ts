import { describe, expect, it } from 'vitest'
import { ApiError, errorMessage } from '@/lib/api'
import {
  PERMIT_REFUSED,
  RISK_GROUP_4_REFUSED,
  RISK_GROUP_ABOVE_BOX_CAP,
  RISK_GROUP_STEP_TOO_BIG,
  GMO_IMPORT_NOTICE_REQUIRED,
  STRAIN_ERRORS,
  strainError,
  AGENT_ENTRY_REQUIRED_BY_KIND,
  AGENT_NOT_COVERED_BY_KIND,
  AGENT_REFUSED,
  PERMIT_REFUSED_BY_KIND,
  permitRefusalText,
  DIAGNOSTIC_CULTURE_OVERDUE,
  DIAGNOSTIC_DESIGNATION_REQUIRED,
  GMO_AUTHORISATION_REQUIRED,
  RAT_NOTICE_REQUIRED,
} from './strainErrors'

/** Every message as it was written before the lookup table, by status ('*' for any) and code. */
const EXPECTED: [string, string, string][] = [
  ['422', 'lab_authorisation_required', PERMIT_REFUSED],
  // #170: the permit holds, its agents do not cover the strain's.
  ['422', 'agent_not_covered', 'No valid permit of this lab covers this agent.'],
  ['422', 'agent_entry_required', 'A permit covers agents by their entry of the list: enter the entry.'],
  // #181: a RAT only from the 14th day after the lab's notice to SÚJB.
  [
    '422',
    'rat_notice_required',
    'No notice of this lab to SÚJB, made at least 14 days ago, covers this agent. Staff record the notice; until 14 days after it, the strain cannot be added with it.',
  ],
  ['422', 'diagnostic_culture_overdue', 'The 30 days a culture from a diagnostic sample may be held without a notice are over.'],
  // #184: a strain of risk group 2 to 4 only from the 30th day after the lab's notice to the public health authority.
  [
    '422',
    'health_notice_required',
    'No notice of this lab to the public health authority, made at least 30 days ago, covers this risk group. Staff record the notice; until 30 days after it, a strain of this group cannot be added.',
  ],
  // #182: a GMO only under the lab's authorisation that names it.
  [
    '422',
    'gmo_authorisation_required',
    'No authorisation of this lab for contained use names this GMO of its category and covers it today. Staff record the notification or permit; a category 2 notification covers its GMOs from its 45th day.',
  ],
  [
    '422',
    'diagnostic_designation_required',
    'Only a reference or diagnostic laboratory holds a culture from a diagnostic sample without a notice. Untick it, or staff record the designation.',
  ],
  ['*', 'risk_group_4_refused', RISK_GROUP_4_REFUSED],
  ['*', 'risk_group_above_box_cap', RISK_GROUP_ABOVE_BOX_CAP],
  ['409', 'accession_taken', 'Another strain took this number at the same moment. Save again.'],
  ['409', 'restriction_ended', 'This restriction has ended already. Reload to see it.'],
  ['409', 'end_proposed', 'Someone has proposed to end this restriction already. Close this and look at it again.'],
  ['409', 'end_not_proposed', 'The proposal changed meanwhile. Close this and read it again before you decide.'],
  ['409', 'end_proposal_changed', 'The proposal changed meanwhile. Close this and read it again before you decide.'],
  ['403', 'confirm_own_end_proposal', 'You proposed to end this restriction: a different manager confirms it.'],
  ['409', 'strain_deaccessioned', 'This strain has left the collection already. Reload to see it.'],
  ['422', 'second_person_required', 'This strain is regulated now: close this and propose the deaccession, a manager other than you confirms it.'],
  ['422', 'deaccession_in_one_step', 'This strain is no longer regulated: close this and deaccession it in one step.'],
  ['409', 'deaccession_proposed', 'Someone has proposed to deaccession this strain already. Close this and look at it again.'],
  ['409', 'deaccession_not_proposed', 'The proposal changed meanwhile. Close this and read it again before you decide.'],
  ['409', 'deaccession_proposal_changed', 'The proposal changed meanwhile. Close this and read it again before you decide.'],
  ['409', 'deaccession_proposal_outdated', "The strain's restrictions changed since the proposal. Withdraw it and propose the deaccession again."],
  [
    '409',
    'request_awaits_confirmation',
    'A shipment of this strain waits for its second person. Withdraw the prepared shipment on its request first, then deaccession the strain.',
  ],
  ['403', 'confirm_own_deaccession', 'You proposed to deaccession this strain: a different manager confirms it.'],
  ['*', 'risk_group_step_too_big', RISK_GROUP_STEP_TOO_BIG],
  ['422', 'risk_group_second_person_required', 'A lower risk group is not set in one step: close this and propose it, a manager other than you confirms it.'],
  ['422', 'risk_group_not_lower', 'This is not a lower risk group: close this and change it in one step.'],
  ['409', 'risk_group_proposed', "Someone has proposed to lower this strain's risk group already. Close this and look at it again."],
  ['409', 'risk_group_not_proposed', 'The proposal changed meanwhile. Close this and read it again before you decide.'],
  ['409', 'risk_group_proposal_changed', 'The proposal changed meanwhile. Close this and read it again before you decide.'],
  ['409', 'risk_group_proposal_outdated', "The strain's risk group changed since the proposal. Withdraw it and propose again."],
  ['403', 'confirm_own_risk_group', 'You proposed this risk group: a different manager confirms it.'],
]

const answer = (status: number, code: string) => new ApiError(status, { code })

describe('strainError', () => {
  it.each(EXPECTED)('answers %s %s with its message', (status, code, message) => {
    const statuses = status === '*' ? [400, 409, 422, 500] : [Number(status)]
    for (const s of statuses) expect(strainError(answer(s, code))).toBe(message)
  })

  it('has exactly the keys the messages above need', () => {
    const keys = [...EXPECTED.map(([status, code]) => `${status}:${code}`), '422:gmo_import_notice_required']
    expect(Object.keys(STRAIN_ERRORS).toSorted()).toEqual(keys.toSorted())
  })

  it('shows the server words of a GMO import without its notice (#172), else its own', () => {
    const detail = 'Testella exempli D1 came from AT and is a GMO: record the notice to the ministry of its import.'
    expect(strainError(new ApiError(422, { code: 'gmo_import_notice_required', detail }))).toBe(detail)
    expect(strainError(answer(422, 'gmo_import_notice_required'))).toBe(GMO_IMPORT_NOTICE_REQUIRED)
  })

  it('does not answer a code the table keeps for another status', () => {
    for (const [status, code] of EXPECTED.filter(([s]) => s !== '*')) {
      const other = answer(Number(status) === 418 ? 419 : 418, code)
      expect(strainError(other)).toBe(errorMessage(other))
    }
  })

  it('falls back to the generic message for an unknown code, a bare status and a plain error', () => {
    const unknown = answer(409, 'no_such_code')
    expect(strainError(unknown)).toBe(errorMessage(unknown))
    expect(strainError(unknown)).toBe('Someone else changed it. Reload and try again.')
    expect(strainError(new ApiError(409, undefined))).toBe('Someone else changed it. Reload and try again.')
    expect(strainError(new Error('boom'))).toBe('Something went wrong. Try again.')
  })

  it('does not read an inherited property as a code', () => {
    expect(strainError(answer(409, 'constructor'))).toBe('Someone else changed it. Reload and try again.')
  })
})

describe('permitRefusalText (#170)', () => {
  it.each([
    ['lab_authorisation_required', 'cz_vrat', PERMIT_REFUSED_BY_KIND.cz_vrat],
    ['lab_authorisation_required', 'gmo', PERMIT_REFUSED],
    ['agent_not_covered', 'cz_vrat', AGENT_NOT_COVERED_BY_KIND.cz_vrat],
    ['agent_not_covered', 'quarantine_pest', AGENT_NOT_COVERED_BY_KIND.quarantine_pest],
    ['agent_not_covered', 'gmo', AGENT_REFUSED],
    ['agent_entry_required', 'quarantine_pest', AGENT_ENTRY_REQUIRED_BY_KIND.quarantine_pest],
    ['agent_entry_required', 'gmo', AGENT_REFUSED],
    ['agent_entry_required', 'cz_rat', AGENT_ENTRY_REQUIRED_BY_KIND.cz_rat],
    ['rat_notice_required', 'cz_rat', RAT_NOTICE_REQUIRED],
    ['diagnostic_culture_overdue', 'cz_rat', DIAGNOSTIC_CULTURE_OVERDUE],
    ['diagnostic_designation_required', 'cz_rat', DIAGNOSTIC_DESIGNATION_REQUIRED],
    ['gmo_authorisation_required', 'gmo', GMO_AUTHORISATION_REQUIRED],
    ['risk_group_4_refused', 'cz_vrat', undefined],
    [undefined, 'cz_vrat', undefined],
  ])('answers %s of a %s restriction in the form words', (code, kind, text) => {
    expect(permitRefusalText(code, kind)).toBe(text)
  })
})
