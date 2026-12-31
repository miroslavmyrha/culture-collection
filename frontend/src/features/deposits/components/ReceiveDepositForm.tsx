import { zodResolver } from '@hookform/resolvers/zod'
import { useMemo, useRef, useState } from 'react'
import { type FieldErrors, FormProvider, useController, useForm, type UseFormRegister, useWatch } from 'react-hook-form'
import { useUnsavedGuard } from '@/components/UnsavedGuard'
import { Alert, Box, Button, SelectField, Stack, TextField, Typography } from '@/components/ui'
import { errorMessage } from '@/lib/api'
import { type FocusReturn, rememberFocus } from '@/lib/focus'
import { applyServerErrors } from '@/lib/forms'
import { useReceiveDeposit } from '../api/mutations'
import {
  CONDITION_LABELS,
  CONDITIONS,
  type Deposit,
  type Depositor,
  emptyTerms,
  options,
  type ReceiveForm,
  type ReceiveValues,
  receiveSchema,
  STATEMENT_LABELS,
  STATEMENTS,
  statedBody,
  statedKinds,
  termsBody,
} from '../schemas'
import { statementRefusal } from '../receiptErrors'
import { DepositorDialog } from './DepositorDialog'
import { DepositorField } from './DepositorField'
import { TERMS_FIELDS, TermsFields } from './TermsFields'
import { countryOptions } from '@/lib/countries'
import { today } from '@/lib/dates'

type Props = { labId: string; onReceived: (deposit: Deposit) => void }

const FIELDS = [
  'depositor',
  'received_on',
  'sent_from',
  'name_as_received',
  'stated',
  'vrat_entry',
  'quarantine_entry',
  'condition',
  'condition_note',
  'depositor_passages',
  ...TERMS_FIELDS,
] as const

const defaults = (): ReceiveForm => ({
  depositor: null,
  received_on: today(),
  condition: 'intact',
  condition_note: '',
  name_as_received: '',
  depositor_passages: '',
  sent_from: '',
  stated: '',
  vrat_entry: '',
  quarantine_entry: '',
  terms: emptyTerms(),
})

/** What the server is sent for a filled form: the depositor by id, the passages as a number or none, the terms as the API takes them. */
function receiptBody(values: ReceiveValues, depositor: Depositor) {
  return {
    depositor: depositor.public_id,
    received_on: values.received_on,
    condition: values.condition,
    condition_note: values.condition_note,
    name_as_received: values.name_as_received,
    depositor_passages: values.depositor_passages === '' ? null : Number(values.depositor_passages),
    sent_from: values.sent_from,
    stated_restrictions: statedBody(values),
    terms: termsBody(values.terms),
  }
}

/** What the note on the condition asks for: about the material when it is intact, what was wrong otherwise. */
const NOTE_HINTS = { intact: 'Optional. About the material: name no person.', other: 'Say what was wrong with it. Name no person.' }

type FieldProps = { register: UseFormRegister<ReceiveForm>; errors: FieldErrors<ReceiveForm> }
type ReceiptProps = FieldProps & { condition: ReceiveForm['condition']; stated: ReceiveForm['stated'] }

const STATEMENT_OPTIONS = [{ value: '', label: 'Choose what the depositor states' }, ...options(STATEMENT_LABELS, STATEMENTS)]

/** #455: what the depositor states, and the entry of each list it names. */
function StatementFields({ register, errors, stated }: FieldProps & { stated: ReceiveForm['stated'] }) {
  const kinds = statedKinds(stated)
  return (
    <>
      <SelectField
        label="VRAT or quarantine pest"
        hint="Required. What the depositor states: either is received only under a permit of the lab that covers it."
        options={STATEMENT_OPTIONS}
        error={errors.stated?.message}
        {...register('stated')}
      />
      {kinds.includes('cz_vrat') && (
        <TextField
          label="VRAT list entry"
          hint="The entry in Annex 1 of decree 474/2002 Sb., for example annex-1 I.II 2"
          autoComplete="off"
          error={errors.vrat_entry?.message}
          {...register('vrat_entry')}
        />
      )}
      {kinds.includes('quarantine_pest') && (
        <TextField
          label="Quarantine pest list entry"
          hint="The entry in Annex II of Implementing Regulation (EU) 2019/2072, for example B.2.2"
          autoComplete="off"
          error={errors.quarantine_entry?.message}
          {...register('quarantine_entry')}
        />
      )}
    </>
  )
}

