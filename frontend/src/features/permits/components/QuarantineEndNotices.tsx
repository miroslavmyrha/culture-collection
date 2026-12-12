import { zodResolver } from '@hookform/resolvers/zod'
import { useId, useState } from 'react'
import { useForm } from 'react-hook-form'
import { LoadError } from '@/components/LoadError'
import { StaleNotice } from '@/components/StaleNotice'
import { Box, Button, ConfirmDialog, Stack, TextField, Typography } from '@/components/ui'
import { errorMessage } from '@/lib/api'
import { placeError, REASON_HINT } from '@/lib/forms'
import { useQuarantineEndDue, useQuarantineEndNoticeList, useRecordQuarantineEnd } from '../api/queries'
import { emptyQuarantineEnd, quarantineEndSchema, type QuarantineEndDue, type QuarantineEndForm, type QuarantineEndNotice } from '../schemas'

/** What one owed notice is about, in words. */
function dueLine(d: QuarantineEndDue): string {
  if (d.strain_label === null)
    return `The quarantine activity under ÚKZÚZ ${d.permit_reference} ends on ${d.ends_on}: notify ÚKZÚZ at least a month before, by ${d.notify_by}.`
  return `The last material of ${d.strain_label} was destroyed on ${d.ends_on}: notify ÚKZÚZ of the end of the activity with it (permit ${d.permit_reference}).`
}

/**
 * The notices ÚKZÚZ is owed about the end of the activity with quarantine material (#162; ÚKZÚZ guide for confinement facilities, 2022), each with a
 * button to record it, and the notices recorded. Lists, not tables.
 */
export function QuarantineEndNotices({ labId }: { labId: string }) {
  const due = useQuarantineEndDue(labId)
  const recorded = useQuarantineEndNoticeList(labId)
  const [open, setOpen] = useState<QuarantineEndDue>()
  if (due.data === undefined || recorded.data === undefined) {
    if (due.isPending || recorded.isPending) return <Typography>Loading the notices…</Typography>
    const failed = due.data === undefined ? due : recorded
    return <LoadError what="the notices" error={failed.error} onRetry={() => void failed.refetch()} />
  }
  return (
    <>
      <StaleNotice what="the notices" query={due} />
      <DueList due={due.data} onRecord={setOpen} />
      {recorded.data.length > 0 && <Recorded notices={recorded.data} />}
      {open && <RecordDialog labId={labId} due={open} onClose={() => setOpen(undefined)} />}
    </>
  )
}

function DueList({ due, onRecord }: { due: readonly QuarantineEndDue[]; onRecord: (due: QuarantineEndDue) => void }) {
  if (due.length === 0) return <Typography>No notice of an end is owed to ÚKZÚZ.</Typography>
  return (
    <Box component="ul" aria-label="Notices owed to ÚKZÚZ" sx={{ m: 0, pl: 2 }}>
      {due.map((d) => (
        <Box component="li" key={`${d.authorisation}-${d.strain ?? ''}`} sx={{ mb: 1.5, overflowWrap: 'anywhere' }}>
          <Typography component="span">{dueLine(d)}</Typography>{' '}
          <Button size="small" onClick={() => onRecord(d)}>
            Record the notice
          </Button>
        </Box>
      ))}
    </Box>
  )
}

function Recorded({ notices }: { notices: readonly QuarantineEndNotice[] }) {
  return (
    <Box component="ul" aria-label="Notices to ÚKZÚZ recorded" sx={{ mt: 2, mb: 0, pl: 2 }}>
      {notices.map((n) => (
        <Box component="li" key={n.public_id} sx={{ mb: 1, overflowWrap: 'anywhere' }}>
          <Typography component="span">
            {n.strain_label === null ? `End of the activity under ${n.permit_reference}` : `Last material of ${n.strain_label}`}: notified on {n.notified_on},
            ÚKZÚZ {n.reference}, recorded by {n.recorded_by_name}.
          </Typography>
        </Box>
      ))}
    </Box>
  )
}

function RecordDialog({ labId, due, onClose }: { labId: string; due: QuarantineEndDue; onClose: () => void }) {
  const record = useRecordQuarantineEnd(labId)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<QuarantineEndForm>({
    resolver: zodResolver(quarantineEndSchema),
    defaultValues: emptyQuarantineEnd(),
  })
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    record.mutate(
      {
        authorisation: due.authorisation,
        strain: due.strain,
        notified_on: values.notified_on,
        reference: values.reference.trim(),
        reason: values.reason.trim(),
      },
      {
        onSuccess: onClose,
        onError: (error) => setFailure(placeError(error, ['notified_on', 'reference', 'reason'], setError, errorMessage, 'reason')),
      },
    )
  })
  return (
    <ConfirmDialog
      open
      title="Record the notice of the end to ÚKZÚZ"
      description={`${dueLine(due)} Record when ÚKZÚZ was told and the reference it gave.`}
      confirmLabel="Record notice"
      form={formId}
      pending={record.isPending}
      error={failure}
      onClose={onClose}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Notice of the end to ÚKZÚZ" spacing={2} sx={{ mt: 2 }}>
        <TextField
          label="Notified on"
          hint="YYYY-MM-DD"
          autoComplete="off"
          // oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog)
          autoFocus
          error={formState.errors.notified_on?.message}
          {...register('notified_on')}
        />
        <TextField
          label="ÚKZÚZ reference"
          hint="As ÚKZÚZ wrote it, with its number. Name no person."
          autoComplete="off"
          error={formState.errors.reference?.message}
          {...register('reference')}
        />
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} error={formState.errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}
