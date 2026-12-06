import { LoadError } from '@/components/LoadError'
import { StaleNotice } from '@/components/StaleNotice'
import { Box, StatusChip, Typography } from '@/components/ui'
import { useHealthNoticeList } from '../api/queries'
import { HEALTH_STANDING_LABELS, healthDetail, type HealthNotice } from '../schemas'

const TONES = { waiting: 'warning', in_force: 'success', ended: 'neutral' } as const

/**
 * The lab's notices to the public health authority, per workplace (#184; act 258/2000 Sb., § 41(1)), read only: staff record them in the Django
 * admin. A list, not a table: nothing in it takes a keyboard stop.
 */
export function HealthNotices({ labId }: { labId: string }) {
  const list = useHealthNoticeList(labId)
  if (list.data === undefined) {
    if (list.isPending) return <Typography>Loading the notices…</Typography>
    return <LoadError what="the notices" error={list.error} onRetry={() => void list.refetch()} />
  }
  return (
    <>
      <StaleNotice what="the notices" query={list} />
      {list.data.length === 0 ? (
        <Typography>The lab has no notice to the public health authority on record: a strain of risk group 2 to 4 is accepted only after one.</Typography>
      ) : (
        <Box component="ul" aria-label="Notices to the public health authority" sx={{ m: 0, pl: 2 }}>
          {list.data.map((n) => (
            <NoticeItem key={n.public_id} notice={n} />
          ))}
        </Box>
      )}
    </>
  )
}

function NoticeItem({ notice: n }: { notice: HealthNotice }) {
  return (
    <Box component="li" sx={{ mb: 1.5, overflowWrap: 'anywhere' }}>
      <Typography component="span" sx={{ fontWeight: 600 }}>
        {n.authority} {n.reference}
      </Typography>{' '}
      <StatusChip tone={TONES[n.standing]}>{HEALTH_STANDING_LABELS[n.standing]}</StatusChip>
      <Typography component="span" sx={{ display: 'block' }}>
        {n.workplace}, notified on {n.notified_on}, up to risk group {n.highest_group}. {healthDetail(n)}
      </Typography>
    </Box>
  )
}
