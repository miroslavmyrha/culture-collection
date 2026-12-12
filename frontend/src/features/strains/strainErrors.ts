import { errorMessage, isApiError, readProblem } from '@/lib/api'
import { type ErrorTable, lookupError } from '@/lib/errorTable'

/** The permit a kind needs (ADR 0009), for the refusal the server sends. */
export const PERMIT_REFUSED = 'This lab holds no valid permit for this restriction. Staff record permits; until then the strain cannot be added with it.'
export const PERMIT_REFUSED_BY_KIND: Record<string, string> = {
  cz_vrat:
    'This lab holds no valid SÚJB permit for highly risky agents (VRAT). Staff record the permit; until then the strain cannot be added with this restriction.',
  quarantine_pest:
    'This lab holds no valid ÚKZÚZ permit for quarantine pests. Staff record the permit; until then the strain cannot be added with this restriction.',
}
/** #170: a valid permit of the lab holds, but it does not name this agent. */
export const AGENT_NOT_COVERED_BY_KIND: Record<string, string> = {
  cz_vrat:
    'No valid SÚJB permit of this lab covers this agent. A permit covers the agents staff recorded with it; until one covers this entry, the strain cannot be added with it.',
  quarantine_pest:
    'No valid ÚKZÚZ permit of this lab covers this pest. A permit covers the pests staff recorded with it; until one covers this entry, the strain cannot be added with it.',
}
/** #170: a permit names its agents by their list entry, so the reference must be one. */
export const AGENT_ENTRY_REQUIRED_BY_KIND: Record<string, string> = {
  cz_vrat: 'A permit covers agents by their entry of decree 474/2002 Sb.: enter the entry, for example annex-1 I.II 2.',
  quarantine_pest: 'A permit covers pests by their entry of Annex II of Regulation (EU) 2019/2072: enter the entry, for example B.2.2.',
  cz_rat: 'A notice to SÚJB covers agents by their entry of decree 474/2002 Sb.: enter the entry, for example annex-2 I.II 3.',
}
/** #181: a RAT is accepted only from the 14th day after the lab's notice to SÚJB that names it. */
export const RAT_NOTICE_REQUIRED =
  'No notice of this lab to SÚJB, made at least 14 days ago, covers this agent. Staff record the notice; until 14 days after it, the strain cannot be added with it.'
export const DIAGNOSTIC_CULTURE_OVERDUE = 'The 30 days a culture from a diagnostic sample may be held without a notice are over.'
export const DIAGNOSTIC_DESIGNATION_REQUIRED =
  'Only a reference or diagnostic laboratory holds a culture from a diagnostic sample without a notice. Untick it, or staff record the designation.'
/** #184: act 258/2000 Sb., § 41(1). */
export const HEALTH_NOTICE_REQUIRED =
  'No notice of this lab to the public health authority, made at least 30 days ago, covers this risk group. Staff record the notice; until 30 days after it, a strain of this group cannot be added.'
export const AGENT_REFUSED = 'No valid permit of this lab covers this agent.'
/** #182: a GMO only under the lab's authorisation for its contained use that names it, of its category, in force today. */
export const GMO_AUTHORISATION_REQUIRED =
  'No authorisation of this lab for contained use names this GMO of its category and covers it today. Staff record the notification or permit; a category 2 notification covers its GMOs from its 45th day.'

/** Refusals whose words depend on the restriction's kind, each with its words for an unknown kind. */
const BY_KIND: Record<string, [Record<string, string>, string]> = {
  lab_authorisation_required: [PERMIT_REFUSED_BY_KIND, PERMIT_REFUSED],
  agent_not_covered: [AGENT_NOT_COVERED_BY_KIND, AGENT_REFUSED],
  agent_entry_required: [AGENT_ENTRY_REQUIRED_BY_KIND, AGENT_REFUSED],
}

/** Refusals with the same words for any kind (#181, #182). */
const ANY_KIND: Record<string, string> = {
  rat_notice_required: RAT_NOTICE_REQUIRED,
  diagnostic_culture_overdue: DIAGNOSTIC_CULTURE_OVERDUE,
  diagnostic_designation_required: DIAGNOSTIC_DESIGNATION_REQUIRED,
  gmo_authorisation_required: GMO_AUTHORISATION_REQUIRED,
}

