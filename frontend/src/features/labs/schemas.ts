import { z } from 'zod'
import type { components } from '@/api/schema'
export type { PageParams } from '@/lib/paging'

export type Lab = components['schemas']['LabOutput']
export type Member = components['schemas']['MemberOutput']
export type Role = components['schemas']['Role']

/** Lowest first, as on the server (cultures/labs/permissions.py, ADR 0006). */
export const ROLES = ['viewer', 'technician', 'curator', 'manager'] as const satisfies readonly Role[]
export const ROLE_LABELS: Record<Role, string> = {
  viewer: 'Viewer',
  technician: 'Technician',
  curator: 'Curator',
  manager: 'Manager',
}

/** Only managers manage members. The server decides; this only hides what it would refuse. */
export const canManageMembers = (role: Role | undefined): boolean => role === 'manager'

/** The own role and every role below it: the ceiling of a grant (may_grant on the server). */
export const rolesUpTo = (own: Role): Role[] => ROLES.slice(0, ROLES.indexOf(own) + 1)

/** The roles a member manager may grant: up to their own, never above. */
export const grantableRoles = (own: Role): Role[] => (canManageMembers(own) ? rolesUpTo(own) : [])

export const roleOptions = (roles: readonly Role[]) => roles.map((value) => ({ value, label: ROLE_LABELS[value] }))

/** Add a member: an existing active user by username, with a role. Limits mirror the backend. */
export const addMemberSchema = z.object({
  username: z.string().trim().min(1, 'Enter a username').max(150, 'Use at most 150 characters'),
  role: z.enum(ROLES, 'Choose a role'),
})
export type AddMemberInput = z.output<typeof addMemberSchema>

export const changeRoleSchema = z.object({ role: z.enum(ROLES, 'Choose a role') })
export type ChangeRoleInput = z.output<typeof changeRoleSchema>

export type LocationGrant = components['schemas']['LocationGrantOutput']

/** A grant or a revocation of the regulated locations: always with a reason (ADR 0009). */
export const locationGrantSchema = z.object({ reason: z.string().trim().min(1, 'Say why').max(2000, 'Use at most 2000 characters') })
export type LocationGrantInput = z.input<typeof locationGrantSchema>

/** An entry of the lab's VRAT access list (act 281/2002 Sb., § 14a(4)): open while `ended_at` is null. */
export type VratAccess = components['schemas']['VratAccessOutput']

/** Put a member on the VRAT access list of a workplace (#329): by username, with a reason. Limits mirror the backend. */
export const vratAccessSchema = z.object({
  username: z.string().trim().min(1, 'Enter a username').max(150, 'Use at most 150 characters'),
  workplace: z.string().min(1, 'Choose a workplace'),
  reason: z.string().trim().min(1, 'Say why').max(2000, 'Use at most 2000 characters'),
})
export type VratAccessInput = z.input<typeof vratAccessSchema>

/** Who ended an entry by the name kept on it (#351), their username when none was recorded, or the
 *  system when nobody signed in (a command deactivated the account). */
export const endedBy = (entry: VratAccess): string => entry.ended_by_name || entry.ended_by || 'the system'

/** Who put a person on the list, by the name kept on the entry (#351), else their username. */
export const grantedBy = (entry: VratAccess): string => entry.granted_by_name || entry.granted_by

/** The name of a person on the list as the entry keeps it (#351): it outlasts an erasure. Empty
 *  for an entry made before #351 whose person had no name recorded. */
export const personName = (entry: Pick<VratAccess, 'person_name'>): string => entry.person_name

/** A workplace of the lab, each with its own VRAT access list (#329). */
export type Workplace = components['schemas']['Workplace']

/** A training a person of the lab took (#330); `valid_until` is the last Czech day it counts. */
export type Training = components['schemas']['TrainingOutput']
export type TrainingKind = components['schemas']['TrainingKind']
export type TrainingBody = components['schemas']['TrainingInputRequest']

export const TRAINING_KINDS: Record<TrainingKind, string> = {
  vrat_security: 'Security of highly risky agents (VRAT)',
  rat_security: 'Security of risky agents (RAT)',
  gmo: 'Contained use of GMOs',
  other: 'Other',
}

/** Record a training: who, about what, when, and who trained. Limits mirror the backend. */
export const trainingSchema = z.object({
  username: z.string().trim().min(1, 'Enter a username').max(150, 'Use at most 150 characters'),
  kind: z.enum(['vrat_security', 'rat_security', 'gmo', 'other']),
  trained_on: z.iso.date('Enter a date as YYYY-MM-DD'),
  topic: z.string().trim().min(1, 'Say what the training covered').max(2000, 'Use at most 2000 characters'),
  trainer: z.string().trim().min(1, 'Name who trained').max(300, 'Use at most 300 characters'),
})
export type TrainingInput = z.input<typeof trainingSchema>
