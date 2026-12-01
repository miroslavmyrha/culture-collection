import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ensureCsrf, unwrap } from '@/lib/api'
import { registerKeys } from './keys'

const lab = (labId: string) => ({ path: { lab_public_id: labId } })

export const registerSheetsOptions = (labId: string) =>
  queryOptions({
    queryKey: registerKeys.sheets(labId),
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/labs/{lab_public_id}/register-sheets/', { signal, params: { ...lab(labId), query: { limit: 200 } } })),
  })

export function useRegisterSheets(labId: string) {
  return useQuery(registerSheetsOptions(labId))
}

/** A sheet holds a line for every movement of its agent: the first 200, in number order. */
export const registerLinesOptions = (labId: string, sheetId: string) =>
  queryOptions({
    queryKey: registerKeys.lines(labId, sheetId),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/labs/{lab_public_id}/register-lines/', {
          signal,
          params: { ...lab(labId), query: { sheet: sheetId, limit: 200 } },
        }),
      ),
  })

export function useRegisterLines(labId: string, sheetId: string) {
  return useQuery(registerLinesOptions(labId, sheetId))
}

// Each dialog shows its own failure (meta.handlesError). onSuccess returns the refresh of the
// register, so the dialog closes on lines that already show the signature.
function useRegisterWrite<T, R>(labId: string, write: (input: T) => Promise<R>) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (input: T) => {
      await ensureCsrf()
      return write(input)
    },
    meta: { handlesError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: registerKeys.lab(labId) }),
  })
}

export function useSignLine(labId: string) {
  return useRegisterWrite(labId, ({ lineId, quantity }: { lineId: string; quantity: string | null }) =>
    unwrap(
      api.POST('/api/v1/labs/{lab_public_id}/register-lines/{public_id}/sign/', {
        params: { path: { lab_public_id: labId, public_id: lineId } },
        body: quantity === null ? {} : { quantity },
      }),
    ),
  )
}

export function useOpenSheets(labId: string) {
  return useRegisterWrite(labId, () => unwrap(api.POST('/api/v1/labs/{lab_public_id}/register-sheets/open/', { params: lab(labId) })))
}

export type Correction = { lineId: string; received: string | null; issued: string | null; note: string }

export function useCorrectLine(labId: string) {
  return useRegisterWrite(labId, ({ lineId, received, issued, note }: Correction) =>
    unwrap(
      api.POST('/api/v1/labs/{lab_public_id}/register-lines/{public_id}/correct/', {
        params: { path: { lab_public_id: labId, public_id: lineId } },
        body: { received, issued, note },
      }),
    ),
  )
}
