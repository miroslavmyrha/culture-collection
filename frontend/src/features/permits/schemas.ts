import { z } from 'zod'
import type { components } from '@/api/schema'
import { today } from '@/lib/dates'
import { reasonSchema } from '@/lib/growth'

export type Permit = components['schemas']['LabPermitOutput']
export type PermitAgent = Permit['agents'][number]
export type Standing = components['schemas']['Standing']

/** Where a permit stands today, in words (biosafety.selectors.Standing on the server). */
export const STANDING_LABELS: Record<Standing, string> = {
  expires_soon: 'Expires soon',
  valid: 'Valid',
  not_yet_valid: 'Not valid yet',
  expired: 'Expired',
  ended: 'Ended',
}

const text = (value: string | null | undefined) => value ?? ''

/** The line for a permit that is in force today: valid, or expiring soon. */
function inForceDetail(p: Permit): string {
  if (p.days_left === null) return 'No expiry stated'
  if (p.days_left === 0) return `Last valid day today, ${text(p.last_valid_day)}`
  return `Last valid day ${text(p.last_valid_day)}, in ${p.days_left} ${p.days_left === 1 ? 'day' : 'days'}`
}

const DETAILS: Partial<Record<Standing, (p: Permit) => string>> = {
  not_yet_valid: (p) => `Valid from ${p.valid_from}`,
  expired: (p) => `Last valid day ${text(p.expires_on)}`,
  ended: (p) => `Ended on ${text(p.ended_on)}: ${p.end_reason}`,
}

/** The line under the status: when it stops, or stopped, being valid. Dates are Czech days. */
export const standingDetail = (p: Permit): string => (DETAILS[p.standing] ?? inForceDetail)(p)

/** What an agent of a permit allows, as the permit states it: "at most 40 ampule held at one time". */
export const agentLimit = (a: PermitAgent): string => `at most ${a.quantity} ${a.unit_label} held at one time`

/** How the app holds an agent to its quantity (#170): it counts vials against pieces, a person confirms the rest. */
export const agentCheck = (a: PermitAgent): string =>
  a.counted ? 'counted against the vials the lab holds' : 'not measured here: confirmed at each preservation'

/** A permit with no agent covers none until staff record them (#170). */
export const NO_AGENTS = 'No agent recorded: it covers none until staff record the agents and quantities it covers.'

export type RatNotice = components['schemas']['RatNoticeOutput']
export type RatNoticeStanding = components['schemas']['RatNoticeStanding']
export type Designation = components['schemas']['DiagnosticDesignationOutput']

/** Where a notice to SÚJB stands today (#181): its agents are handled from the 14th day after it. */
export const NOTICE_STANDING_LABELS: Record<RatNoticeStanding, string> = {
  waiting: 'Waiting for its 14 days',
  in_force: 'In force',
  ended: 'Ended',
}

/** The sentence under a notice's status: from when its agents are handled, or when it ended and why. */
export const noticeDetail = (n: RatNotice): string => {
  if (n.standing !== 'ended') return `Its agents are handled from ${n.handled_from}.`
  const reason = n.end_reason.trim()
  return `Ended on ${n.ended_on ?? ''}: ${reason}${reason.endsWith('.') ? '' : '.'}`
}

/** A designation in force today names the exception of act 281/2002 Sb., § 17a(4) b). */
export const designationLine = (d: Designation): string =>
  `${d.workplace}: ${d.basis}, from ${d.valid_from}${d.ended_on ? `, ended on ${d.ended_on}: ${d.end_reason}` : ''}.`

export type HealthNotice = components['schemas']['HealthNoticeOutput']

/** Where a notice to the public health authority stands today (#184): its groups are used from the 30th day after it. */
export const HEALTH_STANDING_LABELS: Record<RatNoticeStanding, string> = {
  waiting: 'Waiting for its 30 days',
  in_force: 'In force',
  ended: 'Ended',
}

