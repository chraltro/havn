/** The accounts that `text` ("5000-5999, 7100") names. The server decides what can be saved. */
export function accountsIn<T extends { number: number }>(text: string, accounts: T[]): T[] {
  const ranges = text
    .split(/[,;\n]/)
    .map((part) => /^\s*(\d+)\s*(?:(?:-|–|til|to)\s*(\d+))?\s*$/i.exec(part))
    .filter((m) => m !== null)
    .map((m) => [Number(m[1]), Number(m[2] ?? m[1])]);
  return accounts.filter((a) => ranges.some(([from, to]) => from <= a.number && a.number <= to));
}
