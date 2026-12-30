import { useState } from 'react'
import { LoadError } from '@/components/LoadError'
import { StaleNotice } from '@/components/StaleNotice'
import { Box, Button, ConfirmDialog, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography } from '@/components/ui'
import { rememberFocus, type FocusReturn } from '@/lib/focus'
import { safeHref } from '@/lib/safe'
import { CorrectLine } from './CorrectLine'
import { useRegisterLines, useRegisterSheets, useSignLine } from '../api/queries'
import {
  correctionState,
  fieldError,
  formError,
  LINE_KIND_LABELS,
  nextToSign,
  quantity,
  type RegisterLine,
  type RegisterSheet,
  registerError,
  sheetTitle,
} from '../schemas'

// The field a measured quantity's refusal belongs to (an issue above the stock, #521).
const QUANTITY = ['quantity'] as const

/**
 * One sheet of the register with its head and its lines, the columns of decree 474/2002 Sb.,
 * Annex 3. A register keeper signs the next unsigned line; in a unit the app does not measure
 * the keeper gives its quantity from the paper book, except for a correction, which states its
 * quantity when written.
 */
export function RegisterSheetView({ labId, sheetId }: { labId: string; sheetId: string }) {
  const sheets = useRegisterSheets(labId)
  const lines = useRegisterLines(labId, sheetId)
  if (sheets.data === undefined || lines.data === undefined) {
    if (sheets.isPending || lines.isPending) return <Typography>Loading the sheet…</Typography>
    return <LoadError what="the sheet" error={sheets.error ?? lines.error} onRetry={() => void Promise.all([sheets.refetch(), lines.refetch()])} />
  }
  const sheet = sheets.data.results.find((s) => s.public_id === sheetId)
  if (sheet === undefined) return <Typography>This sheet is not in the lab&apos;s register.</Typography>
  return (
    <>
      <StaleNotice what="the sheet" query={lines} />
      <SheetHead sheet={sheet} />
      <LinesTable lines={lines.data.results} />
      <SheetActions labId={labId} sheet={sheet} lines={lines.data.results} />
    </>
  )
}

function SheetHead({ sheet }: { sheet: RegisterSheet }) {
  const workplace = `${sheet.workplace}, ${sheet.workplace_location}`
  return (
    <>
      <Typography component="h2" variant="h6">
        {sheetTitle(sheet)}
      </Typography>
      <Box component="dl" sx={{ display: 'grid', gridTemplateColumns: 'max-content 1fr', columnGap: 2, mb: 2, '& dd': { m: 0, overflowWrap: 'anywhere' } }}>
        <dt>Workplace</dt>
        <dd>{workplace}</dd>
        <dt>Agent</dt>
        <dd>{sheet.agent_name}</dd>
        <dt>Unit</dt>
        <dd>{sheet.counted ? `${sheet.unit_label}, counted as vials` : `${sheet.unit_label}, given by the keeper`}</dd>
        {sheet.closed_at !== null && (
          <>
            <dt>Closed</dt>
            <dd>{`${sheet.closed_at.slice(0, 10)}: the permit's unit for the agent changed, and its lines go on the agent's new sheet`}</dd>
          </>
        )}
      </Box>
    </>
  )
}

