import type { components } from '@/api/schema'
import { errorMessage, isApiError, readProblem } from '@/lib/api'
import { type ErrorTable, lookupError } from '@/lib/errorTable'

export type Diary = components['schemas']['GmoDiaryOutput']
export type Entry = components['schemas']['GmoDiaryEntryOutput']

export const ENTRY_KIND_LABELS: Record<Entry['kind'], string> = {
  movement: 'Movement of material',
  inspection: 'Inspection or check',
  incident: 'Incident or accident',
  deviation: 'Deviation from the description',
  data: 'Primary data or note',
  correction: 'Correction',
}

/** The kinds people write (decree 209/2004 Sb., § 8 odst. 3 b) to e)); movements write themselves. */
export const MANUAL_KINDS = ['inspection', 'incident', 'deviation', 'data'] as const satisfies readonly Entry['kind'][]

/** The head of a diary: its authorisation and workplace. */
export function diaryTitle(diary: Diary): string {
  return `GMO diary of ${diary.reference} at ${diary.workplace}`
}

/** What an entry says: a movement names its strain, GMO and vials; a correction the entry it corrects. */
export function entryText(entry: Entry): string {
  if (entry.kind === 'movement') {
    const vials = entry.vials ? `, ${entry.vials} ${entry.vials === 1 ? 'vial' : 'vials'} ${entry.received ? 'in' : 'out'}` : ''
    return `${entry.text} (${entry.strain ?? ''}, ${entry.gmo ?? ''}${vials})`
  }
  if (entry.kind === 'correction') return `Corrects entry ${entry.corrects ?? ''}: ${entry.text}`
  return entry.text
}

/** The details beside an entry's text: a result, a reason, a day, who decided. */
export function entryDetails(entry: Entry): string {
  const parts = [
    entry.result && `Result: ${entry.result}`,
    entry.reason && `Reason: ${entry.reason}`,
    entry.occurred_on && `On ${entry.occurred_on}`,
    entry.decided_by_name && `Decided by ${entry.decided_by_name}`,
  ]
  return parts.filter(Boolean).join('. ')
}

export const DIARY_ERRORS: ErrorTable = {
  '403:not_a_register_keeper': 'Only a register keeper of the lab signs, describes or closes its GMO diary. Staff designate the keepers.',
  '403:not_a_diary_writer': "Only a member who handles the lab's vials, or a register keeper, writes in its GMO diary.",
  '403:step_up_required': 'Signing the diary asks your second factor again. Confirm it on the Security page of your account, then sign.',
  '422:gmo_diary_entry_signed': 'This entry was signed meanwhile. Reload to see it.',
  '422:name_missing':
    'Your first and last name are not recorded, and the GMO diary keeps the name of who moves, writes and signs. Ask an administrator to record them.',
  '409:gmo_diary_closed': 'This GMO diary is closed with its final report: it takes no new entry.',
}

export function diaryError(error: unknown): string {
  return lookupError(DIARY_ERRORS, error) ?? errorMessage(error)
}

/** The server's message for one of these fields of a refused write, or undefined. */
export function fieldError(error: unknown, attrs: readonly string[]): string | undefined {
  if (!isApiError(error)) return undefined
  return readProblem(error.body)?.errors?.find((e) => e.attr !== null && e.attr !== undefined && attrs.includes(e.attr))?.detail
}

/** A refusal no field owns: the table's text, or the server's own message. */
export function formError(error: unknown, attrs: readonly string[]): string | undefined {
  if (error === null || error === undefined || fieldError(error, attrs) !== undefined) return undefined
  return diaryError(error)
}
