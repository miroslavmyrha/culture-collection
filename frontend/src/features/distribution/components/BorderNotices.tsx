import { zodResolver } from '@hookform/resolvers/zod'
import { type MouseEvent, useId, useState } from 'react'
import { useForm } from 'react-hook-form'
import { Box, Button, ConfirmDialog, Stack, TextField, Typography } from '@/components/ui'
import { today } from '@/lib/dates'
import { useDialogSlot } from '@/lib/dialog'
import { useRecordBorderNotice } from '../api/mutations'
import {
  BORDER_KIND_LABELS,
  type BorderNotice,
  type BorderNoticeForm,
  borderNoticeSchema,
  type BorderNoticeValues,
  type Request,
  type RequestBorderKind,
  type Role,
} from '../schemas'
import { submitFailure } from '../submitErrors'
import { STATE_ERRORS } from '../requestErrors'
import { ButtonRow, canManage, day, Section } from './requestParts'

const FIELDS = ['kind', 'notified_on', 'reference', 'content'] as const

/** One recorded notice: its day, reference, who recorded it, and whether it came late. */
export function noticeText(n: BorderNotice) {
  const late = n.late ? ` Late: the last day was ${day(n.last_day ?? n.notified_on)}.` : ''
  return `${BORDER_KIND_LABELS[n.kind]}: notified on ${day(n.notified_on)}, reference ${n.reference}, recorded by ${n.recorded_by_name}.${late}`
}

/**
 * The notices of a border crossing (#172): what is owed and by when, what is recorded. The
 * ministry is told at the latest 5 days before a GMO leaves; SÚJB within 5 days after a VRAT or
 * RAT left. A late notice is recorded and marked, never refused.
 */
export function BorderSection({ labId, request: r, role }: { labId: string; request: Request; role: Role }) {
  const { slot, openFrom, close, exited } = useDialogSlot<{ open: boolean; kind: RequestBorderKind }>()
  if (r.border_due.length === 0 && r.border_notices.length === 0) return null
  const show = (kind: RequestBorderKind) => (event: MouseEvent<HTMLButtonElement>) => openFrom(event.currentTarget, { open: true, kind })
  return (
    <Section title="Border crossing">
      <Stack spacing={2}>
        {r.border_due.map((due) => (
          <Typography key={due.kind}>
            {due.kind === 'ministry_gmo'
              ? 'Owed: the notice to the ministry, at the latest 5 days before the GMO leaves (act 78/2004 Sb., § 25(5)). The shipment is not confirmed without it.'
              : `Owed: the notice to SÚJB, by ${day(due.last_day ?? '')} (act 281/2002 Sb., § 14(5), § 17b(1)).`}
          </Typography>
        ))}
        {r.border_notices.length > 0 && (
          <Box component="ul" sx={{ pl: 3, my: 0 }}>
            {r.border_notices.map((n) => (
              <Typography component="li" key={n.public_id} sx={{ overflowWrap: 'anywhere' }}>
                {noticeText(n)}
              </Typography>
            ))}
          </Box>
        )}
        {canManage(role) && r.border_due.length > 0 && (
          <ButtonRow>
            {r.border_due.map(({ kind }) =>
              kind === 'sujb_import' || kind === 'ministry_gmo_import' ? null : (
                <Button key={kind} variant="outlined" onClick={show(kind)}>
                  {kind === 'ministry_gmo' ? 'Record the notice to the ministry' : 'Record the notice to SÚJB'}
                </Button>
              ),
            )}
          </ButtonRow>
        )}
      </Stack>
      {slot && <BorderNoticeDialog labId={labId} request={r} kind={slot.kind} open={slot.open} onClose={close} onExited={exited} />}
    </Section>
  )
}

type DialogProps = { labId: string; request: Request; kind: RequestBorderKind; open: boolean; onClose: () => void; onExited: () => void }

function BorderNoticeDialog({ labId, request, kind, open, onClose, onExited }: DialogProps) {
  const record = useRecordBorderNotice(labId, request.public_id)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<BorderNoticeForm, unknown, BorderNoticeValues>({
    resolver: zodResolver(borderNoticeSchema),
    defaultValues: { kind, notified_on: today(), reference: '', content: '' },
  })
  const errors = formState.errors
  const onSubmit = handleSubmit((values) => {
    if (record.isPending) return
    setFailure(undefined)
    record.mutate(values, { onSuccess: onClose, onError: (error) => setFailure(submitFailure(error, FIELDS, setError, STATE_ERRORS)) })
  })
  const ministry = kind === 'ministry_gmo'
  return (
    <ConfirmDialog
      open={open}
      title={ministry ? 'Record the notice to the ministry' : 'Record the notice to SÚJB'}
      description={
        ministry
          ? 'The day the ministry was told, its reference, and what the notice said. The GMO leaves from the 5th day after it. A notice is never changed.'
          : 'The day SÚJB was told and its reference. A notice after the last day is recorded and marked late. A notice is never changed.'
      }
      confirmLabel="Record the notice"
      form={formId}
      pending={record.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Border notice" spacing={2} sx={{ mt: 2 }}>
        <TextField label="Notified on" hint="YYYY-MM-DD" autoComplete="off" error={errors.notified_on?.message} {...register('notified_on')} />
        <TextField
          label="Reference"
          hint="The authority's reference or the number of the sent notice."
          autoComplete="off"
          error={errors.reference?.message}
          {...register('reference')}
        />
        {ministry && (
          <TextField
            label="What the notice said"
            hint="The kind and quantity of the GMOs and the expected exit point. Name no person."
            multiline
            minRows={3}
            error={errors.content?.message}
            {...register('content')}
          />
        )}
      </Stack>
    </ConfirmDialog>
  )
}
