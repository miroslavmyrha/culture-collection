import { LoadError } from '@/components/LoadError'
import { StaleNotice } from '@/components/StaleNotice'
import { Box, StatusChip, Typography } from '@/components/ui'
import { useDesignationList, useRatNoticeList } from '../api/queries'
import { designationLine, NOTICE_STANDING_LABELS, noticeDetail, type RatNotice } from '../schemas'

const TONES = { waiting: 'warning', in_force: 'success', ended: 'neutral' } as const

/**
 * The lab's notices to SÚJB of the RAT it handles, per workplace (#181; act 281/2002 Sb., § 17a(1)), read only: staff record them in the Django
 * admin. A list, not a table: nothing in it takes a keyboard stop.
 */
export function RatNotices({ labId }: { labId: string }) {
  const list = useRatNoticeList(labId)
  if (list.data === undefined) {
    if (list.isPending) return <Typography>Loading the notices…</Typography>
    return <LoadError what="the notices" error={list.error} onRetry={() => void list.refetch()} />
  }
  return (
    <>
      <StaleNotice what="the notices" query={list} />
      {list.data.length === 0 ? (
        <Typography>The lab has no notice of a RAT on record: a RAT strain is accepted only after one.</Typography>
      ) : (
        <Box component="ul" aria-label="Notices of RAT to SÚJB" sx={{ m: 0, pl: 2 }}>
          {list.data.map((n) => (
            <NoticeItem key={n.public_id} notice={n} />
          ))}
        </Box>
      )}
    </>
  )
}

function NoticeItem({ notice: n }: { notice: RatNotice }) {
  return (
    <Box component="li" sx={{ mb: 1.5, overflowWrap: 'anywhere' }}>
      <Typography component="span" sx={{ fontWeight: 600 }}>
        SÚJB {n.reference}
      </Typography>{' '}
      <StatusChip tone={TONES[n.standing]}>{NOTICE_STANDING_LABELS[n.standing]}</StatusChip>
      <Typography component="span" sx={{ display: 'block' }}>
        {n.workplace}, notified on {n.notified_on}. {noticeDetail(n)}
      </Typography>
      <Typography component="span" sx={{ display: 'block' }}>
        Covers: {n.agents.map((a) => `${a.entry_code} ${a.entry_name}`).join('; ')}.
      </Typography>
    </Box>
  )
}

/** The lab as a reference or diagnostic laboratory (#181): it may hold a culture from a diagnostic sample without a notice for less than 30 days. */
export function Designations({ labId }: { labId: string }) {
  const list = useDesignationList(labId)
  if (list.data === undefined) {
    if (list.isPending) return null
    return <LoadError what="the designations" error={list.error} onRetry={() => void list.refetch()} />
  }
  if (list.data.length === 0) return <Typography>No workplace of the lab is designated a reference or diagnostic laboratory.</Typography>
  return (
    <Box component="ul" aria-label="Designations as a reference or diagnostic laboratory" sx={{ m: 0, pl: 2 }}>
      {list.data.map((d) => (
        <li key={d.public_id}>{designationLine(d)}</li>
      ))}
    </Box>
  )
}
