import { useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronRight, Cpu, PackageOpen } from "lucide-react";
import { Dialog } from "./Dialog";
import type { Product } from "../types/catalog";

const columns = [
  ["product_name", "Product"],
  ["vendor", "Vendor"],
  ["category", "Category"],
  ["memory_gb", "Memory"],
  ["ai_tops_max", "Peak TOPS"],
  ["lifecycle_status", "Lifecycle"],
] as const;
type Key = (typeof columns)[number][0];

export function ProductsTable({
  products,
  query,
}: {
  products: Product[] | undefined;
  query: string;
}) {
  const [selected, select] = useState<Product | null>(null);
  const [sort, setSort] = useState<{ key: Key; direction: number }>({
    key: "product_name",
    direction: 1,
  });
  const rows = (products ?? []).filter((p) =>
    Object.values(p).some(
      (value) =>
        value !== null && String(value).toLowerCase().includes(query.trim().toLowerCase()),
    ),
  );
  rows.sort((a, b) => {
    const x = a[sort.key],
      y = b[sort.key];
    if (x === null || y === null) return Number(x === null) - Number(y === null);
    return sort.direction * String(x).localeCompare(String(y), undefined, { numeric: true });
  });
  return (
    <>
      <div className="scroll">
        <table aria-label="Catalog products">
          <thead>
            <tr>
              {columns.map(([key, title]) => {
                const active = key === sort.key;
                const Icon = !active
                  ? ArrowUpDown
                  : sort.direction === 1
                    ? ArrowUp
                    : ArrowDown;
                return (
                  <th
                    key={key}
                    aria-sort={
                      active ? (sort.direction === 1 ? "ascending" : "descending") : "none"
                    }
                  >
                    <button
                      onClick={() => setSort({ key, direction: active ? -sort.direction : 1 })}
                    >
                      {title}
                      <Icon size={13} />
                    </button>
                  </th>
                );
              })}
              <th aria-label="Details" />
            </tr>
          </thead>
          <tbody>
            {rows.map((product) => (
              <tr key={product.product_id} onClick={() => select(product)} className="product">
                <td>
                  <button className="product-name">
                    <Cpu size={16} />
                    {product.product_name}
                  </button>
                </td>
                <td>{product.vendor ?? "—"}</td>
                <td>{product.category ?? "—"}</td>
                <td>{product.memory_gb === null ? "—" : product.memory_gb + " GB"}</td>
                <td>{product.ai_tops_max ?? "—"}</td>
                <td>
                  {product.lifecycle_status ? (
                    <span
                      className={
                        "pill " + (product.lifecycle_status === "Active" ? "teal" : "neutral")
                      }
                    >
                      {product.lifecycle_status}
                    </span>
                  ) : (
                    "—"
                  )}
                </td>
                <td>
                  <ChevronRight size={16} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && (
        <div className="empty">
          <PackageOpen size={30} />
          <strong>{!products ? "No products yet" : "No matching products"}</strong>
          <span>
            {!products
              ? "Upload datasheets to populate your catalog."
              : "Try a different search."}
          </span>
        </div>
      )}
      {selected && (
        <Dialog title={selected.product_name} close={() => select(null)}>
          <p>
            Populated fields from {selected.datasheet_file}. See Sources in the workbook for
            citations.
          </p>
          <dl className="details">
            {Object.entries(selected)
              .filter(([, v]) => v !== null)
              .map(([field, value]) => (
                <div key={field}>
                  <dt>{field.replaceAll("_", " ")}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
          </dl>
        </Dialog>
      )}
    </>
  );
}
