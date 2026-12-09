import type React from "react";
import { useId } from "react";
import { X } from "lucide-react";
// DS motion/overlays: keeps the layer mounted (inert) while its exit plays; immediate in tests and under reduced motion.
import { usePresence } from "../../../vendor/spaceworks-design-system/motion/toast/react/usePresence";

import { cn } from "../../lib/cn";
import { useDialogLayer } from "./dialogLayer";
import { IconButton } from "./IconButton";

export type DialogSize = "sm" | "md" | "lg" | "xl";

export type ModalProps = {
  open: boolean;
  onClose: () => void;
  title: React.ReactNode;
  /** One line under the title; becomes the dialog's accessible description. */
  description?: React.ReactNode;
  children: React.ReactNode;
  /** Actions, right-aligned: secondary first, then the primary/danger action. */
  footer?: React.ReactNode;
  size?: DialogSize;
  backdrop?: "plain" | "blur";
  /** `alertdialog` for confirmations that interrupt. */
  role?: "dialog" | "alertdialog";
  /** Hide the corner close button (Escape and the backdrop still close). */
  hideClose?: boolean;
  closeLabel?: string;
};

// DS dialog widths: `md` is the bounded standard task (max-w-lg) and `xl` the wide-content dialog (max-w-4xl);
// `sm` and `lg` sit either side of them. Every size is also capped by the viewport (.dialog-panel).
const sizeClasses: Record<DialogSize, string> = {
  sm: "max-w-[480px]",
  md: "max-w-lg",
  lg: "max-w-[760px]",
  xl: "max-w-4xl",
};

/**
 * The one dialog. Rounded-2xl canvas panel over a dimmed scrim, title + body + actions.
 * Focus, Escape and stacking go through `dialogFocus`: only the topmost dialog reacts,
 * covered dialogs become `inert`, and closing restores focus to the opener.
 */
export function Modal({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  size = "md",
  backdrop = "plain",
  role = "dialog",
  hideClose = false,
  closeLabel = "Close dialog",
}: ModalProps) {
  const titleId = useId();
  const descriptionId = useId();
  const { active, layerRef, panelRef, portal } = useDialogLayer<HTMLDivElement>(open, onClose);
  const presence = usePresence(open);
  if (!presence.present) return null;

  return portal(
    <div
      ref={layerRef}
      inert={!active || presence.closing}
      data-state={presence.state}
      className={cn("dialog-overlay sw-fx-fade fixed inset-0 z-[100] grid place-items-center bg-overlay", backdrop === "blur" && "backdrop-blur-sm")}
      onMouseDown={(event) => {
        if (active && event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        ref={panelRef}
        data-state={presence.state}
        role={role}
        aria-modal={active ? "true" : undefined}
        aria-labelledby={titleId}
        aria-describedby={description ? descriptionId : undefined}
        tabIndex={-1}
        className={cn(
          "dialog-panel desk-panel sw-fx-pop relative flex w-full flex-col overflow-y-auto rounded-lg border-line bg-panel text-ink shadow-overlay focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
          sizeClasses[size],
        )}
      >
        {/* The close button comes last in the DOM so initial focus lands on the content. */}
        <div className={cn("flex shrink-0 flex-col gap-1.5 px-5 pb-2 pt-5 sm:px-6 sm:pt-6", !hideClose && "pr-14 sm:pr-14")}>
          <h2 id={titleId} className="text-h3 text-ink">
            {title}
          </h2>
          {description ? <p id={descriptionId} className="text-body-ui text-ink-secondary">{description}</p> : null}
        </div>
        <div className="desk-panel-body min-h-[min(6rem,25dvh)] min-w-0 overflow-y-auto overflow-x-hidden px-5 py-3 sm:px-6">{children}</div>
        {footer ? <div className="shrink-0 px-5 pb-5 pt-3 sm:px-6 sm:pb-6">{footer}</div> : null}
        {hideClose ? null : (
          <IconButton label={closeLabel} variant="quiet" size="sm" className="absolute right-3 top-3" onClick={onClose}>
            <X aria-hidden="true" />
          </IconButton>
        )}
      </div>
    </div>
  );
}

/** Same component under the reference name; prefer `Dialog` in new code. */
export const Dialog = Modal;
export type DialogProps = ModalProps;
