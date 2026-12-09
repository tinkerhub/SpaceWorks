import type { QueryClient } from "@tanstack/react-query";
import type { PrinterPool } from "../../../../generated/api";
import type { Machine, MachineTypeCapabilityConfig, MeteringUnit } from "../../machinesApi";

export type PoolUnit = "grams" | "milliliters" | "millimeters" | "count";

export const poolQueryKey = (makerspaceId: number) => ["machine-service-pools", makerspaceId];
export const poolPath = (makerspaceId: number) =>
  `/admin/makerspaces/${makerspaceId}/machine-service/consumable-pools`;

export function refreshPoolViews(client: QueryClient, makerspaceId: number) {
  return Promise.all([
    client.invalidateQueries({ queryKey: poolQueryKey(makerspaceId) }),
    client.invalidateQueries({ queryKey: ["public-service-types"] }),
  ]);
}

export const unitLabels: Record<MeteringUnit, string> = {
  weight: "grams",
  volume: "milliliters",
  length: "millimeters",
  count: "count",
  minutes: "minutes",
};

/** Short unit for field labels and amounts ("Actual quantity (g)"). */
export const unitShort: Record<MeteringUnit, string> = {
  weight: "g",
  volume: "ml",
  length: "mm",
  count: "items",
  minutes: "min",
};

/** The unit a job or run's measured quantity is typed in, or undefined for a minutes type. */
export function quantityUnit(meteringUnit: MeteringUnit): string | undefined {
  return meteringUnit === "minutes" ? undefined : unitShort[meteringUnit];
}

export const poolUnits: Partial<Record<MeteringUnit, PoolUnit>> = {
  weight: "grams",
  volume: "milliliters",
  length: "millimeters",
  count: "count",
};

export function poolHasUnit(pool: PrinterPool, unit: PoolUnit) {
  return pool.unit === unit || (!pool.unit && unit === "grams");
}

export function usablePools(
  pools: PrinterPool[],
  unit: PoolUnit | undefined,
  machineId: string,
  machines: Machine[],
  makerspaceId: number,
  automaticTypeId?: number,
) {
  if (!unit) return [];
  if (!machineId) {
    if (automaticTypeId === undefined || !machines.some((machine) =>
      machine.makerspace === makerspaceId && machine.machine_type.id === automaticTypeId,
    )) return [];
    return pools.filter((pool) =>
      poolHasUnit(pool, unit) &&
      pool.is_active === true &&
      Number(pool.remaining_grams) > 0 &&
      pool.machine_id === null &&
      (pool.machine_type_id === null || pool.machine_type_id === automaticTypeId),
    );
  }
  const selectedId = Number(machineId);
  const machine = machines.find((candidate) => candidate.id === selectedId && candidate.makerspace === makerspaceId);
  if (!machine) return [];
  return pools.filter((pool) =>
    poolHasUnit(pool, unit) &&
    (
      pool.machine_id === machine.id ||
      (
        pool.machine_id === null &&
        (pool.machine_type_id === null || pool.machine_type_id === machine.machine_type.id)
      )
    ),
  );
}

export function printerStartPools(pools: PrinterPool[], payload: unknown, typeConfig: Pick<MachineTypeCapabilityConfig, "accepted_materials" | "accepted_colours">) {
  const preference = payload as { requested_material?: string; requested_color?: string; no_filament_preference?: boolean } | null;
  const matches = (value: string | undefined, expected?: string) => !expected || value?.toLowerCase() === expected.toLowerCase();
  const allowed = (value: string | undefined, choices?: string[]) =>
    !choices || choices.some((choice) => matches(value, choice));
  return pools.filter((pool) =>
    pool.is_active && Number(pool.remaining_grams) > 0 &&
    allowed(pool.material, typeConfig.accepted_materials) && allowed(pool.color, typeConfig.accepted_colours) &&
    (preference?.no_filament_preference || (
      matches(pool.material, preference?.requested_material) && matches(pool.color, preference?.requested_color)
    )),
  );
}

export function poolLabel(pool: PrinterPool) {
  return [pool.brand, pool.material, pool.color].filter(Boolean).join(" ");
}
