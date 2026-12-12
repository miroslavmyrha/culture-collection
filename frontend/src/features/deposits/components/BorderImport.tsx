import { zodResolver } from '@hookform/resolvers/zod'
import { type MouseEvent, useId, useState } from 'react'
import { useForm } from 'react-hook-form'
import { Box, Button, ConfirmDialog, Stack, TextField, Typography } from '@/components/ui'
import { errorMessage } from '@/lib/api'
import { countryName } from '@/lib/countries'
import { today } from '@/lib/dates'
import { useDialogSlot } from '@/lib/dialog'
import { applyServerErrors } from '@/lib/forms'
import { useRecordImportNotice } from '../api/mutations'
import { type Deposit, type ImportNoticeForm, importNoticeSchema, type ImportNoticeKind, type ImportNoticeValues } from '../schemas'
import { Section } from './DepositParts'

const FIELDS = ['kind', 'notified_on', 'reference', 'content'] as const
const SUJB_LAW = 'act 281/2002 Sb., § 14(5), § 17b(1)'
const MINISTRY_LAW = 'act 78/2004 Sb., § 25(5)'

type Notice = Deposit['border_notices'][number]
const LABELS: Record<ImportNoticeKind, string> = { sujb_import: 'SÚJB', ministry_gmo_import: 'the ministry' }

/**
 * A deposit that came from abroad (#172). SÚJB is told within 5 days after a VRAT or RAT came:
 * the page shows the notice owed and its last day until it is recorded. A GMO is an import: its
 * notice to the ministry, made at the latest 5 days before it came, is recorded before the
 * deposit is accepted (decision of 2026-12-09). A late notice is recorded and marked.
 */
export function BorderImportSection({ labId, deposit: d, canManage }: { labId: string; deposit: Deposit; canManage: boolean }) {
  const { slot, openFrom, close, exited } = useDialogSlot<{ open: boolean; kind: ImportNoticeKind }>()
  if (!d.border_due && !d.gmo_import_open && d.border_notices.length === 0) return null
  const show = (kind: ImportNoticeKind) => (event: MouseEvent<HTMLButtonElement>) => openFrom(event.currentTarget, { open: true, kind })
  return (
    <Section title="Border crossing">
      <Stack spacing={2}>
        <BorderFacts deposit={d} />
        {canManage && <RecordButtons deposit={d} show={show} />}
      </Stack>
      {slot && <ImportNoticeDialog labId={labId} deposit={d} kind={slot.kind} open={slot.open} onClose={close} onExited={exited} />}
    </Section>
  )
}

function RecordButtons({ deposit: d, show }: { deposit: Deposit; show: (kind: ImportNoticeKind) => (event: MouseEvent<HTMLButtonElement>) => void }) {
  const kinds: ImportNoticeKind[] = [...(d.gmo_import_open ? ['ministry_gmo_import' as const] : []), ...(d.border_due ? ['sujb_import' as const] : [])]
  if (kinds.length === 0) return null
  return (
    <Box>
      <Stack direction="row" spacing={2} useFlexGap sx={{ flexWrap: 'wrap' }}>
        {kinds.map((kind) => (
          <Button key={kind} variant="outlined" onClick={show(kind)}>
            {`Record the notice to ${LABELS[kind]}`}
          </Button>
        ))}
      </Stack>
    </Box>
  )
}

/** What is owed and by when, and the notices once recorded. */
function BorderFacts({ deposit: d }: { deposit: Deposit }) {
  const country = countryName(d.sent_from)
  return (
    <>
      {d.gmo_import_open && (
        <Typography>
          If the material is a GMO, it came from {country} as an import: record the notice to the ministry, made at the latest 5 days before it came (
          {MINISTRY_LAW}). The deposit is not accepted as a GMO without it.
        </Typography>
      )}
      {d.border_due && (
        <Typography>
          Owed: the notice to SÚJB that the material came from {country}, by {d.border_due} ({SUJB_LAW}).
        </Typography>
      )}
      {d.border_notices.map((notice) => (
        <Typography key={notice.public_id} sx={{ overflowWrap: 'anywhere' }}>
          {noticeText(notice)}
        </Typography>
      ))}
    </>
  )
}

const WHO: Record<Notice['kind'], string> = { sujb_import: 'SÚJB', ministry_gmo_import: 'The ministry', ministry_gmo: 'The ministry', sujb_export: 'SÚJB' }

function noticeText(n: Notice) {
  const late = n.late ? ` Late: the last day was ${n.last_day ?? ''}.` : ''
  return `${WHO[n.kind]} was told on ${n.notified_on}, reference ${n.reference}, recorded by ${n.recorded_by_name}.${late}`
}

type DialogProps = { labId: string; deposit: Deposit; kind: ImportNoticeKind; open: boolean; onClose: () => void; onExited: () => void }

const TEXT: Record<ImportNoticeKind, string> = {
  sujb_import: 'The day SÚJB was told and its reference. A notice after the last day is recorded and marked late. A notice is never changed.',
  ministry_gmo_import:
    'The day the ministry was told, its reference, and what the notice said. One made fewer than 5 days before the material came is recorded and marked late. A notice is never changed.',
}

function ImportNoticeDialog({ labId, deposit, kind, open, onClose, onExited }: DialogProps) {
  const record = useRecordImportNotice(labId, deposit.public_id)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<ImportNoticeForm, unknown, ImportNoticeValues>({
    resolver: zodResolver(importNoticeSchema),
    defaultValues: { kind, notified_on: today(), reference: '', content: '' },
  })
  const errors = formState.errors
  const onSubmit = handleSubmit((values) => {
    if (record.isPending) return
    setFailure(undefined)
    record.mutate(values, {
      onSuccess: onClose,
      onError: (error) => setFailure(applyServerErrors(error, FIELDS, setError) ? undefined : errorMessage(error)),
    })
  })
  const ministry = kind === 'ministry_gmo_import'
  return (
    <ConfirmDialog
      open={open}
      title={`Record the notice to ${LABELS[kind]}`}
      description={TEXT[kind]}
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
            hint="The kind and quantity of the GMOs and the expected entry point. Name no person."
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
