import { getRouteApi } from '@tanstack/react-router'
import { Link, PageTitle, Typography } from '@/components/ui'
import { LabGate } from '@/features/labs/components/LabGate'
import { RegisterSheetView } from '@/features/register/components/RegisterSheetView'

const route = getRouteApi('/_authenticated/labs/$labId/register/$sheetId')

export function RegisterSheetPage() {
  const { labId, sheetId } = route.useParams()
  return (
    <section>
      <LabGate labId={labId}>
        {(lab) => (
          <>
            <PageTitle>{`Register sheet | ${lab.name}`}</PageTitle>
            <Typography component="h1" variant="h4" gutterBottom sx={{ overflowWrap: 'anywhere' }}>
              Register sheet of {lab.name}
            </Typography>
            <Typography sx={{ mb: 2 }}>
              <Link to="/labs/$labId/register" params={{ labId }}>
                All sheets of the register
              </Link>
            </Typography>
            <RegisterSheetView labId={labId} sheetId={sheetId} />
          </>
        )}
      </LabGate>
    </section>
  )
}
