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

// --- the register books (#355) ---------------------------------------------------------------

export const registerBooksOptions = (labId: string) =>
  queryOptions({
    queryKey: registerKeys.books(labId),
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/labs/{lab_public_id}/register-books/', { signal, params: { ...lab(labId), query: { limit: 200 } } })),
  })

export function useRegisterBooks(labId: string) {
  return useQuery(registerBooksOptions(labId))
}

export const registerBookOptions = (labId: string, bookId: string) =>
  queryOptions({
    queryKey: registerKeys.book(labId, bookId),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/labs/{lab_public_id}/register-books/{public_id}/', { signal, params: { path: { lab_public_id: labId, public_id: bookId } } })),
  })

export function useRegisterBook(labId: string, bookId: string) {
  return useQuery(registerBookOptions(labId, bookId))
}

const book = (labId: string, bookId: string) => ({ params: { path: { lab_public_id: labId, public_id: bookId } } })

export type Opening = {
  bookId: string
  holder_name: string
  holder_seat: string
  holder_ico: string
  records_from: string
}

export function useBookOpening(labId: string) {
  return useRegisterWrite(labId, ({ bookId, ...body }: Opening) =>
    unwrap(api.POST('/api/v1/labs/{lab_public_id}/register-books/{public_id}/opening/', { ...book(labId, bookId), body })),
  )
}

export function useSignBook(labId: string) {
  return useRegisterWrite(labId, ({ bookId, address }: { bookId: string; address: string }) =>
    unwrap(api.POST('/api/v1/labs/{lab_public_id}/register-books/{public_id}/sign/', { ...book(labId, bookId), body: { address } })),
  )
}

export function useSignStatutory(labId: string) {
  return useRegisterWrite(labId, ({ bookId, address }: { bookId: string; address: string }) =>
    unwrap(api.POST('/api/v1/labs/{lab_public_id}/register-books/{public_id}/statutory-sign/', { ...book(labId, bookId), body: { address } })),
  )
}

export function useCloseBook(labId: string) {
  return useRegisterWrite(labId, ({ bookId, ...body }: { bookId: string; closed_on: string; reason: string }) =>
    unwrap(api.POST('/api/v1/labs/{lab_public_id}/register-books/{public_id}/close/', { ...book(labId, bookId), body })),
  )
}

export function useHandOverBook(labId: string) {
  return useRegisterWrite(labId, ({ bookId, ...body }: { bookId: string; handed_over_on: string; reference: string }) =>
    unwrap(api.POST('/api/v1/labs/{lab_public_id}/register-books/{public_id}/handover/', { ...book(labId, bookId), body })),
  )
}
