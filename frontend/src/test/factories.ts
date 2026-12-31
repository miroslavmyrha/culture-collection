import type { components } from '@/api/schema'
import type { Problem, ProblemError } from '@/lib/api'

export type Me = components['schemas']['MeOutput']
export type Paginated<T> = { count: number; next: string | null; previous: string | null; results: T[] }

// A counter, not random values: unique and repeatable.
let seq = 0
const next = () => ++seq
export const resetFactories = () => {
  seq = 0
}
const uuid = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`

export function makeMe(overrides: Partial<Me> = {}): Me {
  const n = next()
  return { public_id: uuid(n), username: `user-${n}`, first_name: '', last_name: '', email: `user-${n}@example.org`, ...overrides }
}

export function page<T>(results: T[], overrides: Partial<Paginated<T>> = {}): Paginated<T> {
  return { count: results.length, next: null, previous: null, results, ...overrides }
}

/** A problem-details body as the backend sends it for 4xx. */
export function problem(status: number, overrides: Partial<Problem> = {}): Problem {
  return { type: 'about:blank', title: 'Error', status, detail: 'Request failed.', code: 'error', ...overrides }
}

export function validationProblem(errors: ProblemError[]): Problem {
  return problem(400, { title: 'Invalid input.', detail: 'Invalid input.', code: 'invalid', errors })
}

export type Lab = components['schemas']['LabOutput']
export type Member = components['schemas']['MemberOutput']

export function makeLab(overrides: Partial<Lab> = {}): Lab {
  const n = next()
  return { public_id: uuid(n), name: `Lab ${n}`, code: `L${n}`, my_role: 'viewer', ...overrides }
}

export function makeMember(overrides: Partial<Member> = {}): Member {
  const n = next()
  const at = new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString()
  return { public_id: uuid(n), username: `member-${n}`, first_name: '', last_name: '', role: 'viewer', created_at: at, ...overrides }
}

type Schemas = components['schemas']
export type Taxon = Schemas['TaxonOutput']
export type StrainRow = Schemas['StrainListOutput']
export type Strain = Schemas['StrainDetailOutput']

export function makeTaxon(overrides: Partial<Taxon> = {}): Taxon {
  const n = next()
  return {
    public_id: uuid(n),
    name: `Genus species${n}`,
    authority: '',
    rank: 'species',
    status: 'accepted',
    parent: null,
    accepted: null,
    identifiers: [],
    ...overrides,
  }
}

const brief = ({ public_id, name, authority, rank, status }: Taxon) => ({ public_id, name, authority, rank, status })

export function makeStrainRow(overrides: Partial<StrainRow> = {}): StrainRow {
  const n = next()
  const at = new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString()
  return {
    public_id: uuid(n),
    accession_number: `MYC ${n}`,
    name_as_received: `strain ${n}`,
    taxon: brief(makeTaxon()),
    risk_group: 1,
    status: 'active',
    restrictions: [],
    vials_distributable: 0,
    created_at: at,
    ...overrides,
  }
}

export function makeStrain(overrides: Partial<Strain> = {}): Strain {
  const row = makeStrainRow()
  const n = next()
  return {
    ...row,
    animal_pathogenicity: 'unknown',
    plant_pathogenicity: 'unknown',
    isolation_source: '',
    country_of_origin: '',
    isolation_date: '',
    former_number: '',
    identifications: [
      {
        public_id: uuid(n),
        taxon: row.taxon,
        identified_on: '2026-01-10',
        method: '16S rRNA gene sequence',
        reason: 'Identification at accession',
        is_current: true,
        created_at: row.created_at,
      },
    ],
    restriction_history: [],
    growth: noGrowth(),
    // An active restriction of any kind makes it regulated (ADR 0009), as the server says.
    regulated: (overrides.restriction_history ?? []).some((r) => r.ended_at === null),
    deaccession: null,
    deaccession_proposal: null,
    // #174 and #169: the accession states what the group rests on, here on no list entry, and
    // nobody has proposed a lower group.
    risk_group_basis: 'Recorded with the accession papers.',
    risk_group_entry: null,
    risk_group_proposal: null,
    // The server sends it only to those who may open deposits (#154).
    deposit: null,
    ...overrides,
  }
}

export type Depositor = Schemas['DepositorOutput']
export type MtaTemplate = Schemas['MtaTemplateDetailOutput']
export type Terms = Schemas['TermsOutput']
export type DepositRow = Schemas['DepositListOutput']
export type Deposit = Schemas['DepositDetailOutput']

const USES = [
  'research_noncommercial',
  'research_commercial',
  'teaching',
  'diagnostics',
  'production',
  'reference_qc',
  'patent_deposit_related',
  'redistribution',
] as const

/** Invented people at example.org: a depositor is personal data. */
export function makeDepositor(overrides: Partial<Depositor> = {}): Depositor {
  const n = next()
  const at = new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString()
  return {
    public_id: uuid(n),
    name: `Depositor ${n}`,
    institution: 'Example University',
    erased: false,
    email: `depositor-${n}@example.org`,
    postal_address: '',
    created_at: at,
    ...overrides,
  }
}

export function makeMtaTemplate(overrides: Partial<MtaTemplate> = {}): MtaTemplate {
  const n = next()
  const at = new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString()
  return { public_id: uuid(n), code: 'STD', version: 1, title: 'Standard MTA', text_sha256: 'ab'.repeat(32), created_at: at, text: 'Terms.', ...overrides }
}

export function makeTerms(overrides: Partial<Terms> = {}): Terms {
  const n = next()
  const at = new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString()
  return {
    public_id: uuid(n),
    version: 1,
    is_active: true,
    mta: null,
    abs_scope: 'not_in_scope',
    country_of_origin: '',
    collection_date: '',
    pic_reference: '',
    mat_reference: '',
    ircc: '',
    permit_reference: '',
    mat_uses: [],
    reason: '',
    uses: USES.map((use) => ({ use, decision: 'permit' as const })),
    created_at: at,
    ...overrides,
  }
}

export function makeDepositRow(overrides: Partial<DepositRow> = {}): DepositRow {
  const n = next()
  const at = new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString()
  const { public_id, name, institution, erased } = makeDepositor()
  return {
    public_id: uuid(n),
    status: 'received',
    received_on: '2026-10-01',
    name_as_received: `Testella exempli D${n}`,
    depositor: { public_id, name, institution, erased },
    strain: null,
    created_at: at,
    ...overrides,
  }
}

export function makeDeposit(overrides: Partial<Deposit> = {}): Deposit {
  const terms = makeTerms()
  return {
    ...makeDepositRow(),
    condition: 'intact',
    condition_note: '',
    depositor_passages: null,
    decided_at: null,
    rejection_reason: '',
    sent_from: '',
    stated_restrictions: [],
    terms,
    terms_history: [terms],
    border_notices: [],
    border_due: null,
    gmo_import_open: false,
    ...overrides,
  }
}

export type UnitRow = Schemas['UnitOutput']
export type Unit = Schemas['UnitDetailOutput']
export type BoxType = Schemas['BoxTypeOutput']

export function makeBoxType(overrides: Partial<BoxType> = {}): BoxType {
  const n = next()
  return { public_id: uuid(n), name: `Cryobox ${n}`, rows: 9, cols: 9, ...overrides }
}

/** A freezer by default; a rack or box needs `parent`, a box also its size. Empty unless `counts` says otherwise: a box has all its positions free. */
export function makeUnitRow(overrides: Partial<UnitRow> = {}): UnitRow {
  const n = next()
  const at = new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString()
  const free = (overrides.rows ?? 0) * (overrides.cols ?? 0)
  return {
    public_id: uuid(n),
    kind: 'freezer',
    name: `Freezer ${n}`,
    parent: null,
    slot: null,
    barcode: null,
    status: 'active',
    box_type: null,
    workplace: null,
    rows: null,
    cols: null,
    temperature_c: null,
    max_risk_group: 2,
    effective_max_risk_group: 2,
    path_active: true,
    counts: { boxes: 0, vials: 0, free_positions: free },
    created_at: at,
    retired_at: null,
    ...overrides,
  }
}

export function makeUnit(overrides: Partial<Unit> = {}): Unit {
  return { ...makeUnitRow(), ancestors: [], children: [], ...overrides }
}

export type PassageRow = Schemas['PassageOutput']
export type BatchRow = Schemas['BatchOutput']
export type VialRow = Schemas['VialOutput']
export type CheckRow = Schemas['BatchCheckOutput']
export type LocationGrant = Schemas['LocationGrantOutput']

export function makePassage(overrides: Partial<PassageRow> = {}): PassageRow {
  const n = next()
  return {
    public_id: uuid(n),
    strain: uuid(9000),
    number: 0,
    source_kind: 'deposit',
    source_passage: null,
    source_vial: null,
    parent: null,
    source_vial_label: null,
    growth: noGrowth(),
    created_at: new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString(),
    ...overrides,
  }
}

export function makeBatch(overrides: Partial<BatchRow> = {}): BatchRow {
  const n = next()
  return {
    public_id: uuid(n),
    strain: uuid(9000),
    number: 1,
    passage: uuid(9001),
    passage_number: 0,
    method: 'cryo_minus80',
    cryoprotectant: '10 % glycerol',
    preserved_on: '2026-10-01',
    purpose: 'distribution',
    status: 'pending_check',
    status_reason: '',
    status_changed_at: null,
    latest_checks: { identity: null, purity: null, viability: null },
    vial_count_created: 3,
    vials_available: 3,
    vials_distributable: 0,
    created_at: new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString(),
    ...overrides,
  }
}

/** A passed viability check after preservation, valid, without a vial. */
export function makeCheck(overrides: Partial<CheckRow> = {}): CheckRow {
  const n = next()
  return {
    public_id: uuid(n),
    batch: uuid(9003),
    batch_number: 1,
    kind: 'viability',
    stage: 'after_preservation',
    checked_on: '2026-10-02',
    performed_by: 'technician',
    method: 'growth',
    method_detail: '',
    result: 'pass',
    value: null,
    unit: '',
    vial: null,
    vial_label: null,
    note: '',
    status: 'valid',
    supersedes: null,
    reason: '',
    created_at: new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString(),
    ...overrides,
  }
}

/** Available and not placed by default. */
export function makeVial(overrides: Partial<VialRow> = {}): VialRow {
  const n = next()
  return {
    public_id: uuid(n),
    label: `MYC 42 / 1 / ${n}`,
    batch: uuid(9002),
    batch_number: 1,
    seq: n,
    barcode: null,
    status: 'available',
    status_changed_at: null,
    escape_notices: [],
    placed: false,
    location: null,
    location_masked: false,
    can_reveal: false,
    police_report: null,
    ...overrides,
  }
}

/** A confirmed grant (#267); pass confirmed_by and confirmed_at null for a proposal. */
export function makeLocationGrant(overrides: Partial<LocationGrant> = {}): LocationGrant {
  const n = next()
  return {
    public_id: uuid(n),
    member: uuid(9003),
    username: 'bob',
    reason: 'keeps the register',
    created_at: '2026-10-01T10:00:00Z',
    proposed_by: 'alice',
    confirmed_by: 'carol',
    confirmed_at: '2026-10-01T11:00:00Z',
    may_confirm: false,
    ...overrides,
  }
}

export type VratAccess = Schemas['VratAccessOutput']

/**
 * An open entry of the VRAT access list for another person; pass ended_at, ended_by and end_reason
 * for an ended one, awaits_confirmation and may_confirm for a manager's own entry (#518).
 */
export function makeVratAccess(overrides: Partial<VratAccess> = {}): VratAccess {
  const n = next()
  return {
    public_id: uuid(n),
    workplace: '00000000-0000-4000-8000-0000000000a1',
    workplace_name: 'Main workplace',
    username: `member-${n}`,
    first_name: '',
    last_name: '',
    granted_at: '2026-10-01T10:00:00Z',
    granted_by: 'alice',
    reason: 'works with the VRAT strains',
    ended_at: null,
    ended_by: null,
    end_reason: '',
    person_name: '',
    granted_by_name: '',
    ended_by_name: '',
    awaits_confirmation: false,
    confirmed_by: null,
    confirmed_at: null,
    may_confirm: false,
    ...overrides,
  }
}

export type Training = Schemas['TrainingOutput']

/**
 * A VRAT security training of today a year ago and counting; pass withdrawn_at to withdraw it,
 * awaits_confirmation and may_confirm for a manager's own record (#518).
 */
export function makeTraining(overrides: Partial<Training> = {}): Training {
  const n = next()
  return {
    public_id: uuid(n),
    username: `member-${n}`,
    person_name: `Test member-${n}`,
    kind: 'vrat_security',
    trained_on: '2026-12-01',
    valid_until: '2027-12-01',
    topic: 'Security against misuse, loss and theft',
    trainer: 'Jana',
    recorded_by: 'alice',
    recorded_by_name: 'Alice Manager',
    created_at: '2026-12-01T10:00:00Z',
    withdrawn_at: null,
    withdrawn_by_name: '',
    withdraw_reason: '',
    awaits_confirmation: false,
    confirmed_by: null,
    confirmed_at: null,
    may_confirm: false,
    ...overrides,
  }
}

export type BoxGrid = Schemas['BoxGridOutput']
export type BoxPosition = Schemas['BoxPosition']
export type BoxVial = Schemas['BoxVial']

/** An available vial of MYC 42 (Testella exempli, an invented taxon) in a box. */
export function makeBoxVial(overrides: Partial<BoxVial> = {}): BoxVial {
  const n = next()
  return {
    public_id: uuid(n),
    label: `MYC 42 / 1 / ${n}`,
    status: 'available',
    barcode: null,
    strain: uuid(9001),
    accession_number: 'MYC 42',
    taxon_name: 'Testella exempli',
    ...overrides,
  }
}

/** A taken position by its label ("B3"). 'masked' is what the API sends for a regulated strain: no vial. */
export function makePosition(label: string, vial: BoxVial | 'masked'): BoxPosition {
  const row = (label.codePointAt(0) ?? 64) - 64
  const col = Number(label.slice(1))
  return vial === 'masked' ? { row, col, label, masked: true, vial: null } : { row, col, label, masked: false, vial }
}

export function makeBoxGrid(overrides: Partial<BoxGrid> = {}): BoxGrid {
  const n = next()
  return { public_id: uuid(n), name: 'Box 1', rows: 9, cols: 9, positions: [], ...overrides }
}

// Distribution (#18). Invented institutions and people at example.org.
type RequestRow = components['schemas']['RequestListOutput']
type RequestDetail = components['schemas']['RequestDetailOutput']
type RequestLine = components['schemas']['LineOutput']
type Requester = components['schemas']['RequesterOutput']
type Permit = components['schemas']['PermitOutput']
type Finding = components['schemas']['Finding']
type Acceptance = components['schemas']['AcceptanceOutput']
type DepositorAnswer = components['schemas']['DepositorAnswerOutput']
type Shipment = components['schemas']['ShipmentOutput']
type ShipmentDocument = components['schemas']['ShipmentDocument']
type Preparation = components['schemas']['PreparationOutput']

export function makeRequestRow(overrides: Partial<RequestRow> = {}): RequestRow {
  const n = next()
  const at = new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString()
  return {
    public_id: uuid(n),
    number: `2026/${n}`,
    requester: { public_id: uuid(n + 1000), institution: 'Example Institute of Microbiology', country: 'CZ' },
    destination_country: 'CZ',
    use: 'research_noncommercial',
    status: 'submitted',
    line_count: 1,
    vial_count: 2,
    regulated: false,
    created_at: at,
    decided_at: null,
    ...overrides,
  }
}

export function makeRequestLine(overrides: Partial<RequestLine> = {}): RequestLine {
  const n = next()
  return {
    public_id: uuid(n),
    strain: { public_id: uuid(n + 2000), accession_number: `MYC ${n}`, taxon: 'Testella exempli', risk_group: 1 },
    quantity: 2,
    terms_version: 1,
    mta: { public_id: uuid(n + 3000), code: 'STD', version: 1, title: 'Standard MTA' },
    reserved: [],
    shipped: [],
    permits: [],
    on_request: false,
    depositor_answer: null,
    ...overrides,
  }
}

export function makeDepositorAnswer(overrides: Partial<DepositorAnswer> = {}): DepositorAnswer {
  const n = next()
  return {
    public_id: uuid(n),
    agreed: true,
    answered_on: '2026-10-27',
    note: 'The depositor’s e-mail of the same day.',
    document: null,
    recorded_by: 'curator',
    recorded_at: new Date(Date.UTC(2026, 9, 27, 9, 0, n)).toISOString(),
    ...overrides,
  }
}

export function makeFinding(overrides: Partial<Finding> = {}): Finding {
  return { code: 'mta_not_accepted', severity: 'block', sentence: 'MYC 1: no acceptance of MTA STD version 1 is recorded.', line: null, ...overrides }
}

export function makeAcceptance(overrides: Partial<Acceptance> = {}): Acceptance {
  const n = next()
  return {
    public_id: uuid(n),
    mta: { public_id: uuid(n + 3000), code: 'STD', version: 1, title: 'Standard MTA' },
    signer_name: 'Karel Podpisový',
    signer_role: 'head_of_institution',
    authorised_signatory: true,
    accepted_on: '2026-10-02',
    document: null,
    created_at: new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString(),
    ...overrides,
  }
}

export function makeRequest(overrides: Partial<RequestDetail> = {}): RequestDetail {
  const row = makeRequestRow()
  return {
    ...row,
    end_use: 'Teaching of antibiotic testing.',
    containment_level: 2,
    submitted_by: 'curator',
    decided_by: null,
    decision_reason: '',
    cancelled_by: null,
    cancelled_at: null,
    cancel_reason: '',
    lines: [makeRequestLine()],
    acceptances: [],
    findings: [],
    shipment: null,
    preparations: [],
    border_notices: [],
    border_due: [],
    ...overrides,
  }
}

export function makeShipment(overrides: Partial<Shipment> = {}): Shipment {
  const n = next()
  const at = new Date(Date.UTC(2026, 9, 22, 8, 0, n)).toISOString()
  return {
    public_id: uuid(n),
    transport_class: 'not_subject',
    classification_basis: 'exempt_non_pathogenic',
    basis_note: '',
    classified_by: 'curator',
    classified_at: at,
    packing_instruction: 'triple_packaging',
    coolant: '',
    coolant_kg: null,
    responsible_name: 'Jan Odpovědný',
    responsible_phone: '+420 555 000 111',
    carrier: 'Example Courier',
    tracking_number: 'EX123456789CZ',
    shipped_by: 'curator',
    shipped_at: at,
    preparation: null,
    documents: [],
    ...overrides,
  }
}

export function makeShipmentDocument(overrides: Partial<ShipmentDocument> = {}): ShipmentDocument {
  const n = next()
  return {
    public_id: uuid(n),
    kind: 'delivery_note',
    strain: null,
    text_sha256: '3f'.repeat(32),
    created_at: new Date(Date.UTC(2026, 9, 22, 8, 0, n)).toISOString(),
    request: uuid(n + 1000),
    request_number: '2026/7',
    shipment: uuid(n + 2000),
    text: 'DELIVERY NOTE\n',
    ...overrides,
  }
}

export function makePreparation(overrides: Partial<Preparation> = {}): Preparation {
  const n = next()
  return {
    public_id: uuid(n),
    transport_class: 'not_subject',
    classification_basis: 'exempt_non_pathogenic',
    basis_note: '',
    packing_instruction: 'triple_packaging',
    coolant: '',
    coolant_kg: null,
    responsible_name: 'Jan Odpovědný',
    responsible_phone: '+420 555 000 111',
    carrier: 'Example Courier',
    tracking_number: 'EX123456789CZ',
    prepared_by: 'curator',
    prepared_at: new Date(Date.UTC(2026, 9, 21, 8, 0, n)).toISOString(),
    withdrawn_by: null,
    withdrawn_at: null,
    withdraw_reason: '',
    carrier_informed_on: null,
    carrier_information: '',
    confirm_refusal: null,
    ...overrides,
  }
}

export function makePermit(overrides: Partial<Permit> = {}): Permit {
  const n = next()
  const at = new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString()
  return {
    public_id: uuid(n),
    requester: uuid(n + 1000),
    kind: 'sujb_rat_notice',
    issuer: 'SÚJB',
    issuer_country: 'CZ',
    reference: `DEV/${n} (invented example)`,
    valid_from: '2026-01-01',
    expires_on: null,
    covers: '',
    quantity_allowed: null,
    sendings_allowed: null,
    endorsement_reference: '',
    endorsed_on: null,
    gmo_category: null,
    risk_group: null,
    document: { public_id: uuid(n + 4000), content_type: 'application/pdf', size_bytes: 40, sha256: '0'.repeat(64), created_at: at },
    ended_on: null,
    end_reason: '',
    valid_today: true,
    created_at: at,
    ...overrides,
  }
}

export function makeRequester(overrides: Partial<Requester> = {}): Requester {
  const n = next()
  return {
    public_id: uuid(n),
    institution: `Example Institute ${n}`,
    legal_form: 'legal_person',
    registration_number: '',
    seat: '',
    country: 'CZ',
    lab_evidence: 'The department page lists a microbiology laboratory.',
    lab_confirmed_on: '2026-10-01',
    name: 'Petra Ukázková',
    email: 'petra@example.org',
    postal_address: 'Testovací 5, Brno',
    erased: false,
    permits: [],
    created_at: new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString(),
    ...overrides,
  }
}

// Home (#69)
export type Overview = components['schemas']['Overview']
export type WaitingGroup = components['schemas']['WaitingGroup']
export type WaitingItem = components['schemas']['WaitingItem']
export type MyLab = components['schemas']['MyLab']
export type ActivityLine = components['schemas']['ActivityLine']

export function makeWaitingItem(overrides: Partial<WaitingItem> = {}): WaitingItem {
  const n = next()
  return {
    lab: uuid(1000 + n),
    subject: `Testella exempli W${n}`,
    reason: 'Received, not checked yet',
    since: '2026-10-05',
    due: null,
    target: 'deposit',
    target_id: uuid(n),
    needs_manager: false,
    vial: null,
    ...overrides,
  }
}

export function makeWaitingGroup(overrides: Partial<WaitingGroup> = {}): WaitingGroup {
  const items = overrides.items ?? [makeWaitingItem()]
  return { kind: 'deposit_received', total: items.length, items, ...overrides }
}

export function makeMyLab(overrides: Partial<MyLab> = {}): MyLab {
  const n = next()
  return {
    public_id: uuid(n),
    name: `Lab ${n}`,
    code: `L${n}`,
    role: 'viewer',
    strains: 0,
    batches: { pending_check: 0, released: 0, on_hold: 0, exhausted: 0 },
    vials_available: 0,
    vials: null,
    free_positions: 0,
    open_requests: 0,
    requests_to_decide: null,
    deposits_to_check: null,
    actions: [],
    ...overrides,
  }
}

export function makeOverview(overrides: Partial<Overview> = {}): Overview {
  return { waiting: [], labs: [], ...overrides }
}

export type HistoryLine = Schemas['HistoryLine']

/** A line of a strain's history (#19): a line of Home's activity without the lab. */
export function makeHistoryLine(overrides: Partial<HistoryLine> = {}): HistoryLine {
  const n = next()
  return {
    occurred_at: new Date(Date.UTC(2026, 9, 23, 8, 0, n)).toISOString(),
    actor: `user:${uuid(2000 + n)}`,
    summary: `preserved MYC 42 batch ${n}`,
    target: 'strain',
    target_id: uuid(n),
    ...overrides,
  }
}

export function makeActivityLine(overrides: Partial<ActivityLine> = {}): ActivityLine {
  const n = next()
  return {
    occurred_at: new Date(Date.UTC(2026, 9, 23, 8, 0, n)).toISOString(),
    lab: uuid(1000 + n),
    lab_code: 'MYC',
    actor: `user:${uuid(2000 + n)}`,
    summary: `accessioned MYC ${n}`,
    target: 'strain',
    target_id: uuid(n),
    ...overrides,
  }
}

// The top bar's search (#76)
export type SearchHit = Schemas['SearchHit']
export type SearchGroup = Schemas['SearchGroup']

export const SEARCH_LAB = '00000000-0000-4000-8000-0000000000ba'

/** A strain hit of the lab SEARCH_LAB (BAC); a vial adds its strain and place. */
export function makeSearchHit(overrides: Partial<SearchHit> = {}): SearchHit {
  const n = next()
  return {
    public_id: uuid(n),
    lab: SEARCH_LAB,
    lab_code: 'BAC',
    identifier: `BAC ${n}`,
    title: 'Bacillus subtilis',
    detail: '',
    status: 'active',
    exact: false,
    strain: null,
    location: null,
    location_masked: false,
    ...overrides,
  }
}

/** A group of hits; the total and the lab's total count them unless given. */
export function makeSearchGroup(overrides: Partial<SearchGroup> = {}): SearchGroup {
  const hits = overrides.hits ?? [makeSearchHit()]
  const total = overrides.total ?? hits.length
  return { kind: 'strain', total, labs: [{ lab: SEARCH_LAB, lab_code: 'BAC', total }], hits, ...overrides }
}

export type Reveal = Schemas['RevealLogEntry']

/** A reveal in the lab's log (#83): who, which vial and when, never where. */
export function makeReveal(overrides: Partial<Reveal> = {}): Reveal {
  const n = next()
  return {
    occurred_at: '2026-10-20T08:00:00Z',
    person: { public_id: uuid(n + 1000), username: `holder-${n}`, first_name: '', last_name: '', erased: false },
    vial: uuid(n),
    vial_label: `MYC ${n} / 1 / 1`,
    strain: uuid(n + 2000),
    accession_number: `MYC ${n}`,
    ...overrides,
  }
}

export type ListMatch = Schemas['ListMatchOutput']

/**
 * An entry of an official list that matches a strain's taxon (#169). The organism, the entry
 * code and the act are invented, so no test states a legal fact about a real organism.
 */
export function makeListMatch(overrides: Partial<ListMatch> = {}): ListMatch {
  const n = next()
  return {
    public_id: uuid(n),
    list: 'eu-2021-821-annex-i',
    list_title: 'Regulation (EU) 2021/821, Annex I',
    act: '2021/821',
    version: '32025R2003',
    version_date: '2025-09-08',
    code: '1C351.c.99',
    name: 'Mockia fictiva',
    kind: 'organism',
    restriction_kind: 'dual_use',
    suggests_act: '(EU) 2025/2003',
    risk_group: null,
    match_name: 'mockia fictiva',
    match_scope: 'exact',
    through_synonym: '',
    ...overrides,
  }
}

export type StrainDisagreement = Schemas['ListDisagreementOutput']

/** A strain the lists name a restriction for that it does not carry (#169). */
export function makeStrainDisagreement(overrides: Partial<StrainDisagreement> = {}): StrainDisagreement {
  return {
    strain: makeStrainRow(),
    findings: [{ disagreement: 'restriction_missing', restriction_kind: 'dual_use', entry: makeListMatch(), accepted_because: '' }],
    ...overrides,
  }
}

export type LabPermit = Schemas['LabPermitOutput']

export type LabPermitAgent = LabPermit['agents'][number]

/** An agent a permit covers (#170): the list entry of Brucella abortus, ten ampoules at one time. */
export function makePermitAgent(overrides: Partial<LabPermitAgent> = {}): LabPermitAgent {
  return {
    entry_code: 'annex-1 I.II 2',
    entry_name: 'Brucella abortus;',
    quantity: '10',
    unit: 'ampoule',
    unit_label: 'ampule',
    counted: true,
    ...overrides,
  }
}

/** A valid SÚJB permit of the lab with an invented reference, no expiry stated, covering one agent. */
export function makeLabPermit(overrides: Partial<LabPermit> = {}): LabPermit {
  const n = next()
  return {
    public_id: uuid(n),
    kind: 'cz_vrat',
    kind_label: 'Permit to handle highly risky agents (VRAT)',
    issuer: 'sujb',
    issuer_label: 'SÚJB',
    permit_reference: `DEV/VRAT/${n}`,
    valid_from: '2026-01-01',
    expires_on: null,
    ended_on: null,
    end_reason: '',
    destruction_method: '',
    standing: 'valid',
    last_valid_day: null,
    days_left: null,
    agents: [makePermitAgent()],
    ...overrides,
  }
}

export type Medium = Schemas['MediumOutput']
export type Growth = Schemas['GrowthOutput']

/** A lab's medium (#79), active unless retired_at is given. */
export function makeMedium(overrides: Partial<Medium> = {}): Medium {
  const n = next()
  return {
    public_id: uuid(n),
    name: `Medium ${n}`,
    composition_reference: '',
    retired_at: null,
    created_at: new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString(),
    ...overrides,
  }
}

/** The conditions of a strain or passage with none recorded. */
export const noGrowth = (): Growth => ({ medium: null, temperature_low_c: null, temperature_high_c: null, atmosphere: '' })

export const mediumBrief = (medium: Medium) => ({
  public_id: medium.public_id,
  name: medium.name,
  composition_reference: medium.composition_reference,
  retired_at: medium.retired_at,
})

export type Destruction = Schemas['DestructionOutput']

/** A destruction record of a strain without restrictions (#160): two vials autoclaved, done at recording. */
export function makeDestruction(overrides: Partial<Destruction> = {}): Destruction {
  const n = next()
  return {
    public_id: uuid(n),
    number: `2026/${n}`,
    strain: uuid(n + 3000),
    destroyed_on: '2026-10-05',
    method: 'autoclave',
    method_detail: '',
    verification: '',
    contractor: '',
    handover_document: '',
    inactivated_in_lab: true,
    run: '',
    reason: 'Contaminated.',
    witness: null,
    permit_reference: null,
    recorded_by: 'tech',
    recorded_at: '2026-10-05T09:00:00Z',
    confirmed_by: null,
    confirmed_at: null,
    completed_at: '2026-10-05T09:00:00Z',
    awaits_confirmation: false,
    status: 'valid',
    error_reason: '',
    entered_in_error_by: null,
    entered_in_error_at: null,
    vials: [
      { public_id: uuid(n + 4000), label: 'MYC 42 / 1 / 1' },
      { public_id: uuid(n + 4001), label: 'MYC 42 / 1 / 2' },
    ],
    recorded_by_name: '',
    witness_name: '',
    confirmed_by_name: '',
    entered_in_error_by_name: '',
    ...overrides,
  }
}

export type RegisterSheetRow = Schemas['RegisterSheetOutput']
export type RegisterLineRow = Schemas['RegisterLineOutput']

/** A VRAT sheet in ampule with its workplace, every line signed unless `unsigned` says otherwise. */
export function makeRegisterSheet(overrides: Partial<RegisterSheetRow> = {}): RegisterSheetRow {
  const n = next()
  return {
    public_id: uuid(n),
    book: 'cz_vrat',
    agent_key: 'annex-1:I.II 2',
    agent_name: 'Fictivibrio exempli (invented)',
    ordinal: 1,
    unit: 'ampoule',
    unit_label: 'ampule',
    counted: true,
    workplace: 'BSL-3 suite',
    workplace_location: 'Example Street 1',
    unsigned: 0,
    last_number: 2,
    stock: '2.000',
    opening_signed: true,
    can_sign: false,
    closed_at: null,
    created_at: '2026-11-30T09:00:00Z',
    ...overrides,
  }
}

export function makeRegisterLine(overrides: Partial<RegisterLineRow> = {}): RegisterLineRow {
  const n = next()
  return {
    public_id: uuid(n),
    sheet: uuid(1),
    number: 1,
    kind: 'opening',
    entered_on: '2026-11-30',
    received: null,
    issued: null,
    stock: '0.000',
    vials: 0,
    counterparty: '',
    document: '',
    note: 'Opening stock',
    corrects: null,
    written_by: 'e2e-technician',
    signed_by: null,
    signed_at: null,
    written_by_name: '',
    signed_by_name: '',
    ...overrides,
  }
}

export type RegisterBookRow = Schemas['RegisterBookOutput']

/** An open VRAT book with one sheet and an empty opening page (#355). */
export function makeRegisterBook(overrides: Partial<RegisterBookRow> = {}): RegisterBookRow {
  const n = next()
  return {
    public_id: uuid(n),
    book: 'cz_vrat',
    number: 1,
    workplace: 'BSL-3 suite',
    workplace_location: 'Example Street 1',
    holder_name: '',
    holder_seat: '',
    holder_ico: '',
    records_from: null,
    statutory_name: '',
    statutory_address: '',
    statutory_signed_at: null,
    recorded_by_name: '',
    keepers: [],
    sheets: [{ public_id: uuid(n + 1000), ordinal: 1, agent_name: 'Fictivibrio exempli (invented)', unit_label: 'ampule', closed_at: null }],
    sheet_count: 1,
    unsigned: 0,
    opening_complete: false,
    closed_on: null,
    close_reason: '',
    last_record_on: null,
    closed_by_name: '',
    keep_until: null,
    handed_over_on: null,
    handover_reference: '',
    handed_over_by_name: '',
    handover_due: false,
    can_sign: false,
    signed_by_reader: false,
    can_sign_statutory: false,
    created_at: '2026-11-30T09:00:00Z',
    ...overrides,
  }
}

type GmoDiaryRow = components['schemas']['GmoDiaryOutput']
type GmoDiaryEntryRow = components['schemas']['GmoDiaryEntryOutput']

export function makeGmoDiary(overrides: Partial<GmoDiaryRow> = {}): GmoDiaryRow {
  const n = next()
  return {
    public_id: uuid(n),
    authorisation: uuid(n + 1000),
    reference: 'MZP/2026/7',
    category: 2,
    workplace: 'BSL-2 suite',
    workplace_location: 'Example Street 1',
    description: 'Cloning in E. coli K-12 (invented).',
    described_by_name: 'Klára Klíčová',
    entry_count: 2,
    unsigned: 1,
    closed_on: null,
    final_report: '',
    assessment: '',
    closed_by_name: '',
    keep_until: null,
    can_sign: false,
    created_at: '2026-12-01T09:00:00Z',
    ...overrides,
  }
}

export function makeGmoDiaryEntry(overrides: Partial<GmoDiaryEntryRow> = {}): GmoDiaryEntryRow {
  const n = next()
  return {
    public_id: uuid(n),
    diary: uuid(1),
    number: 1,
    kind: 'movement',
    entered_on: '2026-12-01',
    text: 'Accessioned as MYC 1',
    result: '',
    reason: '',
    occurred_on: null,
    strain: 'MYC 1',
    gmo: 'E. coli K-12 pUC19 (invented)',
    vials: 0,
    received: true,
    corrects: null,
    decided_by_name: '',
    written_by_name: 'Tomáš Vzorový',
    signed_by_name: '',
    signed_at: null,
    ...overrides,
  }
}
