import { useEffect, useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  CircleAlert,
  Download,
  FileSpreadsheet,
  ListChecks,
  Plus,
  Search,
  Table2,
  X,
} from "lucide-react";
import { UploadZone } from "./components/UploadZone";
import { Dialog } from "./components/Dialog";
import { KpiCards } from "./components/KpiCards";
import { ProductsTable } from "./components/ProductsTable";
import { DataQualityTable } from "./components/DataQualityTable";
import { download, health, ingest } from "./api/client";
import type { Catalog, Limits } from "./types/catalog";

export default function App() {
  const [limits, setLimits] = useState<Limits | null>(null);
  const [offline, setOffline] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [job, setJob] = useState<Catalog | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [guide, showGuide] = useState(false);
  const [quality, showQuality] = useState(false);
  const [query, setQuery] = useState("");
  useEffect(() => {
    let mounted = true;
    function refresh() {
      health()
        .then((data) => {
          if (mounted) {
            setLimits(data);
            setOffline(false);
          }
        })
        .catch(() => {
          if (mounted) setOffline(true);
        });
    }
    refresh();
    const id = setInterval(refresh, 30000);
    return () => {
      mounted = false;
      clearInterval(id);
    };
  }, []);

  function update(next: File[]) {
    setError("");
    setFiles(next);
    setJob(null);
    showQuality(false);
    setQuery("");
  }
  async function run(task: () => Promise<void>) {
    setError("");
    setBusy(true);
    try {
      await task();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not complete the request.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <header>
        <div className="wrap between">
          <div className="brand">
            <img src="/mark.svg" alt="" />
            SpecForge
          </div>
          <div className="actions">
            <span className={"status " + (offline ? "offline" : limits ? "online" : "")}>
              <i />
              {offline ? "API offline" : limits ? "API online" : "Connecting"}
            </span>
            <button className="ghost" onClick={() => showGuide(true)}>
              <BookOpen size={17} />
              Quick guide
            </button>
          </div>
        </div>
      </header>
      <main className="wrap">
        <div className="heading between">
          <div>
            <h1>Catalog workspace</h1>
            <p>Turn hardware datasheets into a verified Excel catalog.</p>
          </div>
          <button
            className={job ? "primary" : "secondary"}
            disabled={!job || busy}
            onClick={() => job && run(() => download(job))}
          >
            <Download size={17} />
            Download Excel
          </button>
        </div>
        {!job ? (
          <UploadZone
            files={files}
            limits={limits}
            setFiles={update}
            busy={busy}
            report={setError}
            generate={() => run(async () => setJob(await ingest(files)))}
          />
        ) : (
          <section className="card success between" role="status">
            <span className="tile teal">
              <FileSpreadsheet size={24} />
            </span>
            <div>
              <h2>
                <CheckCircle2 size={17} />
                Workbook verified
              </h2>
              <p>
                {job.page_count} pages processed · 11 sheets · Download available for{" "}
                {job.expires_in_minutes} minutes
              </p>
            </div>
            <button className="secondary" disabled={busy} onClick={() => update([])}>
              <Plus size={17} />
              New upload
            </button>
          </section>
        )}
        {error && (
          <div className="alert" role="alert">
            <CircleAlert size={18} />
            {error}
            {job && (
              <button className="link" onClick={() => update(files)}>
                Review files
              </button>
            )}
            <button className="icon" aria-label="Dismiss error" onClick={() => setError("")}>
              <X size={16} />
            </button>
          </div>
        )}
        <KpiCards result={job} />
        <section className="card results" aria-label="Catalog preview">
          <div className="toolbar between">
            <div className="tabs" role="group" aria-label="Preview view">
              <button aria-pressed={!quality} onClick={() => showQuality(false)}>
                <Table2 size={17} />
                Products
              </button>
              <button aria-pressed={quality} onClick={() => showQuality(true)}>
                <ListChecks size={18} />
                Data quality
                {!!job?.issues.length && (
                  <span className="pill amber">{job.issues.length}</span>
                )}
              </button>
            </div>
            {!quality && (
              <label className="search">
                <Search size={16} />
                <input
                  type="search"
                  placeholder="Search products…"
                  value={query}
                  aria-label="Search products"
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
            )}
          </div>
          {quality ? (
            <DataQualityTable issues={job?.issues} />
          ) : (
            <ProductsTable products={job?.products} query={query} />
          )}
        </section>
        <footer>
          SpecForge <span>·</span> Deterministic PDF extraction
        </footer>
      </main>
      {guide && (
        <Dialog title="Quick guide" close={() => showGuide(false)}>
          <ol className="guide">
            <li>
              <strong>Choose datasheets</strong>
              <p>
                Use searchable PDFs with one product per file. Drop them together or upload one
                ZIP. For a folder, zip it first.
              </p>
              {limits && (
                <p>
                  Up to {limits.max_files} files, {limits.max_pdf_mb} MiB per PDF and{" "}
                  {limits.max_batch_mb} MiB per batch.
                </p>
              )}
            </li>
            <li>
              <strong>Generate the workbook</strong>
              <p>
                Review your files, then select Generate workbook. Identical PDFs are counted
                once. Image-only scans need OCR first.
              </p>
            </li>
            <li>
              <strong>Review the results</strong>
              <p>
                Select a product to see its populated fields. A dash or blank means unknown.
                Data quality explains rejected or uncertain values.
              </p>
            </li>
            <li>
              <strong>Download Excel</strong>
              <p>
                The 11 sheets include a dashboard, operating modes, source citations and page
                text. Match a product ID and field in Sources to verify a value.
              </p>
            </li>
          </ol>
        </Dialog>
      )}
    </>
  );
}
