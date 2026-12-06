import { LoadError } from '@/components/LoadError'
import { StaleNotice } from '@/components/StaleNotice'
import { Link, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography } from '@/components/ui'
import { useDiaries } from '../api/queries'
import type { Diary } from '../schemas'

/**
 * The lab's GMO operating diaries (#183): one per authorisation for contained use, so per
 * workplace (decree 209/2004 Sb., § 8 odst. 3; act 78/2004 Sb., § 19 b)). A diary opens with the
 * first movement of a GMO its authorisation names.
 */
export function GmoDiaries({ labId }: { labId: string }) {
  const diaries = useDiaries(labId)
  if (diaries.data === undefined) {
    if (diaries.isPending) return <Typography>Loading the GMO diaries…</Typography>
    return <LoadError what="the GMO diaries" error={diaries.error} onRetry={() => void diaries.refetch()} />
  }
  const rows = diaries.data.results
  return (
    <>
      <StaleNotice what="the GMO diaries" query={diaries} />
      {rows.length === 0 ? (
        <Typography>No GMO diary yet: a diary opens with the first movement of a GMO an authorisation of the lab names.</Typography>
      ) : (
        <DiariesTable labId={labId} rows={rows} />
      )}
    </>
  )
}

function state(diary: Diary): string {
  if (diary.closed_on !== null) return `Closed ${diary.closed_on}, kept until ${diary.keep_until ?? ''}`
  return diary.description ? 'Open' : 'Open, the handling not described yet'
}

function DiariesTable({ labId, rows }: { labId: string; rows: Diary[] }) {
  return (
    <TableContainer
      component="section"
      tabIndex={0}
      aria-label="GMO diaries table"
      sx={{ border: 1, borderColor: 'divider', borderRadius: 1, bgcolor: 'background.paper', mb: 2 }}
    >
      <Table aria-label="GMO diaries">
        <TableHead>
          <TableRow>
            <TableCell>Authorisation</TableCell>
            <TableCell>Category</TableCell>
            <TableCell>Workplace</TableCell>
            <TableCell>Entries</TableCell>
            <TableCell>To sign</TableCell>
            <TableCell>State</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map((d) => (
            <TableRow key={d.public_id}>
              <TableCell sx={{ overflowWrap: 'anywhere' }}>
                <Link to="/labs/$labId/gmo-diaries/$diaryId" params={{ labId, diaryId: d.public_id }}>
                  {d.reference}
                </Link>
              </TableCell>
              <TableCell>{d.category}</TableCell>
              <TableCell sx={{ overflowWrap: 'anywhere' }}>{d.workplace}</TableCell>
              <TableCell>{d.entry_count}</TableCell>
              <TableCell>{d.unsigned}</TableCell>
              <TableCell>{state(d)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}
