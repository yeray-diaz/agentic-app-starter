import * as React from 'react'
import { timezoneList, timezoneOptions } from '~/lib/timezone'

/** Validated IANA timezone picker. */
export function TimezoneSelect({
  value,
  onChange,
  id,
  className = 'input mt-1.5',
}: {
  value: string
  onChange: (timezone: string) => void
  id?: string
  className?: string
}) {
  const [baseZones] = React.useState<string[]>(timezoneList)
  const options = React.useMemo(() => timezoneOptions(value, baseZones), [value, baseZones])
  return (
    <select id={id} value={value} onChange={(e) => onChange(e.target.value)} className={className} title="Detected from your device — change it if needed">
      {options.map((z) => (
        <option key={z} value={z}>
          {z}
        </option>
      ))}
    </select>
  )
}