/** What came and in what state: the date, the name as received, what the depositor states of it, the condition and its note, the passages. */
function ReceiptFields({ register, errors, condition, stated }: ReceiptProps) {
  // Required: the empty first choice asks for one instead of saying "Unknown".
  const countries = useMemo(() => [{ value: '', label: 'Choose a country' }, ...countryOptions().filter((o) => o.value !== '')], [])
  return (
    <>
      <TextField label="Received on" hint="YYYY-MM-DD" autoComplete="off" error={errors.received_on?.message} {...register('received_on')} />
      <SelectField
        label="Sent from"
        hint="Required, the Czech Republic too. A VRAT, RAT or GMO from abroad owes its authority a notice."
        options={countries}
        error={errors.sent_from?.message}
        {...register('sent_from')}
      />
      <TextField
        label="Name as received"
        hint="As the depositor gave it. The strain keeps it unchanged."
        autoComplete="off"
        error={errors.name_as_received?.message}
        {...register('name_as_received')}
      />
      <StatementFields register={register} errors={errors} stated={stated} />
      <SelectField label="Condition on arrival" options={options(CONDITION_LABELS, CONDITIONS)} error={errors.condition?.message} {...register('condition')} />
      <TextField
        label="Note on the condition"
        hint={NOTE_HINTS[condition === 'intact' ? 'intact' : 'other']}
        multiline
        minRows={2}
        error={errors.condition_note?.message}
        {...register('condition_note')}
      />
      <TextField
        label="Passages stated by the depositor"
        hint="Optional. How many times it was subcultured before it came."
        inputMode="numeric"
        autoComplete="off"
        error={errors.depositor_passages?.message}
        {...register('depositor_passages')}
      />
    </>
  )
}

/** An error line, or nothing. */
function FormError({ message }: { message: string | undefined }) {
  if (!message) return null
  return <Alert severity="error">{message}</Alert>
}

/**
 * For curators: the material arrived. One page: who deposited it, what came and in what
 * state, and the terms under which it may be used. Saving records the deposit as received,
 * with its terms as version 1; the check and the decision follow on the deposit's page.
 */
export function ReceiveDepositForm({ labId, onReceived }: Props) {
  const receive = useReceiveDeposit(labId)
  const [failure, setFailure] = useState<string>()
  const [adding, setAdding] = useState<{ open: boolean } | null>(null)
  const spot = useRef<FocusReturn | null>(null)
  const form = useForm<ReceiveForm, unknown, ReceiveValues>({ resolver: zodResolver(receiveSchema), defaultValues: defaults() })
  const { control, register, handleSubmit, formState, setError } = form
  // Before every register() below: the first invalid field focused is the first on the form.
  const { field: depositorController } = useController({ control, name: 'depositor' })
  const { value: depositor, onChange: onDepositorChange, onBlur: onDepositorBlur, name: depositorName, ref: depositorRef } = depositorController
  const [condition, stated] = useWatch({ control, name: ['condition', 'stated'] })
  const errors = formState.errors
  const guard = useUnsavedGuard(formState.isDirty)

  const onSubmit = handleSubmit((values) => {
    if (receive.isPending) return // aria-disabled keeps focus on the button, so guard here
    if (!values.depositor) return // the schema refused it already
    setFailure(undefined)
    const body = receiptBody(values, values.depositor)
    receive.mutate(body, {
      onSuccess: (deposit) => {
        guard.allowLeaving() // the move to the saved deposit is not a way out of the form
        onReceived(deposit)
      },
      onError: (error) => {
        const refusal = statementRefusal(error, body.stated_restrictions)
        if (refusal) setError(refusal.field, { type: 'server', message: refusal.message }, { shouldFocus: true })
        else setFailure(applyServerErrors(error, FIELDS, setError) ? undefined : errorMessage(error))
      },
    })
  })

  return (
    <FormProvider {...form}>
      <Box component="form" onSubmit={onSubmit} noValidate aria-label="Receive a deposit">
        <Stack spacing={2} sx={{ maxWidth: 640 }}>
          <Typography component="h2" variant="h6">
            Depositor
          </Typography>
          <DepositorField
            labId={labId}
            error={errors.depositor?.message}
            value={depositor ?? null}
            onChange={onDepositorChange}
            onBlur={onDepositorBlur}
            name={depositorName}
            ref={depositorRef}
          />
          <Box>
            <Button
              onClick={(event) => {
                spot.current = rememberFocus(event.currentTarget)
                setAdding({ open: true })
              }}
            >
              Add a depositor
            </Button>
          </Box>

          <Typography component="h2" variant="h6">
            Receipt
          </Typography>
          <ReceiptFields register={register} errors={errors} condition={condition} stated={stated} />

          <Typography component="h2" variant="h6">
            Terms
          </Typography>
          <TermsFields labId={labId} />

          <FormError message={errors.root?.server?.message ?? failure} />
          <Box>
            <Button type="submit" variant="contained" aria-disabled={receive.isPending}>
              Record the deposit
            </Button>
          </Box>
        </Stack>
      </Box>
      {guard.dialog}
      {adding && (
        <DepositorDialog
          labId={labId}
          open={adding.open}
          onSaved={(saved) => onDepositorChange(saved)}
          onClose={() => setAdding((current) => current && { open: false })}
          onExited={() => {
            spot.current?.restore()
            spot.current = null
            setAdding(null)
          }}
        />
      )}
    </FormProvider>
  )
}
