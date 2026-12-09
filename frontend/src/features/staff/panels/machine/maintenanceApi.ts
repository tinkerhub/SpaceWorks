import { admitUpload, uploadBytes, type UploadGuard } from "../../../../lib/uploadProtocol";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { getSessionGeneration, staffRequest, StructuredApiError } from "../../../../lib/api";
import { requireCurrentSession } from "../../../../lib/apiResponses";
import { machineKeys } from "../../machinesApi";
import { useMaintenanceDocumentTask } from "./useMaintenanceDocumentTask";

export type MaintenanceDocument = {
  id: number;
  log_id: number;
  object_key: string;
  size_bytes: number;
  uploaded_by_id: number | null;
  created_at: string;
};
export type MaintenanceSchedule = {
  id: number;
  machine_id: number;
  description: string;
  interval_days: number;
  next_due: string;
  is_active: boolean;
  created_by_id: number | null;
  created_at: string;
  updated_at: string;
  overdue: boolean;
};
export type MaintenanceLog = {
  id: number;
  machine_id: number;
  performed_by_id: number | null;
  performed_at: string;
  summary: string;
  cost: string | null;
  parts_note: string;
  created_at: string;
  documents: MaintenanceDocument[];
};
export type MaintenancePage<T> = {
  count: number;
  next?: string | null;
  previous?: string | null;
  results: T[];
};
export type ScheduleInput = {
  description: string;
  interval_days: number;
  next_due: string;
};
export type LogInput = {
  summary: string;
  performed_at?: string;
  cost?: string | null;
  parts_note?: string;
  set_idle?: boolean;
  schedule_id?: number;
  expected_due?: string;
  idempotency_key?: string;
};
export type UploadContract = {
  object_key: string;
  upload: {
    url: string;
    method?: string;
    fields?: Record<string, string>;
    headers?: Record<string, string>;
  };
};

export const maintenanceKeys = {
  schedules: (machineId: number) => ["maintenance", "schedules", machineId] as const,
  logs: (machineId: number) => ["maintenance", "logs", machineId] as const,
  logDocuments: (logId: number) => ["maintenance", "documents", logId] as const,
};

const schedulePath = (makerspaceId: number, machineId: number) =>
  `/admin/makerspaces/${makerspaceId}/machines/${machineId}/maintenance/schedules/`;
const logPath = (makerspaceId: number, machineId: number) =>
  `/admin/makerspaces/${makerspaceId}/machines/${machineId}/maintenance/logs/`;

export function useMaintenanceSchedules(
  makerspaceId: number, machineId: number, enabled: boolean,
) {
  return useQuery({
    queryKey: maintenanceKeys.schedules(machineId),
    queryFn: () => staffRequest<MaintenancePage<MaintenanceSchedule>>(
      schedulePath(makerspaceId, machineId),
    ),
    enabled,
  });
}

export function useMaintenanceLogs(
  makerspaceId: number, machineId: number, enabled: boolean,
) {
  return useQuery({
    queryKey: maintenanceKeys.logs(machineId),
    queryFn: () => staffRequest<MaintenancePage<MaintenanceLog>>(
      logPath(makerspaceId, machineId),
    ),
    enabled,
  });
}

function useScheduleInvalidation(makerspaceId: number, machineId: number) {
  const client = useQueryClient();
  return async () => {
    await Promise.all([
      client.invalidateQueries({ queryKey: maintenanceKeys.schedules(machineId) }),
      client.invalidateQueries({ queryKey: ["dashboard", makerspaceId] }),
    ]);
  };
}

export function useCreateMaintenanceSchedule(makerspaceId: number, machineId: number) {
  const invalidate = useScheduleInvalidation(makerspaceId, machineId);
  return useMutation({
    mutationFn: (input: ScheduleInput) =>
      staffRequest<MaintenanceSchedule>(schedulePath(makerspaceId, machineId), {
        method: "POST", body: JSON.stringify(input),
      }),
    onSuccess: invalidate,
  });
}

export function useUpdateMaintenanceSchedule(makerspaceId: number, machineId: number) {
  const invalidate = useScheduleInvalidation(makerspaceId, machineId);
  return useMutation({
    mutationFn: ({ id, input }: { id: number; input: Partial<ScheduleInput> }) =>
      staffRequest<MaintenanceSchedule>(`/admin/maintenance/schedules/${id}/`, {
        method: "PATCH", body: JSON.stringify(input),
      }),
    onSuccess: invalidate,
  });
}

export function useDeactivateMaintenanceSchedule(makerspaceId: number, machineId: number) {
  const invalidate = useScheduleInvalidation(makerspaceId, machineId);
  return useMutation({
    mutationFn: (id: number) =>
      staffRequest<MaintenanceSchedule>(
        `/admin/maintenance/schedules/${id}/deactivate/`,
        { method: "POST", body: JSON.stringify({}) },
      ),
    onSuccess: invalidate,
  });
}

