import { useState, type ReactNode } from 'react'
import { Button, ConfirmDialog, TextField } from '@/components/ui'
import { today } from '@/lib/dates'
import { rememberFocus, type FocusReturn } from '@/lib/focus'
import { useBookOpening, useCloseBook, useHandOverBook, useSignBook, useSignStatutory } from '../api/queries'
import { type RegisterBook, bookTitle, fieldError, formError } from '../schemas'

/** A button that opens a dialog holding a form, and puts the focus back where it was on close. */
function DialogButton({
  label,
  onOpen,
  children,
}: {
  label: string
  onOpen: () => void
  children: (open: boolean, close: () => void, focus: FocusReturn | null) => ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [focus, setFocus] = useState<FocusReturn | null>(null)
  return (
    <>
      <Button
        variant="outlined"
        onClick={(event) => {
          setFocus(rememberFocus(event.currentTarget))
          onOpen()
          setOpen(true)
        }}
      >
        {label}
      </Button>
      {children(open, () => setOpen(false), focus)}
    </>
  )
}

const OPENING_FIELDS = ['holder_name', 'holder_seat', 'holder_ico', 'records_from'] as const
type OpeningField = (typeof OPENING_FIELDS)[number]
const OPENING_LABELS: Record<OpeningField, string> = {
  holder_name: 'Holder (name)',
  holder_seat: 'Seat',
  holder_ico: 'IČO',
  records_from: 'Records from',
}

/** A keeper records the opening page (decree 474/2002 Sb., § 5 odst. 3 a) 1, 2). */
export function RecordOpening({ labId, book }: { labId: string; book: RegisterBook }) {
  const record = useBookOpening(labId)
  const initial = (): Record<OpeningField, string> => ({
    holder_name: book.holder_name,
    holder_seat: book.holder_seat,
    holder_ico: book.holder_ico,
    records_from: book.records_from ?? today(),
  })
  const [values, setValues] = useState(initial)
  const formId = `opening-${book.public_id}`
  return (
    <DialogButton
      label="Record the opening page"
      onOpen={() => {
        setValues(initial())
        record.reset()
      }}
    >
      {(open, close, focus) => (
        <ConfirmDialog
          open={open}
          title="Record the opening page"
          description={`The opening page of ${bookTitle(book)}. It asks your second factor.`}
          confirmLabel="Record the opening page"
          pending={record.isPending}
          error={formError(record.error, OPENING_FIELDS)}
          onClose={close}
          onExited={() => focus?.restore()}
          form={formId}
        >
          <form
            id={formId}
            onSubmit={(event) => {
              event.preventDefault()
              if (record.isPending) return
              record.mutate({ bookId: book.public_id, ...values }, { onSuccess: close })
            }}
          >
            {OPENING_FIELDS.map((field) => (
              <TextField
                key={field}
                label={OPENING_LABELS[field]}
                type={field === 'records_from' ? 'date' : 'text'}
                value={values[field]}
                onChange={(event) => setValues({ ...values, [field]: event.target.value })}
                error={fieldError(record.error, [field])}
                slotProps={field === 'records_from' ? { inputLabel: { shrink: true } } : undefined}
                sx={{ mt: 2 }}
                fullWidth
              />
            ))}
          </form>
        </ConfirmDialog>
      )}
    </DialogButton>
  )
}

/** A keeper signs the opening page as a designated person, with their permanent address. */
export function SignBook({ labId, book }: { labId: string; book: RegisterBook }) {
  const sign = useSignBook(labId)
  const [address, setAddress] = useState('')
  const formId = `sign-book-${book.public_id}`
  return (
    <DialogButton
      label="Sign as a designated person"
      onOpen={() => {
        setAddress('')
        sign.reset()
      }}
    >
      {(open, close, focus) => (
        <ConfirmDialog
          open={open}
          title="Sign the opening page"
          description="Your first and last name and your permanent address go on the book and stay there. It asks your second factor."
          confirmLabel="Sign"
          pending={sign.isPending}
          error={formError(sign.error, ['address'])}
          onClose={close}
          onExited={() => focus?.restore()}
          form={formId}
        >
          <form
            id={formId}
            onSubmit={(event) => {
              event.preventDefault()
              if (sign.isPending) return
              sign.mutate({ bookId: book.public_id, address }, { onSuccess: close })
            }}
          >
            <TextField
              label="Your permanent address"
              value={address}
              onChange={(event) => setAddress(event.target.value)}
              error={fieldError(sign.error, ['address'])}
              sx={{ mt: 2 }}
              fullWidth
            />
          </form>
        </ConfirmDialog>
      )}
    </DialogButton>
  )
}

/**
 * A statutory representative of the lab signs the opening page for the statutory body, with
 * their permanent address (§ 5 odst. 3 a) 4), once.
 */
export function SignStatutory({ labId, book }: { labId: string; book: RegisterBook }) {
  const sign = useSignStatutory(labId)
  const [address, setAddress] = useState('')
  const formId = `sign-statutory-${book.public_id}`
  return (
    <DialogButton
      label="Sign for the statutory body"
      onOpen={() => {
        setAddress('')
        sign.reset()
      }}
    >
      {(open, close, focus) => (
        <ConfirmDialog
          open={open}
          title="Sign for the statutory body"
          description="Your first and last name and your permanent address go on the book as the statutory body's and stay there. It asks your second factor."
          confirmLabel="Sign"
          pending={sign.isPending}
          error={formError(sign.error, ['address'])}
          onClose={close}
          onExited={() => focus?.restore()}
          form={formId}
        >
          <form
            id={formId}
            onSubmit={(event) => {
              event.preventDefault()
              if (sign.isPending) return
              sign.mutate({ bookId: book.public_id, address }, { onSuccess: close })
            }}
          >
            <TextField
              label="Your permanent address"
              value={address}
              onChange={(event) => setAddress(event.target.value)}
              error={fieldError(sign.error, ['address'])}
              sx={{ mt: 2 }}
              fullWidth
            />
          </form>
        </ConfirmDialog>
      )}
    </DialogButton>
  )
}

/** A keeper closes the book, every line signed; it takes no further record (§ 5 odst. 5). */
export function CloseBook({ labId, book }: { labId: string; book: RegisterBook }) {
  const [open, setOpen] = useState(false)
  const [focus, setFocus] = useState<FocusReturn | null>(null)
  return (
    <>
      <Button
        variant="outlined"
        onClick={(event) => {
          setFocus(rememberFocus(event.currentTarget))
          setOpen(true)
        }}
      >
        Close the book
      </Button>
      <CloseBookDialog labId={labId} book={book} open={open} onClose={() => setOpen(false)} onExited={() => focus?.restore()} />
    </>
  )
}

/** The dialog of CloseBook, its fields fresh each time it opens. */
export function CloseBookDialog({
  labId,
  book,
  open,
  onClose,
  onExited,
}: {
  labId: string
  book: RegisterBook
  open: boolean
  onClose: () => void
  onExited: () => void
}) {
  const closeBook = useCloseBook(labId)
  const [day, setDay] = useState(today())
  const [reason, setReason] = useState('')
  const formId = `close-book-${book.public_id}`
  return (
    <ConfirmDialog
      open={open}
      title="Close the book"
      description="The book takes no further record; the next movement opens a new book. It is kept ten years from the day it closes. It asks your second factor."
      confirmLabel="Close the book"
      destructive
      pending={closeBook.isPending}
      error={formError(closeBook.error, ['closed_on', 'reason'])}
      onClose={onClose}
      onExited={() => {
        setDay(today())
        setReason('')
        closeBook.reset()
        onExited()
      }}
      form={formId}
    >
      <form
        id={formId}
        onSubmit={(event) => {
          event.preventDefault()
          if (closeBook.isPending) return
          closeBook.mutate({ bookId: book.public_id, closed_on: day, reason }, { onSuccess: onClose })
        }}
      >
        <TextField
          label="Closed on"
          type="date"
          value={day}
          onChange={(event) => setDay(event.target.value)}
          error={fieldError(closeBook.error, ['closed_on'])}
          slotProps={{ inputLabel: { shrink: true } }}
          sx={{ mt: 2 }}
          fullWidth
        />
        <TextField
          label="Why the book closes"
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={fieldError(closeBook.error, ['reason'])}
          multiline
          sx={{ mt: 2 }}
          fullWidth
        />
      </form>
    </ConfirmDialog>
  )
}

/** A keeper records the closed book's handover to SÚJB (act 281/2002 Sb., § 16 odst. 3). */
export function HandOverBook({ labId, book }: { labId: string; book: RegisterBook }) {
  const handOver = useHandOverBook(labId)
  const [day, setDay] = useState(today())
  const [reference, setReference] = useState('')
  const formId = `handover-${book.public_id}`
  return (
    <DialogButton
      label="Record the handover to SÚJB"
      onOpen={() => {
        setDay(today())
        setReference('')
        handOver.reset()
      }}
    >
      {(open, close, focus) => (
        <ConfirmDialog
          open={open}
          title="Record the handover to SÚJB"
          description="The day and reference of the whole book's handover, once. It asks your second factor."
          confirmLabel="Record the handover"
          pending={handOver.isPending}
          error={formError(handOver.error, ['handed_over_on', 'reference'])}
          onClose={close}
          onExited={() => focus?.restore()}
          form={formId}
        >
          <form
            id={formId}
            onSubmit={(event) => {
              event.preventDefault()
              if (handOver.isPending) return
              handOver.mutate({ bookId: book.public_id, handed_over_on: day, reference }, { onSuccess: close })
            }}
          >
            <TextField
              label="Handed over on"
              type="date"
              value={day}
              onChange={(event) => setDay(event.target.value)}
              error={fieldError(handOver.error, ['handed_over_on'])}
              slotProps={{ inputLabel: { shrink: true } }}
              sx={{ mt: 2 }}
              fullWidth
            />
            <TextField
              label="Reference"
              value={reference}
              onChange={(event) => setReference(event.target.value)}
              error={fieldError(handOver.error, ['reference'])}
              sx={{ mt: 2 }}
              fullWidth
            />
          </form>
        </ConfirmDialog>
      )}
    </DialogButton>
  )
}
