import { zodResolver } from '@hookform/resolvers/zod'
import { useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import { GrowthFields } from '@/components/GrowthFields'
import { CheckboxField, ConfirmDialog, SelectField, Stack, TextField, Typography } from '@/components/ui'
import { isApiError, readProblem } from '@/lib/api'
import { placeError, REASON_HINT } from '@/lib/forms'
import { type Growth, type GrowthBody, type GrowthForm, GROWTH_FIELDS, growthBody, growthDefaults, growthSchema, mediaListOptions } from '@/lib/growth'
import { useNotifyEscape, usePlace, usePreserve, useReportLoss, useRevive, useSetVialStatus, useSubculture } from '../api/mutations'
import {
  AUTHORITY_NAMES,
  type BoxChoice,
  emptyEscapeNotice,
  emptyLossReport,
  type EscapeAuthority,
  type EscapeNoticeForm,
  escapeNoticeSchema,
  emptyPreserve,
  DESTROYED_BY_RECORD,
  LOSS_DUTY,
  type LossReportForm,
  lossReportSchema,
  nextStates,
  type Passage,
  type PlaceForm,
  type PlaceValues,
  placeSchema,
  type PreserveForm,
  type PreserveValues,
  preserveSchema,
  type StatusForm,
  statusSchema,
  type Vial,
  VIAL_STATUS_LABELS,
} from '../schemas'
import { vialError } from '../vialErrors'
import { BoxesWait, PlaceFields, PreserveFields } from './VialDialogFields'

type Common = { labId: string; strainId: string; open: boolean; onClose: () => void; onExited: () => void }

// A failed box load is no empty list: "no boxes" would read as a lab without storage.
const BOXES_FAILED = 'Could not load the boxes. Close this dialog and try again.'
const BOXES_FAILED_PRESERVE =
  'Could not load the boxes, so the vials cannot be placed now. Close this dialog and try again, or preserve them and place them later.'

type PreserveProps = Common & { accession: string; passages: readonly Passage[]; boxes: readonly BoxChoice[] | undefined; boxesFailed?: boolean }

const PRESERVE_FIELDS = ['passage', 'method', 'purpose', 'cryoprotectant', 'preserved_on', 'vial_count', 'box'] as const

const preserveBody = (values: PreserveValues) => ({
  passage: values.passage,
  method: values.method,
  purpose: values.purpose,
  cryoprotectant: values.cryoprotectant.trim(),
  preserved_on: values.preserved_on,
  vial_count: values.vial_count,
  box: values.box || null,
  within_permit: values.within_permit,
})

/** What the dialog asks after the server named a permit quantity the app does not measure (#170). */
export const WITHIN_PERMIT_ASKED = 'Confirm the lab stays within its permit, then preserve again.'

export function PreserveBatchDialog({ labId, strainId, accession, passages, boxes, boxesFailed, open, onClose, onExited }: PreserveProps) {
  const preserve = usePreserve(labId, strainId)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  // The permit's quantity in the server's sentence: only the server knows the permits (#170).
  const [limit, setLimit] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<PreserveForm, unknown, PreserveValues>({
    resolver: zodResolver(preserveSchema),
    defaultValues: emptyPreserve(passages.at(-1)?.public_id),
  })
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    preserve.mutate(preserveBody(values), {
      onSuccess: onClose,
      onError: (error) => {
        if (isApiError(error, 422) && error.code === 'within_permit_unconfirmed') {
          setLimit(readProblem(error.body)?.detail)
          setFailure(WITHIN_PERMIT_ASKED)
          return
        }
        setFailure(placeError(error, PRESERVE_FIELDS, setError, vialError))
      },
    })
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Preserve a batch of ${accession}`}
      description="A new batch of vials from one passage. With a box, the vials go into its free positions row by row."
      confirmLabel="Preserve batch"
      form={formId}
      pending={preserve.isPending}
      error={failure ?? (boxesFailed ? BOXES_FAILED_PRESERVE : undefined)}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="New batch" spacing={2} sx={{ mt: 2 }}>
        <PreserveFields register={register} errors={formState.errors} passages={passages} boxes={boxes} boxesFailed={boxesFailed} />
        {limit !== undefined && (
          <>
            <Typography variant="body2">{limit}</Typography>
            <CheckboxField label="The lab stays within this quantity of its permit" {...register('within_permit')} />
          </>
        )}
      </Stack>
    </ConfirmDialog>
  )
}

type VialProps = Common & { vial: Vial }

type PlaceProps = VialProps & {
  boxes: readonly BoxChoice[] | undefined
  boxesFailed?: boolean
  /** After the server placed or moved the vial, before the dialog closes. */
  onPlaced?: () => void
}

/** The words of the dialog: a vial in no box is placed, one in a box is moved. */
const PLACE_TEXTS = {
  place: { verb: 'Place', confirm: 'Place vial' },
  move: { verb: 'Move', confirm: 'Move vial' },
}

const placeDefaults = (location: Vial['location']): PlaceForm => ({
  box: location?.box ?? '',
  row: location ? String(location.row) : '',
  col: location ? String(location.col) : '',
})

export function PlaceVialDialog({ labId, strainId, vial, boxes, boxesFailed, open, onClose, onExited, onPlaced }: PlaceProps) {
  const place = usePlace(labId, strainId)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { control, register, handleSubmit, formState, setError, setValue } = useForm<PlaceForm, unknown, PlaceValues>({
    resolver: zodResolver(placeSchema),
    defaultValues: placeDefaults(vial.location),
  })
  const boxId = useWatch({ control, name: 'box' })
  const box = boxes?.find((b) => b.public_id === boxId)
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    place.mutate(
      { vialId: vial.public_id, ...values },
      {
        onSuccess: () => {
          onPlaced?.()
          onClose()
        },
        onError: (error) => setFailure(placeError(error, ['box', 'row', 'col'], setError, vialError)),
      },
    )
  })
  const words = PLACE_TEXTS[vial.placed ? 'move' : 'place']
  return (
    <ConfirmDialog
      open={open}
      title={`${words.verb} vial ${vial.label}`}
      description="Choose the box and the position. A move keeps the old position in the vial's history."
      confirmLabel={words.confirm}
      form={formId}
      pending={place.isPending}
      error={failure ?? (boxesFailed ? BOXES_FAILED : undefined)}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Position" spacing={2} sx={{ mt: 2 }}>
        {boxes ? <PlaceFields register={register} errors={formState.errors} setValue={setValue} boxes={boxes} box={box} /> : <BoxesWait failed={boxesFailed} />}
      </Stack>
    </ConfirmDialog>
  )
}

type StatusProps = VialProps & {
  /** The strain was deaccessioned with its material destroyed (#150): its vials go only to destruction. */
  materialDestroyed: boolean
  /** The strain is a VRAT or RAT: a loss is reported to the police (act 281/2002 Sb., § 5(5), #159). */
  lossReported: boolean
}

export function VialStatusDialog({ labId, strainId, vial, materialDestroyed, lossReported, open, onClose, onExited }: StatusProps) {
  const change = useSetVialStatus(labId, strainId)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const states = nextStates(vial, materialDestroyed)
  const found = materialDestroyed && vial.status === 'lost' ? ' Its strain was deaccessioned and its material destroyed: a found vial goes to destruction.' : ''
  const destruction = states.includes('to_destroy') ? ` ${DESTROYED_BY_RECORD}` : ''

  const { register, handleSubmit, formState, setError, control } = useForm<StatusForm>({
    resolver: zodResolver(statusSchema),
    defaultValues: { status: states[0] ?? 'available', reason: '' },
  })
  // The duty shows with the choice, before the person saves it: it describes the select.
  const chosen = useWatch({ control, name: 'status' })
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    change.mutate(
      { vialId: vial.public_id, status: values.status, reason: values.reason.trim() },
      {
        onSuccess: onClose,
        onError: (error) => setFailure(placeError(error, ['status', 'reason'], setError, vialError, 'reason')),
      },
    )
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Change the state of vial ${vial.label}`}
      description={`Now ${VIAL_STATUS_LABELS[vial.status].toLowerCase()}.${found}${destruction} A vial that is consumed, lost or entered in error leaves its position.`}
      confirmLabel="Save state"
      form={formId}
      pending={change.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="New state" spacing={2} sx={{ mt: 2 }}>
        <SelectField
          label="New state"
          options={states.map((value) => ({ value, label: VIAL_STATUS_LABELS[value] }))}
          // oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog)
          autoFocus
          hint={lossReported && chosen === 'lost' ? LOSS_DUTY : undefined}
          error={formState.errors.status?.message}
          {...register('status')}
        />
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} error={formState.errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}

type LossReportProps = VialProps & {
  /** When the vial went lost, as the list read it: the loss the report is of. */
  lostAt: string
}

/**
 * Records that the loss of a VRAT or RAT vial was reported to the police (#159, act 281/2002 Sb.,
 * § 5(5)): the day, the reference the police gave, and why. Managers only; the server decides.
 */
export function LossReportDialog({ labId, strainId, vial, lostAt, open, onClose, onExited }: LossReportProps) {
  const report = useReportLoss(labId, strainId)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<LossReportForm>({
    resolver: zodResolver(lossReportSchema),
    defaultValues: emptyLossReport(),
  })
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    report.mutate(
      { vialId: vial.public_id, lost_at: lostAt, reported_on: values.reported_on, reference: values.reference.trim(), reason: values.reason.trim() },
      {
        onSuccess: onClose,
        onError: (error) => setFailure(placeError(error, ['reported_on', 'reference', 'reason'], setError, vialError, 'reason')),
      },
    )
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Record the police report of vial ${vial.label}`}
      description="Act 281/2002 Sb., § 5(5): the loss of a highly risky or risky agent is reported to the Police of the Czech Republic without undue delay. Record when it was reported and the reference the police gave."
      confirmLabel="Record report"
      form={formId}
      pending={report.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Police report" spacing={2} sx={{ mt: 2 }}>
        <TextField
          label="Reported on"
          hint="YYYY-MM-DD"
          autoComplete="off"
          // oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog)
          autoFocus
          error={formState.errors.reported_on?.message}
          {...register('reported_on')}
        />
        <TextField
          label="Police reference"
          hint="As the police wrote it. Name no person."
          autoComplete="off"
          error={formState.errors.reference?.message}
          {...register('reference')}
        />
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} error={formState.errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}

type EscapeNoticeProps = LossReportProps & { authority: EscapeAuthority }

/** Every loss of a VRAT, RAT or quarantine pest vial is an escape its authority is told of (#184, #397). */
const ESCAPE_SOURCES: Record<EscapeAuthority, string> = {
  sujb: 'Act 281/2002 Sb., § 13 l) and § 17c(1) c): an escape of a highly risky or risky agent is notified to SÚJB without undue delay.',
  ukzuz: 'Regulation (EU) 2019/829, Art. 8(b): an escape of quarantine material is notified to ÚKZÚZ immediately.',
}

export function EscapeNoticeDialog({ labId, strainId, vial, lostAt, authority, open, onClose, onExited }: EscapeNoticeProps) {
  const notify = useNotifyEscape(labId, strainId)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<EscapeNoticeForm>({
    resolver: zodResolver(escapeNoticeSchema),
    defaultValues: emptyEscapeNotice(),
  })
  const name = AUTHORITY_NAMES[authority]
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    notify.mutate(
      { vialId: vial.public_id, lost_at: lostAt, authority, notified_on: values.notified_on, reference: values.reference.trim(), reason: values.reason.trim() },
      {
        onSuccess: onClose,
        onError: (error) => setFailure(placeError(error, ['notified_on', 'reference', 'reason'], setError, vialError, 'reason')),
      },
    )
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Record the escape notice of vial ${vial.label} to ${name}`}
      description={`${ESCAPE_SOURCES[authority]} A lost vial counts as an escape. Record when it was notified and the reference ${name} gave.`}
      confirmLabel="Record notice"
      form={formId}
      pending={notify.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Escape notice" spacing={2} sx={{ mt: 2 }}>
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
          label={`${name} reference`}
          hint="As the authority wrote it. Name no person."
          autoComplete="off"
          error={formState.errors.reference?.message}
          {...register('reference')}
        />
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} error={formState.errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}

type StepProps = Common & {
  /** The strain's own conditions: what the new passage records unless the person changes them. */
  strainGrowth: Growth
  title: string
  description: string
  confirmLabel: string
  label: string
  destructive?: boolean
  pending: boolean
  send: (growth: GrowthBody | undefined, options: { onSuccess: () => void; onError: (error: unknown) => void }) => void
}

/**
 * A revival or a subculture starts a passage (#79). It records the medium, temperature and
 * atmosphere it used: the fields start as the strain's. Left as they are, nothing is sent and
 * the server records the strain's; changed, the conditions of this passage are sent whole.
 */
function GrowthStepDialog({ labId, strainGrowth, title, description, confirmLabel, label, destructive, pending, send, open, onClose, onExited }: StepProps) {
  const media = useQuery(mediaListOptions(labId))
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<GrowthForm>({
    resolver: zodResolver(growthSchema),
    defaultValues: growthDefaults(strainGrowth),
  })
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    const body = growthBody(values)
    const unchanged = JSON.stringify(body) === JSON.stringify(growthBody(growthDefaults(strainGrowth)))
    send(unchanged ? undefined : body, { onSuccess: onClose, onError: (error) => setFailure(placeError(error, GROWTH_FIELDS, setError, vialError)) })
  })
  return (
    <ConfirmDialog
      open={open}
      title={title}
      description={description}
      confirmLabel={confirmLabel}
      destructive={destructive ?? false}
      form={formId}
      pending={pending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label={label} spacing={2} sx={{ mt: 2 }}>
        <GrowthFields
          register={(name) => register(name)}
          errors={formState.errors}
          media={media.data?.results}
          mediaFailed={media.isError && media.data === undefined}
          current={strainGrowth.medium}
          // oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog)
          autoFocus={!destructive}
        />
      </Stack>
    </ConfirmDialog>
  )
}

