import { z } from 'zod'
import type { components } from '@/api/schema'
import { isCountry } from '@/lib/countries'
import { pageDefaults } from '@/lib/paging'
import { USES } from '@/lib/terms'

type Schemas = components['schemas']
export type RequestRow = Schemas['RequestListOutput']
export type Request = Schemas['RequestDetailOutput']
export type Line = Schemas['LineOutput']
export type Finding = Schemas['Finding']
export type Acceptance = Schemas['AcceptanceOutput']
export type DepositorAnswer = Schemas['DepositorAnswerOutput']
export type Requester = Schemas['RequesterOutput']
export type Permit = Schemas['PermitOutput']
export type RequestStatus = Schemas['RequestStatus']
export type PermitKind = Schemas['PermitKind']
export type LegalForm = Schemas['LegalForm']
export type SignerRole = Schemas['SignerRole']
export type Use = Schemas['Use']
export type CountryCode = Schemas['CountryCode']
export type Role = Schemas['Role']
export type StrainChoice = Schemas['StrainListOutput']
export type Shipment = Schemas['ShipmentOutput']
export type Preparation = Schemas['PreparationOutput']
export type TransportClass = Schemas['TransportClass']
export type ClassificationBasis = Schemas['ClassificationBasis']
export type PackingInstruction = Schemas['PackingInstruction']
export type Coolant = Schemas['Coolant']
export type ShipmentDocument = Schemas['ShipmentDocument']
export type ShipmentDocumentBrief = Schemas['ShipmentDocumentBrief']
export type ShipmentDocumentKind = Schemas['ShipmentDocumentKind']

/** Everyone in the lab reads requests (distribution.view): what is asked and what is reserved. */
export const canSeeRequests = (role: Role | undefined): boolean => role !== undefined
/** Curators and managers enter requests and requesters and decide (distribution.manage). */
export const canManageRequests = (role: Role | undefined): boolean => role === 'curator' || role === 'manager'
/** Only managers approve over a finding that needs one (distribution.approve_regulated). */
export const canApproveRegulated = (role: Role | undefined): boolean => role === 'manager'
/**
 * Curators and managers ship an approved request in one step. A regulated one leaves in two
 * (ADR 0009): one of them prepares the shipment, and another, neither the approver nor the
 * preparer, confirms it. The server refuses the one-step shipment with second_person_required.
 */
export const canShip = (request: Pick<RequestRow, 'status' | 'regulated'>, role: Role | undefined): boolean =>
  canManageRequests(role) && request.status === 'approved' && !request.regulated
export const canPrepare = (request: Pick<RequestRow, 'status' | 'regulated'>, role: Role | undefined): boolean =>
  canManageRequests(role) && request.status === 'approved' && request.regulated
/**
 * The documents of a shipment name the responsible person (#90): curators and managers open them
 * (distribution.view_requesters). Everyone in the lab sees which exist.
 */
export const canReadDocuments = (role: Role | undefined): boolean => role === 'curator' || role === 'manager'
export const DOCUMENT_KIND_LABELS: Record<ShipmentDocumentKind, string> = {
  delivery_note: 'Delivery note',
  abs_sheet: 'ABS information',
  register_entry: 'Register entry and handover protocol',
}
/** "Delivery note", or a per-line document with its strain: "ABS information for MYC 3". */
export const documentTitle = (d: Pick<ShipmentDocumentBrief, 'kind' | 'strain'>): string =>
  d.strain ? `${DOCUMENT_KIND_LABELS[d.kind]} for ${d.strain}` : DOCUMENT_KIND_LABELS[d.kind]
/** Enough of a SHA-256 to compare by eye; the document shows all of it. */
export const shortSha = (sha: string): string => sha.slice(0, 12)
/** A file a requester or a depositor gave (a permit, a signed MTA, a depositor's answer): curators and managers download it. */
export const fileHref = (labId: string, documentId: string): string => `/api/v1/labs/${encodeURIComponent(labId)}/documents/${encodeURIComponent(documentId)}/`
/**
 * The lines whose pinned terms leave the request's use on request to the depositor and that wait
 * for the depositor's answer (#144): curators and managers record it while the request waits.
 */
