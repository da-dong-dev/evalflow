// 后端时间戳是 ISO 串(models.py 的 datetime.isoformat(timespec="seconds"))。
//
// 注意：后端跑在容器里，容器默认时区是 UTC，所以这个串**实际是 UTC，但不带时区标记**。
// 直接 replace('T',' ') 会把它显示成“凌晨”，和北京时间的用户预期差 8 小时。
//
// 这里统一按 UTC 解释无时区串，再转成北京时间展示。带 Z / +08:00 的串按原时区解析，
// 这样以后后端改成 timezone-aware 也不会重复加 8 小时。
const DISPLAY_TIME_ZONE = 'Asia/Shanghai'

/** ISO 串 → 北京时间 "2026-12-03 10:41:18"；空/非法返回 '—'。 */
export function formatTime(iso?: string | null): string {
  if (!iso) return '—'

  // 有显式时区就尊重它；没有则按 UTC 解释（当前后端就是 UTC 无标记）
  const hasZone = /(?:[zZ]|[+-]\d{2}:\d{2})$/.test(iso)
  const date = new Date(hasZone ? iso : `${iso}Z`)
  if (Number.isNaN(date.getTime())) return '—'

  // sv-SE 的本地化格式正好是 YYYY-MM-DD HH:mm:ss，避免再手工拼月份/补零
  return date.toLocaleString('sv-SE', { timeZone: DISPLAY_TIME_ZONE })
}
