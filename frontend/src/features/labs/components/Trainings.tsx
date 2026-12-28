import { zodResolver } from '@hookform/resolvers/zod'
import { type MouseEvent, useId, useState } from 'react'
import { type FieldErrors, type UseFormRegister, type UseFormSetError, useForm } from 'react-hook-form'
import { LoadError } from '@/components/LoadError'
import { StaleNotice } from '@/components/StaleNotice'
import {
  Alert,
  Box,
  Button,
  ConfirmDialog,
  SelectField,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from '@/components/ui'
import { errorMessage, isApiError, readProblem } from '@/lib/api'
import { today } from '@/lib/dates'
import { applyServerErrors, REASON_HINT } from '@/lib/forms'
import { useDialogSlot } from '@/lib/dialog'
import { useConfirmTraining, useRecordTraining, useWithdrawTraining } from '../api/mutations'
import { useTrainings } from '../api/queries'
import { type LocationGrantInput, locationGrantSchema, type Training, TRAINING_KINDS, type TrainingInput, trainingSchema } from '../schemas'

const regionSx = {
  border: 1,
  borderColor: 'divider',
  borderRadius: 1,
  bgcolor: 'background.paper',
  '&:focus-visible': { outline: '2px solid', outlineColor: 'primary.main', outlineOffset: 2 },
}

const KIND_OPTIONS = Object.entries(TRAINING_KINDS).map(([value, label]) => ({ value, label }))

/**
 * For managers, on the lab page: the trainings of the lab's people (#330). Act 281/2002 Sb.,
 * § 14a(6) asks everyone with access to a VRAT to be trained every year: without a VRAT security
 * training from the last year nobody goes on the VRAT access list and an access stops counting.
 * A training recorded in error is withdrawn with a reason and never counted. A manager's own record
 * counts once another manager of the lab confirms it here (#518).
 */
export function Trainings({ labId }: { labId: string }) {
  const headingId = useId()
  return (
    <Box component="section" aria-labelledby={headingId} sx={{ mt: 5 }}>
      <Typography component="h2" variant="h6" id={headingId} tabIndex={-1} gutterBottom>
        Trainings
      </Typography>
      <Typography sx={{ mb: 2 }}>
        A VRAT security training counts for a year by the calendar (act 281/2002 Sb., § 14a(6)): trained on 7 December, it counts through 7 December of the next
        year. A training a manager records of themselves counts once another manager of the lab confirms it.
      </Typography>
      <TrainingList labId={labId} />
      <RecordForm labId={labId} />
    </Box>
  )
}

type Step = 'withdraw' | 'confirm'

function TrainingList({ labId }: { labId: string }) {
  const list = useTrainings(labId)
  const { slot: open, openFrom, close, exited } = useDialogSlot<{ training: Training; step: Step; open: boolean }>()
  const show = (training: Training, step: Step) => (event: MouseEvent<HTMLButtonElement>) => openFrom(event.currentTarget, { training, step, open: true })
  return (
    <>
      <Rows list={list} show={show} />
      {open && <TrainingDialog labId={labId} training={open.training} step={open.step} open={open.open} onClose={close} onExited={exited} />}
    </>
  )
}

type RowsProps = { list: ReturnType<typeof useTrainings>; show: (training: Training, step: Step) => (event: MouseEvent<HTMLButtonElement>) => void }

/** The last day a record counts, why it never counted, or that it waits for a second manager (#518). */
function countsThrough(t: Training): string {
  if (t.withdrawn_at !== null) return `withdrawn: ${t.withdraw_reason}`
  if (t.awaits_confirmation) return `${t.valid_until}, once a second manager confirms it`
  return t.valid_until
}

function Rows({ list, show }: RowsProps) {
  if (list.data === undefined) {
    if (list.isPending) return <Typography>Loading the trainings…</Typography>
    return <LoadError what="the trainings" error={list.error} onRetry={() => void list.refetch()} />
  }
  if (list.data.length === 0) return <Typography sx={{ mb: 2 }}>No training is recorded.</Typography>
  return (
    <>
      <StaleNotice what="the trainings" query={list} />
      <TableContainer sx={{ ...regionSx, mb: 2 }}>
        <Table aria-label="Trainings of the lab's people">
          <TableHead>
            <TableRow>
              <TableCell>Person</TableCell>
              <TableCell>About</TableCell>
              <TableCell>Trained on</TableCell>
              <TableCell>Counts through</TableCell>
              <TableCell>Topic and trainer</TableCell>
              <TableCell>Actions</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {list.data.map((t) => (
              <TableRow key={t.public_id}>
                <TableCell sx={{ overflowWrap: 'anywhere' }}>{t.person_name || t.username}</TableCell>
                <TableCell>{TRAINING_KINDS[t.kind]}</TableCell>
                <TableCell sx={{ whiteSpace: 'nowrap' }}>{t.trained_on}</TableCell>
                <TableCell sx={{ whiteSpace: t.awaits_confirmation ? 'normal' : 'nowrap' }}>{countsThrough(t)}</TableCell>
                <TableCell sx={{ overflowWrap: 'break-word' }}>
                  {t.topic}, {t.trainer}
                </TableCell>
                <TableCell>
                  {t.may_confirm && (
                    <Button size="small" aria-label={`Confirm the training of ${t.username} on ${t.trained_on}`} onClick={show(t, 'confirm')}>
                      Confirm
                    </Button>
                  )}
                  {t.withdrawn_at === null && (
                    <Button size="small" aria-label={`Withdraw the training of ${t.username} on ${t.trained_on}`} onClick={show(t, 'withdraw')}>
                      Withdraw
                    </Button>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>
    </>
  )
}

/** Record a training a member took: who, about what, when, and who trained. */
function RecordForm({ labId }: { labId: string }) {
  const record = useRecordTraining(labId)
  const [failure, setFailure] = useState<string>()
  const [recorded, setRecorded] = useState<Training>()
  const { register, handleSubmit, formState, reset, setError } = useForm<TrainingInput>({
    resolver: zodResolver(trainingSchema),
    defaultValues: { username: '', kind: 'vrat_security', trained_on: today(), topic: '', trainer: '' },
  })
  const onSubmit = handleSubmit((values) => {
    if (record.isPending) return // aria-disabled keeps focus on the button, so guard here
    setFailure(undefined)
    setRecorded(undefined)
    record.mutate(values, {
      onSuccess: (training) => {
        reset()
        setRecorded(training)
      },
      onError: (error) => setFailure(recordError(error, setError)),
    })
  })
  const message = formState.errors.root?.server?.message ?? failure
  return (
    <Box component="form" onSubmit={onSubmit} noValidate aria-label="Record a training" sx={{ mt: 2 }}>
      <Typography component="h3" variant="subtitle1" gutterBottom>
        Record a training
      </Typography>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} useFlexGap sx={{ alignItems: 'flex-start', flexWrap: 'wrap' }}>
        <RecordFields register={register} errors={formState.errors} />
        <Button type="submit" variant="contained" aria-disabled={record.isPending} sx={{ mt: 1 }}>
          Record the training
        </Button>
      </Stack>
      {message && (
        <Alert severity="error" sx={{ mt: 2 }}>
          {message}
        </Alert>
      )}
      {recorded && (
        <output>
          Recorded a training of {recorded.username}.{recorded.awaits_confirmation && ' It counts once another manager of the lab confirms it.'}
        </output>
      )}
    </Box>
  )
}

type FieldsProps = { register: UseFormRegister<TrainingInput>; errors: FieldErrors<TrainingInput> }

/** The fields of a training, each with the error the schema or the server gave it. */
function RecordFields({ register, errors }: FieldsProps) {
  return (
    <>
      <TextField label="Username" autoComplete="off" hint="An active member of this lab" error={errors.username?.message} {...register('username')} />
      <SelectField label="About" options={KIND_OPTIONS} error={errors.kind?.message} {...register('kind')} />
      <TextField label="Trained on" type="date" error={errors.trained_on?.message} {...register('trained_on')} />
      <TextField label="Topic" error={errors.topic?.message} {...register('topic')} />
      <TextField label="Trainer" hint="Who trained, of the lab or from outside" error={errors.trainer?.message} {...register('trainer')} />
    </>
  )
}

/** A refused record on its field (focused), or the message for the whole form. */
function recordError(error: unknown, setError: UseFormSetError<TrainingInput>): string | undefined {
  const known = trainingFailure(error)
  if (known) {
    setError(known.field, { type: 'server', message: known.message }, { shouldFocus: true })
    return undefined
  }
  return applyServerErrors(error, ['username', 'kind', 'trained_on', 'topic', 'trainer'], setError) ? undefined : errorMessage(error)
}

/**
 * A refused withdrawal or confirmation: changed by someone else since it was read, a reason refused
 * on its field, the server's own words for a rule it refused by (confirm_own_training, a person who
 * left the lab), or else the message.
 */
function decisionError(error: unknown, setError: UseFormSetError<LocationGrantInput>): string | undefined {
  const changed = changedMeanwhile(error)
  if (changed) return changed
  if (applyServerErrors(error, ['reason'], setError)) return undefined
  return serverWords(error)
}

/** A 409: someone withdrew or confirmed the record since the list was read. */
function changedMeanwhile(error: unknown): string | undefined {
  if (!isApiError(error, 409)) return undefined
  if (error.code === 'training_withdrawn') return 'This training was withdrawn already. Reload to see it.'
  if (error.code === 'nothing_to_confirm') return 'This training waits for no confirmation any more. Reload to see it.'
  return undefined
}

/** The server's own words for a rule it refused by (400, 422), else the message for the status. */
function serverWords(error: unknown): string {
  const words = isApiError(error, 422) || isApiError(error, 400) ? readProblem(error.body)?.detail : undefined
  return words ?? errorMessage(error)
}

type TrainingField = 'username' | 'trained_on' | 'topic' | 'trainer'

/** The answers of the server that name one field, in the words of the form. */
export function trainingFailure(error: unknown): { field: TrainingField; message: string } | undefined {
  if (!isApiError(error)) return undefined
  if (error.code === 'invalid_user' || unknownUser(error.body)) return { field: 'username', message: 'No active member of this lab has this username' }
  if (error.code === 'name_missing')
    return { field: 'username', message: 'This member has no first and last name recorded: an administrator records them first' }
  return undefined
}

const unknownUser = (body: unknown) => readProblem(body)?.errors?.some((e) => e.attr === 'username' && e.code === 'does_not_exist') === true

type DialogProps = { labId: string; training: Training; step: Step; open: boolean; onClose: () => void; onExited: () => void }

const TEXTS = {
  withdraw: {
    title: (u: string) => `Withdraw the training of ${u}`,
    description: 'A training recorded in error never counts. The record stays with the reason.',
    confirm: 'Withdraw',
  },
  confirm: {
    title: (u: string) => `Confirm the training of ${u}`,
    description: 'They recorded this training of themselves. From now on it counts, for a year by the calendar.',
    confirm: 'Confirm',
  },
} as const

/** Withdraws a record, or confirms a manager's own record as a second manager (#518), each with a reason the history keeps. */
function TrainingDialog({ labId, training, step, open, onClose, onExited }: DialogProps) {
  const withdraw = useWithdrawTraining(labId)
  const confirm = useConfirmTraining(labId)
  const text = TEXTS[step]
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<LocationGrantInput>({
    resolver: zodResolver(locationGrantSchema),
    defaultValues: { reason: '' },
  })
  const onSubmit = handleSubmit(({ reason }) => {
    setFailure(undefined)
    const done = { onSuccess: onClose, onError: (error: unknown) => setFailure(decisionError(error, setError)) }
    if (step === 'confirm') confirm.mutate({ trainingId: training.public_id, reason }, done)
    else withdraw.mutate({ trainingId: training.public_id, reason }, done)
  })
  return (
    <ConfirmDialog
      open={open}
      title={text.title(training.username)}
      description={text.description}
      confirmLabel={text.confirm}
      form={formId}
      pending={withdraw.isPending || confirm.isPending}
      error={failure ?? formState.errors.root?.server?.message}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Reason" spacing={2} sx={{ mt: 2 }}>
        <TextField
          label="Reason"
          hint={REASON_HINT}
          multiline
          minRows={2}
          // oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog)
          autoFocus
          error={formState.errors.reason?.message}
          {...register('reason')}
        />
      </Stack>
    </ConfirmDialog>
  )
}
