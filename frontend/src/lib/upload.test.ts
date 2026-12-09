import { describe, expect, it } from 'vitest'
import { fileKey, missingParts, validateFile } from './upload'

describe('upload helpers', () => {
  it('lists only the parts the server has not received', () => {
    expect(missingParts(5, [2, 4])).toEqual([1, 3, 5])
    expect(missingParts(2, [1, 2])).toEqual([])
  })
  it('validates type and size', () => {
    expect(validateFile(new File(['x'], 'a.exe'))).toMatch(/PDF/)
    expect(validateFile(new File([], 'a.pdf'))).toMatch(/rỗng/)
    expect(validateFile(new File(['x'], 'notes.MD'))).toBeNull()
  })
  it('keys resumable uploads by name, size and mtime', () => {
    expect(fileKey({ name: 'a.pdf', size: 3, lastModified: 7 })).toBe('lt-upload:a.pdf:3:7')
  })
})
