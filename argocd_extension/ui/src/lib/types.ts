export type Tab = "catalog" | "list" | "detail" | "create" | "profiles" | "schedules" | "settings";
export type CreateMode = "create" | "retry";
export type ProfileSubview = "list" | "create" | "edit";
export type CatalogSubview = "list" | "create" | "edit";
export type ScheduleSubview = "list" | "create" | "edit";
export const DETAIL_SUBVIEWS = ["info", "logs", "viewer", "output"] as const;
export type DetailSubview = (typeof DETAIL_SUBVIEWS)[number];
export type LogStatus = "idle" | "loading" | "ready" | "not_ready" | "error";

export type KeyValuePair = { key: string; value: string };

export type CreateForm = {
  profile_id: string;
  pipeline_data: string;
  pipeline_vars: KeyValuePair[];
  pipeline_vars_secure: KeyValuePair[];
  is_dry_run: boolean;
  log_level: string;
  env_vars: KeyValuePair[];
  pde_image: string;
};

export type TemplateForm = CreateForm & {
  id: string; // set after load for edit; server-generated on create
  name: string;
  description: string;
  tagsText: string;
};

export type RetryForm = {
  retry_vars: KeyValuePair[];
  pde_image: string;
};

export type ScheduleForm = {
  id: string; // set after load for edit; server-generated on create
  name: string;
  description: string;
  cronExpression: string;
  timezone: string;
  enabled: boolean;
  overlapPolicy: string;
  templateId: string; // set when started from a catalog template
  run: CreateForm;
};

export type ProfileForm = {
  id: string;
  pde_image: string;
  envVarsText: string;
  resourcesText: string;
};

export type CleanupForm = {
  older_than_days: number;
};

export const SETTINGS_SUBVIEWS = ["general", "import-export", "repositories"] as const;
export type SettingsSubview = (typeof SETTINGS_SUBVIEWS)[number];

export type RepositoryAuthMode = "none" | "password" | "ssh";

export type Repository = {
  id: string;
  name: string | null;
  url: string;
  ref: string | null;
  username: string | null;
  has_password: boolean;
  has_ssh_private_key: boolean;
  credential_source: "own" | "template" | "none";
  credential_template: string | null;
};

export type RepositoryCredential = {
  id: string;
  name: string | null;
  url: string;
  username: string | null;
  has_password: boolean;
  has_ssh_private_key: boolean;
};

export type RepositoryCheckResult = {
  ok: boolean;
  branch: string | null;
  commit_sha: string | null;
  commit_message: string | null;
  author: string | null;
  committed_at: string | null;
  error: string | null;
};

export type RepositoryForm = {
  id: string;
  name: string;
  url: string;
  ref: string;
  authMode: RepositoryAuthMode;
  username: string;
  password: string;
  sshPrivateKey: string;
  hasPassword: boolean;
  hasSshPrivateKey: boolean;
};
