import { Boxes, Layers3, ScanText, ShieldAlert } from "lucide-react";
import type { Catalog } from "../types/catalog";
export function KpiCards({ result }: { result: Catalog | null }) {
  const metrics = [
    { title: "Products", value: result?.products.length, Icon: Boxes, color: "blue" },
    { title: "Operating modes", value: result?.mode_count, Icon: Layers3, color: "purple" },
    { title: "Source citations", value: result?.source_count, Icon: ScanText, color: "teal" },
    {
      title: "Quality issues",
      value: result?.issues.length,
      Icon: ShieldAlert,
      color: "amber",
    },
  ];
  return (
    <dl className="metrics" aria-label="Catalog totals">
      {metrics.map(({ title, value, Icon, color }) => (
        <div className="card metric" key={title}>
          <dt>
            <span className={"tile " + color}>
              <Icon size={21} />
            </span>
            {title}
          </dt>
          <dd>{value?.toLocaleString() ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}
