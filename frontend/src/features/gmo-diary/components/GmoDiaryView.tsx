import { useState } from 'react'
import { LoadError } from '@/components/LoadError'
import { StaleNotice } from '@/components/StaleNotice'
import { Box, Button, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography } from '@/components/ui'
import { CloseDiary, CorrectEntry, DescribeDiary, SignNext, WriteEntry } from './DiaryDialogs'
import { useDiaries, useEntries } from '../api/queries'
import { type Diary, type Entry, ENTRY_KIND_LABELS, diaryTitle, entryDetails, entryText } from '../schemas'

/**
 * One GMO diary with its head and its entries (decree 209/2004 Sb., § 8 odst. 3): the day, what
 * each records, who wrote it and the keeper's signature. Members who handle the vials write
 * entries; a register keeper signs them, describes the handling and closes the diary with the
 * final report. A period narrows the entries for printing.
 */
export function GmoDiaryView({ labId, diaryId }: { labId: string; diaryId: string }) {
  const diaries = useDiaries(labId)
  const entries = useEntries(labId, diaryId)
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  if (diaries.data === undefined || entries.data === undefined) {
    if (diaries.isPending || entries.isPending) return <Typography>Loading the diary…</Typography>
    return <LoadError what="the diary" error={diaries.error ?? entries.error} onRetry={() => void Promise.all([diaries.refetch(), entries.refetch()])} />
  }
  const diary = diaries.data.results.find((d) => d.public_id === diaryId)
  if (diary === undefined) return <Typography>This diary is not among the lab&apos;s GMO diaries.</Typography>
  const all = entries.data.results
  const shown = all.filter((e) => (from === '' || e.entered_on >= from) && (to === '' || e.entered_on <= to))
  return (
    <>
      <StaleNotice what="the diary" query={entries} />
      <DiaryHead diary={diary} />
      <Period from={from} to={to} setFrom={setFrom} setTo={setTo} />
      <EntriesTable entries={shown} />
      <DiaryActions labId={labId} diary={diary} entries={all} />
    </>
  )
}

function DiaryHead({ diary }: { diary: Diary }) {
  return (
    <>
      <Typography component="h2" variant="h6">
        {diaryTitle(diary)}
      </Typography>
      <Box component="dl" sx={{ display: 'grid', gridTemplateColumns: 'max-content 1fr', columnGap: 2, mb: 2, '& dd': { m: 0, overflowWrap: 'anywhere' } }}>
        <dt>Workplace</dt>
        <dd>{`${diary.workplace}, ${diary.workplace_location}`}</dd>
        <dt>Category</dt>
        <dd>{diary.category}</dd>
        <dt>Handling</dt>
        <dd>{diary.description || 'Not described yet: a register keeper describes it as the notification or permit states it.'}</dd>
        {diary.closed_on !== null && (
          <>
            <dt>Closed</dt>
            <dd>{`${diary.closed_on} by ${diary.closed_by_name} with the final report ${diary.final_report}: ${diary.assessment}`}</dd>
            <dt>Kept until</dt>
            <dd>{diary.keep_until}</dd>
          </>
        )}
      </Box>
    </>
  )
}

function Period({ from, to, setFrom, setTo }: { from: string; to: string; setFrom: (v: string) => void; setTo: (v: string) => void }) {
  return (
    <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', alignItems: 'center', mb: 2, displayPrint: 'none' }}>
      <TextField label="Entries from" type="date" value={from} onChange={(event) => setFrom(event.target.value)} slotProps={{ inputLabel: { shrink: true } }} />
      <TextField label="Entries to" type="date" value={to} onChange={(event) => setTo(event.target.value)} slotProps={{ inputLabel: { shrink: true } }} />
      <Button variant="outlined" onClick={() => window.print()}>
        Print the diary
      </Button>
    </Box>
  )
}

function EntriesTable({ entries }: { entries: Entry[] }) {
  return (
    <TableContainer
      component="section"
      tabIndex={0}
      aria-label="GMO diary entries table"
      sx={{ border: 1, borderColor: 'divider', borderRadius: 1, bgcolor: 'background.paper', mb: 2 }}
    >
      <Table aria-label="GMO diary entries" size="small">
        <TableHead>
          <TableRow>
            <TableCell>No.</TableCell>
            <TableCell>Date</TableCell>
            <TableCell>Kind</TableCell>
            <TableCell>Entry</TableCell>
            <TableCell>Written by</TableCell>
            <TableCell>Signed by</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {entries.map((e) => (
            <TableRow key={e.public_id}>
              <TableCell>{e.number}</TableCell>
              <TableCell sx={{ whiteSpace: 'nowrap' }}>{e.entered_on}</TableCell>
              <TableCell>{ENTRY_KIND_LABELS[e.kind]}</TableCell>
              <TableCell sx={{ overflowWrap: 'anywhere' }}>
                {entryText(e)}
                {entryDetails(e) && <Typography variant="body2">{entryDetails(e)}</Typography>}
              </TableCell>
              <TableCell>{e.written_by_name}</TableCell>
              <TableCell sx={{ whiteSpace: 'nowrap' }}>{e.signed_by_name ? `${e.signed_by_name}, ${e.signed_at?.slice(0, 10) ?? ''}` : 'Not signed'}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

function DiaryActions({ labId, diary, entries }: { labId: string; diary: Diary; entries: Entry[] }) {
  const next = entries.find((e) => e.signed_at === null)
  return (
    <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', alignItems: 'center', displayPrint: 'none' }}>
      {diary.closed_on === null && <WriterActions labId={labId} diary={diary} entries={entries} />}
      {diary.can_sign && <KeeperActions labId={labId} diary={diary} next={next} />}
      {next === undefined && <Typography>Every entry is signed.</Typography>}
    </Box>
  )
}

/** What a member who handles the vials does in an open diary: an entry, a correction. */
function WriterActions({ labId, diary, entries }: { labId: string; diary: Diary; entries: Entry[] }) {
  return (
    <>
      <WriteEntry labId={labId} diary={diary} />
      {entries.length > 0 && <CorrectEntry labId={labId} diary={diary} entries={entries} />}
    </>
  )
}

/** What a register keeper does: sign the next entry, describe the handling, close the diary. */
function KeeperActions({ labId, diary, next }: { labId: string; diary: Diary; next: Entry | undefined }) {
  const open = diary.closed_on === null
  return (
    <>
      {next !== undefined && <SignNext labId={labId} entry={next} />}
      {open && !diary.description && <DescribeDiary labId={labId} diary={diary} />}
      {open && next === undefined && <CloseDiary labId={labId} diary={diary} />}
    </>
  )
}