export const awaitingAnswer = (request: Pick<Request, 'status' | 'lines'>): Line[] =>
  request.status === 'submitted' ? request.lines.filter((l) => l.on_request && l.depositor_answer === null) : []
export const documentDownloadHref = (labId: string, documentId: string): string =>
  `/api/v1/labs/${encodeURIComponent(labId)}/shipment-documents/${encodeURIComponent(documentId)}/download/`
/** The preparation a second person may confirm: the one not withdrawn, while the request waits. */
export const openPreparation = (request: Pick<Request, 'status' | 'preparations'>): Preparation | undefined =>
  request.status === 'awaiting_confirmation' ? request.preparations.find((p) => p.withdrawn_at === null) : undefined
/** Why the signed-in person may not confirm (the server says it; it refuses anyway). */
export const CONFIRM_REFUSALS: Record<NonNullable<Preparation['confirm_refusal']>, string> = {
  confirm_own_approval: 'You approved this request, so a different person confirms its shipment.',
  confirm_own_preparation: 'You prepared this shipment, so a different person confirms it.',
}

export const STATUSES = ['submitted', 'approved', 'awaiting_confirmation', 'shipped', 'rejected', 'cancelled'] as const satisfies readonly RequestStatus[]
export const STATUS_LABELS: Record<RequestStatus, string> = {
  submitted: 'Waiting for a decision',
  approved: 'Approved, vials reserved',
  awaiting_confirmation: 'Shipment prepared, waiting for a second person',
  shipped: 'Shipped',
  rejected: 'Rejected',
  cancelled: 'Cancelled',
}
export { USE_LABELS, USES } from '@/lib/terms'
export const LEGAL_FORMS = ['legal_person', 'business'] as const satisfies readonly LegalForm[]
export const LEGAL_FORM_LABELS: Record<LegalForm, string> = {
  legal_person: 'Legal person (an institution or a company)',
  business: 'Natural person licensed to do business',
}
export const PERMIT_KINDS = [
  'sujb_vrat',
  'sujb_rat_notice',
  'sujb_exception',
  'plant_health_loa',
  'plant_health_isolation',
  'gmo_contained_use',
  'pathogen_work_permit',
] as const satisfies readonly PermitKind[]
export const PERMIT_KIND_LABELS: Record<PermitKind, string> = {
  sujb_vrat: 'SÚJB permit for highly risky agents (VRAT)',
  sujb_rat_notice: 'Notice to SÚJB of handling risky agents (RAT)',
  sujb_exception: 'SÚJB decision allowing a VRAT to a non-holder',
  plant_health_loa: 'Letter of Authority for a quarantine pest',
  plant_health_isolation: 'Authorisation of an isolation facility for quarantine pests',
  gmo_contained_use: 'Authorisation for contained use of GMOs',
  pathogen_work_permit: 'Permit to work with pathogens',
}
/** The kinds that name the agents or pests they cover: the server reads the strain's name there. */
export const NAMES_AGENTS: readonly PermitKind[] = ['sujb_vrat', 'sujb_rat_notice', 'sujb_exception', 'plant_health_loa']
export const SIGNER_ROLES = ['responsible_scientist', 'head_of_institution', 'authorised_representative'] as const satisfies readonly SignerRole[]
export const SIGNER_ROLE_LABELS: Record<SignerRole, string> = {
  responsible_scientist: 'Responsible scientist',
  head_of_institution: 'Head of the institution or department',
  authorised_representative: 'Authorised representative',
}

