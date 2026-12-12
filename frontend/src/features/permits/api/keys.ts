/** The lab's permits (#82): one list per lab, read by managers only. */
export const permitKeys = {
  all: ['permits'] as const,
  list: (labId: string) => [...permitKeys.all, labId] as const,
  ratNotices: (labId: string) => [...permitKeys.all, labId, 'rat-notices'] as const,
  healthNotices: (labId: string) => [...permitKeys.all, labId, 'health-notices'] as const,
  designations: (labId: string) => [...permitKeys.all, labId, 'diagnostic-designations'] as const,
  gmoAuthorisations: (labId: string) => [...permitKeys.all, labId, 'gmo-authorisations'] as const,
  quarantineEnds: (labId: string) => [...permitKeys.all, labId, 'quarantine-end-notices'] as const,
}
