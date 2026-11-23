'use client'

import { useEffect, useState } from 'react'

/** "⌘" on Apple platforms, "Ctrl" elsewhere (decided after mount, so server and client render alike). */
export function useModKey(): string {
  const [mod, setMod] = useState('Ctrl')
  useEffect(() => {
    if (/Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent)) setMod('⌘')
  }, [])
  return mod
}
