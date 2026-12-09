import { useState } from "react";

import { ErrorText, Modal } from "../../../components/ui";
import { BoxCodeField, FormFooter, submitForm } from "./QueuesModalShared";
import { boxCapturePayload, type BoxCapture, type FormModalProps } from "./QueuesModalTypes";

export function AssignBoxModal({ row, open, pending, error, onClose, onSubmit, makerspaceId, canEdit }: FormModalProps<ReturnType<typeof boxCapturePayload>> & {
  makerspaceId: number; canEdit: () => boolean;
}) {
  const [capture, setCapture] = useState<BoxCapture>();
  const [code, setCode] = useState("");
  const [validationError, setValidationError] = useState("");
  return (
    <Modal open={open} title={`Assign container to request #${row?.id}`} onClose={onClose}
      description="Choose a container for the accepted request."
      footer={<FormFooter formId="assign-box-form" pending={pending} submitLabel="Assign container" onCancel={onClose} />}>
      <form id="assign-box-form" className="grid gap-4" onSubmit={(event) => submitForm(event, () => {
        if (!canEdit()) return;
        if (!code.trim()) { setValidationError("Scan or choose a container."); return; }
        onSubmit(boxCapturePayload(code.trim(), capture));
      })}>
        <BoxCodeField value={code} onChange={(value, source) => { setCode(value); setCapture(source); setValidationError(""); }}
          canEdit={canEdit} makerspaceId={makerspaceId} pending={pending} forRequestId={row?.id} />
        <ErrorText message={validationError || error} />
      </form>
    </Modal>
  );
}
