import { LoadError } from '@/components/LoadError'
import { Link, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography } from '@/components/ui'
import { useRegisterBooks } from '../api/queries'
import { BOOK_LABELS, bookState } from '../schemas'

/**
 * The lab's register books (#355): one per workplace and group, opened by its first sheet, with
 * its opening page, its close and its handover to SÚJB (decree 474/2002 Sb., § 5; act 281/2002
 * Sb., § 16 odst. 3).
 */
export function RegisterBooks({ labId }: { labId: string }) {
  const books = useRegisterBooks(labId)
  if (books.data === undefined) {
    if (books.isPending) return <Typography>Loading the books…</Typography>
    return <LoadError what="the register books" error={books.error} onRetry={() => void books.refetch()} />
  }
  const rows = books.data.results
  if (rows.length === 0) return <Typography sx={{ mb: 2 }}>No book yet: a book opens with its first sheet.</Typography>
  return (
    <TableContainer
      component="section"
      tabIndex={0}
      aria-label="Register books table"
      sx={{ border: 1, borderColor: 'divider', borderRadius: 1, bgcolor: 'background.paper', mb: 2 }}
    >
      <Table aria-label="Register books">
        <TableHead>
          <TableRow>
            <TableCell>Book</TableCell>
            <TableCell>Workplace</TableCell>
            <TableCell>Sheets</TableCell>
            <TableCell>State</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map((b) => (
            <TableRow key={b.public_id}>
              <TableCell>
                <Link to="/labs/$labId/register/books/$bookId" params={{ labId, bookId: b.public_id }}>
                  {`${BOOK_LABELS[b.book] ?? b.book} ${b.number}`}
                </Link>
              </TableCell>
              <TableCell sx={{ overflowWrap: 'anywhere' }}>{b.workplace}</TableCell>
              <TableCell>{b.sheet_count}</TableCell>
              <TableCell>{bookState(b)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}
