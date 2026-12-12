/** The lab's VRAT and RAT register (#171): its sheets, the lines of one sheet, its books (#355). */
export const registerKeys = {
  all: ['register'] as const,
  lab: (labId: string) => [...registerKeys.all, labId] as const,
  sheets: (labId: string) => [...registerKeys.lab(labId), 'sheets'] as const,
  lines: (labId: string, sheetId: string) => [...registerKeys.lab(labId), 'lines', sheetId] as const,
  books: (labId: string) => [...registerKeys.lab(labId), 'books'] as const,
  book: (labId: string, bookId: string) => [...registerKeys.lab(labId), 'book', bookId] as const,
}
