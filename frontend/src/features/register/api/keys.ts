/** The lab's VRAT and RAT register (#171): its sheets, and the lines of one sheet. */
export const registerKeys = {
  all: ['register'] as const,
  lab: (labId: string) => [...registerKeys.all, labId] as const,
  sheets: (labId: string) => [...registerKeys.lab(labId), 'sheets'] as const,
  lines: (labId: string, sheetId: string) => [...registerKeys.lab(labId), 'lines', sheetId] as const,
}