/** The classes this collection ships (ADR 0009): Category A is refused, UN 3245 is for a GMO. */
export const TRANSPORT_CLASSES = ['not_subject', 'un3373', 'un3245'] as const satisfies readonly TransportClass[]
export const TRANSPORT_CLASS_LABELS: Record<TransportClass, string> = {
  not_subject: 'Not subject to the dangerous goods rules (exempt)',
  un3373: 'UN 3373, Biological substance, Category B',
  un3245: 'UN 3245, Genetically modified micro-organisms',
}
export const CLASSIFICATION_BASES = [
  'exempt_non_pathogenic',
  'exempt_inactivated',
  'indicative_list',
  'professional_judgement',
  'gmo_not_infectious',
] as const satisfies readonly ClassificationBasis[]
export const BASIS_LABELS: Record<ClassificationBasis, string> = {
  exempt_non_pathogenic: 'Exempt: not pathogenic to humans or animals',
  exempt_inactivated: 'Exempt: neutralised or inactivated',
  indicative_list: 'Not on the indicative list of Category A',
  professional_judgement: 'Professional judgement',
  gmo_not_infectious: 'A genetically modified micro-organism that is not an infectious substance',
}
/** The bases each class may rest on, as the server holds them (distribution.models.BASES). */
export const BASES: Record<TransportClass, readonly ClassificationBasis[]> = {
  not_subject: ['exempt_non_pathogenic', 'exempt_inactivated'],
  un3373: ['indicative_list', 'professional_judgement'],
  un3245: ['gmo_not_infectious'],
}
export const PACKING_INSTRUCTIONS = ['p650', 'p904', 'triple_packaging'] as const satisfies readonly PackingInstruction[]
export const PACKING_LABELS: Record<PackingInstruction, string> = { p650: 'P650', p904: 'P904', triple_packaging: 'Basic triple packaging' }
/** The packing a class takes, filled when the class is chosen (ADR 4.1.4.1: P650 for UN 3373, P904 for UN 3245). */
export const PACKING_OF: Partial<Record<TransportClass, PackingInstruction>> = { un3373: 'p650', un3245: 'p904' }
export const isTransportClass = (value: string): value is TransportClass => TRANSPORT_CLASSES.some((c) => c === value)
export const COOLANTS = ['dry_ice', 'cold_packs', 'liquid_nitrogen'] as const satisfies readonly Coolant[]
export const COOLANT_LABELS: Record<Coolant, string> = {
  dry_ice: 'Dry ice (UN 1845)',
  cold_packs: 'Ice or cold packs',
  liquid_nitrogen: 'Liquid nitrogen in a dry shipper',
}

export const options = <T extends string>(labels: Record<T, string>, values: readonly T[]) => values.map((value) => ({ value, label: labels[value] }))

/** Who the requester is, also once the contact was erased. */
export const scientistName = (r: Pick<Requester, 'name' | 'erased'>) => (r.erased ? 'Erased contact' : r.name)

// The lists' URL state. Defaults stay out of the URL; a bad value falls back to the default.
export const requestListDefaults = { ...pageDefaults, status: undefined, search: undefined }
export const requestListSearch = z.object({
  limit: z.number().int().min(1).max(200).default(pageDefaults.limit).catch(pageDefaults.limit),
  offset: z.number().int().min(0).default(pageDefaults.offset).catch(pageDefaults.offset),
  status: z.enum(STATUSES).optional().catch(undefined),
  search: z.string().trim().max(200).optional().catch(undefined),
})
export type RequestListParams = z.output<typeof requestListSearch>
export type RequestFilters = Omit<RequestListParams, 'limit' | 'offset'>

export const requesterListDefaults = { ...pageDefaults, search: undefined }
export const requesterListSearch = z.object({
  limit: z.number().int().min(1).max(200).default(pageDefaults.limit).catch(pageDefaults.limit),
  offset: z.number().int().min(0).default(pageDefaults.offset).catch(pageDefaults.offset),
  search: z.string().trim().max(200).optional().catch(undefined),
})
export type RequesterListParams = z.output<typeof requesterListSearch>

// Forms. Limits mirror the backend; the server still decides and its errors map back.
const required = (message: string) => z.string().trim().min(1, message)
const optionalText = (max: number) => z.string().trim().max(max, `Use at most ${max} characters`)
const isoDay = z.iso.date('Enter a date as YYYY-MM-DD')
const optionalDay = z.union([z.literal(''), z.iso.date('Enter a date as YYYY-MM-DD')])
/** A native select gives text: '' until chosen, then one of the values as the API takes it. */
const choice = <T extends string>(values: readonly T[], message: string) =>
  z.string().transform((value, ctx): T => {
    const found = values.find((v) => v === value)
    if (found !== undefined) return found
    ctx.addIssue({ code: 'custom', message })
    return z.NEVER
  })
/** A file input registered with react-hook-form gives a FileList: its first file, or none. */
const fileOf = (message: string) =>
  z
    .custom<FileList | null>((v) => v === null || v instanceof FileList)
    .transform((v, ctx): File => {
      const file = v?.[0]
      if (file !== undefined) return file
      ctx.addIssue({ code: 'custom', message })
      return z.NEVER
    })
