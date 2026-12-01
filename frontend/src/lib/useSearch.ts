import { useCallback, useEffect, useState } from "react";

/** Commit search text and page reset together, avoiding a request for the old query. */
export function useSearch() {
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  useEffect(() => {
    if (q === query) return;
    const timer = setTimeout(() => { setQuery(q); setPage(1); }, 250);
    return () => clearTimeout(timer);
  }, [q, query]);
  const reset = useCallback(() => { setQ(""); setQuery(""); setPage(1); }, []);
  return { q, setQ, query, page, setPage, reset };
}

export function useSearchFilter(resetPage: (page: number) => void) {
  const [value, setValue] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    if (value === query) return;
    const timer = setTimeout(() => { setQuery(value); resetPage(1); }, 250);
    return () => clearTimeout(timer);
  }, [value, query, resetPage]);
  const reset = useCallback(() => { setValue(""); setQuery(""); }, []);
  return { value, setValue, query, reset };
}
