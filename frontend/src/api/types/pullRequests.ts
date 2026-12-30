export interface PRComment {
  id: string;
  author: string;
  body: string;
  created_at: string;
  comment_type: string;
  file: string | null;
  line: number | null;
}

export interface PullRequest {
  id: string;
  title: string;
  description: string;
  base_ref: string;
  head_ref: string;
  author: string;
  status: string;
  created_at: string;
  updated_at: string;
  comments: PRComment[];
  approvers: string[];
  change_requesters: string[];
  require_approval: boolean;
  merged_by: string | null;
  merged_at: string | null;
  closed_by: string | null;
  closed_at: string | null;
}

export interface PrBuildDiffEntry {
  status: string;
  main_rows: number;
  pr_rows: number;
  added_rows: number;
  removed_rows: number;
  schema_changes: Array<{
    type: string;
    column: string;
    from?: string;
    to?: string;
    data_type?: string;
  }>;
}

export interface PrStateStatus {
  is_git_repo: boolean;
  dirty: boolean;
  unpushed_count: number;
}
