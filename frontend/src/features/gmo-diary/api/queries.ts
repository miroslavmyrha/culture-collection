import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ensureCsrf, unwrap } from '@/lib/api'
import { diaryKeys } from './keys'

const lab = (labId: string) => ({ path: { lab_public_id: labId } })

export const diariesOptions = (labId: string) =>
  queryOptions({
    queryKey: diaryKeys.diaries(labId),
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/labs/{lab_public_id}/gmo-diaries/', { signal, params: { ...lab(labId), query: { limit: 200 } } })),
  })

export function useDiaries(labId: string) {
  return useQuery(diariesOptions(labId))
}

/** A diary's entries in number order: the first 200. */
export const entriesOptions = (labId: string, diaryId: string) =>
  queryOptions({
    queryKey: diaryKeys.entries(labId, diaryId),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/labs/{lab_public_id}/gmo-diary-entries/', { signal, params: { ...lab(labId), query: { diary: diaryId, limit: 200 } } })),
  })

export function useEntries(labId: string, diaryId: string) {
  return useQuery(entriesOptions(labId, diaryId))
}

// Each dialog shows its own failure (meta.handlesError). onSuccess returns the refresh of the
// diaries, so the dialog closes on an entry that already shows.
function useDiaryWrite<T, R>(labId: string, write: (input: T) => Promise<R>) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (input: T) => {
      await ensureCsrf()
      return write(input)
    },
    meta: { handlesError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: diaryKeys.lab(labId) }),
  })
}

export type NewEntry = { diary: string; kind: string; text: string; result: string; reason: string; occurred_on: string | null }

export function useWriteEntry(labId: string) {
  return useDiaryWrite(labId, (body: NewEntry) => unwrap(api.POST('/api/v1/labs/{lab_public_id}/gmo-diary-entries/', { params: lab(labId), body })))
}

export function useSignEntry(labId: string) {
  return useDiaryWrite(labId, (entryId: string) =>
    unwrap(api.POST('/api/v1/labs/{lab_public_id}/gmo-diary-entries/{public_id}/sign/', { params: { path: { lab_public_id: labId, public_id: entryId } } })),
  )
}

export type Correction = { entryId: string; text: string; reason: string; decided_by: string | null }

export function useCorrectEntry(labId: string) {
  return useDiaryWrite(labId, ({ entryId, ...body }: Correction) =>
    unwrap(
      api.POST('/api/v1/labs/{lab_public_id}/gmo-diary-entries/{public_id}/correct/', { params: { path: { lab_public_id: labId, public_id: entryId } }, body }),
    ),
  )
}

export function useDescribeDiary(labId: string) {
  return useDiaryWrite(labId, ({ diaryId, description }: { diaryId: string; description: string }) =>
    unwrap(
      api.POST('/api/v1/labs/{lab_public_id}/gmo-diaries/{public_id}/describe/', {
        params: { path: { lab_public_id: labId, public_id: diaryId } },
        body: { description },
      }),
    ),
  )
}

export type Close = { diaryId: string; closed_on: string; final_report: string; assessment: string }

export function useCloseDiary(labId: string) {
  return useDiaryWrite(labId, ({ diaryId, ...body }: Close) =>
    unwrap(api.POST('/api/v1/labs/{lab_public_id}/gmo-diaries/{public_id}/close/', { params: { path: { lab_public_id: labId, public_id: diaryId } }, body })),
  )
}

/** The lab's members, for who decided a correction: the first 200. */
export function useMembers(labId: string, enabled: boolean) {
  return useQuery({
    queryKey: [...diaryKeys.lab(labId), 'members'],
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/labs/{lab_public_id}/members/', { signal, params: { ...lab(labId), query: { limit: 200 } } })),
    enabled,
  })
}
