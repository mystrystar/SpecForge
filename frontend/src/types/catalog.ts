export interface Limits {
  max_pdf_mb: number;
  max_batch_mb: number;
  max_files: number;
}
export interface Product {
  [field: string]: string | number | null;
  product_id: string;
  product_name: string;
  vendor: string | null;
  category: string | null;
  memory_gb: number | null;
  ai_tops_max: number | null;
  lifecycle_status: string | null;
  datasheet_file: string;
}
export interface Issue {
  issue_id: string;
  product_ids: string | null;
  issue: string;
  risk: string;
  original_issue: string;
  catalog_action: string;
  remaining_action: string;
}
export interface Catalog {
  job_id: string;
  download_url: string;
  filename: string;
  products: Product[];
  issues: Issue[];
  source_count: number;
  mode_count: number;
  page_count: number;
  expires_in_minutes: number;
}