/** The sentence under a health notice's status: from when its groups are used, or when it ended and why. */
export const healthDetail = (n: HealthNotice): string => {
  if (n.standing !== 'ended') return `Strains up to risk group ${n.highest_group} are used from ${n.used_from}.`
  const reason = n.end_reason.trim()
  return `Ended on ${n.ended_on ?? ''}: ${reason}${reason.endsWith('.') ? '' : '.'}`
}

export type GmoAuthorisation = components['schemas']['GmoAuthorisationOutput']
export type GmoAuthorisationStanding = components['schemas']['GmoAuthorisationStanding']

/** Where a GMO authorisation stands today (#182; act 78/2004 Sb.). */
export const GMO_STANDING_LABELS: Record<GmoAuthorisationStanding, string> = {
  waiting: 'Waiting to start',
  in_force: 'In force',
  renewal_pending: 'In force while its renewal is decided',
  ran_out: 'Ran out',
  ended: 'Ended',
}

/** The sentence under a GMO authorisation's status: from and to when it covers its GMOs, or when it ended and why. */
export const gmoDetail = (a: GmoAuthorisation): string => {
  if (a.standing === 'ended') {
    const reason = a.end_reason.trim()
    return `Ended on ${a.ended_on ?? ''}: ${reason}${reason.endsWith('.') ? '' : '.'}`
  }
  if (a.standing === 'renewal_pending') return `Its last day was ${a.expires_on ?? ''}; a renewal asked for in time waits for the ministry's decision.`
  const until = a.last_day === null ? '' : ` to ${a.last_day}`
  return `It covers its GMOs from ${a.covers_from}${until}.`
}

/** One line of a GMO an authorisation covers, a risk assessment's addition named (§ 16a(4)). */
export const gmoLine = (o: GmoAuthorisation['organisms'][number]): string =>
  `${o.name}, category ${o.category}${o.risk_assessment ? `, by the risk assessment ${o.risk_assessment} of ${o.added_on}` : ''}`

/** The day the final report reached the ministry and its reference (#354). */
export const gmoFinalReportSchema = z.object({
  sent_on: z.iso.date('Enter a date as YYYY-MM-DD').refine((d) => d <= today(), 'This date is in the future'),
  reference: z.string().trim().min(1, 'Give the reference of the report').max(100, 'Use at most 100 characters'),
})
export type GmoFinalReportForm = z.input<typeof gmoFinalReportSchema>

/** Where an authorisation's final report stands (#354): sent, due by a day, or nothing yet while the use lasts. */
export const finalReportLine = (a: GmoAuthorisation, onDay: string): string | undefined => {
  if (a.final_report) return `Final report sent to the ministry on ${a.final_report.sent_on}, reference ${a.final_report.reference}.`
  if (a.use_ended_on === null || a.final_report_due === null) return undefined
  const when = a.final_report_due < onDay ? 'was due' : 'is due'
  return `Contained use ended on ${a.use_ended_on}: the final report to the ministry ${when} by ${a.final_report_due} (act 78/2004 Sb., § 19 d)).`
}

/** A notice ÚKZÚZ is owed about the end of the quarantine activity (#162), and one recorded. */
export type QuarantineEndDue = components['schemas']['QuarantineEndDue']
export type QuarantineEndNotice = components['schemas']['QuarantineEndNoticeOutput']

/** The notice as recorded: the day it reached ÚKZÚZ and ÚKZÚZ's reference, which carries a number and names no person. */
export const quarantineEndSchema = z.object({
  notified_on: z.iso.date('Enter a date as YYYY-MM-DD').refine((d) => d <= today(), 'This date is in the future'),
  reference: z
    .string()
    .trim()
    .min(1, 'Give the reference ÚKZÚZ gave the notice')
    .max(100, 'Use at most 100 characters')
    .refine((v) => /[0-9]/.test(v), "Give ÚKZÚZ's reference of the notice: it carries a number and names no person"),
  reason: reasonSchema,
})
export type QuarantineEndForm = z.input<typeof quarantineEndSchema>
export const emptyQuarantineEnd = (): QuarantineEndForm => ({ notified_on: today(), reference: '', reason: '' })
