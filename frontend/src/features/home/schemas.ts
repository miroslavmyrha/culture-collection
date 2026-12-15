import type { components } from '@/api/schema'

export type Overview = components['schemas']['Overview']
export type WaitingGroup = components['schemas']['WaitingGroup']
export type WaitingItem = components['schemas']['WaitingItem']
export type MyLab = components['schemas']['MyLab']
export type ActivityLine = components['schemas']['ActivityLine']
export type Kind = WaitingGroup['kind']
export type Action = MyLab['actions'][number]
export type Role = MyLab['role']
export { actorLabel, moment } from '@/lib/activity'

/** The heading of each group on Home, in the server's order (overview/selectors.py, Kind). */
export const KIND_TITLES: Record<Kind, string> = {
  loss_to_report: 'Losses to report to the police',
  escape_to_notify: 'Escapes to notify to SÚJB or ÚKZÚZ',
  border_notice_owed: 'Border crossings to notify to SÚJB',
  quarantine_end_to_notify: 'Ends of the quarantine activity to notify to ÚKZÚZ',
  deposit_received: 'Deposits received',
  deposit_checking: 'Deposits in checking',
  batch_checks_missing: 'Batches waiting for their checks',
  batch_to_release: 'Batches to release',
  batch_on_hold: 'Batches on hold',
  request_to_decide: 'Requests to decide',
  shipment_to_confirm: 'Shipments to confirm',
  request_to_ship: 'Requests to ship',
  recipient_permit_expiring: 'Recipient permits expiring',
  lab_permit_expiring: 'Lab permits expiring',
  lab_permit_agents_missing: 'Lab permits without their agents',
  vials_under_ended_permit: 'Vials held after their permit ended',
  rat_without_notice: 'RAT held without a notice to SÚJB',
  health_notice_missing: 'Risk group 2 to 4 held without a notice to the public health authority',
  gmo_without_authorisation: 'GMO held without an authorisation for contained use',
  gmo_permit_expiring: 'GMO permits near their last day',
  diagnostic_culture_due: 'Diagnostic cultures at the end of their 30 days',
  vials_to_destroy: 'Vials to destroy',
  destruction_to_confirm: 'Destructions to confirm',
  register_to_sign: 'Register lines to sign',
  register_book_to_complete: 'Register books whose opening page waits',
  register_book_to_hand_over: 'Register books to hand over to SÚJB',
  register_book_statutory_to_sign: 'Register books to sign for the statutory body',
  gmo_diary_to_sign: 'GMO diaries to sign or describe',
  gmo_handler_without_name: 'Members who handle GMO without a name on record',
  vrat_training_runs_out: 'VRAT security trainings running out',
  vrat_access_stopped: 'VRAT access that stopped counting',
  gmo_final_report_due: 'GMO final reports to send to the ministry',
  gmo_training_runs_out: 'GMO trainings running out',
  gmo_work_stopped: 'Members whose GMO work stopped without a training',
  rat_training_runs_out: 'RAT security trainings running out',
  rat_work_stopped: 'Members whose RAT work stopped without a training',
}

export const ACTION_LABELS: Record<Action, string> = {
  receive_deposit: 'Receive a deposit',
  record_check: 'Record a check',
  find_vial: 'Find a vial',
  enter_request: 'Enter a request',
}
export const ACTIONS = ['receive_deposit', 'record_check', 'find_vial', 'enter_request'] as const satisfies readonly Action[]

export const ROLE_LABELS: Record<Role, string> = { viewer: 'Viewer', technician: 'Technician', curator: 'Curator', manager: 'Manager' }

/** How many of each batch status, the ones there are: "1 pending check, 3 released". */
export function batchSummary(batches: MyLab['batches']): string {
  const parts = [
    [batches.pending_check, 'pending check'],
    [batches.on_hold, 'on hold'],
    [batches.released, 'released'],
    [batches.exhausted, 'exhausted'],
  ] as const
  const shown = parts.filter(([count]) => count > 0).map(([count, label]) => `${count} ${label}`)
  return shown.length ? shown.join(', ') : 'None'
}

/** The vial states and their words on Home, in the order of a vial's life (the same words as the vials feature, app/search-labels.test.ts). */
export const VIAL_STATE_WORDS = [
  ['available', 'available'],
  ['reserved', 'reserved'],
  ['quarantined', 'quarantined'],
  ['to_destroy', 'to destroy'],
  ['consumed', 'consumed'],
  ['distributed', 'distributed'],
  ['lost', 'lost'],
  ['destroyed', 'destroyed'],
  ['entered_in_error', 'entered in error'],
] as const satisfies readonly (readonly [keyof NonNullable<MyLab['vials']>, string])[]

/** How many vials in each state, the states there are: "7 available, 1 reserved". */
export function vialSummary(vials: NonNullable<MyLab['vials']>): string {
  const shown = VIAL_STATE_WORDS.filter(([state]) => vials[state] > 0).map(([state, word]) => `${vials[state]} ${word}`)
  return shown.length ? shown.join(', ') : 'None'
}
