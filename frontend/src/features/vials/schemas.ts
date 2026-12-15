import { z } from 'zod'
import { addIssues, type Rule } from '@/lib/rules'
import type { components } from '@/api/schema'
import { today } from '@/lib/dates'

type Schemas = components['schemas']
export type Passage = Schemas['PassageOutput']
export type Batch = Schemas['BatchOutput']
export type Vial = Schemas['VialOutput']
export type Location = Schemas['Location']
export type VialStatus = Schemas['VialStatus']
export type ManualStatus = Schemas['VialStatusInputStatusEnum']
export type Method = Schemas['PreservationMethod']
export type Purpose = Schemas['PurposeEnum']
export type BatchStatus = Schemas['BatchOutputStatusEnum']
export type Role = Schemas['Role']
export type Unit = Schemas['UnitOutput']
export type BoxGrid = Schemas['BoxGridOutput']
export type BoxPosition = Schemas['BoxPosition']
export type BoxVial = Schemas['BoxVial']
export type BatchCheck = Schemas['BatchCheckOutput']
export type CheckKind = Schemas['CheckKind']
export type CheckStage = Schemas['CheckStage']
export type CheckMethod = Schemas['CheckMethod']
export type CheckResult = Schemas['CheckResult']
export type CheckUnit = Schemas['CheckUnit']
export type Destruction = Schemas['DestructionOutput']
export type DestructionMethod = Schemas['DestructionMethod']

/**
 * The Material tab's URL (#72): a page of the strain's vials, of all batches or of one. A
 * strain's vials may be many more than one answer holds (200), so the table pages and the count
 * of every vial shows. Defaults stay out of the URL; a bad value falls back to them.
 */
export const VIAL_PAGE = 50
export const vialPageDefaults = { limit: VIAL_PAGE, offset: 0, batch: undefined, vial: undefined }
export const vialPageSearch = z.object({
  limit: z.number().int().min(1).max(200).default(VIAL_PAGE).catch(VIAL_PAGE),
  offset: z.number().int().min(0).default(0).catch(0),
  batch: z.uuid().optional().catch(undefined),
  /** One vial, the one a search result opened (#76): the list narrows to it. */
  vial: z.uuid().optional().catch(undefined),
})
export type VialPage = z.output<typeof vialPageSearch>

/** Technicians and up do the bench work (vials.handle). The server decides; this only hides. */
export const canHandleVials = (role: Role | undefined): boolean => role === 'technician' || role === 'curator' || role === 'manager'

/** Curators and up release and hold batches (batches.release). The server decides; this only hides. */
export const canReleaseBatches = (role: Role | undefined): boolean => role === 'curator' || role === 'manager'

export const METHOD_LABELS: Record<Method, string> = {
  cryo_minus80: 'Frozen at -80 °C',
  cryo_ln2: 'Frozen in liquid nitrogen',
  lyophilised: 'Freeze-dried',
}
export const PURPOSE_LABELS: Record<Purpose, string> = { seed: 'Seed stock', distribution: 'Distribution stock' }
export const BATCH_STATUS_LABELS: Record<BatchStatus, string> = {
  pending_check: 'Pending check',
  released: 'Released',
  on_hold: 'On hold',
  exhausted: 'Exhausted',
}
export const VIAL_STATUS_LABELS: Record<VialStatus, string> = {
  available: 'Available',
  reserved: 'Reserved',
  consumed: 'Consumed',
  quarantined: 'Quarantined',
  to_destroy: 'To destroy',
  destroyed: 'Destroyed',
  lost: 'Lost',
  distributed: 'Distributed',
  entered_in_error: 'Entered in error',
}

/**
 * The states a person may set from each state (ADR 0008, D7, without reservation and dispatch,
 * which distribution records, and without destroyed, which only a destruction record sets, #160).
 * The server checks the same edges; this only offers them.
 */
export const NEXT_STATES: Record<VialStatus, ManualStatus[]> = {
  available: ['quarantined', 'to_destroy', 'consumed', 'lost', 'entered_in_error'],
  reserved: ['to_destroy'],
  quarantined: ['available', 'to_destroy'],
  to_destroy: [],
  lost: ['available'],
  consumed: [],
  destroyed: [],
  distributed: [],
  entered_in_error: [],
}
/**
 * The same for a vial whose strain was deaccessioned with its material destroyed (#150, ADR 0008
 * amendment of 2026-10-31): no state the collection holds for use, and a found vial goes to
 * destruction. The server checks the same edges (lineage.models.EDGES_MATERIAL_DESTROYED).
 */