export function ReviveDialog({ labId, strainId, vial, strainGrowth, open, onClose, onExited }: VialProps & { strainGrowth: Growth }) {
  const revive = useRevive(labId, strainId)
  return (
    <GrowthStepDialog
      labId={labId}
      strainId={strainId}
      strainGrowth={strainGrowth}
      title={`Revive vial ${vial.label}?`}
      description="The vial is used up and leaves its position, and a new passage starts from it. This cannot be undone. Record how the culture is grown."
      confirmLabel="Revive vial"
      label="Growth conditions of the revival"
      destructive
      pending={revive.isPending}
      send={(growth, options) => revive.mutate({ vialId: vial.public_id, growth }, options)}
      open={open}
      onClose={onClose}
      onExited={onExited}
    />
  )
}

export function SubcultureDialog({ labId, strainId, passage, strainGrowth, open, onClose, onExited }: Common & { passage: Passage; strainGrowth: Growth }) {
  const subculture = useSubculture(labId, strainId)
  return (
    <GrowthStepDialog
      labId={labId}
      strainId={strainId}
      strainGrowth={strainGrowth}
      title={`Subculture passage ${passage.number}`}
      description={`Records passage ${passage.number + 1}, grown from passage ${passage.number}. Record how the culture is grown.`}
      confirmLabel="Record subculture"
      label="Growth conditions of the subculture"
      pending={subculture.isPending}
      send={(growth, options) => subculture.mutate({ sourcePassage: passage.public_id, growth }, options)}
      open={open}
      onClose={onClose}
      onExited={onExited}
    />
  )
}
