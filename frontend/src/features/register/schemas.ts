import type { components } from '@/api/schema'
import { errorMessage, isApiError, readProblem } from '@/lib/api'
import { type ErrorTable, lookupError } from '@/lib/errorTable'

export type RegisterSheet = components['schemas']['RegisterSheetOutput']
export type RegisterLine = components['schemas']['RegisterLineOutput']
export type RegisterBook = components['schemas']['RegisterBookOutput']

export const BOOK_LABELS: Partial<Record<RegisterSheet['book'], string>> = {
  cz_vrat: 'VRAT',
  cz_rat: 'RAT',
}

export const LINE_KIND_LABELS: Record<RegisterLine['kind'], string> = {
  opening: 'Opening stock',
  receipt: 'Receipt',
  issue: 'Issue',
  correction: 'Correction',
}

/** The head of a sheet as the register prints it: book, ordinal, workplace. */
export function sheetTitle(sheet: RegisterSheet): string {
  const book = BOOK_LABELS[sheet.book] ?? sheet.book
  return `${book} sheet ${sheet.ordinal} at ${sheet.workplace}`
}

/** A quantity as stored, without the trailing zeros of its three places; empty stays empty. */
export function quantity(value: string | null): string {
  if (value === null) return ''
  return value.includes('.') ? value.replace(/\.?0+$/, '') : value
}

export const REGISTER_ERRORS: ErrorTable = {
  '403:not_a_register_keeper': 'Only a register keeper of the lab signs or corrects its register. Staff designate the keepers.',
  '403:step_up_required': 'Signing the register asks your second factor again. Confirm it on the Security page of your account, then sign.',
  '422:earlier_line_unsigned': 'Sign the earlier lines of this sheet first.',
  '422:line_signed': 'This line was signed meanwhile. Reload to see it.',
  '409:register_sheet_closed': "This sheet is closed: the permit's unit for the agent changed. It takes no correction now: write it on the agent's new sheet.",
  '409:register_book_closed': 'This book is closed: it takes no further record. Reload to see it.',
  '422:register_book_signed': "You signed this book's opening page already.",
  '422:register_book_handed_over': "This book's handover to SÚJB is recorded already. Reload to see it.",
  '422:name_missing': 'Your first and last name are not recorded: a book kept by law names who signs it, so an administrator records them first.',
}

export function registerError(error: unknown): string {
  return lookupError(REGISTER_ERRORS, error) ?? errorMessage(error)
}

/** The server's message for one of these fields of a refused write, or undefined. */
export function fieldError(error: unknown, attrs: readonly string[]): string | undefined {
  if (!isApiError(error)) return undefined
  return readProblem(error.body)?.errors?.find((e) => e.attr !== null && e.attr !== undefined && attrs.includes(e.attr))?.detail
}

/** A refusal no field owns: the table's text, or the server's own message. */
export function formError(error: unknown, attrs: readonly string[]): string | undefined {
  if (error === null || error === undefined || fieldError(error, attrs) !== undefined) return undefined
  return registerError(error)
}

/** A book as the register names it: group, number, workplace (#355). */
export function bookTitle(book: RegisterBook): string {
  return `${BOOK_LABELS[book.book] ?? book.book} register book ${book.number} at ${book.workplace}`
}

/** Where a book stands: handed over, closed, or open with its opening page complete or not. */
export function bookState(book: RegisterBook): string {
  if (book.handed_over_on !== null) return `Handed over to SÚJB on ${book.handed_over_on}`
  if (book.closed_on !== null) return `Closed on ${book.closed_on}, kept until ${book.keep_until ?? ''}`
  return book.opening_complete ? 'Open' : 'Open, its opening page to complete'
}

/** A correction written with its stock and not signed yet: it is signed next (#521). */
function waitingCorrection(lines: RegisterLine[]): RegisterLine | undefined {
  return lines.find((l) => l.kind === 'correction' && l.signed_by === null && l.stock !== null)
}

/**
 * The line a keeper signs next: the first unsigned one, or on a measured sheet the correction
 * written past it when that is an issue (#521).
 */
export function nextToSign(sheet: RegisterSheet, lines: RegisterLine[]): RegisterLine | undefined {
  const first = lines.find((l) => l.signed_by === null)
  if (sheet.counted || first?.kind !== 'issue') return first
  return waitingCorrection(lines) ?? first
}

export type CorrectionState = { offered: boolean; receivesOnly: boolean; lines: RegisterLine[]; reason: string | undefined }

/**
 * Whether a keeper may write a correction now, of which lines, and why not (#521): on a counted
 * sheet or below signed lines always; on a measured sheet whose first unsigned line is an issue
 * only a receipt, of a signed line, and one at a time. A closed sheet takes only the last kind
 * (#526), and its head says it is closed.
 */
export function correctionState(sheet: RegisterSheet, lines: RegisterLine[]): CorrectionState {
  const first = lines.find((l) => l.signed_by === null)
  const pastIssue = !sheet.counted && first?.kind === 'issue'
  if (sheet.closed_at !== null && !pastIssue) return { offered: false, receivesOnly: false, lines, reason: undefined }
  if (sheet.counted || first === undefined) return { offered: true, receivesOnly: false, lines, reason: undefined }
  const refused = { offered: false, receivesOnly: false, lines }
  if (first.kind !== 'issue') {
    return {
      ...refused,
      reason: 'A correction is written once every line of this sheet is signed: in a measured unit it builds on the stock of the line above it.',
    }
  }
  const waiting = waitingCorrection(lines)
  if (waiting !== undefined) return { ...refused, reason: `Sign the correction on line ${waiting.number} first: another one builds on its stock.` }
  return {
    offered: true,
    receivesOnly: true,
    lines: lines.filter((l) => l.signed_by !== null),
    reason: `If the sheet holds less than line ${first.number} issues, a line above it was given too little: a correction of that line, with what more was received, may come first and is signed before the issue.`,
  }
}
