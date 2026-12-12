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
import { useRecordTraining, useWithdrawTraining } from '../api/mutations'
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
 * A training recorded in error is withdrawn with a reason and never counted.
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
        year.
      </Typography>
      <TrainingList labId={labId} />
      <RecordForm labId={labId} />
    </Box>
  )
}

function TrainingList({ labId }: { labId: string }) {
  const list = useTrainings(labId)
  const { slot: open, openFrom, close, exited } = useDialogSlot<{ training: Training; open: boolean }>()
  const show = (training: Training) => (event: MouseEvent<HTMLButtonElement>) => openFrom(event.currentTarget, { training, open: true })
  return (
    <>
      <Rows list={list} show={show} />
      {open && <WithdrawDialog labId={labId} training={open.training} open={open.open} onClose={close} onExited={exited} />}
    </>
  )
}

type RowsProps = { list: ReturnType<typeof useTrainings>; show: (training: Training) => (event: MouseEvent<HTMLButtonElement>) => void }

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
                <TableCell sx={{ whiteSpace: 'nowrap' }}>{t.withdrawn_at === null ? t.valid_until : `withdrawn: ${t.withdraw_reason}`}</TableCell>
                <TableCell sx={{ overflowWrap: 'break-word' }}>
                  {t.topic}, {t.trainer}
                </TableCell>
                <TableCell>
                  {t.withdrawn_at === null && (
                    <Button size="small" aria-label={`Withdraw the training of ${t.username} on ${t.trained_on}`} onClick={show(t)}>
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
  const [recorded, setRecorded] = useState<string>()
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
        setRecorded(training.username)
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
      {recorded && <output>Recorded a training of {recorded}.</output>}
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

/** A refused withdrawal: already withdrawn by someone else, a reason refused on its field, or else the message. */
function withdrawError(error: unknown, setError: UseFormSetError<LocationGrantInput>): string | undefined {
  if (isApiError(error, 409) && error.code === 'training_withdrawn') return 'This training was withdrawn already. Reload to see it.'
  return applyServerErrors(error, ['reason'], setError) ? undefined : errorMessage(error)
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

type DialogProps = { labId: string; training: Training; open: boolean; onClose: () => void; onExited: () => void }

function WithdrawDialog({ labId, training, open, onClose, onExited }: DialogProps) {
  const withdraw = useWithdrawTraining(labId)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<LocationGrantInput>({
    resolver: zodResolver(locationGrantSchema),
    defaultValues: { reason: '' },
  })
  const onSubmit = handleSubmit(({ reason }) => {
    setFailure(undefined)
    withdraw.mutate(
      { trainingId: training.public_id, reason },
      {
        onSuccess: onClose,
        onError: (error) => setFailure(withdrawError(error, setError)),
      },
    )
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Withdraw the training of ${training.username}`}
      description="A training recorded in error never counts. The record stays with the reason."
      confirmLabel="Withdraw"
      form={formId}
      pending={withdraw.isPending}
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
