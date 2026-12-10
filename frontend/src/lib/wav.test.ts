import { describe, expect, it } from 'vitest'
import { encodeWav, rmsLevel } from './wav'

describe('wav', () => {
  it('writes a valid 16-bit mono header and clamps samples', () => {
    const buf = encodeWav(new Float32Array([0, 1, -1, 2]), 16000)
    const v = new DataView(buf)
    const tag = (o: number) => String.fromCharCode(...new Uint8Array(buf, o, 4))
    expect(tag(0)).toBe('RIFF')
    expect(tag(8)).toBe('WAVE')
    expect(v.getUint32(24, true)).toBe(16000)
    expect(v.getUint32(40, true)).toBe(8)
    expect(v.getInt16(46, true)).toBe(0x7fff)
    expect(v.getInt16(48, true)).toBe(-0x8000)
    expect(v.getInt16(50, true)).toBe(0x7fff)
  })
  it('computes a bounded level', () => {
    expect(rmsLevel(new Float32Array(10))).toBe(0)
    expect(rmsLevel(new Float32Array([1, -1]))).toBe(1)
  })
})
