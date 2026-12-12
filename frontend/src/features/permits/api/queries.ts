import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ensureCsrf, unwrap } from '@/lib/api'
import type { components } from '@/api/schema'
import { permitKeys } from './keys'

/** One options object for the hook, the route loader and typed cache access in tests. */
export const permitListOptions = (labId: string) =>
  queryOptions({
    queryKey: permitKeys.list(labId),
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/labs/{lab_public_id}/permits/', { signal, params: { path: { lab_public_id: labId } } })),
  })

/** The page mounts the list only for managers; the server refuses everyone else (403). */
export function usePermitList(labId: string) {
  return useQuery(permitListOptions(labId))
}

/** The lab's notices to SÚJB of the RAT it handles (#181), read by managers like the permits. */
export const ratNoticeListOptions = (labId: string) =>
  queryOptions({
    queryKey: permitKeys.ratNotices(labId),
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/labs/{lab_public_id}/rat-notices/', { signal, params: { path: { lab_public_id: labId } } })),
  })

/** The lab's designations as a reference or diagnostic laboratory (#181). */
export const designationListOptions = (labId: string) =>
  queryOptions({
    queryKey: permitKeys.designations(labId),
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/labs/{lab_public_id}/diagnostic-designations/', { signal, params: { path: { lab_public_id: labId } } })),
  })

export function useRatNoticeList(labId: string) {
  return useQuery(ratNoticeListOptions(labId))
}

export function useDesignationList(labId: string) {
  return useQuery(designationListOptions(labId))
}

/** The lab's authorisations for contained use of GMOs (#182), read by managers like the permits. */
export const gmoAuthorisationListOptions = (labId: string) =>
  queryOptions({
    queryKey: permitKeys.gmoAuthorisations(labId),
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/labs/{lab_public_id}/gmo-authorisations/', { signal, params: { path: { lab_public_id: labId } } })),
  })

export function useGmoAuthorisationList(labId: string) {
  return useQuery(gmoAuthorisationListOptions(labId))
}

/** The lab's notices to the public health authority (#184), read by managers like the permits. */
export const healthNoticeListOptions = (labId: string) =>
  queryOptions({
    queryKey: permitKeys.healthNotices(labId),
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/labs/{lab_public_id}/health-notices/', { signal, params: { path: { lab_public_id: labId } } })),
  })

export function useHealthNoticeList(labId: string) {
  return useQuery(healthNoticeListOptions(labId))
}

/** A manager records the final report on an ended contained use sent to the ministry (#354; act 78/2004 Sb., § 19 d)). */
export function useRecordGmoFinalReport(labId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ authorisationId, ...body }: components['schemas']['GmoFinalReportInputRequest'] & { authorisationId: string }) => {
      await ensureCsrf()
      return unwrap(
        api.POST('/api/v1/labs/{lab_public_id}/gmo-authorisations/{public_id}/final-report/', {
          params: { path: { lab_public_id: labId, public_id: authorisationId } },
          body,
        }),
      )
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: permitKeys.gmoAuthorisations(labId) }),
    meta: { handlesError: true },
  })
}

/** The notices ÚKZÚZ is owed about the end of the quarantine activity (#162), and those recorded. */
export const quarantineEndDueOptions = (labId: string) =>
  queryOptions({
    queryKey: [...permitKeys.quarantineEnds(labId), 'due'],
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/labs/{lab_public_id}/quarantine-end-notices/due/', { signal, params: { path: { lab_public_id: labId } } })),
  })

export const quarantineEndNoticeListOptions = (labId: string) =>
  queryOptions({
    queryKey: [...permitKeys.quarantineEnds(labId), 'list'],
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/labs/{lab_public_id}/quarantine-end-notices/', { signal, params: { path: { lab_public_id: labId } } })),
  })

export function useQuarantineEndDue(labId: string) {
  return useQuery(quarantineEndDueOptions(labId))
}

export function useQuarantineEndNoticeList(labId: string) {
  return useQuery(quarantineEndNoticeListOptions(labId))
}

/** Records that ÚKZÚZ was told of the end of the activity (#162), managers only; refreshes both lists. */
export function useRecordQuarantineEnd(labId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (body: components['schemas']['QuarantineEndNoticeInputRequest']) => {
      await ensureCsrf()
      return unwrap(api.POST('/api/v1/labs/{lab_public_id}/quarantine-end-notices/record/', { params: { path: { lab_public_id: labId } }, body }))
    },
    meta: { handlesError: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: permitKeys.quarantineEnds(labId) }),
  })
}
