import { zodResolver } from '@hookform/resolvers/zod'
import { type MouseEvent, useId, useState } from 'react'
import { useForm } from 'react-hook-form'
import { LoadError } from '@/components/LoadError'
import { StaleNotice } from '@/components/StaleNotice'
import {
  Alert,
  Box,
  Button,
  ConfirmDialog,
  Link,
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
import { moment } from '@/lib/activity'
import { errorMessage, isApiError, readProblem } from '@/lib/api'
import { applyServerErrors, REASON_HINT } from '@/lib/forms'
import { useConfirmVratAccess, useEndVratAccess, useGrantVratAccess } from '../api/mutations'
import { useVratAccess, useWorkplaces } from '../api/queries'
import {
  endedBy,
  grantedBy,
  type LocationGrantInput,
  locationGrantSchema,
  personName,
  type VratAccess,
  type VratAccessInput,
  vratAccessSchema,
  type Workplace,
} from '../schemas'
import { useDialogSlot } from '@/lib/dialog'

type Step = 'end' | 'confirm'
type Open = { entry: VratAccess; step: Step; open: boolean } | null

const regionSx = {
  border: 1,
  borderColor: 'divider',
  borderRadius: 1,
  bgcolor: 'background.paper',
  '&:focus-visible': { outline: '2px solid', outlineColor: 'primary.main', outlineOffset: 2 },
}

/**
 * For managers, on the lab page: the lab's list of the people with access to its highly risky
 * agents (VRAT), which act 281/2002 Sb., § 14a(4) asks the permit holder to keep up to date. Who
 * is on it now, with the End action, the form to put a member on it, the entries that ended, and
 * a link to the printable list. A manager's own entry waits for another manager, who confirms it
 * here (#518). Separate from the regulated locations column: seeing where a strain is stored is
 * not access to the agent.
 */
export function VratAccessList({ labId }: { labId: string }) {
  const headingId = useId()
  return (
    <Box component="section" aria-labelledby={headingId} sx={{ mt: 5 }}>
      {/* tabIndex -1: a focus target when an ended entry takes the last End button with it. */}
      <Typography component="h2" variant="h6" id={headingId} tabIndex={-1} gutterBottom>
        VRAT access list
      </Typography>
      <Typography sx={{ mb: 2 }}>
        The people with access to the lab&apos;s highly risky agents (VRAT), which the permit holder keeps up to date for each workplace (act 281/2002 Sb., §
        14a(4), (5)). Only members with a VRAT security training from the last year go on it, and an access stops counting the day after the training&apos;s
        year (§ 14a(6)). A manager who puts themselves on it waits for another manager of the lab to confirm the entry. Leaving the lab or a deactivated account
        ends an entry. Seeing regulated locations is a separate right.
      </Typography>
      <Entries labId={labId} />
      <AddToListForm labId={labId} />
    </Box>
  )
}

function Entries({ labId }: { labId: string }) {
  const list = useVratAccess(labId)
  const { slot: open, openFrom, close, exited } = useDialogSlot<NonNullable<Open>>()
  const show = (entry: VratAccess, step: Step) => (event: MouseEvent<HTMLButtonElement>) => {
    openFrom(event.currentTarget, { entry, step, open: true })
  }
  // The dialog renders in every state, outside the list's branches: ending the last open entry
  // must still run onExited to place the focus.
  return (
    <>
      <EntryTables labId={labId} list={list} show={show} />
      {open && <EntryDialog labId={labId} entry={open.entry} step={open.step} open={open.open} onClose={close} onExited={exited} />}
    </>
  )
}

type TablesProps = {
  labId: string
  list: ReturnType<typeof useVratAccess>
  show: (entry: VratAccess, step: Step) => (event: MouseEvent<HTMLButtonElement>) => void
}

function EntryTables({ labId, list, show }: TablesProps) {
  if (list.data === undefined) {
    if (list.isPending) return <Typography>Loading the VRAT access list…</Typography>
    return <LoadError what="the VRAT access list" error={list.error} onRetry={() => void list.refetch()} />
  }
  const current = list.data.filter((e) => e.ended_at === null)
  const ended = list.data.filter((e) => e.ended_at !== null)
  return (
    <>
      <StaleNotice what="the VRAT access list" query={list} />
      {current.length === 0 ? (
        <Typography sx={{ mb: 2 }}>Nobody is on the VRAT access list.</Typography>
      ) : (
        <TableContainer sx={{ ...regionSx, mb: 2 }}>
          <Table aria-label="People with VRAT access">
            <TableHead>
              <TableRow>
                <TableCell>Workplace</TableCell>
                <TableCell>Username</TableCell>
                <TableCell>Name</TableCell>
                <TableCell>From</TableCell>
                <TableCell>Put on by</TableCell>
                <TableCell>Reason</TableCell>
                <TableCell>Actions</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {current.map((e) => (
                <TableRow key={e.public_id}>
                  <TableCell sx={{ overflowWrap: 'anywhere' }}>{workplaceOf(e)}</TableCell>
                  <TableCell sx={{ overflowWrap: 'anywhere' }}>{e.username}</TableCell>
                  <TableCell>{personName(e)}</TableCell>
                  <TableCell sx={{ whiteSpace: 'nowrap' }}>
                    <time dateTime={e.granted_at}>{moment(e.granted_at)}</time>
                    {e.awaits_confirmation && (
                      <Box component="span" sx={{ display: 'block', whiteSpace: 'normal' }}>
                        waits for a second manager
                      </Box>
                    )}
                  </TableCell>
                  <TableCell sx={{ overflowWrap: 'anywhere' }}>{grantedBy(e)}</TableCell>
                  <TableCell sx={{ overflowWrap: 'break-word' }}>{e.reason}</TableCell>
                  <TableCell>
                    {e.may_confirm && (
                      <Button size="small" aria-label={`Confirm VRAT access of ${e.username}`} onClick={show(e, 'confirm')}>
                        Confirm
                      </Button>
                    )}
                    <Button size="small" aria-label={`End VRAT access of ${e.username}`} onClick={show(e, 'end')}>
                      End access
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}
      <Stack direction="row" spacing={2} useFlexGap sx={{ flexWrap: 'wrap', mb: 3 }}>
        <Link to="/labs/$labId/vrat-access" params={{ labId }}>
          Print the VRAT access list
        </Link>
      </Stack>
      {ended.length > 0 && (
        <>
          <Typography component="h3" variant="subtitle1" gutterBottom>
            Ended entries
          </Typography>
          {/* No control inside and it may scroll sideways: a named region and a tab stop (WCAG 2.1.1). */}
          <TableContainer component="section" tabIndex={0} aria-label="Ended entries table" sx={{ ...regionSx, mb: 2 }}>
            <Table aria-label="Ended entries of the VRAT access list">
              <TableHead>
                <TableRow>
                  <TableCell>Workplace</TableCell>
                  <TableCell>Username</TableCell>
                  <TableCell>From</TableCell>
                  <TableCell>Until</TableCell>
                  <TableCell>Ended by</TableCell>
                  <TableCell>Why it ended</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {ended.map((e) => (
                  <TableRow key={e.public_id}>
                    <TableCell sx={{ overflowWrap: 'anywhere' }}>{workplaceOf(e)}</TableCell>
                    <TableCell sx={{ overflowWrap: 'anywhere' }}>{e.username}</TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>
                      <time dateTime={e.granted_at}>{moment(e.granted_at)}</time>
                    </TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>{e.ended_at && <time dateTime={e.ended_at}>{moment(e.ended_at)}</time>}</TableCell>
                    <TableCell sx={{ overflowWrap: 'anywhere' }}>{endedBy(e)}</TableCell>
                    <TableCell sx={{ overflowWrap: 'break-word' }}>{e.end_reason}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        </>
      )}
    </>
  )
}

/** The member by username, with a reason. Who cannot be on the list gets one message on the field. */
function AddToListForm({ labId }: { labId: string }) {
  const add = useGrantVratAccess(labId)
  const workplaces = useWorkplaces(labId)
  const [failure, setFailure] = useState<string>()
  const [added, setAdded] = useState<VratAccess>()
  const { register, handleSubmit, formState, reset, setError } = useForm<VratAccessInput>({
    resolver: zodResolver(vratAccessSchema),
    defaultValues: { username: '', workplace: '', reason: '' },
  })
  const onSubmit = handleSubmit(({ username, workplace, reason }) => {
    if (add.isPending) return // aria-disabled keeps focus on the button, so guard here
    setFailure(undefined)
    setAdded(undefined)
    add.mutate(
      // The schema trims both fields.
      { username, workplace, reason },
      {
        onSuccess: (entry) => {
          reset()
          setAdded(entry)
        },
        onError: (error) => {
          const known = knownFailure(error)
          if (known) return setError(known.field, { type: 'server', message: known.message }, { shouldFocus: true })
          if (!applyServerErrors(error, ['username', 'workplace', 'reason'], setError)) setFailure(errorMessage(error))
        },
      },
    )
  })
  const message = formState.errors.root?.server?.message ?? failure
  return (
    <Box component="form" onSubmit={onSubmit} noValidate aria-label="Put a member on the VRAT access list" sx={{ mt: 2 }}>
      <Typography component="h3" variant="subtitle1" gutterBottom>
        Put a member on the list
      </Typography>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} sx={{ alignItems: 'flex-start' }}>
        <TextField
          label="Username"
          autoComplete="off"
          hint="An active member of this lab"
          error={formState.errors.username?.message}
          {...register('username')}
        />
        <SelectField
          label="Workplace"
          options={workplaceOptions(workplaces.data)}
          hint="Each workplace keeps its own list (act 281/2002 Sb., § 14a(5))"
          error={formState.errors.workplace?.message}
          {...register('workplace')}
        />
        <TextField label="Reason" hint="Stored for good. Name no person." error={formState.errors.reason?.message} {...register('reason')} />
        <Button type="submit" variant="contained" aria-disabled={add.isPending} sx={{ mt: 1 }}>
          Put on the list
        </Button>
      </Stack>
      {message && (
        <Alert severity="error" sx={{ mt: 2 }}>
          {message}
        </Alert>
      )}
      {added && <Added entry={added} />}
    </Box>
  )
}

/** What the form says it did: a manager's own entry counts once another manager confirms it (#518). */
function Added({ entry }: { entry: VratAccess }) {
  const waits = entry.awaits_confirmation ? ' It counts once another manager of the lab confirms it.' : ''
  return (
    <output>
      Put {entry.username} on the VRAT access list.{waits}
    </output>
  )
}

type KnownFailure = { field: 'username' | 'workplace' | 'reason'; message: string }

/** The answers of the server that name one field: an unknown, inactive or foreign username is one message. */
function knownFailure(error: unknown): KnownFailure | undefined {
  if (!isApiError(error)) return undefined
  if (error.code === 'invalid_user' || unknownUser(error.body)) return { field: 'username', message: 'No active member of this lab has this username' }
  if (error.code === 'already_on_list') return { field: 'username', message: "This member is on this workplace's list already" }
  if (error.code === 'training_required') return { field: 'username', message: 'This member has no VRAT security training from the last year: record it first' }
  if (error.code === 'invalid_workplace') return { field: 'workplace', message: 'Choose a workplace of this lab' }
  if (error.code === 'reason_required') return { field: 'reason', message: 'Say why' }
  return undefined
}

/** The options of the workplace select: an empty first choice, then the lab's workplaces. */
const workplaceOptions = (workplaces: Workplace[] | undefined) => [
  { value: '', label: workplaces === undefined ? 'Loading the workplaces…' : 'Choose a workplace' },
  ...(workplaces ?? []).map((w) => ({ value: w.public_id, label: w.name })),
]

/** The workplace of an entry, or a note for one made before the lists were kept per workplace (#329). */
const workplaceOf = (entry: VratAccess): string => entry.workplace_name ?? 'none: enter again for a workplace'

const unknownUser = (body: unknown) => readProblem(body)?.errors?.some((e) => e.attr === 'username' && e.code === 'does_not_exist') === true

type DialogProps = { labId: string; entry: VratAccess; step: Step; open: boolean; onClose: () => void; onExited: () => void }

const TEXTS = {
  end: {
    title: (u: string) => `End VRAT access of ${u}`,
    description: "From now on they are not on the lab's VRAT access list. The entry stays in the list's history with the reason.",
    confirm: 'End access',
  },
  confirm: {
    title: (u: string) => `Confirm VRAT access of ${u}`,
    description: "They put themselves on the list. From now on the entry counts: they have access to the lab's VRAT at this workplace.",
    confirm: 'Confirm',
  },
} as const

/** A refused end or confirmation the list words itself: the entry changed since it was read. */
function conflict(error: unknown): string | undefined {
  if (isApiError(error, 409) && error.code === 'vrat_access_ended') return 'This entry has ended already. Reload to see it.'
  if (isApiError(error, 409) && error.code === 'nothing_to_confirm') return 'This entry waits for no confirmation any more. Reload to see it.'
  return undefined
}

/** The server's own words for a rule it refused by (422: confirm_own_entry, training_required). */
const refusal = (error: unknown): string => (isApiError(error, 422) ? readProblem(error.body)?.detail : undefined) ?? errorMessage(error)

/** Ends an entry, or confirms a manager's own entry as a second manager (#518), each with a reason the history keeps. */
function EntryDialog({ labId, entry, step, open, onClose, onExited }: DialogProps) {
  const end = useEndVratAccess(labId)
  const confirm = useConfirmVratAccess(labId)
  const text = TEXTS[step]
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<LocationGrantInput>({
    resolver: zodResolver(locationGrantSchema),
    defaultValues: { reason: '' },
  })
  const onSubmit = handleSubmit(({ reason }) => {
    setFailure(undefined)
    const done = {
      onSuccess: onClose,
      onError: (error: unknown) => {
        if (isApiError(error) && error.code === 'reason_required') {
          setError('reason', { type: 'server', message: 'Say why' }, { shouldFocus: true })
          return
        }
        setFailure(conflict(error) ?? (applyServerErrors(error, ['reason'], setError) ? undefined : refusal(error)))
      },
    }
    if (step === 'confirm') confirm.mutate({ entryId: entry.public_id, reason }, done)
    else end.mutate({ entryId: entry.public_id, reason }, done)
  })
  return (
    <ConfirmDialog
      open={open}
      title={text.title(entry.username)}
      description={text.description}
      confirmLabel={text.confirm}
      form={formId}
      pending={end.isPending || confirm.isPending}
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
