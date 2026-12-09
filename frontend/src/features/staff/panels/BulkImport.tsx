import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Button, Card, CardHeader, ErrorText, Field, Input, Textarea, useToast } from "../../../components/ui";
import { staffRequest } from "../../../lib/api";
import { invalidateInventoryViews } from "../queryInvalidation";
import {
  mapRow,
  parseDelimited,
  parseFileSample,
  suggestMapping,
  type BulkImportJob,
  type ImportResult,
  type Mapping,
  type RawRow,
} from "./BulkImportHelpers";
import { ImportProgress, ImportSummary, MappingDialog } from "./BulkImportParts";
import { errorText, Panel, type Makerspace } from "./shared";

export function BulkImport({ makerspace }: { makerspace: Makerspace }) {
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [rawJson, setRawJson] = useState('[{"name":"New Kit","total_quantity":"1","available_quantity":"1"}]');
  const [tableText, setTableText] = useState("");
  const [headers, setHeaders] = useState<string[]>([]);
  const [sourceRows, setSourceRows] = useState<RawRow[]>([]);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const sampleRequest = useRef(0);
  const [mapping, setMapping] = useState<Mapping>({});
  const [mappingOpen, setMappingOpen] = useState(false);
  const [jobId, setJobId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const settledJobs = useRef(new Set<number>());
  // Apply unlocks only after a preview of exactly what would be applied. Every change to the
  // table/file data or its mapping (or to the JSON) bumps a revision; a preview records the
  // revision it was sent with, so a late response for older input never unlocks Apply.
  const [revision, setRevision] = useState({ table: 0, json: 0 });
  const [previewed, setPreviewed] = useState<{ table: number | null; json: number | null }>({ table: null, json: null });
  const jobRevisions = useRef(new Map<number, number>());
  const bump = (source: Source) => setRevision((current) => ({ ...current, [source]: current[source] + 1 }));
  const markPreviewed = (source: Source, value: number | null) => setPreviewed((current) => ({ ...current, [source]: value }));
  const changeMapping: Dispatch<SetStateAction<Mapping>> = (update) => { setMapping(update); bump("table"); };

  // An applied import changes inventory (and may add categories), so every inventory view is stale.
  const refreshInventory = () => {
    invalidateInventoryViews(queryClient, makerspace.id, makerspace.slug);
    queryClient.invalidateQueries({ queryKey: ["categories", makerspace.id] });
  };
  const syncMutation = useMutation({
    mutationFn: ({ apply, rows }: { apply: boolean; rows: RawRow[]; source: Source; rev: number }) =>
      staffRequest<ImportResult>(`/admin/makerspace/${makerspace.id}/inventory/import/${apply ? "apply" : "preview"}`, {
        method: "POST",
        body: JSON.stringify({ rows }),
      }),
    onMutate: () => setJobId(null),
    onSuccess: (result, { apply, source, rev }) => {
      markPreviewed(source, !apply && result.valid ? rev : null);
      if (apply) {
        if (announceApply(result, showToast)) refreshInventory();
      } else {
        showToast(result.valid ? "Preview ready" : "Preview contains errors", { tone: result.valid ? "success" : "warning" });
      }
    },
    onError: (failure, { apply }) => showToast(errorText(failure, apply ? "Couldn't apply the import" : "Couldn't preview the import"), { tone: "error" }),
  });
  const jobMutation = useMutation({
    mutationFn: ({ file, mode }: { file: File; mode: "preview" | "apply"; rev: number }) => {
      const body = new FormData();
      body.append("mode", mode);
      body.append("file", file);
      body.append("mapping", JSON.stringify(mapping));
      return staffRequest<BulkImportJob>(`/admin/makerspace/${makerspace.id}/inventory/import/jobs`, { method: "POST", body });
    },
    onMutate: () => setJobId(null),
    onSuccess: (job, { rev }) => { jobRevisions.current.set(job.id, rev); setJobId(job.id); },
    onError: (failure) => showToast(errorText(failure, "Couldn't start the import"), { tone: "error" }),
  });
  const jobQuery = useQuery({
    queryKey: ["bulk-import-job", makerspace.id, jobId],
    queryFn: () => staffRequest<BulkImportJob>(`/admin/makerspace/${makerspace.id}/inventory/import/jobs/${jobId}`),
    enabled: jobId !== null,
    refetchInterval: (query) => (isRunning(query.state.data as BulkImportJob | undefined) ? 1000 : false),
  });
  const activeJob = jobQuery.data?.id === jobId ? jobQuery.data
    : jobMutation.data?.id === jobId ? jobMutation.data : undefined;
  const pending = syncMutation.isPending || jobMutation.isPending || isRunning(activeJob);
  const syncRun = syncMutation.variables;
  const result = activeJob ? activeJob.result
    : !jobMutation.isPending && syncRun && syncRun.rev === revision[syncRun.source] ? syncMutation.data : undefined;

  // A file job finishes on the server; react once when it settles.
  useEffect(() => {
    if (!activeJob || isRunning(activeJob) || settledJobs.current.has(activeJob.id)) return;
    settledJobs.current.add(activeJob.id);
    if (activeJob.status === "failed") {
      showToast(activeJob.error || "Import job failed", { tone: "error" });
      return;
    }
    const summary = activeJob.result?.summary;
    const canApply = activeJob.result?.valid || (summary?.create ?? 0) + (summary?.update ?? 0) > 0;
    markPreviewed("table", activeJob.mode === "preview" && canApply ? jobRevisions.current.get(activeJob.id) ?? null : null);
    if (activeJob.mode === "apply") {
      if (announceApply(activeJob.result, showToast)) refreshInventory();
    } else {
      showToast(activeJob.result?.valid ? "Preview ready" : "Preview contains errors",
        { tone: activeJob.result?.valid ? "success" : "warning" });
    }
    // Keyed on the job only: the settled-id set makes this fire once per job.
  }, [activeJob]);

  const mappedRows = () => sourceRows.map((row) => mapRow(row, mapping));
  const submitRows = (apply: boolean, rows: RawRow[], source: Source) => {
    setError("");
    syncMutation.mutate({ apply, rows, source, rev: revision[source] });
  };
  const startFileJob = (mode: "preview" | "apply") => {
    if (!selectedFile) {
      setError("Select a CSV, TSV, or XLSX file first.");
      return;
    }
    setError("");
    jobMutation.mutate({ file: selectedFile, mode, rev: revision.table });
  };
  // A chosen file is only SAMPLED for the mapping (first 256 KB of a CSV), so preview and
  // apply must run as a file job over the whole file; pasted rows go through the sync path.
  const run = (apply: boolean) => (selectedFile ? startFileJob(apply ? "apply" : "preview") : submitRows(apply, mappedRows(), "table"));
  const submitJson = (apply: boolean) => {
    try {
      const parsed = JSON.parse(rawJson);
      if (!Array.isArray(parsed) || parsed.some((row) => !row || typeof row !== "object" || Array.isArray(row))) {
        setError("Advanced JSON must be an array of row objects.");
        return;
      }
      submitRows(apply, parsed as RawRow[], "json");
    } catch {
      setError("Advanced JSON couldn't be parsed. Check commas, quotes, and brackets.");
    }
  };
  const loadRows = (rows: RawRow[]) => {
    if (!rows.length) {
      setError("No rows were found.");
      return;
    }
    const nextHeaders = Object.keys(rows[0]);
    setSourceRows(rows);
    setHeaders(nextHeaders);
    setMapping(suggestMapping(nextHeaders));
    bump("table");
    setMappingOpen(true);
    setError("");
  };
  const changeTableSource = () => {
    setSourceRows([]);
    setHeaders([]);
    setMapping({});
    setMappingOpen(false);
    setJobId(null);
    bump("table");
  };
  const hasData = sourceRows.length > 0;
  const tableReady = hasData && previewed.table === revision.table;
  const jsonReady = previewed.json === revision.json;

  return (
    <Panel title="Bulk import" description="Add or update many inventory items at once from a spreadsheet or pasted table.">
      <div className="grid gap-5">
        <Card as="section">
          <CardHeader title="Choose your data" description="Upload a file or paste a table, then match its columns to inventory fields." />
          <div className="grid gap-4">
            <Field label="Upload CSV or XLSX" helperText={selectedFile ? `Selected: ${selectedFile.name}` : "CSV, TSV or XLSX. The first row holds the column names."}>
              <Input
                type="file"
                accept=".csv,.tsv,.xlsx"
                disabled={pending}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (!file) return;
                  const request = ++sampleRequest.current;
                  changeTableSource();
                  setSelectedFile(file);
                  setTableText("");
                  parseFileSample(file).then((rows) => {
                    if (sampleRequest.current === request) loadRows(rows);
                  }).catch((exc: Error) => {
                    if (sampleRequest.current === request) setError(exc.message);
                  });
                  event.currentTarget.value = "";
                }}
              />
            </Field>
            <Field label="Or paste a table">
              <Textarea rows={5} value={tableText} disabled={jobMutation.isPending || isRunning(activeJob)} onChange={(event) => {
                sampleRequest.current += 1;
                changeTableSource();
                setSelectedFile(null);
                setTableText(event.target.value);
              }} />
            </Field>
            <div className="flex flex-wrap gap-2.5">
              <Button disabled={pending || !tableText.trim()} onClick={() => { setSelectedFile(null); loadRows(parseDelimited(tableText)); }}>Map pasted table</Button>
              <Button disabled={pending || !sourceRows.length} onClick={() => setMappingOpen(true)}>Edit mapping</Button>
              <Button variant={tableReady ? "secondary" : "primary"} disabled={pending || !hasData} onClick={() => run(false)}>Preview</Button>
              <Button variant={tableReady ? "primary" : "secondary"} disabled={pending || !tableReady} onClick={() => run(true)}>Apply import</Button>
            </div>
            {tableText.trim() && !hasData ? <p className="text-caption text-ink-muted">Map the current pasted table before previewing.</p> : null}
            {hasData && !tableReady ? <p className="text-caption text-ink-muted">Preview the current data and mapping to enable Apply import.</p> : null}
          </div>
        </Card>

        <details className="rounded-lg border border-line bg-canvas p-4" open={advancedOpen} onToggle={(event) => setAdvancedOpen(event.currentTarget.open)}>
          <summary className="cursor-pointer text-label text-ink">Advanced JSON</summary>
          <div className="mt-4 grid gap-3">
            <Field label="JSON rows"><Textarea rows={6} className="font-mono text-sm" value={rawJson} onChange={(event) => { setRawJson(event.target.value); bump("json"); }} /></Field>
            <div className="flex flex-wrap gap-2.5">
              <Button variant={jsonReady ? "secondary" : "primary"} disabled={pending} onClick={() => submitJson(false)}>Preview JSON</Button>
              <Button variant={jsonReady ? "primary" : "secondary"} disabled={pending || !jsonReady} onClick={() => submitJson(true)}>Apply JSON</Button>
            </div>
            {jsonReady ? null : <p className="text-caption text-ink-muted">Preview the current JSON to enable Apply JSON.</p>}
          </div>
        </details>

        {pending || activeJob ? <ImportProgress job={activeJob} loading={jobMutation.isPending || syncMutation.isPending} /> : null}
        <ErrorText message={error} />
        {syncMutation.error ? <ErrorText message={syncMutation.error.message} /> : null}
        {jobMutation.error ? <ErrorText message={jobMutation.error.message} /> : null}
        {jobQuery.error ? <div><ErrorText message={jobQuery.error.message} /><Button onClick={() => void jobQuery.refetch()}>Retry job status</Button></div> : null}
        {activeJob?.status === "failed" ? <ErrorText message={activeJob.error || "Import job failed."} /> : null}
        {result ? <ImportSummary result={result} /> : null}
      </div>
      <MappingDialog
        open={mappingOpen}
        headers={headers}
        mapping={mapping}
        setMapping={changeMapping}
        onClose={() => setMappingOpen(false)}
        onPreview={() => { setMappingOpen(false); run(false); }}
      />
    </Panel>
  );
}

type Source = "table" | "json";

function isRunning(job?: BulkImportJob) {
  return job?.status === "pending" || job?.status === "running";
}

function announceApply(result: (ImportResult & { partial?: boolean }) | undefined, showToast: ReturnType<typeof useToast>["showToast"]) {
  const created = result?.created ?? 0;
  const updated = result?.updated ?? 0;
  if (!result?.applied || created + updated === 0) {
    showToast("No inventory items imported", { tone: "warning" });
    return false;
  }
  showToast(`Import ${result.partial ? "partially applied" : "applied"}. ${created} created, ${updated} updated.`,
    { tone: result.partial ? "warning" : "success" });
  return true;
}
