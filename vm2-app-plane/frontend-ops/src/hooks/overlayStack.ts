export interface OverlayEntry {
  id: symbol;
  priority: number;
  onClose: () => void;
  isDismissable: () => boolean;
}

export interface OverlayStack {
  register(entry: OverlayEntry): () => void;
  getTopmost(): OverlayEntry | null;
  isTopmost(id: symbol): boolean;
  dismissTopmost(): boolean;
  size(): number;
}

export function createOverlayStack(): OverlayStack {
  const entries: OverlayEntry[] = [];

  const getTopmost = (): OverlayEntry | null => {
    if (entries.length === 0) return null;
    let best = entries[0];
    for (let i = 1; i < entries.length; i += 1) {
      const candidate = entries[i];
      if (candidate.priority >= best.priority) {
        best = candidate;
      }
    }
    return best;
  };

  const register = (entry: OverlayEntry): (() => void) => {
    const existingIdx = entries.findIndex((item) => item.id === entry.id);
    if (existingIdx >= 0) {
      entries.splice(existingIdx, 1);
    }
    entries.push(entry);

    return () => {
      const idx = entries.findIndex((item) => item.id === entry.id);
      if (idx >= 0) {
        entries.splice(idx, 1);
      }
    };
  };

  const isTopmost = (id: symbol): boolean => getTopmost()?.id === id;

  const dismissTopmost = (): boolean => {
    const top = getTopmost();
    if (!top || !top.isDismissable()) {
      return false;
    }
    top.onClose();
    return true;
  };

  const size = (): number => entries.length;

  return {
    register,
    getTopmost,
    isTopmost,
    dismissTopmost,
    size,
  };
}

export const storefrontOverlayStack: OverlayStack = createOverlayStack();