export const NEXT_STATES_MATERIAL_DESTROYED: Record<VialStatus, ManualStatus[]> = {
  available: ['to_destroy', 'consumed', 'lost', 'entered_in_error'],
  reserved: ['to_destroy'],
  quarantined: ['to_destroy'],
  to_destroy: [],
  lost: ['to_destroy'],
  consumed: [],
  destroyed: [],
  distributed: [],
  entered_in_error: [],
}
/** A vial in one of these is in no box. */
export const OUT_OF_A_BOX: readonly VialStatus[] = ['consumed', 'destroyed', 'distributed', 'entered_in_error', 'lost']

/** The final uses that keep a deaccessioned strain's material (strains.models.KEEPS_MATERIAL). */
const KEEPS_MATERIAL: readonly string[] = ['collection', 'storage']

/**
 * The strain was deaccessioned and its material destroyed: every final use but collection and
 * storage, and none (lineage.models.material_destroyed).
 */
export const strainMaterialDestroyed = (strain: { status: Schemas['StrainStatus']; deaccession: { final_use: string } | null }): boolean =>
  strain.status === 'deaccessioned' && !KEEPS_MATERIAL.includes(strain.deaccession?.final_use ?? '')

export const nextStates = (vial: Vial, materialDestroyed: boolean): ManualStatus[] =>
  (materialDestroyed ? NEXT_STATES_MATERIAL_DESTROYED : NEXT_STATES)[vial.status].filter(
    // Entered in error only while the state never changed (the server says so too).
    (s) => s !== 'entered_in_error' || vial.status_changed_at === null,
  )

/** What the state dialog says when To destroy is offered (#160). */
export const DESTROYED_BY_RECORD = 'A vial marked to destroy is destroyed with a destruction record, in the Destruction section of this tab.'

/**
 * Act 281/2002 Sb., § 5(5) (#159): whoever finds a loss of a highly risky (VRAT) or risky (RAT)
 * agent reports it to the police. A strain with an active restriction of these kinds owes it for
 * a lost vial (lineage.models.LOSS_REPORTED_KINDS); the server decides which loss owes one.
 */
const LOSS_REPORTED_KINDS: readonly string[] = ['cz_vrat', 'cz_rat']
export const lossMustBeReported = (strain: { restrictions: readonly { kind: string }[] }): boolean =>
  strain.restrictions.some((r) => LOSS_REPORTED_KINDS.includes(r.kind))

/** What the state dialog says when Lost is chosen for such a vial. */
export const LOSS_DUTY =
  "Its strain is a highly risky or risky agent: whoever finds the loss reports it to the Police of the Czech Republic without undue delay (Act 281/2002 Sb., § 5(5)). Home lists the loss for the lab's managers until they record the report."

/** Managers record that a loss was reported (distribution.approve_regulated). The server decides; this only hides. */
export const canRecordLossReport = (role: Role | undefined): boolean => role === 'manager'

/** D6: rows as letters, columns as numbers, both from 1. */
export const rowLabel = (row: number) => String.fromCodePoint(64 + row)

export const sourceLabel = (p: Passage, passages: readonly Passage[]) => {
  if (p.source_kind === 'deposit') return 'As received'
  if (p.source_kind === 'vial') return p.source_vial_label ? `Revived from vial ${p.source_vial_label}` : 'Revived from a vial'
  const parent = passages.find((q) => q.public_id === p.source_passage)
  return parent ? `Subculture of passage ${parent.number}` : 'Subculture'
}

export type PassageNode = { passage: Passage; children: PassageNode[] }

/**
 * The passages as a tree from the original deposit (#19): passage 0 at the root, a subculture
 * under the passage it was grown from, a revival under the passage its vial's batch came from
 * (the server's `parent`). Children keep the order of the list, by number. A passage whose
 * parent is not in the list (the first page of a longer list) starts a tree of its own, so none
 * is dropped.
 */
