"use client"

import * as React from "react"
import * as MenuPrimitive from "@radix-ui/react-dropdown-menu"

import { cn } from "@/lib/utils"

/**
 * Menu items that open a dialog (delete, cancel, preview) must use `onAction`, not `onSelect`.
 *
 * A modal menu locks `pointer-events` on <body>. A dialog opened while the menu is still closing shares that
 * lock, and when the dialog closes <body> is left at `pointer-events: none`: nothing on the page can be
 * clicked any more (radix-ui/primitives#1241). `onAction` runs once the menu has fully closed.
 * Making the menu non-modal instead is no fix: inside a sheet (the mobile sidebar) it closes as it opens.
 */
const PendingAction = React.createContext<React.MutableRefObject<(() => void) | null> | null>(null)

function DropdownMenu({ onOpenChange, ...props }: React.ComponentProps<typeof MenuPrimitive.Root>) {
  const pending = React.useRef<(() => void) | null>(null)
  return (
    <PendingAction.Provider value={pending}>
      <MenuPrimitive.Root
        onOpenChange={(open) => {
          if (open) pending.current = null
          onOpenChange?.(open)
        }}
        {...props}
      />
    </PendingAction.Provider>
  )
}
const DropdownMenuTrigger = MenuPrimitive.Trigger

function DropdownMenuContent({ className, sideOffset = 6, onCloseAutoFocus, ...props }: React.ComponentProps<typeof MenuPrimitive.Content>) {
  const pending = React.useContext(PendingAction)
  return (
    <MenuPrimitive.Portal>
      <MenuPrimitive.Content
        sideOffset={sideOffset}
        onCloseAutoFocus={(event) => {
          onCloseAutoFocus?.(event)
          const action = pending?.current
          if (!action) return
          pending.current = null
          // Focus must not return to the trigger: the action usually opens a dialog that takes focus itself.
          event.preventDefault()
          action()
        }}
        className={cn(
          "z-50 min-w-44 overflow-hidden rounded-lg border bg-popover p-1 text-[13px] text-popover-foreground shadow-xl shadow-black/20",
          "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95",
          className
        )}
        {...props}
      />
    </MenuPrimitive.Portal>
  )
}

function DropdownMenuItem({
  className,
  destructive = false,
  onAction,
  onSelect,
  ...props
}: React.ComponentProps<typeof MenuPrimitive.Item> & { destructive?: boolean; /** Runs after the menu has closed */ onAction?: () => void }) {
  const pending = React.useContext(PendingAction)
  return (
    <MenuPrimitive.Item
      onSelect={(event) => {
        onSelect?.(event)
        if (onAction && pending) pending.current = onAction
      }}
      className={cn(
        "flex cursor-default select-none items-center gap-2 rounded-md px-2.5 py-1.5 outline-none data-[disabled]:pointer-events-none data-[disabled]:opacity-50 data-[highlighted]:bg-accent [&_svg]:size-3.5 [&_svg]:text-muted-foreground",
        destructive && "text-destructive [&_svg]:text-destructive",
        className
      )}
      {...props}
    />
  )
}

function DropdownMenuLabel({ className, ...props }: React.ComponentProps<typeof MenuPrimitive.Label>) {
  return <MenuPrimitive.Label className={cn("px-2.5 py-1.5 text-[11px] text-muted-foreground", className)} {...props} />
}

function DropdownMenuSeparator({ className, ...props }: React.ComponentProps<typeof MenuPrimitive.Separator>) {
  return <MenuPrimitive.Separator className={cn("mx-1 my-1 h-px bg-border", className)} {...props} />
}

const DropdownMenuRadioGroup = MenuPrimitive.RadioGroup

function DropdownMenuRadioItem({ className, children, ...props }: React.ComponentProps<typeof MenuPrimitive.RadioItem>) {
  return (
    <MenuPrimitive.RadioItem
      className={cn("flex cursor-default select-none items-center justify-between gap-2 rounded-md px-2.5 py-1.5 outline-none data-[highlighted]:bg-accent", className)}
      {...props}
    >
      {children}
      <MenuPrimitive.ItemIndicator>
        <span aria-hidden="true" className="block size-1.5 rounded-full bg-foreground" />
      </MenuPrimitive.ItemIndicator>
    </MenuPrimitive.RadioItem>
  )
}

export {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
}
