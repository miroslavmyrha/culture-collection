import { useState, type ReactNode } from 'react'
import { Button, ConfirmDialog, SelectField, TextField } from '@/components/ui'
import { today } from '@/lib/dates'
import { rememberFocus, type FocusReturn } from '@/lib/focus'
import { useCloseDiary, useCorrectEntry, useDescribeDiary, useMembers, useSignEntry, useWriteEntry } from '../api/queries'
import { type Diary, type Entry, ENTRY_KIND_LABELS, MANUAL_KINDS, diaryError, diaryTitle, fieldError, formError } from '../schemas'

/** A button that opens a dialog holding a form, and puts the focus back where it was on close. */
function DialogButton({
  label,
  variant = 'outlined',
  onOpen,
  children,
}: {
  label: string
  variant?: 'outlined' | 'contained'
  onOpen: () => void
  children: (open: boolean, close: () => void, focus: FocusReturn | null) => ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [focus, setFocus] = useState<FocusReturn | null>(null)
  return (
    <>
      <Button
        variant={variant}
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

const ENTRY_FIELDS = ['kind', 'text', 'result', 'reason', 'occurred_on'] as const

/**
 * A member writes an inspection with its result, an incident, a deviation with its reason and
 * day, or primary data (decree 209/2004 Sb., § 8 odst. 3 b) to e), odst. 5).
 */
export function WriteEntry({ labId, diary }: { labId: string; diary: Diary }) {
  const write = useWriteEntry(labId)
  const [kind, setKind] = useState<(typeof MANUAL_KINDS)[number]>('inspection')
  const [text, setText] = useState('')
  const [result, setResult] = useState('')
  const [reason, setReason] = useState('')
  const [day, setDay] = useState('')
  const formId = `write-${diary.public_id}`
  return (
    <DialogButton
      label="Write an entry"
      variant="contained"
      onOpen={() => {
        setKind('inspection')
        setText('')
        setResult('')
        setReason('')
        setDay(today())
        write.reset()
      }}
    >
      {(open, close, focus) => (
        <ConfirmDialog
          open={open}
          title="Write an entry"
          description={`A new entry of ${diaryTitle(diary)}. A register keeper signs it.`}
          confirmLabel="Write the entry"
          pending={write.isPending}
          error={formError(write.error, ENTRY_FIELDS)}
          onClose={close}
          onExited={() => focus?.restore()}
          form={formId}
        >
          <form
            id={formId}
            onSubmit={(event) => {
              event.preventDefault()
              if (write.isPending) return
              const deviation = kind === 'deviation'
              write.mutate(
                {
                  diary: diary.public_id,
                  kind,
                  text,
                  result: kind === 'inspection' ? result : '',
                  reason: deviation ? reason : '',
                  occurred_on: deviation ? day : null,
                },
                { onSuccess: close },
              )
            }}
          >
            <SelectField
              label="Kind"
              value={kind}
              onChange={(event) => setKind(MANUAL_KINDS.find((k) => k === event.target.value) ?? 'inspection')}
              options={MANUAL_KINDS.map((k) => ({ value: k, label: ENTRY_KIND_LABELS[k] }))}
              error={fieldError(write.error, ['kind'])}
              sx={{ mt: 2 }}
              fullWidth
            />
            <TextField
              label="What happened"
              value={text}
              onChange={(event) => setText(event.target.value)}
              error={fieldError(write.error, ['text'])}
              multiline
              sx={{ mt: 2 }}
              fullWidth
            />
            <KindFields kind={kind} error={write.error} result={result} setResult={setResult} reason={reason} setReason={setReason} day={day} setDay={setDay} />
          </form>
        </ConfirmDialog>
      )}
    </DialogButton>
  )
}

function KindFields(props: {
  kind: string
  error: unknown
  result: string
  setResult: (v: string) => void
  reason: string
  setReason: (v: string) => void
  day: string
  setDay: (v: string) => void
}) {
  if (props.kind === 'inspection') {
    return (
      <TextField
        label="Result"
        value={props.result}
        onChange={(event) => props.setResult(event.target.value)}
        error={fieldError(props.error, ['result'])}
        sx={{ mt: 2 }}
        fullWidth
      />
    )
  }
  if (props.kind !== 'deviation') return null
  return (
    <>
      <TextField
        label="Why the handling deviated"
        value={props.reason}
        onChange={(event) => props.setReason(event.target.value)}
        error={fieldError(props.error, ['reason'])}
        sx={{ mt: 2 }}
        fullWidth
      />
      <TextField
        label="Day it was decided or happened"
        type="date"
        value={props.day}
        onChange={(event) => props.setDay(event.target.value)}
        error={fieldError(props.error, ['occurred_on'])}
        slotProps={{ inputLabel: { shrink: true } }}
        sx={{ mt: 2 }}
        fullWidth
      />
    </>
  )
}

const CORRECT_FIELDS = ['text', 'reason', 'decided_by'] as const

/**
 * A correction is a new entry naming the corrected one, which stays as it was written, with the
 * reason and the member who decided it (decree 209/2004 Sb., § 8 odst. 6).
 */
export function CorrectEntry({ labId, diary, entries }: { labId: string; diary: Diary; entries: Entry[] }) {
  const correct = useCorrectEntry(labId)
  // The members are read when the dialog first opens, not with the diary.
  const [asked, setAsked] = useState(false)
  const members = useMembers(labId, asked)
  const [entry, setEntry] = useState('')
  const [text, setText] = useState('')
  const [reason, setReason] = useState('')
  const [decider, setDecider] = useState('')
  const formId = `correct-${diary.public_id}`
  const options = [{ value: '', label: 'Choose a member' }, ...(members.data?.results ?? []).map((m) => ({ value: m.public_id, label: m.username }))]
  return (
    <DialogButton
      label="Write a correction"
      onOpen={() => {
        setEntry(entries[entries.length - 1]?.public_id ?? '')
        setText('')
        setReason('')
        setDecider('')
        setAsked(true)
        correct.reset()
      }}
    >
      {(open, close, focus) => (
        <ConfirmDialog
          open={open}
          title="Write a correction"
          description={`A new entry of ${diaryTitle(diary)} that names the entry it corrects; that entry stays as it was written.`}
          confirmLabel="Write the correction"
          pending={correct.isPending}
          error={formError(correct.error, CORRECT_FIELDS)}
          onClose={close}
          onExited={() => focus?.restore()}
          form={formId}
        >
          <form
            id={formId}
            onSubmit={(event) => {
              event.preventDefault()
              if (correct.isPending) return
              correct.mutate({ entryId: entry, text, reason, decided_by: decider === '' ? null : decider }, { onSuccess: close })
            }}
          >
            <SelectField
              label="Entry it corrects"
              value={entry}
              onChange={(event) => setEntry(event.target.value)}
              options={entries.map((e) => ({ value: e.public_id, label: `Entry ${e.number}` }))}
              sx={{ mt: 2 }}
              fullWidth
            />
            <TextField
              label="What the entry should say"
              value={text}
              onChange={(event) => setText(event.target.value)}
              error={fieldError(correct.error, ['text'])}
              multiline
              sx={{ mt: 2 }}
              fullWidth
            />
            <TextField
              label="Why it is corrected"
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              error={fieldError(correct.error, ['reason'])}
              sx={{ mt: 2 }}
              fullWidth
            />
            <SelectField
              label="Decided by"
              value={decider}
              onChange={(event) => setDecider(event.target.value)}
              options={options}
              error={fieldError(correct.error, ['decided_by'])}
              sx={{ mt: 2 }}
              fullWidth
            />
          </form>
        </ConfirmDialog>
      )}
    </DialogButton>
  )
}

/** A register keeper signs the next unsigned entry, with a fresh second factor (decree 209/2004 Sb., § 8 odst. 3 f)). */
export function SignNext({ labId, entry }: { labId: string; entry: Entry }) {
  const sign = useSignEntry(labId)
  const formId = `sign-${entry.public_id}`
  return (
    <DialogButton label={`Sign entry ${entry.number}`} variant="contained" onOpen={() => sign.reset()}>
      {(open, close, focus) => (
        <ConfirmDialog
          open={open}
          title={`Sign entry ${entry.number}`}
          description={`You sign entry ${entry.number} as a register keeper. Read it first.`}
          confirmLabel="Sign"
          pending={sign.isPending}
          error={sign.error ? diaryError(sign.error) : undefined}
          onClose={close}
          onExited={() => focus?.restore()}
          form={formId}
        >
          <form
            id={formId}
            onSubmit={(event) => {
              event.preventDefault()
              if (!sign.isPending) sign.mutate(entry.public_id, { onSuccess: close })
            }}
          />
        </ConfirmDialog>
      )}
    </DialogButton>
  )
}

/** A keeper describes the handling once, as the notification or permit states it (decree 209/2004 Sb., § 8 odst. 3 a)). */
export function DescribeDiary({ labId, diary }: { labId: string; diary: Diary }) {
  const describe = useDescribeDiary(labId)
  const [text, setText] = useState('')
  const formId = `describe-${diary.public_id}`
  return (
    <DialogButton
      label="Describe the handling"
      onOpen={() => {
        setText('')
        describe.reset()
      }}
    >
      {(open, close, focus) => (
        <ConfirmDialog
          open={open}
          title="Describe the handling"
          description="The handling as the notification or permit states it. It is written once; a later change is a deviation entry."
          confirmLabel="Save the description"
          pending={describe.isPending}
          error={formError(describe.error, ['description'])}
          onClose={close}
          onExited={() => focus?.restore()}
          form={formId}
        >
          <form
            id={formId}
            onSubmit={(event) => {
              event.preventDefault()
              if (!describe.isPending) describe.mutate({ diaryId: diary.public_id, description: text }, { onSuccess: close })
            }}
          >
            <TextField
              label="Handling"
              value={text}
              onChange={(event) => setText(event.target.value)}
              error={fieldError(describe.error, ['description'])}
              multiline
              sx={{ mt: 2 }}
              fullWidth
            />
          </form>
        </ConfirmDialog>
      )}
    </DialogButton>
  )
}

const CLOSE_FIELDS = ['closed_on', 'final_report', 'assessment'] as const

/** A keeper closes the diary with the final report the expert adviser assessed positively (decree 209/2004 Sb., § 8 odst. 8). */
export function CloseDiary({ labId, diary }: { labId: string; diary: Diary }) {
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
        Close the diary
      </Button>
      <CloseDiaryDialog labId={labId} diary={diary} open={open} onClose={() => setOpen(false)} onExited={() => focus?.restore()} />
    </>
  )
}

/** The dialog of CloseDiary, its fields fresh each time it opens. */
export function CloseDiaryDialog({
  labId,
  diary,
  open,
  onClose,
  onExited,
}: {
  labId: string
  diary: Diary
  open: boolean
  onClose: () => void
  onExited: () => void
}) {
  const closeDiary = useCloseDiary(labId)
  const [day, setDay] = useState(today())
  const [report, setReport] = useState('')
  const [assessment, setAssessment] = useState('')
  const formId = `close-${diary.public_id}`
  return (
    <ConfirmDialog
      open={open}
      title="Close the diary"
      description="The diary closes with the final report and takes no new entry. It is kept five years from the day it closes."
      confirmLabel="Close the diary"
      destructive
      pending={closeDiary.isPending}
      error={formError(closeDiary.error, CLOSE_FIELDS)}
      onClose={onClose}
      onExited={() => {
        setDay(today())
        setReport('')
        setAssessment('')
        closeDiary.reset()
        onExited()
      }}
      form={formId}
    >
      <form
        id={formId}
        onSubmit={(event) => {
          event.preventDefault()
          if (!closeDiary.isPending) closeDiary.mutate({ diaryId: diary.public_id, closed_on: day, final_report: report, assessment }, { onSuccess: onClose })
        }}
      >
        <TextField
          label="Closed on"
          type="date"
          value={day}
          onChange={(event) => setDay(event.target.value)}
          error={fieldError(closeDiary.error, ['closed_on'])}
          slotProps={{ inputLabel: { shrink: true } }}
          sx={{ mt: 2 }}
          fullWidth
        />
        <TextField
          label="Final report"
          value={report}
          onChange={(event) => setReport(event.target.value)}
          error={fieldError(closeDiary.error, ['final_report'])}
          sx={{ mt: 2 }}
          fullWidth
        />
        <TextField
          label="The expert adviser's assessment"
          value={assessment}
          onChange={(event) => setAssessment(event.target.value)}
          error={fieldError(closeDiary.error, ['assessment'])}
          multiline
          sx={{ mt: 2 }}
          fullWidth
        />
      </form>
    </ConfirmDialog>
  )
}