const wholeNumber = (min: number, max: number, message: string) =>
  z
    .string()
    .trim()
    .regex(/^\d+$/, message)
    .transform(Number)
    .refine((n) => n >= min && n <= max, message)
const optionalNumber = (min: number, max: number, message: string) =>
  z.union([
    z.literal(''),
    z
      .string()
      .trim()
      .regex(/^\d+$/, message)
      .refine((v) => Number(v) >= min && Number(v) <= max, message),
  ])

export const reasonSchema = required('Say why').max(2000, 'Use at most 2000 characters')
export const decisionSchema = z.object({ reason: reasonSchema })
export type DecisionForm = z.input<typeof decisionSchema>
export const approveSchema = z.object({ reason: optionalText(2000) })
export type ApproveForm = z.input<typeof approveSchema>

export const requesterSchema = z.object({
  institution: required('Enter the institution').max(200, 'Use at most 200 characters'),
  legal_form: choice(LEGAL_FORMS, 'Choose the legal form'),
  registration_number: optionalText(40),
  seat: optionalText(300),
  country: z.custom<CountryCode | ''>(isCountry, 'Choose a country').refine((v) => v !== '', 'Choose a country'),
  lab_evidence: required('Say how the microbiology laboratory was confirmed').max(2000, 'Use at most 2000 characters'),
  lab_confirmed_on: isoDay,
  name: required('Enter the name of the responsible scientist').max(200, 'Use at most 200 characters'),
  email: z.union([z.literal(''), z.email('Enter an e-mail address').max(254, 'Use at most 254 characters')]),
  postal_address: required('Enter the delivery address of the laboratory').max(1000, 'Use at most 1000 characters'),
})
export type RequesterForm = z.input<typeof requesterSchema>
export type RequesterValues = z.output<typeof requesterSchema>

const permitFields = z.object({
  kind: choice(PERMIT_KINDS, 'Choose the kind'),
  issuer: required('Enter the issuing authority').max(200, 'Use at most 200 characters'),
  issuer_country: z.custom<CountryCode | ''>(isCountry, 'Choose a country').refine((v) => v !== '', 'Choose a country'),
  reference: required('Enter the reference').max(200, 'Use at most 200 characters'),
  valid_from: isoDay,
  expires_on: optionalDay,
  covers: optionalText(2000),
  endorsement_reference: optionalText(200),
  endorsed_on: optionalDay,
  quantity_allowed: optionalNumber(1, 100000, 'Enter a whole number of 1 or more'),
  sendings_allowed: optionalNumber(1, 1000, 'Enter a whole number of 1 or more'),
  gmo_category: optionalNumber(1, 4, 'Enter a category from 1 to 4'),
  risk_group: optionalNumber(1, 4, 'Enter a risk group from 1 to 4'),
  file: fileOf('Choose the file of the document'),
})
type PermitFields = z.output<typeof permitFields>

/** One cross-field rule: the issue it finds in the values, or nothing. */
type Issue = { path: string; message: string }
type Rule<V> = (v: V) => Issue | undefined
const issueIf = (broken: boolean, path: string, message: string): Issue | undefined => (broken ? { path, message } : undefined)
/** The issues of every rule that finds one, in the order of the rules. */
const addIssues = <V>(rules: readonly Rule<V>[], v: V, ctx: z.RefinementCtx) => {
  for (const rule of rules) {
    const issue = rule(v)
    if (issue) ctx.addIssue({ code: 'custom', path: [issue.path], message: issue.message })
  }
}