export function useLogMaintenance(makerspaceId: number, machineId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (input: LogInput) => {
      const owner = { generation: getSessionGeneration() };
      const post = (body: LogInput) => staffRequest<MaintenanceLog>(logPath(makerspaceId, machineId), {
        method: "POST", body: JSON.stringify(body),
      });
      try {
        return await post(input);
      } catch (error) {
        if (!(error instanceof StructuredApiError) || error.status !== 400) throw error;
        const rejected = Object.entries(error.body);
        const legacyFields = ["expected_due", "idempotency_key"];
        if (!rejected.length || !rejected.every(([field, messages]) =>
          legacyFields.includes(field) && input[field as keyof LogInput] !== undefined &&
          (messages === "Unexpected field." || (Array.isArray(messages) && messages.length === 1 && messages[0] === "Unexpected field.")),
        )) throw error;
        requireCurrentSession(owner);
        // The strict serializer rejected the request before the workflow ran.
        const legacy = { ...input };
        for (const [field] of rejected) delete legacy[field as "expected_due" | "idempotency_key"];
        if (input.schedule_id !== undefined && legacy.expected_due === undefined) {
          // The schedule detail route is PATCH-only on 1.0.0. Read the scoped list
          // fresh, since a retry may follow a completion whose response was lost.
          const path = schedulePath(makerspaceId, machineId);
          let schedule: MaintenanceSchedule | undefined;
          for (let page = 1; ; page += 1) {
            const data = await staffRequest<MaintenancePage<MaintenanceSchedule>>(`${path}?page=${page}`, { cache: "no-store" });
            requireCurrentSession(owner);
            schedule = data.results.find(({ id }) => id === input.schedule_id);
            if (schedule || !data.next) break;
          }
          if (!input.expected_due || !schedule?.is_active || schedule.next_due !== input.expected_due) {
            void client.invalidateQueries({ queryKey: maintenanceKeys.schedules(machineId) });
            throw new Error("The maintenance schedule changed. Reopen it to check the current due date before completing it.");
          }
        }
        return post(legacy);
      }
    },
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: maintenanceKeys.logs(machineId) }),
        client.invalidateQueries({ queryKey: maintenanceKeys.schedules(machineId) }),
        client.invalidateQueries({ queryKey: machineKeys.detail(machineId) }),
        client.invalidateQueries({ queryKey: machineKeys.all }),
        client.invalidateQueries({ queryKey: ["dashboard", makerspaceId] }),
      ]);
    },
  });
}

type AdmittedFile = File | { file: File; guard: UploadGuard };
type AdmittedKey = string | { key: string; guard: UploadGuard };
type AdmittedDocument = number | { id: number; guard: UploadGuard };

export function usePresignMaintenanceDocument(logId: number) {
  return useMaintenanceDocumentTask(`presign:${logId}`,
    (input: AdmittedFile) => {
      const file = input instanceof File ? input : input.file;
      return staffRequest<UploadContract>(`/admin/maintenance/logs/${logId}/documents/presign/`, {
        method: "POST",
        body: JSON.stringify({ filename: file.name, content_type: file.type || "application/octet-stream" }),
      });
    },
  );
}

export function useFinalizeMaintenanceDocument(machineId: number, logId: number) {
  const client = useQueryClient();
  return useMaintenanceDocumentTask(`finalize:${machineId}:${logId}`,
    (input: AdmittedKey) => {
      const key = typeof input === "string" ? input : input.key;
      return staffRequest<MaintenanceDocument>(`/admin/maintenance/logs/${logId}/documents/`, {
        method: "POST", body: JSON.stringify({ object_key: key }),
      });
    },
    async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: maintenanceKeys.logs(machineId) }),
        client.invalidateQueries({ queryKey: maintenanceKeys.logDocuments(logId) }),
      ]);
    },
  );
}

export function useMaintenanceDocumentUrl() {
  return useMaintenanceDocumentTask("document-url",
    (input: AdmittedDocument) => {
      const id = typeof input === "number" ? input : input.id;
      return staffRequest<{ url: string }>(`/admin/maintenance/log-documents/${id}/url/`);
    },
  );
}

export function useDeleteMaintenanceDocument(machineId: number, logId: number) {
  const client = useQueryClient();
  return useMaintenanceDocumentTask(`delete:${machineId}:${logId}`,
    async (input: AdmittedDocument) => {
      const id = typeof input === "number" ? input : input.id;
      await staffRequest<void>(`/admin/maintenance/log-documents/${id}/`, { method: "DELETE" });
    },
    async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: maintenanceKeys.logs(machineId) }),
        client.invalidateQueries({ queryKey: maintenanceKeys.logDocuments(logId) }),
      ]);
    },
  );
}

export async function uploadToContract(file: File, contract: UploadContract, guard: UploadGuard = admitUpload()) {
  await uploadBytes(file, contract.upload, guard);
}
