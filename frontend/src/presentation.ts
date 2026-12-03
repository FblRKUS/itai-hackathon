const LAND_USE_LABELS: Record<string, string> = {
  residential: "Residential land",
  mixed: "Mixed-use zone",
  institutional: "Institutions and education",
  industrial: "Industrial land",
  recreation: "Parks and recreation",
  commercial: "Commercial land",
  office: "Offices",
  // Original Russian display labels are translated here without changing source data.
  "Жилая территория": "Residential land",
  "Смешанный район": "Mixed-use zone",
  "Учреждения и образование": "Institutions and education",
  "Промышленная территория": "Industrial land",
  "Парки и рекреация": "Parks and recreation",
  "Коммерческая территория": "Commercial land",
  "Офисы": "Offices",
};

export const landUseLabel = (value: string): string => LAND_USE_LABELS[value] ?? "Unclassified land use";

const VAN_STATUS_LABELS: Record<string, string> = {
  idle: "Idle",
  to_pickup: "Heading to pickup",
  blocked: "Blocked",
  service: "Loading / unloading",
  relocate: "Relocating",
  collect: "Collecting for charging",
  deploy: "Deploying from depot",
  return: "Returning to depot",
  driving: "Driving",
};

export const vanStatusLabel = (value: string): string => VAN_STATUS_LABELS[value] ?? value.replaceAll("_", " ");