export function passageTree(passages: readonly Passage[]): PassageNode[] {
  const nodes = new Map<string, PassageNode>(passages.map((passage) => [passage.public_id, { passage, children: [] }]))
  const roots: PassageNode[] = []
  for (const node of nodes.values()) {
    const parent = node.passage.parent === null ? undefined : nodes.get(node.passage.parent)
    if (parent && parent !== node) parent.children.push(node)
    else roots.push(node)
  }
  return roots
}

/** A box with the names of the units above it, for a select, and how many of its positions hold no vial. */
export type BoxChoice = { public_id: string; label: string; rows: number; cols: number; free: number }

/** The active boxes of a lab's tree, each named by its path ("Freezer A / Rack 1 / Box 1"). */
export function boxChoices(units: readonly Unit[]): BoxChoice[] {
  const byId = new Map(units.map((u) => [u.public_id, u]))
  const path = (unit: Unit): string[] => {
    const parent = unit.parent ? byId.get(unit.parent) : undefined
    return parent ? [...path(parent), unit.name] : [unit.name]
  }
  return units
    .filter((u) => u.kind === 'box' && u.path_active && u.rows !== null && u.cols !== null)
    .map((u) => ({ public_id: u.public_id, label: path(u).join(' / '), rows: u.rows ?? 0, cols: u.cols ?? 0, free: u.counts.free_positions }))
}

/** A box as a select offers it (#80): "Freezer A / Rack 1 / Box 1, 76 free". The path comes first, so typing it picks the box. */
export const boxOption = (b: BoxChoice) => ({ value: b.public_id, label: `${b.label}, ${b.free} free` })

export const locationText = (l: Location) => `${l.path.join(' / ')}, ${l.label}`

// Forms. Limits mirror the backend; the server still decides and its errors map back.
const required = (message: string) => z.string().trim().min(1, message)
export const reasonSchema = required('Say why').max(2000, 'Use at most 2000 characters')

export const preserveSchema = z.object({
  passage: required('Choose the passage'),
  method: z.enum(['cryo_minus80', 'cryo_ln2', 'lyophilised'], 'Choose a method'),
  purpose: z.enum(['seed', 'distribution'], 'Choose a purpose'),
  cryoprotectant: z.string().trim().max(100, 'Use at most 100 characters'),
  preserved_on: z.iso.date('Enter a date as YYYY-MM-DD').refine((d) => d <= today(), 'This date is in the future'),
  vial_count: z
    .string()
    .trim()
    .min(1, 'Enter how many vials')
    .regex(/^\d+$/, 'Enter a whole number')
    .transform(Number)
    .refine((n) => n >= 1 && n <= 200, 'A batch has 1 to 200 vials'),
  box: z.string(),
  // #170: the lab stays within a quantity of its permit the app does not measure.
  within_permit: z.boolean(),
})
export type PreserveForm = z.input<typeof preserveSchema>
export type PreserveValues = z.output<typeof preserveSchema>
export const emptyPreserve = (passage = ''): PreserveForm => ({
  passage,
  method: 'cryo_minus80',
  purpose: 'distribution',
  cryoprotectant: '',
  preserved_on: today(),
  vial_count: '',
  box: '',
  within_permit: false,
})

const position = (message: string) => z.string().regex(/^\d+$/, message).transform(Number)
export const placeSchema = z.object({
  box: required('Choose the box'),
  row: position('Choose the row'),
  col: position('Choose the column'),
})
export type PlaceForm = z.input<typeof placeSchema>
export type PlaceValues = z.output<typeof placeSchema>

export const statusSchema = z.object({
  status: z.enum(['available', 'consumed', 'quarantined', 'to_destroy', 'lost', 'entered_in_error'], 'Choose the new state'),
  reason: reasonSchema,
})
export type StatusForm = z.input<typeof statusSchema>

/** The report of a loss to the police (#159): the day, the police reference, why. */
export const lossReportSchema = z.object({
  reported_on: z.iso.date('Enter a date as YYYY-MM-DD').refine((d) => d <= today(), 'This date is in the future'),
  reference: required('Give the reference the police gave the report').max(100, 'Use at most 100 characters'),
  reason: reasonSchema,
})
export type LossReportForm = z.input<typeof lossReportSchema>

/** A new report: reported today, unless the person says another day. */
export const emptyLossReport = (): LossReportForm => ({ reported_on: today(), reference: '', reason: '' })

