import { PageTitle, Typography } from '@/components/ui'
import { canManageMembers, grantableRoles, type PageParams, ROLE_LABELS } from '../schemas'
import { AddMemberForm } from './AddMemberForm'
import { FactorResets } from './FactorResets'
import { LabGate } from './LabGate'
import { MemberTable } from './MemberTable'
import { Trainings } from './Trainings'
import { VratAccessList } from './VratAccessList'

type Props = { labId: string; params: PageParams; onOffsetChange: (offset: number) => void }

/** One lab: its name, my role, its strains and storage, its members, and for managers the controls to manage them and the VRAT access list. */
export function LabDetail({ labId, params, onOffsetChange }: Props) {
  return (
    <LabGate labId={labId}>
      {({ name, code, my_role: role }) => {
        const grantable = grantableRoles(role)
        return (
          <>
            <PageTitle>{name}</PageTitle>
            <Typography component="h1" variant="h4" gutterBottom>
              {name}
            </Typography>
            <Typography sx={{ mb: 3 }}>
              Code {code}. Your role: {ROLE_LABELS[role]}.
            </Typography>
            <MemberTable labId={labId} labName={name} grantable={grantable} params={params} onOffsetChange={onOffsetChange} />
            {grantable.length > 0 && <AddMemberForm labId={labId} roles={grantable} />}
            {canManageMembers(role) && <VratAccessList labId={labId} />}
            {canManageMembers(role) && <Trainings labId={labId} />}
            {canManageMembers(role) && <FactorResets labId={labId} />}
          </>
        )
      }}
    </LabGate>
  )
}
