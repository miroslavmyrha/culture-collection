import { LoadError } from '@/components/LoadError'
import { safeHref } from '@/lib/safe'
import { StaleNotice } from '@/components/StaleNotice'
import { Alert, Box, Link, Stack, Typography } from '@/components/ui'
import { useRegisterBook } from '../api/queries'
import { type RegisterBook, bookState, bookTitle } from '../schemas'
import { CloseBook, HandOverBook, RecordOpening, SignBook, SignStatutory } from './BookDialogs'

/**
 * One register book (#355): its opening page with the designated persons who signed it (decree
 * 474/2002 Sb., § 5 odst. 3 a)), the list of registered agents (b)), its close and its handover
 * to SÚJB. The names and addresses are those the book keeps. A register keeper records, signs,
 * closes and hands over; a statutory representative of the lab signs for the statutory body; the
 * browser prints the page.
 */
export function RegisterBookView({ labId, bookId }: { labId: string; bookId: string }) {
  const book = useRegisterBook(labId, bookId)
  if (book.data === undefined) {
    if (book.isPending) return <Typography>Loading the book…</Typography>
    return <LoadError what="the register book" error={book.error} onRetry={() => void book.refetch()} />
  }
  const b = book.data
  return (
    <>
      <StaleNotice what="the register book" query={book} />
      <Typography component="h2" variant="h5" gutterBottom>
        {bookTitle(b)}
      </Typography>
      <Typography sx={{ mb: 2 }}>{bookState(b)}</Typography>
      {b.handover_due && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          The lab no longer holds a valid VRAT permit: close this book and hand the whole register to SÚJB (act 281/2002 Sb., § 16(3)).
        </Alert>
      )}
      <Opening book={b} />
      <Agents labId={labId} book={b} />
      <StatutoryAction labId={labId} book={b} />
      {b.can_sign && <Actions labId={labId} book={b} />}
      <Typography sx={{ mt: 2 }}>
        <a href={safeHref(`/api/v1/labs/${labId}/register-books/${b.public_id}/export/`)}>Export the whole book (CSV)</a>
      </Typography>
    </>
  )
}

function Fact({ label, value }: { label: string; value: string | null | undefined }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{value === null || value === undefined || value === '' ? 'Not recorded' : value}</dd>
    </>
  )
}

function Opening({ book }: { book: RegisterBook }) {
  return (
    <Box component="section" aria-label="Opening page" sx={{ mb: 2 }}>
      <Typography component="h3" variant="h6">
        Opening page
      </Typography>
      <Box
        component="dl"
        sx={{ display: 'grid', gridTemplateColumns: 'max-content 1fr', columnGap: 2, rowGap: 0.5, '& dd': { m: 0, overflowWrap: 'anywhere' } }}
      >
        <Fact label="Holder" value={book.holder_name} />
        <Fact label="Seat" value={book.holder_seat} />
        <Fact label="IČO" value={book.holder_ico} />
        <Fact label="Records from" value={book.records_from} />
        <Fact
          label="Statutory body"
          value={
            book.statutory_signed_at === null
              ? 'Not signed'
              : `${book.statutory_name}, ${book.statutory_address}, signed ${book.statutory_signed_at.slice(0, 10)}`
          }
        />
        <Fact label="Last record" value={book.last_record_on} />
        {book.closed_on !== null && <Fact label="Closed" value={`${book.closed_on} by ${book.closed_by_name}: ${book.close_reason}`} />}
        {book.handed_over_on !== null && (
          <Fact label="Handed over" value={`${book.handed_over_on}, ${book.handover_reference}, by ${book.handed_over_by_name}`} />
        )}
      </Box>
      <Typography component="h4" variant="subtitle1" sx={{ mt: 1 }}>
        Designated persons
      </Typography>
      {book.keepers.length === 0 ? (
        <Typography>No designated person has signed the opening page yet.</Typography>
      ) : (
        <ul aria-label="Designated persons">
          {book.keepers.map((k) => (
            <li key={k.public_id}>{`${k.name}, ${k.address}, signed ${k.signed_at.slice(0, 10)}`}</li>
          ))}
        </ul>
      )}
    </Box>
  )
}

function Agents({ labId, book }: { labId: string; book: RegisterBook }) {
  return (
    <Box component="section" aria-label="Registered agents" sx={{ mb: 2 }}>
      <Typography component="h3" variant="h6">
        Registered agents
      </Typography>
      {book.sheets.length === 0 ? (
        <Typography>No sheet yet.</Typography>
      ) : (
        <ol aria-label="Registered agents">
          {book.sheets.map((s) => (
            <li key={s.public_id}>
              <Link to="/labs/$labId/register/$sheetId" params={{ labId, sheetId: s.public_id }}>
                {`${s.ordinal}. ${s.agent_name}`}
              </Link>
              {` (${s.unit_label})`}
            </li>
          ))}
        </ol>
      )}
    </Box>
  )
}

/** A statutory representative signs an open book's opening page for the statutory body, once. */
function StatutoryAction({ labId, book }: { labId: string; book: RegisterBook }) {
  const due = book.can_sign_statutory && book.closed_on === null && book.statutory_signed_at === null
  return due ? <SignStatutory labId={labId} book={book} /> : null
}

function Actions({ labId, book }: { labId: string; book: RegisterBook }) {
  if (book.closed_on !== null) {
    return book.handed_over_on === null ? <HandOverBook labId={labId} book={book} /> : null
  }
  return (
    <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap', gap: 1 }}>
      <RecordOpening labId={labId} book={book} />
      {!book.signed_by_reader && <SignBook labId={labId} book={book} />}
      <CloseBook labId={labId} book={book} />
    </Stack>
  )
}
