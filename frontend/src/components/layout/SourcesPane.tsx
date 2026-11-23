'use client'

import { useEffect, useState } from 'react'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { PanelResizer } from '@/features/chat/sources/PanelResizer'
import { SourcePanel } from '@/features/chat/sources/SourcePanel'
import { useSourcesStore } from '@/features/chat/stores/sources-store'

const DEFAULT_WIDTH = 400
const MIN_WIDTH = 320
const MAX_WIDTH = 720

/** The citation sources beside the chat: a resizable column on desktop, a sheet on smaller screens. */
export function SourcesPane() {
  const open = useSourcesStore((state) => state.isOpen)
  const setOpen = useSourcesStore((state) => state.setIsOpen)
  const [width, setWidth] = useState(DEFAULT_WIDTH)
  const [resizing, setResizing] = useState(false)
  const [desktop, setDesktop] = useState(false)

  useEffect(() => {
    const media = window.matchMedia('(min-width: 1024px)')
    const update = () => setDesktop(media.matches)
    update()
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])

  if (!desktop) {
    return (
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent
          className="left-auto right-0 top-0 h-dvh w-[min(420px,100vw)] max-w-none sm:max-w-none translate-x-0 translate-y-0 rounded-none border-l p-0"
          showCloseButton={false}
        >
          <DialogTitle className="sr-only">Nguồn trích dẫn</DialogTitle>
          <SourcePanel />
        </DialogContent>
      </Dialog>
    )
  }

  return (
    <div
      className="relative h-full shrink-0 overflow-hidden border-l bg-sidebar"
      style={{ width: open ? width : 0, borderLeftWidth: open ? 1 : 0, transition: resizing ? 'none' : 'width 200ms ease' }}
    >
      {open && (
        <>
          <PanelResizer
            direction="horizontal"
            resizeFrom="start"
            size={width}
            minSize={MIN_WIDTH}
            maxSize={MAX_WIDTH}
            onResize={setWidth}
            onResizeStart={() => setResizing(true)}
            onResizeEnd={() => setResizing(false)}
            className="-left-1"
          />
          <div className="h-full" style={{ width }}>
            <SourcePanel />
          </div>
        </>
      )}
    </div>
  )
}
