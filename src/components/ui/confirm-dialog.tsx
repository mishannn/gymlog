import type { ReactNode } from "react"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { useI18n } from "@/lib/i18n"

interface ConfirmDialogProps {
  open: boolean
  onClose: () => void
  title: string
  description?: string
  children?: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  onConfirm?: () => void
  confirmVariant?: "primary" | "danger"
  hideCancel?: boolean
}

export function ConfirmDialog({
  open,
  onClose,
  title,
  description,
  children,
  confirmLabel,
  cancelLabel,
  onConfirm,
  confirmVariant = "primary",
  hideCancel,
}: ConfirmDialogProps) {
  const { t } = useI18n()
  return (
    <AlertDialog
      open={open}
      onOpenChange={(value) => {
        if (!value) onClose()
      }}
    >
      <AlertDialogContent className="max-w-sm gap-0 rounded-2xl border-border bg-card p-5">
        <AlertDialogHeader className="place-items-start gap-1.5 text-left">
          <AlertDialogTitle className="text-lg font-semibold tracking-tight">
            {title}
          </AlertDialogTitle>
          {description ? (
            <AlertDialogDescription className="text-sm leading-relaxed text-muted-foreground">
              {description}
            </AlertDialogDescription>
          ) : null}
        </AlertDialogHeader>
        {children ? <div className="mt-4">{children}</div> : null}
        <AlertDialogFooter className="mt-5 flex-row gap-2">
          {!hideCancel ? (
            <AlertDialogCancel variant="secondary" className="flex-1">
              {cancelLabel ?? t("common.cancel")}
            </AlertDialogCancel>
          ) : null}
          {onConfirm ? (
            <AlertDialogAction
              variant={confirmVariant === "danger" ? "destructive" : "default"}
              className="flex-1"
              onClick={() => onConfirm()}
            >
              {confirmLabel ?? t("common.confirm")}
            </AlertDialogAction>
          ) : null}
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