function LinesTable({ lines }: { lines: RegisterLine[] }) {
  return (
    <TableContainer
      component="section"
      tabIndex={0}
      aria-label="Register lines table"
      sx={{ border: 1, borderColor: 'divider', borderRadius: 1, bgcolor: 'background.paper', mb: 2 }}
    >
      <Table aria-label="Register lines" size="small">
        <TableHead>
          <TableRow>
            <TableCell>No.</TableCell>
            <TableCell>Date</TableCell>
            <TableCell>Kind</TableCell>
            <TableCell>Received</TableCell>
            <TableCell>Issued</TableCell>
            <TableCell>Stock</TableCell>
            <TableCell>Supplier or recipient</TableCell>
            <TableCell>Document</TableCell>
            <TableCell>Signed by</TableCell>
            <TableCell>Note</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {lines.map((l) => (
            <LineRow key={l.public_id} line={l} />
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

function SheetActions({ labId, sheet, lines }: { labId: string; sheet: RegisterSheet; lines: RegisterLine[] }) {
  const next = nextToSign(sheet, lines)
  const corrects = sheet.can_sign && sheet.closed_at === null && lines.length > 0
  return (
    <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', alignItems: 'center' }}>
      {sheet.can_sign && next !== undefined && <SignNext labId={labId} sheet={sheet} line={next} />}
      {corrects && <Correction labId={labId} sheet={sheet} lines={lines} />}
      {next === undefined && <Typography>Every line is signed.</Typography>}
      <a href={safeHref(`/api/v1/labs/${labId}/register-sheets/${sheet.public_id}/export/`)}>Download the sheet as CSV</a>
    </Box>
  )
}

function Correction({ labId, sheet, lines }: { labId: string; sheet: RegisterSheet; lines: RegisterLine[] }) {
  const state = correctionState(sheet, lines)
  return (
    <>
      {state.offered && <CorrectLine labId={labId} sheet={sheet} lines={state.lines} receivesOnly={state.receivesOnly} />}
      {state.reason !== undefined && <Typography>{state.reason}</Typography>}
    </>
  )
}

function LineRow({ line: l }: { line: RegisterLine }) {
  return (
    <TableRow>
      <TableCell>{l.number}</TableCell>
      <TableCell sx={{ whiteSpace: 'nowrap' }}>{l.entered_on}</TableCell>
      <TableCell>{LINE_KIND_LABELS[l.kind]}</TableCell>
      <TableCell>{quantity(l.received)}</TableCell>
      <TableCell>{quantity(l.issued)}</TableCell>
      <TableCell>{quantity(l.stock)}</TableCell>
      <TableCell sx={{ overflowWrap: 'anywhere' }}>{l.counterparty}</TableCell>
      <TableCell sx={{ overflowWrap: 'anywhere' }}>{l.document}</TableCell>
      <TableCell sx={{ whiteSpace: 'nowrap' }}>
        {l.signed_by ? `${l.signed_by_name || l.signed_by}, ${l.signed_at?.slice(0, 10) ?? ''}` : 'Not signed'}
      </TableCell>
      <TableCell sx={{ overflowWrap: 'anywhere' }}>{l.corrects === null ? l.note : `Corrects line ${l.corrects}: ${l.note}`}</TableCell>
    </TableRow>
  )
}

function signText(sheet: RegisterSheet, line: RegisterLine, asks: boolean): string {
  const signs = `You sign line ${line.number} of ${sheetTitle(sheet)} as its keeper`
  if (sheet.counted) return `${signs}. Compare it with the vials first.`
  if (!asks) return `${signs}. Compare the correction with your paper book first.`
  return `${signs} and give its quantity in ${sheet.unit_label} from your paper book.`
}

function SignNext({ labId, sheet, line }: { labId: string; sheet: RegisterSheet; line: RegisterLine }) {
  const sign = useSignLine(labId)
  const [open, setOpen] = useState(false)
  const [amount, setAmount] = useState('')
  const [focus, setFocus] = useState<FocusReturn | null>(null)
  const formId = `sign-${line.public_id}`
  const asks = !sheet.counted && line.kind !== 'correction'
  const close = () => {
    setOpen(false)
    sign.reset()
  }
  return (
    <>
      <Button
        variant="contained"
        onClick={(event) => {
          setFocus(rememberFocus(event.currentTarget))
          setAmount('')
          setOpen(true)
        }}
      >
        Sign line {line.number}
      </Button>
      <ConfirmDialog
        open={open}
        title={`Sign line ${line.number}`}
        description={signText(sheet, line, asks)}
        confirmLabel="Sign"
        pending={sign.isPending}
        error={asks ? formError(sign.error, QUANTITY) : sign.error ? registerError(sign.error) : undefined}
        onClose={close}
        onExited={() => focus?.restore()}
        form={formId}
      >
        <form
          id={formId}
          onSubmit={(event) => {
            event.preventDefault()
            if (sign.isPending) return
            sign.mutate({ lineId: line.public_id, quantity: asks ? amount.trim() : null }, { onSuccess: () => setOpen(false) })
          }}
        >
          {asks && (
            <TextField
              label={`Quantity in ${sheet.unit_label}`}
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              inputMode="decimal"
              required
              error={fieldError(sign.error, QUANTITY)}
              sx={{ mt: 2 }}
            />
          )}
        </form>
      </ConfirmDialog>
    </>
  )
}
