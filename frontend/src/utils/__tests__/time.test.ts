import { formatTime } from '../time'

test('formatTime 把无时区的 UTC 串转成北京时间', () => {
  // 后端 datetime.now() 在 UTC 容器里产生，无时区标记
  expect(formatTime('2026-10-12T21:49:14')).toBe('2026-10-13 05:49:14')
})

test('formatTime 尊重带时区的 ISO 串', () => {
  expect(formatTime('2026-10-12T21:49:14Z')).toBe('2026-10-13 05:49:14')
  expect(formatTime('2026-10-12T21:49:14+00:00')).toBe('2026-10-13 05:49:14')
  expect(formatTime('2026-10-13T05:49:14+08:00')).toBe('2026-10-13 05:49:14')
})

test('formatTime 空值返回破折号', () => {
  expect(formatTime(undefined)).toBe('—')
  expect(formatTime(null)).toBe('—')
  expect(formatTime('')).toBe('—')
})

test('formatTime 非法时间返回破折号', () => {
  expect(formatTime('not-a-time')).toBe('—')
})
