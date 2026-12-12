import { getRouteApi } from '@tanstack/react-router'
import { Link, PageTitle, Typography } from '@/components/ui'
import { LabGate } from '@/features/labs/components/LabGate'
import { RegisterBookView } from '@/features/register/components/RegisterBookView'

const route = getRouteApi('/_authenticated/labs/$labId/register/books/$bookId')

export function RegisterBookPage() {
  const { labId, bookId } = route.useParams()
  return (
    <section>
      <LabGate labId={labId}>
        {(lab) => (
          <>
            <PageTitle>{`Register book | ${lab.name}`}</PageTitle>
            <Typography component="h1" variant="h4" gutterBottom sx={{ overflowWrap: 'anywhere' }}>
              Register book of {lab.name}
            </Typography>
            <Typography sx={{ mb: 2 }}>
              <Link to="/labs/$labId/register" params={{ labId }}>
                The whole register
              </Link>
            </Typography>
            <RegisterBookView labId={labId} bookId={bookId} />
          </>
        )}
      </LabGate>
    </section>
  )
}
