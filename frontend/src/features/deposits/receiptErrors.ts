import { isApiError, readProblem } from '@/lib/api'
import { ENTRY_FIELDS, type StatedKind, type StatedRestriction } from './schemas'

/** #455: why a stated agent is not received, by the server's code and the agent's kind. */
const REFUSALS: Record<string, Record<StatedKind, string>> = {
  lab_authorisation_required: {
    cz_vrat: 'This lab holds no valid SÚJB permit for highly risky agents (VRAT). Staff record the permit; until then the material is not received.',
    quarantine_pest: 'This lab holds no valid ÚKZÚZ permit for quarantine pests. Staff record the permit; until then the material is not received.',
  },
  agent_not_covered: {
    cz_vrat:
      'No valid SÚJB permit of this lab covers this agent. A permit covers the agents staff recorded with it; until one covers this entry, the material is not received.',
    quarantine_pest:
      'No valid ÚKZÚZ permit of this lab covers this pest. A permit covers the pests staff recorded with it; until one covers this entry, the material is not received.',
  },
  agent_entry_required: {
    cz_vrat: 'Annex 1 of decree 474/2002 Sb. has no such entry. Enter it as the list writes it, for example annex-1 I.II 2.',
    quarantine_pest: 'Annex II of Regulation (EU) 2019/2072 has no such entry. Enter it as the list writes it, for example B.2.2.',
  },
  entry_of_another_kind: {
    cz_vrat: 'This entry lists a risky agent (RAT), not a VRAT. Enter an entry of Annex 1 of decree 474/2002 Sb.',
    quarantine_pest: 'This entry does not list a quarantine pest. Enter an entry of Annex II of Regulation (EU) 2019/2072.',
  },
}

/** The kind of the agent a refusal names (`stated_restrictions.1.reference`), and whether it is about the kind or its entry. */
function refusedAgent(body: unknown, stated: readonly StatedRestriction[]): { kind: StatedKind; about: string | undefined } | undefined {
  const attr = readProblem(body)?.errors?.find((e) => e.attr !== null)?.attr ?? ''
  const found = /^stated_restrictions\.(\d+)\.(kind|reference)$/.exec(attr)
  const kind = found ? stated[Number(found[1])]?.kind : undefined
  return kind && { kind, about: found?.[2] }
}

/** The field a refused statement belongs to and what it says there, or undefined for any other failure. */
export function statementRefusal(
  error: unknown,
  stated: readonly StatedRestriction[],
): { field: 'stated' | 'vrat_entry' | 'quarantine_entry'; message: string } | undefined {
  if (!isApiError(error) || error.code === undefined || !Object.hasOwn(REFUSALS, error.code)) return undefined
  const agent = refusedAgent(error.body, stated)
  const message = agent && REFUSALS[error.code]?.[agent.kind]
  return message ? { field: agent.about === 'kind' ? 'stated' : ENTRY_FIELDS[agent.kind], message } : undefined
}