/** The words for a refusal of the lab's permit, by its code and the restriction's kind; undefined for any other failure. */
export function permitRefusalText(code: string | undefined, kind: string): string | undefined {
  if (code === undefined) return undefined
  // Own keys only: a code such as "toString" names nothing here.
  const byKind = Object.hasOwn(BY_KIND, code) ? BY_KIND[code] : undefined
  if (byKind) return Object.hasOwn(byKind[0], kind) ? byKind[0][kind] : byKind[1]
  return Object.hasOwn(ANY_KIND, code) ? ANY_KIND[code] : undefined
}
export const RISK_GROUP_4_REFUSED = 'The collection does not hold risk group 4 agents.'
/** #174: a raise states the basis of each step, so it goes one group at a time. */
export const RISK_GROUP_STEP_TOO_BIG = 'A risk group rises one step at a time: raise it by one, with its basis, then again.'
/** Names no box: where a regulated strain is stays masked (ADR 0009). */
export const RISK_GROUP_ABOVE_BOX_CAP = "A box holding this strain's vials does not allow this risk group. Move the vials first."

/** A GMO from abroad (#172, act 78/2004 Sb., § 25(5)), when the server sends no words. */
export const GMO_IMPORT_NOTICE_REQUIRED = 'Record the notice to the ministry of this GMO import on the deposit first.'

const PROPOSAL_CHANGED = 'The proposal changed meanwhile. Close this and read it again before you decide.'

/** The message the form owns for a failure, by status and problem code. */
export const STRAIN_ERRORS: ErrorTable = {
  '422:lab_authorisation_required': PERMIT_REFUSED,
  '422:agent_not_covered': AGENT_REFUSED,
  '422:agent_entry_required': 'A permit covers agents by their entry of the list: enter the entry.',
  '422:rat_notice_required': RAT_NOTICE_REQUIRED,
  '422:diagnostic_culture_overdue': DIAGNOSTIC_CULTURE_OVERDUE,
  '422:diagnostic_designation_required': DIAGNOSTIC_DESIGNATION_REQUIRED,
  '422:gmo_authorisation_required': GMO_AUTHORISATION_REQUIRED,
  '422:health_notice_required': HEALTH_NOTICE_REQUIRED,
  // #172: the server names the deposit and the country; the notice is recorded on the deposit.
  '422:gmo_import_notice_required': (error) => readProblem(error.body)?.detail ?? GMO_IMPORT_NOTICE_REQUIRED,
  '*:risk_group_4_refused': RISK_GROUP_4_REFUSED,
  '*:risk_group_above_box_cap': RISK_GROUP_ABOVE_BOX_CAP,
  '409:accession_taken': 'Another strain took this number at the same moment. Save again.',
  '409:restriction_ended': 'This restriction has ended already. Reload to see it.',
  '409:end_proposed': 'Someone has proposed to end this restriction already. Close this and look at it again.',
  '409:end_not_proposed': PROPOSAL_CHANGED,
  '409:end_proposal_changed': PROPOSAL_CHANGED,
  '403:confirm_own_end_proposal': 'You proposed to end this restriction: a different manager confirms it.',
  '409:strain_deaccessioned': 'This strain has left the collection already. Reload to see it.',
  '422:second_person_required': 'This strain is regulated now: close this and propose the deaccession, a manager other than you confirms it.',
  '422:deaccession_in_one_step': 'This strain is no longer regulated: close this and deaccession it in one step.',
  '409:deaccession_proposed': 'Someone has proposed to deaccession this strain already. Close this and look at it again.',
  '409:deaccession_not_proposed': PROPOSAL_CHANGED,
  '409:deaccession_proposal_changed': PROPOSAL_CHANGED,
  '409:deaccession_proposal_outdated': "The strain's restrictions changed since the proposal. Withdraw it and propose the deaccession again.",
  '409:request_awaits_confirmation':
    'A shipment of this strain waits for its second person. Withdraw the prepared shipment on its request first, then deaccession the strain.',
  '403:confirm_own_deaccession': 'You proposed to deaccession this strain: a different manager confirms it.',
  '*:risk_group_step_too_big': RISK_GROUP_STEP_TOO_BIG,
  '422:risk_group_second_person_required': 'A lower risk group is not set in one step: close this and propose it, a manager other than you confirms it.',
  '422:risk_group_not_lower': 'This is not a lower risk group: close this and change it in one step.',
  '409:risk_group_proposed': "Someone has proposed to lower this strain's risk group already. Close this and look at it again.",
  '409:risk_group_not_proposed': PROPOSAL_CHANGED,
  '409:risk_group_proposal_changed': PROPOSAL_CHANGED,
  '409:risk_group_proposal_outdated': "The strain's risk group changed since the proposal. Withdraw it and propose again.",
  '403:confirm_own_risk_group': 'You proposed this risk group: a different manager confirms it.',
}

/** The message a form owns for a failure, by the problem code; never the server's own text. */
export function strainError(error: unknown): string {
  return lookupError(STRAIN_ERRORS, error) ?? errorMessage(error)
}

/** The field a 422 names (`restrictions.1.kind`), if any. */
export function problemField(error: unknown): string | undefined {
  if (!isApiError(error)) return undefined
  return readProblem(error.body)?.errors?.find((e) => e.attr !== null)?.attr ?? undefined
}
