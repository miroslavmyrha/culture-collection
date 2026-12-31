import { useState } from 'react'
import { Button, ConfirmDialog, SelectField, TextField } from '@/components/ui'
import { rememberFocus, type FocusReturn } from '@/lib/focus'
import { useCorrectLine } from '../api/queries'
import { fieldError, formError, type RegisterLine, type RegisterSheet, sheetTitle } from '../schemas'

const QUANTITY = ['received', 'issued'] as const
const FIELDS = [...QUANTITY, 'note'] as const

/**
 * A register keeper corrects a line by a new one that names it (decree 474/2002 Sb., § 5 odst. 4):
 * what more the lab received or issued, and why. The corrected line stays as it was written.
 */
export function CorrectLine({
  labId,
  sheet,
  lines,
  receivesOnly = false,
}: {
  labId: string
  sheet: RegisterSheet
  lines: RegisterLine[]
  /** Past an unsigned issue a correction only receives (#521). */
  receivesOnly?: boolean
}) {
  const correct = useCorrectLine(labId)
  const [open, setOpen] = useState(false)
  const [focus, setFocus] = useState<FocusReturn | null>(null)
  const [line, setLine] = useState('')
  const [direction, setDirection] = useState<'received' | 'issued'>('received')
  const [amount, setAmount] = useState('')
  const [note, setNote] = useState('')
  const formId = `correct-${sheet.public_id}`
  const last = lines[lines.length - 1]
  return (
    <>
      <Button
        variant="outlined"
        onClick={(event) => {
          setFocus(rememberFocus(event.currentTarget))
          setLine(last?.public_id ?? '')
          setDirection('received')
          setAmount('')
          setNote('')
          correct.reset()
          setOpen(true)
        }}
      >
        Write a correction
      </Button>
      <ConfirmDialog
        open={open}
        title="Write a correction"
        description={`A new line of ${sheetTitle(sheet)} that names the line it corrects; that line stays as it was written. Sign it like any other.`}
        confirmLabel="Write the correction"
        pending={correct.isPending}
        error={formError(correct.error, FIELDS)}
        onClose={() => setOpen(false)}
        onExited={() => focus?.restore()}
        form={formId}
      >
        <form
          id={formId}
          onSubmit={(event) => {
            event.preventDefault()
            if (correct.isPending) return
            const value = amount.trim()
            correct.mutate(
              { lineId: line, received: direction === 'received' ? value : null, issued: direction === 'issued' ? value : null, note: note.trim() },
              { onSuccess: () => setOpen(false) },
            )
          }}
        >
          <SelectField
            label="Line it corrects"
            value={line}
            onChange={(event) => setLine(event.target.value)}
            options={lines.map((l) => ({ value: l.public_id, label: `Line ${l.number}` }))}
            sx={{ mt: 2 }}
            fullWidth
          />
          <SelectField
            label="The lab"
            value={direction}
            onChange={(event) => setDirection(event.target.value === 'issued' ? 'issued' : 'received')}
            options={[{ value: 'received', label: 'received more' }, ...(receivesOnly ? [] : [{ value: 'issued', label: 'issued more' }])]}
            sx={{ mt: 2 }}
            fullWidth
          />
          <TextField
            label={`Quantity in ${sheet.unit_label}`}
            value={amount}
            onChange={(event) => setAmount(event.target.value)}
            inputMode="decimal"
            error={fieldError(correct.error, QUANTITY)}
            sx={{ mt: 2 }}
            fullWidth
          />
          <TextField
            label="What it corrects"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            error={fieldError(correct.error, ['note'])}
            multiline
            sx={{ mt: 2 }}
            fullWidth
          />
        </form>
      </ConfirmDialog>
    </>
  )
}
