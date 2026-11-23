'use client'

import { useCallback, useState } from 'react'

/** An action that needs confirmation: `ask(item)` opens the dialog, `confirm()` runs it. */
export function useConfirm<T>(action: (item: T) => Promise<unknown>) {
  const [target, setTarget] = useState<T | null>(null)
  const [busy, setBusy] = useState(false)

  const confirm = useCallback(async () => {
    if (target === null) return
    setBusy(true)
    try {
      await action(target)
      setTarget(null)
    } finally {
      setBusy(false)
    }
  }, [action, target])

  return {
    target,
    busy,
    ask: setTarget,
    confirm,
    dismiss: () => {
      if (!busy) setTarget(null)
    },
  }
}
