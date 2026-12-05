import { useLabGmoList } from '../api/queries'
import { zodResolver } from '@hookform/resolvers/zod'
import { useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { type FieldErrors, type UseFormRegister, useController, useForm, useWatch } from 'react-hook-form'
import { GrowthFields } from '@/components/GrowthFields'
import { ConfirmDialog, SelectField, Stack, TextField, Typography } from '@/components/ui'
import { DiagnosticCultureField } from './StrainFactsFields'
import { isApiError } from '@/lib/api'
import { placeError, REASON_HINT } from '@/lib/forms'
import { GROWTH_FIELDS, growthBody, growthDefaults, mediaListOptions } from '@/lib/growth'
import {
  useAddRestriction,
  useConfirmDeaccession,
  useConfirmEnd,
  useConfirmRiskGroup,
  useDeaccession,
  useProposeDeaccession,
  useProposeEnd,
  useProposeRiskGroup,
  useReclassify,
  useSetGrowth,
  useSetRiskGroup,
  useWithdrawDeaccession,
  useWithdrawEnd,
  useWithdrawRiskGroup,
} from '../api/mutations'
import {
  type AddRestrictionForm,
  addRestrictionSchema,
  CAUSE_LABELS,
  CAUSES,
  type DeaccessionForm,
  type DeaccessionProposal,
  deaccessionSchema,
  emptyRestriction,
  type EndReasonForm,
  endReasonSchema,
  type FinalUse,
  FINAL_USE_LABELS,
  FINAL_USES,
  GMO_CATEGORIES,
  GMO_CATEGORY_LABELS,
  isQuarantinePest,
  options,
  REFERENCE_HINTS,
  gmoOptions,
  RESTRICTION_KINDS,
  RESTRICTION_LABELS,
  type ReclassifyForm,
  reclassifySchema,
  restrictionBody,
  type RiskGroupForm,
  type RiskGroupProposal,
  type StrainGrowthForm,
  strainGrowthSchema,
  riskGroupSchema,
  type RiskGroupValues,
  type RestrictionKind,
  type Strain,
} from '../schemas'
import { permitRefusalText, RISK_GROUP_4_REFUSED, RISK_GROUP_ABOVE_BOX_CAP, RISK_GROUP_STEP_TOO_BIG, strainError } from '../strainErrors'
import { TaxonField } from './TaxonField'
import { today } from '@/lib/dates'

type Common = { labId: string; strain: Strain; open: boolean; onClose: () => void; onExited: () => void }

/**
 * A suggestion read from an official list (#169), offered as the first value of a field. The
 * person still chooses, and still gives the reason: nothing here is sent without the form.
 */
export type RestrictionSuggestion = { kind: RestrictionKind; reference: string; act: string }
/** `entry` is the public id of the annex 7 entry the group would rest on (#169). */
export type RiskGroupSuggestion = { risk_group: string; basis: string; entry: string }

const KIND_OPTIONS = options(RESTRICTION_LABELS, RESTRICTION_KINDS)
const CATEGORY_OPTIONS = [{ value: '', label: 'Choose' }, ...GMO_CATEGORIES.map((value) => ({ value: String(value), label: GMO_CATEGORY_LABELS[value] ?? '' }))]
const RISK_OPTIONS = ['1', '2', '3', '4'].map((value) => ({ value, label: value }))

export function ReclassifyDialog({ labId, strain, open, onClose, onExited }: Common) {
  const reclassify = useReclassify(labId, strain.public_id)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { control, register, handleSubmit, formState, setError } = useForm<ReclassifyForm>({
    resolver: zodResolver(reclassifySchema),
    defaultValues: { taxon: null, identified_on: today(), method: '', reason: '' },
  })
  const errors = formState.errors
  // Registered before the fields below, so a missing taxon is the one focused first.
  const { field: taxonController } = useController({ control, name: 'taxon' })
  const { value: taxon, onChange: onTaxonChange, onBlur: onTaxonBlur, ref: taxonRef } = taxonController
  const onSubmit = handleSubmit((values) => {
    if (!values.taxon) return
    setFailure(undefined)
    reclassify.mutate(
      { taxon: values.taxon.public_id, identified_on: values.identified_on, method: values.method.trim(), reason: values.reason.trim() },
      {
        onSuccess: onClose,
        onError: (error) => setFailure(placeError(error, ['taxon', 'identified_on', 'method', 'reason'], setError, strainError, 'reason')),
      },
    )
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Reclassify ${strain.accession_number ?? 'the strain'}`}
      description="The new identification becomes the current one. The earlier ones stay in the history."
      confirmLabel="Save identification"
      form={formId}
      pending={reclassify.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="New identification" spacing={2} sx={{ mt: 2 }}>
        {/* oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog) */}
        <TaxonField label="Taxon" autoFocus error={errors.taxon?.message} value={taxon ?? null} onChange={onTaxonChange} onBlur={onTaxonBlur} ref={taxonRef} />
        <TextField label="Identified on" hint="YYYY-MM-DD" autoComplete="off" error={errors.identified_on?.message} {...register('identified_on')} />
        <TextField
          label="Method"
          hint="For example 16S rRNA gene sequence. Name no person."
          autoComplete="off"
          error={errors.method?.message}
          {...register('method')}
        />
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} error={errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}

const BASIS_HINT =
  'The list entry, the catalogue or the publication the group comes from. An agent missing from a list is not thereby group 1 (NV 361/2007 Sb., Příloha 7).'
const LOWER_WAITS = 'A lower risk group waits for a manager other than you to confirm it. Until then every rule reads the group the strain has now.'

const WORDS = {
  lower: { effect: LOWER_WAITS, confirm: 'Propose the lower group' },
  raise: { effect: 'A higher group takes effect at once and rises one step at a time.', confirm: 'Save risk group' },
} as const

const riskGroupDefaults = (strain: Strain, suggestion: RiskGroupSuggestion | undefined) => ({
  // #169: a suggestion from a list fills the group and the basis; the reason is the person's.
  risk_group: suggestion?.risk_group ?? String(strain.risk_group),
  basis: suggestion?.basis ?? '',
  reason: '',
})

/** The request body: the basis and reason trimmed, and the entry of the suggestion the person took (#169), if any. Without one the group rests on the words alone, which the annex itself asks for. */
const riskGroupBody = (values: RiskGroupValues, suggestion: RiskGroupSuggestion | undefined) => ({
  ...values,
  basis: values.basis.trim(),
  basis_entry: suggestion?.entry ?? null,
  reason: values.reason.trim(),
})

const RISK_GROUP_REFUSALS: Readonly<Record<string, string>> = {
  risk_group_4_refused: RISK_GROUP_4_REFUSED,
  risk_group_above_box_cap: RISK_GROUP_ABOVE_BOX_CAP,
  risk_group_step_too_big: RISK_GROUP_STEP_TOO_BIG,
}

/** The message of a refusal that names the risk group field, if the error is one. */
function riskGroupRefusal(error: unknown): string | undefined {
  if (!isApiError(error) || error.code === undefined || !Object.hasOwn(RISK_GROUP_REFUSALS, error.code)) return undefined
  return RISK_GROUP_REFUSALS[error.code]
}

/**
 * One dialog for both directions (#174): a raise, or the same group again, goes through at once;
 * a lower group becomes a proposal a manager other than the proposer confirms. Every change
 * states the basis of the new group.
 */
export function RiskGroupDialog({ labId, strain, open, onClose, onExited, suggestion }: Common & { suggestion?: RiskGroupSuggestion }) {
  const change = useSetRiskGroup(labId, strain.public_id)
  const propose = useProposeRiskGroup(labId, strain.public_id)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { control, register, handleSubmit, formState, setError } = useForm<RiskGroupForm, unknown, RiskGroupValues>({
    resolver: zodResolver(riskGroupSchema),
    // #169: a suggestion from a list fills the group and the basis; the reason is the person's.
    defaultValues: riskGroupDefaults(strain, suggestion),
  })
  const chosen = useWatch({ control, name: 'risk_group' })
  const lowering = Number(chosen) < strain.risk_group
  const direction = lowering ? 'lower' : 'raise'
  const onError = (error: unknown) => {
    const refusal = riskGroupRefusal(error)
    if (refusal !== undefined) return setError('risk_group', { type: 'server', message: refusal }, { shouldFocus: true })
    setFailure(placeError(error, ['risk_group', 'basis', 'reason'], setError, strainError, 'reason'))
  }
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    // #169: the entry comes from the suggestion the person took, not from a field of its own.
    // Without one the group rests on the words alone, which the annex itself asks for.
    const body = riskGroupBody(values, suggestion)
    const mutation = lowering ? propose : change
    mutation.mutate(body, { onSuccess: onClose, onError })
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Change the risk group of ${strain.accession_number ?? 'the strain'}`}
      description={`Only with a basis and a reason. The change and both go into the strain's history. ${WORDS[direction].effect}`}
      confirmLabel={WORDS[direction].confirm}
      form={formId}
      pending={change.isPending || propose.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Risk group" spacing={2} sx={{ mt: 2 }}>
        {/* oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog) */}
        <SelectField label="Risk group" options={RISK_OPTIONS} autoFocus error={formState.errors.risk_group?.message} {...register('risk_group')} />
        <TextField label="Basis" hint={BASIS_HINT} multiline minRows={2} error={formState.errors.basis?.message} {...register('basis')} />
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} error={formState.errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}

type RiskGroupProposalProps = Common & { proposal: RiskGroupProposal }

/** A manager other than the proposer confirms the proposal they read: the group drops now. */
export function ConfirmRiskGroupDialog({ labId, strain, proposal, open, onClose, onExited }: RiskGroupProposalProps) {
  const confirm = useConfirmRiskGroup(labId, strain.public_id)
  const [failure, setFailure] = useState<string>()
  const onConfirm = () => {
    setFailure(undefined)
    confirm.mutate(proposal.public_id, { onSuccess: onClose, onError: (error) => setFailure(strainError(error)) })
  }
  return (
    <ConfirmDialog
      open={open}
      title={`Lower the risk group to ${proposal.risk_group}?`}
      description={`The strain leaves the rules of risk group ${proposal.from_risk_group}: a box capped at the lower group may hold its vials, a requester needs less containment, and its shipment may be classed lower.`}
      confirmLabel="Lower the risk group"
      destructive
      pending={confirm.isPending}
      error={failure}
      onConfirm={onConfirm}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack spacing={1} sx={{ mt: 2 }}>
        <Typography>Basis given: {proposal.basis}</Typography>
        <Typography>Reason given: {proposal.reason}</Typography>
      </Stack>
    </ConfirmDialog>
  )
}

export function WithdrawRiskGroupDialog({ labId, strain, proposal, open, onClose, onExited }: RiskGroupProposalProps) {
  const withdraw = useWithdrawRiskGroup(labId, strain.public_id)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<EndReasonForm>({
    resolver: zodResolver(endReasonSchema),
    defaultValues: { reason: '' },
  })
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    withdraw.mutate(
      { proposal: proposal.public_id, reason: values.reason.trim() },
      { onSuccess: onClose, onError: (error) => setFailure(placeError(error, ['reason'], setError, strainError, 'reason')) },
    )
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Withdraw the proposal to lower the risk group of ${strain.accession_number ?? 'the strain'}`}
      description="The strain keeps its risk group. The proposal stays in the history with your reason."
      confirmLabel="Withdraw"
      form={formId}
      pending={withdraw.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Withdraw the proposal" spacing={2} sx={{ mt: 2 }}>
        {/* oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog) */}
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} autoFocus error={formState.errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}

export function AddRestrictionDialog({ labId, strain, open, onClose, onExited, suggestion }: Common & { suggestion?: RestrictionSuggestion }) {
  const add = useAddRestriction(labId, strain.public_id)

  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { control, register, handleSubmit, formState, setError } = useForm<AddRestrictionForm>({
    resolver: zodResolver(addRestrictionSchema),
    // #169: a suggestion from a list fills the kind, the entry and the act; the reason is the
    // person's, and the server refuses what the form would not.
    defaultValues: { ...emptyRestriction, ...suggestion, reason: '' },
  })
  const kind = useWatch({ control, name: 'kind' })
  // #182: a GMO restriction picks the GMO of the lab's list, read once the kind is GMO.
  const gmos = useLabGmoList(labId, kind === 'gmo')
  const errors = formState.errors
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    add.mutate(
      { ...restrictionBody(values), reason: values.reason.trim() },
      {
        onSuccess: onClose,
        onError: (error) => {
          const permit = isApiError(error, 422) ? permitRefusalText(error.code, values.kind) : undefined
          if (permit !== undefined) {
            // The lab's permit refuses the kind; one that holds but does not cover refuses the entry (#170).
            setError(refusedField(error), { type: 'server', message: permit }, { shouldFocus: true })
            return
          }
          setFailure(placeError(error, ['kind', 'reference', 'gmo', 'act', 'gmo_category', 'diagnostic_culture', 'reason'], setError, strainError, 'reason'))
        },
      },
    )
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Add a restriction to ${strain.accession_number ?? 'the strain'}`}
      description="A regulatory list the agent is on. A VRAT or a quarantine pest needs the lab's permit."
      confirmLabel="Add restriction"
      form={formId}
      pending={add.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Restriction" spacing={2} sx={{ mt: 2 }}>
        {/* oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog) */}
        <SelectField label="Kind" options={KIND_OPTIONS} autoFocus error={errors.kind?.message} {...register('kind')} />
        {kind === 'gmo' ? (
          <SelectField label="GMO" hint={REFERENCE_HINTS.gmo} options={gmoOptions(gmos.data ?? [])} error={errors.gmo?.message} {...register('gmo')} />
        ) : (
          <TextField label="List entry" hint={REFERENCE_HINTS[kind]} autoComplete="off" error={errors.reference?.message} {...register('reference')} />
        )}
        <RestrictionExtras kind={kind} errors={errors} register={register} />
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} error={errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}

type Restriction = Strain['restriction_history'][number]
type EndProps = Common & { restriction: Restriction }
type ProposalProps = Common & { restriction: Restriction; proposal: NonNullable<Restriction['end_proposal']> }

/** The first of two steps (#105): the restriction stays in force until a manager confirms. */
export function ProposeEndDialog({ labId, strain, restriction, open, onClose, onExited }: EndProps) {
  const propose = useProposeEnd(labId, strain.public_id)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<EndReasonForm>({
    resolver: zodResolver(endReasonSchema),
    defaultValues: { reason: '' },
  })
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    propose.mutate(
      { restrictionId: restriction.public_id, reason: values.reason.trim() },
      { onSuccess: onClose, onError: (error) => setFailure(placeError(error, ['reason'], setError, strainError, 'reason')) },
    )
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Propose to end the restriction ${restriction.reference}`}
      description={`${RESTRICTION_LABELS[restriction.kind]}: it stays in force until a manager other than you confirms the end. It then ends with this reason and stays in the history.`}
      confirmLabel="Propose"
      form={formId}
      pending={propose.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Propose to end the restriction" spacing={2} sx={{ mt: 2 }}>
        {/* oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog) */}
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} autoFocus error={formState.errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}

/** A manager other than the proposer confirms the proposal they read: the restriction ends now. */
export function ConfirmEndDialog({ labId, strain, restriction, proposal, open, onClose, onExited }: ProposalProps) {
  const confirm = useConfirmEnd(labId, strain.public_id)
  const [failure, setFailure] = useState<string>()
  const onConfirm = () => {
    setFailure(undefined)
    confirm.mutate(
      { restrictionId: restriction.public_id, proposal: proposal.public_id },
      { onSuccess: onClose, onError: (error) => setFailure(strainError(error)) },
    )
  }
  return (
    <ConfirmDialog
      open={open}
      title={`End the restriction ${restriction.reference}?`}
      description={`${RESTRICTION_LABELS[restriction.kind]}: the strain leaves the rules of a regulated agent. Its vials' places show again and its requests need no manager's approval or second person.`}
      confirmLabel="End restriction"
      destructive
      pending={confirm.isPending}
      error={failure}
      onConfirm={onConfirm}
      onClose={onClose}
      onExited={onExited}
    >
      <Typography sx={{ mt: 2 }}>Reason given: {proposal.reason}</Typography>
    </ConfirmDialog>
  )
}

export function WithdrawEndDialog({ labId, strain, restriction, proposal, open, onClose, onExited }: ProposalProps) {
  const withdraw = useWithdrawEnd(labId, strain.public_id)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<EndReasonForm>({
    resolver: zodResolver(endReasonSchema),
    defaultValues: { reason: '' },
  })
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    withdraw.mutate(
      { restrictionId: restriction.public_id, proposal: proposal.public_id, reason: values.reason.trim() },
      { onSuccess: onClose, onError: (error) => setFailure(placeError(error, ['reason'], setError, strainError, 'reason')) },
    )
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Withdraw the proposal to end ${restriction.reference}`}
      description="The restriction stays in force. The proposal stays in the history with your reason."
      confirmLabel="Withdraw"
      form={formId}
      pending={withdraw.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Withdraw the proposal" spacing={2} sx={{ mt: 2 }}>
        {/* oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog) */}
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} autoFocus error={formState.errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}

export function GrowthDialog({ labId, strain, open, onClose, onExited }: Common) {
  const change = useSetGrowth(labId, strain.public_id)
  const media = useQuery(mediaListOptions(labId))
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<StrainGrowthForm>({
    resolver: zodResolver(strainGrowthSchema),
    defaultValues: { ...growthDefaults(strain.growth), reason: '' },
  })
  const errors = formState.errors
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    change.mutate(
      { ...growthBody(values), reason: values.reason.trim() },
      { onSuccess: onClose, onError: (error) => setFailure(placeError(error, [...GROWTH_FIELDS, 'reason'], setError, strainError, 'reason')) },
    )
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Growth conditions of ${strain.accession_number ?? 'the strain'}`}
      description="The medium, temperature and atmosphere the strain is grown in. A passage records its own, starting from these. The change and the reason go into the strain's history."
      confirmLabel="Save growth conditions"
      form={formId}
      pending={change.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Growth conditions" spacing={2} sx={{ mt: 2 }}>
        <GrowthFields
          register={(name) => register(name)}
          errors={errors}
          media={media.data?.results}
          mediaFailed={media.isError && media.data === undefined}
          current={strain.growth.medium}
          // oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog)
          autoFocus
        />
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} error={errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}

// Deaccession (#20).

const CAUSE_OPTIONS = [{ value: '', label: 'Choose' }, ...options(CAUSE_LABELS, CAUSES)]
const FINAL_USE_OPTIONS = [{ value: '', label: 'Choose' }, ...options(FINAL_USE_LABELS, FINAL_USES)]
const LEAVES = 'Its open requests are cancelled and its vials still in stock are marked for destruction. The strain, its number and its history stay.'
const KEPT = 'A final use of transfer to a collection or storage keeps the vials where they are.'
const DEACCESSION_FIELDS = ['cause', 'reason', 'final_use'] as const

function useDeaccessionForm(needsFinalUse: boolean) {
  return useForm<DeaccessionForm>({ resolver: zodResolver(deaccessionSchema(needsFinalUse)), defaultValues: { cause: '', reason: '', final_use: '' } })
}

/** The form's values as the API takes them, or undefined while the cause is not chosen. */
function leaving(values: DeaccessionForm) {
  const cause = CAUSES.find((c) => c === values.cause)
  const finalUse: FinalUse | '' = FINAL_USES.find((f) => f === values.final_use) ?? ''
  return cause === undefined ? undefined : { cause, reason: values.reason.trim(), final_use: finalUse }
}

/** One step, for a strain that is not regulated: it leaves now. */
export function DeaccessionDialog({ labId, strain, open, onClose, onExited }: Common) {
  const leave = useDeaccession(labId, strain.public_id)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useDeaccessionForm(false)
  const onSubmit = handleSubmit((values) => {
    const body = leaving(values)
    if (body === undefined) return
    setFailure(undefined)
    leave.mutate(body, {
      onSuccess: onClose,
      onError: (error) => setFailure(placeError(error, DEACCESSION_FIELDS, setError, strainError, 'reason')),
    })
  })
  return (
    <ConfirmDialog
      open={open}
      destructive
      title={`Deaccession ${strain.accession_number ?? 'the strain'}?`}
      description={`The strain leaves the collection for good. ${LEAVES}`}
      confirmLabel="Deaccession"
      form={formId}
      pending={leave.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Deaccession" spacing={2} sx={{ mt: 2 }}>
        <SelectField label="Cause" options={CAUSE_OPTIONS} error={formState.errors.cause?.message} {...register('cause')} />
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} error={formState.errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}

/** The first of two steps for a regulated strain (ADR 0009): it stays until a manager confirms. */
export function ProposeDeaccessionDialog({ labId, strain, open, onClose, onExited }: Common) {
  const propose = useProposeDeaccession(labId, strain.public_id)
  const pest = isQuarantinePest(strain)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useDeaccessionForm(pest)
  const onSubmit = handleSubmit((values) => {
    const body = leaving(values)
    if (body === undefined) return
    setFailure(undefined)
    propose.mutate(body, {
      onSuccess: onClose,
      onError: (error) => setFailure(placeError(error, DEACCESSION_FIELDS, setError, strainError, 'reason')),
    })
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Propose to deaccession ${strain.accession_number ?? 'the strain'}`}
      description={`The strain is regulated: it stays in the collection until a manager other than you confirms. ${LEAVES}${pest ? ` ${KEPT}` : ''}`}
      confirmLabel="Propose"
      form={formId}
      pending={propose.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Propose the deaccession" spacing={2} sx={{ mt: 2 }}>
        {/* oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog) */}
        <SelectField label="Cause" options={CAUSE_OPTIONS} autoFocus error={formState.errors.cause?.message} {...register('cause')} />
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} error={formState.errors.reason?.message} {...register('reason')} />
        {pest && (
          <SelectField
            label="Final use"
            hint="A quarantine pest: what becomes of the material, as its authorisation states (Regulation (EU) 2019/829)."
            options={FINAL_USE_OPTIONS}
            error={formState.errors.final_use?.message}
            {...register('final_use')}
          />
        )}
      </Stack>
    </ConfirmDialog>
  )
}

type DeaccessionProposalProps = Common & { proposal: DeaccessionProposal }

/** A manager other than the proposer confirms the proposal they read: the strain leaves now. */
export function ConfirmDeaccessionDialog({ labId, strain, proposal, open, onClose, onExited }: DeaccessionProposalProps) {
  const confirm = useConfirmDeaccession(labId, strain.public_id)
  const [failure, setFailure] = useState<string>()
  const kept = proposal.final_use === 'collection' || proposal.final_use === 'storage'
  const onConfirm = () => {
    setFailure(undefined)
    confirm.mutate(proposal.public_id, { onSuccess: onClose, onError: (error) => setFailure(strainError(error)) })
  }
  return (
    <ConfirmDialog
      open={open}
      title={`Deaccession ${strain.accession_number ?? 'the strain'}?`}
      description={`The strain leaves the collection for good. ${kept ? 'Its open requests are cancelled and its vials stay where they are, for the final use stated. The strain, its number and its history stay.' : LEAVES}`}
      confirmLabel="Deaccession"
      destructive
      pending={confirm.isPending}
      error={failure}
      onConfirm={onConfirm}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack spacing={1} sx={{ mt: 2 }}>
        <Typography>Cause: {CAUSE_LABELS[proposal.cause]}</Typography>
        <Typography>Reason given: {proposal.reason}</Typography>
        {proposal.final_use && <Typography>Final use: {FINAL_USE_LABELS[proposal.final_use]}</Typography>}
      </Stack>
    </ConfirmDialog>
  )
}

export function WithdrawDeaccessionDialog({ labId, strain, proposal, open, onClose, onExited }: DeaccessionProposalProps) {
  const withdraw = useWithdrawDeaccession(labId, strain.public_id)
  const formId = useId()
  const [failure, setFailure] = useState<string>()
  const { register, handleSubmit, formState, setError } = useForm<EndReasonForm>({
    resolver: zodResolver(endReasonSchema),
    defaultValues: { reason: '' },
  })
  const onSubmit = handleSubmit((values) => {
    setFailure(undefined)
    withdraw.mutate(
      { proposal: proposal.public_id, reason: values.reason.trim() },
      { onSuccess: onClose, onError: (error) => setFailure(placeError(error, ['reason'], setError, strainError, 'reason')) },
    )
  })
  return (
    <ConfirmDialog
      open={open}
      title={`Withdraw the proposal to deaccession ${strain.accession_number ?? 'the strain'}`}
      description="The strain stays in the collection. The proposal stays in the history with your reason."
      confirmLabel="Withdraw"
      form={formId}
      pending={withdraw.isPending}
      error={failure}
      onClose={onClose}
      onExited={onExited}
    >
      <Stack component="form" id={formId} onSubmit={onSubmit} noValidate aria-label="Withdraw the proposal" spacing={2} sx={{ mt: 2 }}>
        {/* oxlint-disable-next-line jsx-a11y/no-autofocus -- a form dialog opens on its first field (WAI-ARIA dialog) */}
        <TextField label="Reason" hint={REASON_HINT} multiline minRows={2} autoFocus error={formState.errors.reason?.message} {...register('reason')} />
      </Stack>
    </ConfirmDialog>
  )
}

/** The field a permit or notice refusal lands on: the kind for a missing permit, the checkbox for a diagnostic culture (#181), else the entry. */
function refusedField(error: unknown): 'kind' | 'reference' | 'diagnostic_culture' {
  if (!isApiError(error)) return 'reference'
  if (error.code === 'lab_authorisation_required') return 'kind'
  return error.code === 'diagnostic_designation_required' ? 'diagnostic_culture' : 'reference'
}

/** The field only some kinds have in the Add restriction dialog: the act, the GMO category, a RAT's diagnostic culture (#181). */
function RestrictionExtras({
  kind,
  errors,
  register,
}: {
  kind: string
  errors: FieldErrors<AddRestrictionForm>
  register: UseFormRegister<AddRestrictionForm>
}) {
  if (kind === 'dual_use')
    return <TextField label="Act Annex I was read in" hint="For example (EU) 2025/2003" autoComplete="off" error={errors.act?.message} {...register('act')} />
  if (kind === 'gmo')
    return <SelectField label="Contained use category" options={CATEGORY_OPTIONS} error={errors.gmo_category?.message} {...register('gmo_category')} />
  if (kind === 'cz_rat') return <DiagnosticCultureField message={errors.diagnostic_culture?.message} {...register('diagnostic_culture')} />
  return null
}
