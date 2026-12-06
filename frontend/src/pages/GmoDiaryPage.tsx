import { getRouteApi } from '@tanstack/react-router'
import { Link, PageTitle, Typography } from '@/components/ui'
import { GmoDiaryView } from '@/features/gmo-diary/components/GmoDiaryView'
import { LabGate } from '@/features/labs/components/LabGate'

const route = getRouteApi('/_authenticated/labs/$labId/gmo-diaries/$diaryId')

export function GmoDiaryPage() {
  const { labId, diaryId } = route.useParams()
  return (
    <section>
      <LabGate labId={labId}>
        {(lab) => (
          <>
            <PageTitle>{`GMO diary | ${lab.name}`}</PageTitle>
            <Typography component="h1" variant="h4" gutterBottom sx={{ overflowWrap: 'anywhere' }}>
              GMO diary of {lab.name}
            </Typography>
            <Typography sx={{ mb: 2, displayPrint: 'none' }}>
              <Link to="/labs/$labId/gmo-diaries" params={{ labId }}>
                All GMO diaries
              </Link>
            </Typography>
            <GmoDiaryView labId={labId} diaryId={diaryId} />
          </>
        )}
      </LabGate>
    </section>
  )
}
