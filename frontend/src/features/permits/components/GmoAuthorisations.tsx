import { LoadError } from '@/components/LoadError'
import { StaleNotice } from '@/components/StaleNotice'
import { Box, StatusChip, Typography } from '@/components/ui'
import { useGmoAuthorisationList } from '../api/queries'
import { GMO_STANDING_LABELS, gmoDetail, gmoLine, type GmoAuthorisation } from '../schemas'

const TONES = { waiting: 'warning', in_force: 'success', renewal_pending: 'warning', ran_out: 'danger', ended: 'neutral' } as const
const KIND = { notification: 'Notification', permit: 'Permit' } as const

/**
 * The lab's authorisations for contained use of GMOs, per workplace (#182; act 78/2004 Sb., § 4(2)), read only: staff record them in the Django
 * admin. A list, not a table: nothing in it takes a keyboard stop.
 */
export function GmoAuthorisations({ labId }: { labId: string }) {
  const list = useGmoAuthorisationList(labId)
  if (list.data === undefined) {
    if (list.isPending) return <Typography>Loading the GMO authorisations…</Typography>
    return <LoadError what="the GMO authorisations" error={list.error} onRetry={() => void list.refetch()} />
  }
  return (
    <>
      <StaleNotice what="the GMO authorisations" query={list} />
      {list.data.length === 0 ? (
        <Typography>The lab has no GMO authorisation on record: a GMO strain is accepted only under one that names it.</Typography>
      ) : (
        <Box component="ul" aria-label="Authorisations for contained use of GMOs" sx={{ m: 0, pl: 2 }}>
          {list.data.map((a) => (
            <AuthorisationItem key={a.public_id} authorisation={a} />
          ))}
        </Box>
      )}
    </>
  )
}

function AuthorisationItem({ authorisation: a }: { authorisation: GmoAuthorisation }) {
  return (
    <Box component="li" sx={{ mb: 1.5, overflowWrap: 'anywhere' }}>
      <Typography component="span" sx={{ fontWeight: 600 }}>
        MŽP {a.reference}
      </Typography>{' '}
      <StatusChip tone={TONES[a.standing]}>{GMO_STANDING_LABELS[a.standing]}</StatusChip>
      <Typography component="span" sx={{ display: 'block' }}>
        {KIND[a.kind]} of risk category {a.category}, {a.workplace}, filed on {a.filed_on}. {gmoDetail(a)}
      </Typography>
      <Typography component="span" sx={{ display: 'block' }}>
        Covers: {a.organisms.map(gmoLine).join('; ')}.
      </Typography>
    </Box>
  )
}
