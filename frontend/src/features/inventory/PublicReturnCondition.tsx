import { useState } from "react";
import { CheckboxField, Field, Textarea } from "../../components/ui";

export function usePublicReturnCondition() {
  const [remark, setRemark] = useState("");
  const [reportProblem, setReportProblem] = useState(false);
  const [problemNote, setProblemNote] = useState("");
  const body = { remark: remark.trim(), report_problem: reportProblem, problem_note: reportProblem ? problemNote.trim() : "" };
  return {
    remark, setRemark, reportProblem, setReportProblem, problemNote, setProblemNote, body,
    ready: Boolean(body.remark && (!reportProblem || body.problem_note)),
    reset: () => { setRemark(""); setReportProblem(false); setProblemNote(""); },
  };
}

export function PublicReturnCondition({ condition, disabled, canEdit }: {
  condition: ReturnType<typeof usePublicReturnCondition>; disabled: boolean; canEdit: () => boolean;
}) {
  return (
    <>
      <p className="text-caption text-ink-muted">Scan any tool on the loan to return all tools on that loan together.</p>
      <Field label="Return condition notes">
        <Textarea required rows={3} disabled={disabled} value={condition.remark}
          onChange={(event) => { if (canEdit()) condition.setRemark(event.target.value); }} />
      </Field>
      <CheckboxField label="Report a problem with this tool" checked={condition.reportProblem} disabled={disabled}
        onCheckedChange={(checked) => { if (canEdit()) condition.setReportProblem(checked === true); }} />
      {condition.reportProblem ? (
        <Field label="What's wrong?" helperText="Staff will review it.">
          <Textarea required rows={2} disabled={disabled} value={condition.problemNote}
            onChange={(event) => { if (canEdit()) condition.setProblemNote(event.target.value); }} />
        </Field>
      ) : null}
    </>
  );
}
