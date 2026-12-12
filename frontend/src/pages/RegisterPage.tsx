import { getRouteApi } from '@tanstack/react-router'
import { PageTitle, Typography } from '@/components/ui'
import { LabGate } from '@/features/labs/components/LabGate'
import { RegisterBooks } from '@/features/register/components/RegisterBooks'
import { RegisterSheets } from '@/features/register/components/RegisterSheets'

const route = getRouteApi('/_authenticated/labs/$labId/register')

export function RegisterPage() {
  const { labId } = route.useParams()
  return (
    <section>
      <LabGate labId={labId}>
        {(lab) => (
          <>
            <PageTitle>{`Register of ${lab.name}`}</PageTitle>
            <Typography component="h1" variant="h4" gutterBottom sx={{ overflowWrap: 'anywhere' }}>
              Register of {lab.name}
            </Typography>
            <Typography sx={{ mb: 2 }}>
              The lab&apos;s register of highly risky (VRAT) and risky (RAT) agents: a sheet per agent and workplace, a line for every movement of its vials,
              written as they move. A register keeper signs each line. Curators, managers and the keepers read it.
            </Typography>
            <Typography component="h2" variant="h5" gutterBottom>
              Books
            </Typography>
            <RegisterBooks labId={labId} />
            <Typography component="h2" variant="h5" gutterBottom>
              Sheets
            </Typography>
            <RegisterSheets labId={labId} />
          </>
        )}
      </LabGate>
    </section>
  )
}
