import { useEffect, useState } from "react";
import { Pagination } from "../../../components/ui";
import { useStaffGet } from "./shared";

type Page<T> = { results: T[]; count?: number; next?: string | null };

export function useInventoryListPage<T, Data extends Page<T> | T[] = Page<T>>(key: unknown[], path: string, enabled = true) {
  const [position, setPosition] = useState({ path, page: 1 });
  const page = position.path === path ? position.page : 1;
  const joiner = path.includes("?") ? "&" : "?";
  const query = useStaffGet<Data>([...key, "page", page], page === 1 ? path : `${path}${joiner}page=${page}`, enabled);
  const data = query.data;
  const count = (Array.isArray(data) ? undefined : data?.count) ?? 0;
  const pageSize = 24;
  const totalPages = Math.max(1, Math.ceil(count / pageSize));

  useEffect(() => {
    if (data && page > totalPages) setPosition({ path, page: totalPages });
  }, [data, page, path, totalPages]);

  return {
    ...query,
    pagination: page > 1 || totalPages > 1 ? (
      <Pagination page={page} totalPages={Math.max(page, totalPages)} count={count} pageSize={pageSize}
        onChange={(next) => setPosition({ path, page: next })} />
    ) : null,
  };
}