const isLoa = (v: PermitFields) => v.kind === 'plant_health_loa'
// Regulation (EU) 2019/829, Art. 6(2): the endorsement and its day travel together, and the
// server refuses one without the other. A letter with none is recorded and lets nothing out.
const PERMIT_RULES: readonly Rule<PermitFields>[] = [
  (v) => issueIf(NAMES_AGENTS.some((k) => k === v.kind) && !v.covers, 'covers', 'Write the agents or pests it names, as on the document'),
  (v) => issueIf(isLoa(v) && !v.quantity_allowed, 'quantity_allowed', 'Enter the quantity the letter allows'),
  (v) => issueIf(isLoa(v) && !v.sendings_allowed, 'sendings_allowed', 'Enter the number of sendings'),
  (v) =>
    issueIf(
      Boolean(v.endorsement_reference) !== Boolean(v.endorsed_on),
      v.endorsement_reference ? 'endorsed_on' : 'endorsement_reference',
      'Give the endorsement with its day',
    ),
  (v) => issueIf(v.kind === 'gmo_contained_use' && !v.gmo_category, 'gmo_category', 'Enter the category'),
  (v) => issueIf(v.kind === 'pathogen_work_permit' && !v.risk_group, 'risk_group', 'Enter the risk group it covers'),
]
export const permitSchema = permitFields.superRefine((v, ctx) => addIssues(PERMIT_RULES, v, ctx))
export type PermitForm = z.input<typeof permitSchema>
export type PermitValues = z.output<typeof permitSchema>

export const endPermitSchema = z.object({ ended_on: isoDay, reason: reasonSchema })
export type EndPermitForm = z.input<typeof endPermitSchema>

export const acceptanceSchema = z.object({
  mta: required('Choose the MTA version'),
  signer_name: required('Enter who signed').max(200, 'Use at most 200 characters'),
  signer_email: z.union([z.literal(''), z.email('Enter an e-mail address').max(254, 'Use at most 254 characters')]),
  signer_role: choice(SIGNER_ROLES, 'Choose the signer’s role'),
  authorised_signatory: z.boolean(),
  accepted_on: isoDay,
  file: fileOf('Choose the signed copy'),
})
export type AcceptanceForm = z.input<typeof acceptanceSchema>
export type AcceptanceValues = z.output<typeof acceptanceSchema>

/** A file input that may stay empty: its first file, or none. */
const optionalFile = z.custom<FileList | null>((v) => v === null || v instanceof FileList).transform((v): File | undefined => v?.[0])
/** The depositor's answer (#144): the evidence is a file, a note, or both. */
export const depositorAnswerSchema = z
  .object({
    line: required('Choose the strain'),
    answered_on: isoDay,
    note: optionalText(2000),
    file: optionalFile,
  })
  .superRefine((v, ctx) => {
    if (!v.note && v.file === undefined) ctx.addIssue({ code: 'custom', path: ['note'], message: 'Give the depositor’s answer as a file, a note, or both' })
  })
export type DepositorAnswerForm = z.input<typeof depositorAnswerSchema>
export type DepositorAnswerValues = z.output<typeof depositorAnswerSchema>

/** As the server takes it: a digit or + first, then digits, spaces, ( ) and -, a digit last. */
const PHONE = /^[+0-9][0-9 ()-]{4,38}[0-9]$/
const shipFields = z.object({
  transport_class: choice(TRANSPORT_CLASSES, 'Choose the transport class'),
  classification_basis: choice(CLASSIFICATION_BASES, 'Choose the basis of the classification'),
  basis_note: optionalText(2000),
  packing_instruction: choice(PACKING_INSTRUCTIONS, 'Choose the packing'),
  coolant: z.union([z.literal(''), choice(COOLANTS, 'Choose the coolant')]),
  coolant_kg: z.union([
    z.literal(''),
    z
      .string()
      .trim()
      .regex(/^\d{1,4}([.,]\d{1,2})?$/, 'Enter kilograms, for example 2.5'),
  ]),
  responsible_name: required('Enter the responsible person').max(200, 'Use at most 200 characters'),
  responsible_phone: z.string().trim().max(40, 'Use at most 40 characters').regex(PHONE, 'Enter a phone number: digits, spaces, + ( ) and -'),
  carrier: required('Enter the carrier').max(200, 'Use at most 200 characters'),
  tracking_number: optionalText(100),
  // #172: for a VRAT, when the carrier was informed and how that is documented; the server asks them.
  carrier_informed_on: optionalDay,
  carrier_information: optionalText(2000),
})
type ShipFields = z.output<typeof shipFields>

