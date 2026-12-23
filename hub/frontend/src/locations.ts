import type { Device } from "./api";

export const LOCATION_VALUES = ["Space", "Pilgrams"] as const;
export type LocationValue = (typeof LOCATION_VALUES)[number];

export const LOCATION_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "— Nicht zugeordnet —" },
  { value: "Space", label: "Space" },
  { value: "Pilgrams", label: "Pilgrams" },
];

export const locationLabel = (d: Pick<Device, "location">): string =>
  (d.location && d.location.trim()) || "Ohne Standort";

export function groupByLocation<T extends Pick<Device, "location" | "name">>(
  devices: T[],
): { location: string; items: T[] }[] {
  const order = ["Space", "Pilgrams", "Ohne Standort"];
  const map = new Map<string, T[]>();
  for (const d of devices) {
    const loc = locationLabel(d);
    if (!map.has(loc)) map.set(loc, []);
    map.get(loc)!.push(d);
  }
  return [...map.entries()]
    .map(([location, items]) => ({
      location,
      items: [...items].sort((a, b) => (a.name || "").localeCompare(b.name || "", "de")),
    }))
    .sort((a, b) => {
      const ia = order.indexOf(a.location);
      const ib = order.indexOf(b.location);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.location.localeCompare(b.location, "de");
    });
}