/** Who is told of an escape (#184, #397): SÚJB for a VRAT or RAT, ÚKZÚZ for a quarantine pest. */
export type EscapeAuthority = components['schemas']['Issuer']
export const AUTHORITY_NAMES: Record<EscapeAuthority, string> = { sujb: 'SÚJB', ukzuz: 'ÚKZÚZ' }

/** The notice of an escape a lost vial owes (#184): the day it went and the authority's reference. */
export const escapeNoticeSchema = z.object({
  notified_on: z.iso.date('Enter a date as YYYY-MM-DD').refine((d) => d <= today(), 'This date is in the future'),
  reference: required('Give the reference the authority gave the notice').max(100, 'Use at most 100 characters'),
  reason: reasonSchema,
})
export type EscapeNoticeForm = z.input<typeof escapeNoticeSchema>

/** A new notice: made today, unless the person says another day. */
export const emptyEscapeNotice = (): EscapeNoticeForm => ({ notified_on: today(), reference: '', reason: '' })

/** What the scanner sends or a person types to find a vial: its barcode or its label. */
export const findSchema = z.object({ code: required('Scan or type the label or barcode').max(200, 'Use at most 200 characters') })
export type FindForm = z.input<typeof findSchema>

// Checks of a batch (#17, ADR 0008, D16). The vocabularies mirror lineage.models; the server
// checks every rule again.
export const CHECK_KINDS: readonly CheckKind[] = ['identity', 'purity', 'viability']
export const KIND_LABELS: Record<CheckKind, string> = { identity: 'Identity', purity: 'Purity', viability: 'Viability' }
export const STAGE_LABELS: Record<CheckStage, string> = {
  after_preservation: 'After preservation',
  periodic: 'Periodic',
  before_dispatch: 'Before dispatch',
}
export const RESULT_LABELS: Record<CheckResult, string> = { pass: 'Passed', reduced: 'Reduced', fail: 'Failed' }
export const CHECK_METHOD_LABELS: Record<CheckMethod, string> = {
  morphology: 'Colony and cell morphology',
  biochemical: 'Biochemical profile',
  maldi_tof: 'MALDI-TOF mass spectrometry',
  sequencing: 'Gene sequencing',
  streak_plate: 'Streak plate',
  microscopy: 'Microscopy',
  growth: 'Growth after revival',
  plate_count: 'Plate count',
  live_dead_stain: 'Live and dead staining',
  other: 'Other',
}
export const METHODS_BY_KIND: Record<CheckKind, readonly CheckMethod[]> = {
  identity: ['morphology', 'biochemical', 'maldi_tof', 'sequencing', 'other'],
  purity: ['streak_plate', 'microscopy', 'other'],
  viability: ['growth', 'plate_count', 'live_dead_stain', 'other'],
}
export const UNIT_LABELS: Record<CheckUnit, string> = { cfu_per_ml: 'CFU/mL', percent: '%' }

/** Reduced counts as passed for a release; its check says what was seen. */
const PASSING: readonly (CheckResult | null)[] = ['pass', 'reduced']

/** The kinds whose latest valid check did not pass: what stands between the batch and a release. */
export const notPassed = (batch: Batch): CheckKind[] => CHECK_KINDS.filter((kind) => !PASSING.includes(batch.latest_checks[kind]))

/** identity; identity and purity; identity, purity and viability. */
export function kindsText(kinds: readonly CheckKind[]): string {
  const names = kinds.map((kind) => KIND_LABELS[kind].toLowerCase())
  return names.length <= 1 ? (names[0] ?? '') : `${names.slice(0, -1).join(', ')} and ${names.at(-1) ?? ''}`
}

/** Why the batch has its status, in a sentence: what it waits for, or the recorded reason. */
export function batchStatusReason(batch: Batch): string {
  if (batch.status === 'pending_check') {
    const missing = notPassed(batch)
    if (missing.length === 0) return 'All checks passed. A curator releases it.'
    return `Waiting for a passed ${kindsText(missing)} check.`
  }
  return batch.status_reason
}

/** A batch a curator may release now: pending or on hold, and its latest checks passed. */
export const mayRelease = (batch: Batch): boolean => (batch.status === 'pending_check' || batch.status === 'on_hold') && notPassed(batch).length === 0
/** A batch a curator may hold now. */
export const mayHold = (batch: Batch): boolean => batch.status === 'pending_check' || batch.status === 'released'

