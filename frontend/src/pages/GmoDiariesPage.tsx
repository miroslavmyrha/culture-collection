import { getRouteApi } from '@tanstack/react-router'
import { PageTitle, Typography } from '@/components/ui'
import { GmoDiaries } from '@/features/gmo-diary/components/GmoDiaries'
import { LabGate } from '@/features/labs/components/LabGate'

const route = getRouteApi('/_authenticated/labs/$labId/gmo-diaries')

export function GmoDiariesPage() {
  const { labId } = route.useParams()
  return (
    <section>
      <LabGate labId={labId}>
        {(lab) => (
          <>
            <PageTitle>{`GMO diaries of ${lab.name}`}</PageTitle>
            <Typography component="h1" variant="h4" gutterBottom sx={{ overflowWrap: 'anywhere' }}>
              GMO diaries of {lab.name}
            </Typography>
            <Typography sx={{ mb: 2 }}>
              The operating diary of each authorisation for contained use of GMOs: an entry for every movement of its GMOs, written as they move, and the
              inspections, incidents, deviations and data people write. A register keeper signs each entry.
            </Typography>
            <GmoDiaries labId={labId} />
          </>
        )}
      </LabGate>
    </section>
  )
}
