import { useState } from 'react'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'

/**
 * Overlays that open from, replace or contain each other must always hand the page back:
 * a leftover `pointer-events: none` on <body> makes every click do nothing.
 */
const pageIsClickable = () => expect(document.body.style.pointerEvents).not.toBe('none')

function MenuToDialog({ onConfirm }: { onConfirm?: () => void }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger>Menu</DropdownMenuTrigger>
        <DropdownMenuContent>
          <DropdownMenuItem onAction={() => setOpen(true)}>Delete</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <ConfirmDialog
        open={open}
        busy={false}
        title="Sure?"
        description="d"
        confirmLabel="Confirm"
        busyLabel="Working"
        onConfirm={() => {
          onConfirm?.()
          setOpen(false)
        }}
        onDismiss={() => setOpen(false)}
      />
    </>
  )
}

describe('overlay flows', () => {
  it('menu item -> confirm dialog -> confirm', async () => {
    render(<MenuToDialog />)
    fireEvent.keyDown(screen.getByRole('button', { name: 'Menu' }), { key: 'Enter' })
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm' }))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    pageIsClickable()
  })

  it('menu item -> confirm dialog -> Escape', async () => {
    render(<MenuToDialog />)
    fireEvent.keyDown(screen.getByRole('button', { name: 'Menu' }), { key: 'Enter' })
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete' }))
    fireEvent.keyDown(await screen.findByRole('alertdialog'), { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    pageIsClickable()
  })

  it('one dialog closes while another opens in the same update (palette -> preview)', async () => {
    function Palette() {
      const [palette, setPalette] = useState(true)
      const [preview, setPreview] = useState(false)
      return (
        <>
          <Dialog open={palette} onOpenChange={setPalette}>
            <DialogContent>
              <DialogTitle>Palette</DialogTitle>
              <button
                onClick={() => {
                  setPalette(false)
                  setPreview(true)
                }}
              >
                Open document
              </button>
            </DialogContent>
          </Dialog>
          <Dialog open={preview} onOpenChange={setPreview}>
            <DialogContent>
              <DialogTitle>Preview</DialogTitle>
              <button onClick={() => setPreview(false)}>Close preview</button>
            </DialogContent>
          </Dialog>
        </>
      )
    }
    render(<Palette />)
    fireEvent.click(await screen.findByRole('button', { name: 'Open document' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Close preview' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    pageIsClickable()
  })

  it('the sheet holding a menu closes while its confirm dialog is still open (mobile sidebar)', async () => {
    function Sheet() {
      const [sheet, setSheet] = useState(true)
      return (
        <Dialog open={sheet} onOpenChange={setSheet}>
          <DialogContent>
            <DialogTitle>Sidebar</DialogTitle>
            <MenuToDialog onConfirm={() => setSheet(false)} />
          </DialogContent>
        </Dialog>
      )
    }
    render(<Sheet />)
    fireEvent.keyDown(await screen.findByRole('button', { name: 'Menu' }), { key: 'Enter' })
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    pageIsClickable()
  })
})