/** How a check reads in the history: method and detail, value and unit, the vial, the person. */
export function checkDetails(check: BatchCheck): string {
  const method = check.method_detail ? `${CHECK_METHOD_LABELS[check.method]} (${check.method_detail})` : CHECK_METHOD_LABELS[check.method]
  const parts = [method]
  if (check.value !== null && check.unit !== '') parts.push(`${formatValue(check.value)} ${UNIT_LABELS[check.unit]}`)
  if (check.vial_label) parts.push(`vial ${check.vial_label}`)
  parts.push(STAGE_LABELS[check.stage].toLowerCase(), `by ${check.performed_by}`)
  return parts.join(', ')
}

/** A stored decimal without its trailing zeros: "250000000.0000" reads 250000000, "12.5000" 12.5. */
export const formatValue = (value: string) => (value.includes('.') ? value.replace(/\.?0+$/, '') : value)

const NUMBER = /^\d+(\.\d{1,4})?([eE]\d{1,2})?$/

const checkFields = z.object({
  kind: z.enum(['identity', 'purity', 'viability'], 'Choose the kind'),
  stage: z.enum(['after_preservation', 'periodic', 'before_dispatch'], 'Choose the stage'),
  checked_on: z.iso.date('Enter a date as YYYY-MM-DD').refine((d) => d <= today(), 'This date is in the future'),
  method: z.enum(
    ['morphology', 'biochemical', 'maldi_tof', 'sequencing', 'streak_plate', 'microscopy', 'growth', 'plate_count', 'live_dead_stain', 'other'],
    'Choose the method',
  ),
  method_detail: z.string().trim().max(200, 'Use at most 200 characters'),
  result: z.enum(['pass', 'reduced', 'fail'], 'Choose the result'),
  value: z
    .string()
    .trim()
    .refine((v) => v === '' || NUMBER.test(v), 'Enter a number, as 12.5 or 2.1e8'),
  unit: z.enum(['', 'cfu_per_ml', 'percent']),
  vial: z.string(),
  note: z.string().trim().max(2000, 'Use at most 2000 characters'),
})

const CHECK_RULES: readonly Rule<z.output<typeof checkFields>>[] = [
  [(f) => !METHODS_BY_KIND[f.kind].includes(f.method), 'method', 'Choose a method of this kind'],
  [(f) => f.method === 'other' && f.method_detail === '', 'method_detail', 'Describe the method'],
  [(f) => f.value !== '' && f.unit === '', 'unit', 'Choose the unit of the value'],
  [(f) => f.value === '' && f.unit !== '', 'value', 'Enter the value, or no unit'],
  [(f) => f.unit === 'percent' && NUMBER.test(f.value) && Number(f.value) > 100, 'value', 'A percentage is at most 100'],
  [(f) => f.result === 'reduced' && f.note === '', 'note', 'Say what was reduced'],
]

export const checkSchema = checkFields.superRefine((form, ctx) => addIssues(CHECK_RULES, form, ctx))
export type CheckForm = z.input<typeof checkSchema>
export type CheckValues = z.output<typeof checkSchema>

/** A new check of the batch: the first kind it still waits for, after preservation if it has none yet. */
export function emptyCheck(batch: Batch): CheckForm {
  const kind = notPassed(batch)[0] ?? 'viability'
  const checked = CHECK_KINDS.some((k) => batch.latest_checks[k] !== null)
  return {
    kind,
    stage: checked ? 'periodic' : 'after_preservation',
    checked_on: today(),
    method: METHODS_BY_KIND[kind][0] ?? 'other',
    method_detail: '',
    result: 'pass',
    value: '',
    unit: '',
    vial: '',
    note: '',
  }
}

/** A release, a hold or a check entered in error: why, in a sentence. */
export const decisionSchema = z.object({ reason: reasonSchema })
export type DecisionForm = z.input<typeof decisionSchema>

// The destruction record (#160). One record per strain per destruction; what it asks depends on
// the strain's active restriction kinds (lineage.services.destructions.Required, decisions of the
// destruction study). The server checks every rule again; this only asks for the fields.
export const DESTRUCTION_METHOD_LABELS: Record<DestructionMethod, string> = {
  autoclave: 'Autoclaving',
  chemical: 'Chemical inactivation',
  incineration: 'Incineration',
  other: 'Other',
}

