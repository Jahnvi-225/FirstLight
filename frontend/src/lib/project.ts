const KEY = "firstlight_project";
export const PROJECT_CHANGE_EVENT = "firstlight:project-change";

export function getSelectedProjectId(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(KEY);
}

export function setSelectedProjectId(id: string | null): void {
  if (typeof window === "undefined") return;
  if (id) localStorage.setItem(KEY, id);
  else localStorage.removeItem(KEY);
  window.dispatchEvent(new Event(PROJECT_CHANGE_EVENT));
}
