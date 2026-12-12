import { useState } from 'react'
import { LoadError } from '@/components/LoadError'
import { StaleNotice } from '@/components/StaleNotice'
import { Alert, Box, Button, Link, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography } from '@/components/ui'
import { useOpenSheets, useRegisterSheets } from '../api/queries'
import { BOOK_LABELS, quantity, type RegisterSheet, registerError } from '../schemas'

/**
 * The lab's register sheets (#171): one per agent, book and workplace, as decree 474/2002 Sb.
 * keeps it. The app writes a line on a sheet each time vials of its agent move; a register
 * keeper signs the lines. A keeper also opens a sheet for an agent the lab holds and has none
 * yet, with the stock it holds now.
 */
export function RegisterSheets({ labId }: { labId: string }) {
  const sheets = useRegisterSheets(labId)
  if (sheets.data === undefined) {
    if (sheets.isPending) return <Typography>Loading the register…</Typography>
    return <LoadError what="the register" error={sheets.error} onRetry={() => void sheets.refetch()} />
  }
  const rows = sheets.data.results
  return (
    <>
      <StaleNotice what="the register" query={sheets} />
      {rows.length === 0 ? (
        <Typography sx={{ mb: 2 }}>The register has no sheet yet: no VRAT or RAT has moved since it began.</Typography>
      ) : (
        <SheetsTable labId={labId} rows={rows} />
      )}
      {(rows.length === 0 || rows.some((s) => s.can_sign)) && <OpenSheets labId={labId} />}
    </>
  )
}

function SheetsTable({ labId, rows }: { labId: string; rows: RegisterSheet[] }) {
  return (
    <TableContainer
      component="section"
      tabIndex={0}
      aria-label="Register sheets table"
      sx={{ border: 1, borderColor: 'divider', borderRadius: 1, bgcolor: 'background.paper', mb: 2 }}
    >
      <Table aria-label="Register sheets">
        <TableHead>
          <TableRow>
            <TableCell>Book</TableCell>
            <TableCell>No.</TableCell>
            <TableCell>Agent</TableCell>
            <TableCell>Workplace</TableCell>
            <TableCell>Stock</TableCell>
            <TableCell>To sign</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map((s) => (
            <TableRow key={s.public_id}>
              <TableCell>{BOOK_LABELS[s.book] ?? s.book}</TableCell>
              <TableCell>{s.ordinal}</TableCell>
              <TableCell sx={{ overflowWrap: 'anywhere' }}>
                <Link to="/labs/$labId/register/$sheetId" params={{ labId, sheetId: s.public_id }}>
                  {s.agent_name}
                </Link>
                {s.closed_at !== null && ' (closed)'}
              </TableCell>
              <TableCell sx={{ overflowWrap: 'anywhere' }}>{s.workplace}</TableCell>
              <TableCell sx={{ whiteSpace: 'nowrap' }}>{s.stock === null ? 'Not given yet' : `${quantity(s.stock)} ${s.unit_label}`}</TableCell>
              <TableCell>{s.unsigned}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

function OpenSheets({ labId }: { labId: string }) {
  const open = useOpenSheets(labId)
  const [opened, setOpened] = useState<number | null>(null)
  return (
    <Box>
      <Button
        variant="outlined"
        aria-disabled={open.isPending}
        onClick={() => !open.isPending && open.mutate(undefined, { onSuccess: (r) => setOpened(r.opened) })}
      >
        Open sheets for the agents held
      </Button>
      {opened !== null && (
        <Typography component="output" sx={{ mt: 1, display: 'block' }}>
          {opened === 0 ? 'Every agent the lab holds has its sheet.' : `Opened ${opened} ${opened === 1 ? 'sheet' : 'sheets'}.`}
        </Typography>
      )}
      {open.error && (
        <Alert severity="error" sx={{ mt: 1 }}>
          {registerError(open.error)}
        </Alert>
      )}
    </Box>
  )
}
