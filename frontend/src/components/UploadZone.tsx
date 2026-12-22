import { useRef, useState } from "react";
import {
  ArrowRight,
  CloudUpload,
  FileArchive,
  FileText,
  LoaderCircle,
  Plus,
  X,
} from "lucide-react";
import type { Limits } from "../types/catalog";

type Props = {
  limits: Limits | null;
  files: File[];
  setFiles: (files: File[]) => void;
  busy: boolean;
  generate: () => void;
  report: (message: string) => void;
};
const MB = 1024 * 1024;

export function UploadZone({ limits, files, setFiles, busy, generate, report }: Props) {
  const chooser = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  function add(chosen: FileList | null) {
    if (!chosen?.length || busy) return;
    const next = [...files, ...Array.from(chosen)];
    const zip = next.length === 1 && next[0]?.name.toLowerCase().endsWith(".zip");
    if (!zip && !next.every((f) => f.name.toLowerCase().endsWith(".pdf"))) {
      report("Choose one ZIP archive or multiple PDFs. Clear the queue to switch formats.");
      return;
    }
    if (
      limits &&
      (next.length > limits.max_files ||
        next.reduce((total, f) => total + f.size, 0) > limits.max_batch_mb * MB)
    ) {
      report(
        "Batch exceeds the limit of " +
          limits.max_files +
          " files or " +
          limits.max_batch_mb +
          " MiB.",
      );
      return;
    }
    if (!zip && limits && next.some((f) => f.size > limits.max_pdf_mb * MB)) {
      report("Each PDF must be " + limits.max_pdf_mb + " MiB or smaller.");
      return;
    }
    setFiles(next);
  }
  return (
    <section
      className={"upload " + (dragging ? "dragging " : "") + (files.length ? "queued" : "")}
      aria-label="Upload datasheets"
      onDragOver={(e) => {
        e.preventDefault();
        if (!busy) setDragging(true);
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        add(e.dataTransfer.files);
      }}
    >
      <input
        ref={chooser}
        type="file"
        accept=".pdf,.zip"
        multiple
        hidden
        aria-label="Choose PDFs or ZIP"
        onChange={(e) => {
          add(e.currentTarget.files);
          e.target.value = "";
        }}
      />
      {!files.length ? (
        <>
          <img src="/upload.svg" className="upload-art" alt="" />
          <h2>{dragging ? "Release to add files" : "Drop datasheets here"}</h2>
          <p>Multiple PDFs or a single ZIP archive</p>
          <button className="primary" onClick={() => chooser.current?.click()}>
            <CloudUpload size={18} />
            Browse files
          </button>
        </>
      ) : (
        <>
          <div className="between queue-head">
            <h2>
              {files.length} {files.length === 1 ? "file" : "files"} selected
            </h2>
            <div className="actions">
              {!files[0]?.name.toLowerCase().endsWith(".zip") && (
                <button
                  className="link"
                  disabled={busy}
                  onClick={() => chooser.current?.click()}
                >
                  <Plus size={16} />
                  Add files
                </button>
              )}
              <button className="ghost" disabled={busy} onClick={() => setFiles([])}>
                Clear all
              </button>
            </div>
          </div>
          <ul className="file-list">
            {files.map((file, i) => (
              <li key={i}>
                {file.name.toLowerCase().endsWith(".zip") ? (
                  <FileArchive size={17} />
                ) : (
                  <FileText size={17} />
                )}
                <span title={file.name}>{file.name}</span>
                <small>{(file.size / MB).toFixed(2)} MiB</small>
                <button
                  className="icon"
                  disabled={busy}
                  aria-label={"Remove " + file.name}
                  onClick={() => setFiles(files.filter((_, index) => index !== i))}
                >
                  <X size={16} />
                </button>
              </li>
            ))}
          </ul>
          <button className="primary" disabled={busy} onClick={generate}>
            {busy ? (
              <>
                <LoaderCircle size={17} className="spin" />
                Building workbook…
              </>
            ) : (
              <>
                Generate workbook
                <ArrowRight size={16} />
              </>
            )}
          </button>
        </>
      )}
    </section>
  );
}
