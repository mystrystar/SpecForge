import { ShieldCheck } from "lucide-react";
import type { Issue } from "../types/catalog";

export function DataQualityTable({ issues }: { issues: Issue[] | undefined }) {
  if (!issues?.length)
    return (
      <div className="empty">
        <ShieldCheck size={30} />
        <strong>{issues ? "No issues flagged" : "No checks yet"}</strong>
        <span>
          {issues
            ? "Review the PDF citations before making a selection."
            : "Quality checks run when you generate a workbook."}
        </span>
      </div>
    );
  return (
    <div className="scroll">
      <table className="quality" aria-label="Data quality issues">
        <thead>
          <tr>
            <th>Risk</th>
            <th>Issue</th>
            <th>Evidence</th>
            <th>Action taken</th>
            <th>Next step</th>
          </tr>
        </thead>
        <tbody>
          {issues.map((issue) => (
            <tr key={issue.issue_id}>
              <td>
                <span className={"pill " + (issue.risk === "High" ? "red" : "amber")}>
                  {issue.risk}
                </span>
              </td>
              <td>
                <strong>{issue.issue}</strong>
                <small>{issue.product_ids}</small>
              </td>
              <td>{issue.original_issue}</td>
              <td>{issue.catalog_action}</td>
              <td>{issue.remaining_action}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
