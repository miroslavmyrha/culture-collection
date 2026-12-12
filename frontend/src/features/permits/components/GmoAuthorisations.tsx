import { zodResolver } from '@hookform/resolvers/zod'
import { useId, useState } from 'react'
import { useForm } from 'react-hook-form'
import { LoadError } from '@/components/LoadError'
import { StaleNotice } from '@/components/StaleNotice'
import { Box, Button, ConfirmDialog, Stack, StatusChip, TextField, Typography } from '@/components/ui'
import { errorMessage } from '@/lib/api'
import { today } from '@/lib/dates'
import { lookupError } from '@/lib/errorTable'
import { placeError } from '@/lib/forms'
import { useGmoAuthorisationList, useRecordGmoFinalReport } from '../api/queries'
import { finalReportLine, GMO_STANDING_LABELS, gmoDetail, gmoFinalReportSchema, gmoLine, type GmoAuthorisation, type GmoFinalReportForm } from '../schemas'

const TONES = { waiting: 'warning', in_force: 'success', renewal_pending: 'warning', ran_out: 'danger', ended: 'neutral' } as const
const KIND = { notification: 'Notification', permit: 'Permit' } as const

/**
 * The lab's authorisations for contained use of GMOs, per workplace (#182; act 78/2004 Sb., § 4(2)), read only: staff record them in the Django
 * admin. A list, not a table: nothing in it takes a keyboard stop.
 */
export function GmoAuthorisations({ labId }: { labId: string }) {
  const [reporting, setReporting] = useState<GmoAuthorisation>()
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
            <AuthorisationItem key={a.public_id} authorisation={a} onReport={() => setReporting(a)} />
          ))}
        </Box>
      )}
      {reporting && <FinalReportDialog labId={labId} authorisation={reporting} onClose={() => setReporting(undefined)} />}
    </>
  )
}

function AuthorisationItem({ authorisation: a, onReport }: { authorisation: GmoAuthorisation; onReport: () => void }) {
  const report = finalReportLine(a, today())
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
      {report && (
        <Typography component="span" sx={{ display: 'block' }}>
          {report}
        </Typography>
      )}
      {a.use_ended_on !== null && a.final_report === null && (
        <Button size="small" variant="outlined" sx={{ mt: 0.5 }} onClick={onReport}>
          Record the final report sent for MŽP {a.reference}
        </Button>
      )}
    </Box>
  )
}

const REPORT_ERRORS = {
  '409:gmo_final_report_recorded': 'The final report on this authorisation is recorded already. Reload to see it.',
  '409:gmo_final_report_not_due': 'Contained use under this authorisation has not ended: the final report follows its end.',
}

const reportError = (error: unknown): string => lookupError(REPORT_ERRORS, error) ?? errorMessage(error)

/** A manager records the day the final report reached the ministry and its reference (#354; act 78/2004 Sb., § 19 d)). */
function FinalReportDialog({ labId, authorisation: a, onClose }: { labId: string; authorisation: GmoAuthorisation; onClose: () => void }) {
  const record = useRecordGmoFinalReport(labId)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<GmoFinalReportForm>({
    resolver: zodResolver(gmoFinalReportSchema),
    defaultValues: { sent_on: today(), reference: '' },
  })
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    record.mutate(
      { authorisationId: a.public_id, sent_on: values.sent_on, reference: values.reference.trim() },
      { onSuccess: onClose, onError: (error) => setFailure(placeError(error, ['sent_on', 'reference'], setError, reportError)) },
    )
  })
  return (
    <ConfirmDialog
      open
      title={`Record the final report on MŽP ${a.reference}`}
      description="The final report on the contained use reaches the ministry within 60 days of its end (act 78/2004 Sb., § 19 d)). It is the report the GMO diary closed with."
      confirmLabel="Record report"
      form={formId}
      pending={record.isPending}
      error={failure}
      onClose={onClose}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Final report" spacing={2} sx={{ mt: 2 }}>
        <TextField
          label="Sent on"
          hint="YYYY-MM-DD"
          autoComplete="off"
          // oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog)
          autoFocus
          error={formState.errors.sent_on?.message}
          {...register('sent_on')}
        />
        <TextField
          label="Reference"
          hint="As the letter or the ministry wrote it. Name no person."
          autoComplete="off"
          error={formState.errors.reference?.message}
          {...register('reference')}
        />
      </Stack>
    </ConfirmDialog>
  )
}
