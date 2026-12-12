/** The lab's GMO operating diaries (#183): one per authorisation, and the entries of one. */
export const diaryKeys = {
  all: ['gmo-diary'] as const,
  lab: (labId: string) => [...diaryKeys.all, labId] as const,
  diaries: (labId: string) => [...diaryKeys.lab(labId), 'diaries'] as const,
  entries: (labId: string, diaryId: string) => [...diaryKeys.lab(labId), 'entries', diaryId] as const,
}
