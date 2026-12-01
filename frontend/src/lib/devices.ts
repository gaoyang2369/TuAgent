import type { Source } from "../api/types";

const names: Record<string, string> = {
  sim_normal: "1# 变频电机",
  sim_f07900_blocked: "2# 变频电机",
  sim_f30002_overvoltage: "3# 变频电机",
  sim_f07011_overtemp: "4# 变频电机",
};

export function deviceDisplayName(tableName?: string | null, sources: Source[] = []): string {
  if (!tableName) return "";
  const key = tableName.toLowerCase();
  const display = sources.find((source) => source.table_name.toLowerCase() === key)?.display_name;
  return display && !/sim_/i.test(display) ? display : names[key] ?? "未识别设备";
}

/** Presentation only: retain raw identifiers in API requests and stored evidence. */
export function displayDeviceText(text: string, sources: Source[] = []): string {
  return text.replace(/\bsim_[a-z0-9_]+/gi, (table) => deviceDisplayName(table, sources));
}