export type DestructionRules = {
  /** A manager other than the recorder confirms it, and the vials go then (ADR 0009). */
  confirmation: boolean
  /** How the inactivation was verified. */
  verification: boolean
  /** A VRAT: the member present at the destruction. */
  witness: boolean
  /** A VRAT or RAT goes to an outside firm only inactivated in the lab (act 281/2002 Sb., § 13 h), § 17a). */
  inactivatedBeforeHandover: boolean
  /** A quarantine pest: the method its permit declares. */
  declaredMethod: boolean
}

/** The rules of a strain with these active restriction kinds: the union of the kinds' rules. */
export function destructionRules(kinds: readonly string[]): DestructionRules {
  const regulated = kinds.length > 0
  return {
    confirmation: regulated,
    verification: regulated,
    witness: kinds.includes('cz_vrat'),
    inactivatedBeforeHandover: kinds.includes('cz_vrat') || kinds.includes('cz_rat'),
    declaredMethod: kinds.includes('quarantine_pest'),
  }
}

/** Managers confirm a regulated strain's destruction (vials.confirm_destruction). The server decides; this only hides. */
export const canConfirmDestruction = (role: Role | undefined): boolean => role === 'manager'

const optionalText = (max: number) => z.string().trim().max(max, `Use at most ${max} characters`)

const destructionFields = z.object({
  vials: z.array(z.string()).min(1, 'Choose at least one vial'),
  destroyed_on: z.iso.date('Enter a date as YYYY-MM-DD').refine((d) => d <= today(), 'This date is in the future'),
  method: z.enum(['autoclave', 'chemical', 'incineration', 'other'], 'Choose how it was destroyed'),
  method_detail: optionalText(200),
  verification: optionalText(500),
  outside: z.boolean(),
  contractor: optionalText(200),
  handover_document: optionalText(100),
  inactivated_in_lab: z.boolean(),
  run: optionalText(100),
  witness: z.string(),
  reason: reasonSchema,
})

const destructionIssues = (rules: DestructionRules): readonly Rule<z.output<typeof destructionFields>>[] => [
  [(v) => v.method === 'other' && v.method_detail === '', 'method_detail', 'Describe the method'],
  [(v) => rules.verification && v.verification === '', 'verification', 'Say how the inactivation was verified'],
  [(v) => rules.witness && v.witness === '', 'witness', 'Choose the member who witnessed it'],
  [(v) => v.outside && v.contractor === '', 'contractor', 'Name the firm'],
  [(v) => v.outside && v.handover_document === '', 'handover_document', 'Give the number of the handover document'],
  [
    (v) => v.outside && rules.inactivatedBeforeHandover && !v.inactivated_in_lab,
    'inactivated_in_lab',
    'A highly risky or risky agent (VRAT, RAT) is inactivated in the lab before a firm takes it',
  ],
]

export const destructionSchema = (rules: DestructionRules) => destructionFields.superRefine((v, ctx) => addIssues(destructionIssues(rules), v, ctx))
export type DestructionForm = z.input<ReturnType<typeof destructionSchema>>
export type DestructionValues = z.output<ReturnType<typeof destructionSchema>>

export const emptyDestruction = (): DestructionForm => ({
  vials: [],
  destroyed_on: today(),
  method: 'autoclave',
  method_detail: '',
  verification: '',
  outside: false,
  contractor: '',
  handover_document: '',
  inactivated_in_lab: true,
  run: '',
  witness: '',
  reason: '',
})

/** What a record's row says of where it stands. */
export function destructionState(d: Destruction): string {
  // People by the names the record keeps (#351), their usernames when none was recorded.
  const recorder = d.recorded_by_name || d.recorded_by
  if (d.status === 'entered_in_error') return `Entered in error by ${d.entered_in_error_by_name || (d.entered_in_error_by ?? '')}: ${d.error_reason}`
  if (d.awaits_confirmation) return `Waits for a manager other than ${recorder} to confirm`
  if (d.confirmed_by) return `Destroyed. Recorded by ${recorder}, confirmed by ${d.confirmed_by_name || d.confirmed_by}`
  return `Destroyed. Recorded by ${recorder}`
}