const SHIP_RULES: readonly Rule<ShipFields>[] = [
  (v) => issueIf(!BASES[v.transport_class].some((b) => b === v.classification_basis), 'classification_basis', 'Choose the basis of the classification'),
  (v) => issueIf(v.classification_basis === 'professional_judgement' && !v.basis_note, 'basis_note', 'Say what the judgement rests on'),
  (v) => issueIf(v.transport_class === 'un3373' && v.packing_instruction !== 'p650', 'packing_instruction', 'UN 3373 is packed to P650'),
  (v) => issueIf(v.transport_class === 'un3245' && v.packing_instruction !== 'p904', 'packing_instruction', 'UN 3245 is packed to P904'),
  (v) => issueIf(v.transport_class !== 'un3245' && v.packing_instruction === 'p904', 'packing_instruction', 'P904 is the packing of UN 3245 only'),
  (v) => issueIf(v.coolant === 'dry_ice' && !v.coolant_kg, 'coolant_kg', 'Give the quantity of dry ice: it is marked on the package'),
  (v) => issueIf(v.coolant === '' && Boolean(v.coolant_kg), 'coolant', 'Choose the coolant of this quantity'),
  (v) => issueIf(Boolean(v.coolant_kg) && Number(v.coolant_kg.replace(',', '.')) <= 0, 'coolant_kg', 'Give more than 0 kg'),
  (v) => issueIf(Boolean(v.carrier_information) && !v.carrier_informed_on, 'carrier_informed_on', 'Give the day the carrier was informed'),
]
export const shipSchema = shipFields.superRefine((v, ctx) => addIssues(SHIP_RULES, v, ctx))
export type ShipForm = z.input<typeof shipSchema>
export type ShipValues = z.output<typeof shipSchema>

const lineSchema = z.object({
  strain: z.custom<StrainChoice | null>().refine((v) => v !== null && v !== undefined, 'Choose the strain'),
  quantity: wholeNumber(1, 50, 'Ask for 1 to 50 vials'),
})
export const requestSchema = z
  .object({
    requester: required('Choose the requester'),
    use: choice(USES, 'Choose the use'),
    end_use: required('Say what the recipient will use it for').max(2000, 'Use at most 2000 characters'),
    containment_level: choice(['1', '2', '3', '4'] as const, 'Choose the containment level'),
    lines: z.array(lineSchema).min(1, 'Add a strain').max(20, 'A request has at most 20 strains'),
  })
  .superRefine((v, ctx) => {
    const seen = new Set<string>()
    v.lines.forEach((line, i) => {
      const id = line.strain?.public_id
      if (id === undefined) return
      if (seen.has(id)) ctx.addIssue({ code: 'custom', path: ['lines', i, 'strain'], message: 'This strain is listed twice' })
      seen.add(id)
    })
  })
export type RequestForm = z.input<typeof requestSchema>
export type RequestValues = z.output<typeof requestSchema>

/** A request's number as people say it. */
export const requestLabel = (r: Pick<RequestRow, 'number'>) => `Request ${r.number}`

/** #172: the notices of a border crossing, in the words of the page. */
export type BorderNotice = Request['border_notices'][number]
export type BorderDue = Request['border_due'][number]
export type RequestBorderKind = Schemas['RequestBorderNoticeKind']
export const BORDER_KIND_LABELS: Record<BorderNotice['kind'], string> = {
  ministry_gmo: 'Notice to the ministry before a GMO leaves (act 78/2004 Sb., § 25(5))',
  ministry_gmo_import: 'Notice to the ministry before a GMO is imported (act 78/2004 Sb., § 25(5))',
  sujb_export: 'Notice to SÚJB after a VRAT or RAT left (act 281/2002 Sb., § 14(5), § 17b(1))',
  sujb_import: 'Notice to SÚJB after a VRAT or RAT entered (act 281/2002 Sb., § 14(5), § 17b(1))',
}
export const borderNoticeSchema = z
  .object({
    kind: choice(['ministry_gmo', 'sujb_export'] as const, 'Choose the notice'),
    notified_on: isoDay,
    reference: required('Enter the reference').max(100, 'Use at most 100 characters'),
    content: optionalText(2000),
  })
  .superRefine((v, ctx) => {
    if (v.kind === 'ministry_gmo' && !v.content)
      ctx.addIssue({ code: 'custom', path: ['content'], message: 'Say what the notice told the ministry: the GMOs, their quantity and the exit point' })
  })
export type BorderNoticeForm = z.input<typeof borderNoticeSchema>
export type BorderNoticeValues = z.output<typeof borderNoticeSchema>
