export interface LatestRequestTracker {
  next(): number;
  isCurrent(token: number): boolean;
  invalidate(): void;
}

export function createLatestRequestTracker(): LatestRequestTracker {
  let latestToken = 0;

  return {
    next: () => {
      latestToken += 1;
      return latestToken;
    },
    isCurrent: (token: number) => token === latestToken,
    invalidate: () => {
      latestToken += 1;
    },
  };
}
