import { useState } from "react";

/**
 * Splits a long list into pages of `size` for a table. Stays on a valid page when the list shrinks
 * (an order removed, a search typed), so the table is never left empty.
 */
export function usePage<T>(items: T[], size: number) {
  const [page, setPage] = useState(1);
  const pages = Math.max(1, Math.ceil(items.length / size));
  const current = Math.min(page, pages);
  return {
    rows: items.slice((current - 1) * size, current * size),
    pager: { page: current, pages, total: items.length, size, onPage: setPage },
  };
}
