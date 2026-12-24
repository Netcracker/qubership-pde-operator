"use strict";

// Serves dist/standalone behind a stub /api/v1 so the UI can be opened without a cluster.
// Usage: npm run preview [-- --port 4173]

const crypto = require("crypto");
const http = require("http");
const fs = require("fs");
const path = require("path");

const DIST = path.resolve(__dirname, "..", "dist", "standalone");
const DEFAULT_PORT = 4173;
const ARTIFACT_KINDS = ["log", "report", "state", "x_debug", "output_files"];
const EMPTY_ZIP = Buffer.from([0x50, 0x4b, 0x05, 0x06, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]);

const HOUR = 60 * 60 * 1000;

// Stub credentials for the local admin login; the stubbed API keeps no session cookie.
const PREVIEW_USER = "admin";
const PREVIEW_PASSWORD = "password";
let previewLoggedIn = false;

function iso(offsetMs) {
  return new Date(Date.now() + offsetMs).toISOString();
}

const RICH_RUN = {
  id: "11111111-1111-4111-8111-111111111111",
  name: "nightly-deploy",
  status: "FAILED",
  finish_code: "PYTHON_ERROR",
  finish_message: "stage 'deploy' failed: connection refused",
  profile_id: "default",
  pde_image: "ghcr.io/netcracker/qubership-pde:0.0.2",
  created_at: "2026-09-29T07:12:03Z",
  started_at: "2026-09-29T07:12:09Z",
  finished_at: "2026-09-29T07:19:41Z",
  output_updated_at: "2026-09-29T07:19:40Z",
  is_dry_run: false,
  log_level: "INFO",
  progress_json: { stagesTotal: 4, stagesCompleted: 3 },
  created_from_template_id: "22222222-2222-4222-8222-222222222222",
  created_from_template_name: "Nightly deploy",
  retry_of_run_id: "33333333-3333-4333-8333-333333333333",
  triggered_by: null,
  pipeline_data: [
    "https://git.example.com/ci/pipelines.git//pipelines/nightly-deploy.yaml",
    "https://git.example.com/ci/pipelines.git//pipelines/stages/deploy.yaml",
    "https://git.example.com/ci/pipelines.git//pipelines/stages/verify.yaml?ref=release-2026.09",
    "extra-local-pipeline.yaml",
  ].join("\n"),
  pipeline_vars: [
    "# deploy target",
    "ENVIRONMENT=dev",
    "NAMESPACE=pde-system",
    "RELEASE_NAME=qubership-pde-operator",
    "CLUSTER=dev-eu-west-1-cluster-with-a-fairly-long-name",
  ].join("\n"),
  pipeline_vars_secure: ["API_TOKEN=[MASKED]", "REGISTRY_PASSWORD=[MASKED]"].join("\n"),
  retry_vars: ["ENVIRONMENT=dev", "DEBUG=true"].join("\n"),
};

const SCHEDULE_ID = "99999999-9999-4999-8999-999999999999";

const SCHEDULED_RUN = {
  ...RICH_RUN,
  id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  name: "nightly-deploy (scheduled)",
  status: "SUCCESS",
  finish_code: null,
  finish_message: null,
  retry_of_run_id: null,
  triggered_by: `schedule:${SCHEDULE_ID}`,
  progress_json: { stagesTotal: 4, stagesCompleted: 4 },
  created_at: iso(-21 * HOUR),
  started_at: iso(-21 * HOUR),
  finished_at: iso(-21 * HOUR + 8 * 60 * 1000),
};

const EMPTY_RUN = {
  ...RICH_RUN,
  id: "44444444-4444-4444-8444-444444444444",
  name: null,
  status: "SUCCEEDED",
  finish_code: null,
  finish_message: null,
  created_from_template_id: null,
  created_from_template_name: null,
  retry_of_run_id: null,
  progress_json: null,
  output_updated_at: null,
  pipeline_data: "",
  pipeline_vars: null,
  pipeline_vars_secure: null,
  retry_vars: null,
};

const RUNS = [RICH_RUN, SCHEDULED_RUN, EMPTY_RUN];

const EMPTY_OUTPUT = { params_yaml: null, params_secure_yaml: null, has_output_files: false };

const PREVIEW_CONFIG_YAML = [
  "apiVersion: v1",
  "kind: Profile",
  "id: default",
  "pde_image: ghcr.io/netcracker/qubership-pipelines-declarative-executor:v2.2.3",
  "env_vars: {}",
  "resources: {}",
  "",
].join("\n");

const RUN_OUTPUTS = {
  [RICH_RUN.id]: {
    params_yaml: "result: ok\nnested:\n  retries: 3\n  targets:\n  - dev\n  - stage\n",
    params_secure_yaml: "api_token: '[MASKED]'\nnested:\n  password: '[MASKED]'\n",
    has_output_files: true,
  },
  [SCHEDULED_RUN.id]: {
    params_yaml: "deployed: true\n",
    params_secure_yaml: null,
    has_output_files: false,
  },
};

const SIMPLE_TEMPLATE = {
  id: "77777777-7777-4777-8777-777777777777",
  name: "Dev Deploy",
  description: "Example deploy pipeline.",
  tags: ["demo", "deploy"],
  template_kind: "simple",
  profile_id: "default",
  pipeline_data: "https://git.example.com/ci/pipelines.git//pipelines/deploy.yaml",
  pipeline_vars: "ENVIRONMENT=dev",
  pipeline_vars_secure: "API_TOKEN=secret",
  is_dry_run: false,
  log_level: "INFO",
  env_vars: null,
  pde_image: null,
  declarative_spec: null,
  created_at: iso(-48 * HOUR),
  updated_at: iso(-24 * HOUR),
};

const DECLARATIVE_TEMPLATE = {
  id: "88888888-8888-4888-8888-888888888888",
  name: "Declarative Deploy",
  description: "Declarative template with a few fields.",
  tags: ["demo", "declarative"],
  template_kind: "declarative",
  profile_id: "default",
  pipeline_data: "",
  pipeline_vars: null,
  pipeline_vars_secure: null,
  is_dry_run: false,
  log_level: "INFO",
  env_vars: null,
  pde_image: null,
  declarative_spec: {
    name: "Declarative Deploy",
    fields: [
      { name: "ENVIRONMENT", field_type: "string", value: "dev", bind_to: "pipeline_var", label: "Environment" },
      {
        name: "API_TOKEN",
        field_type: "string",
        secure: true,
        required: true,
        bind_to: "pipeline_var",
        label: "API token",
      },
      { name: "DRY_RUN", field_type: "checkbox", value: false, bind_to: "is_dry_run", label: "Dry run" },
    ],
  },
  created_at: iso(-48 * HOUR),
  updated_at: iso(-24 * HOUR),
};

const TEMPLATES = [SIMPLE_TEMPLATE, DECLARATIVE_TEMPLATE];

const SCHEDULES = [
  {
    id: SCHEDULE_ID,
    name: "Nightly deploy",
    description: "Deploys dev every night at 02:30 Berlin time.",
    cron_expression: "30 2 * * *",
    timezone: "Europe/Berlin",
    enabled: true,
    overlap_policy: "skip",
    profile_id: "default",
    created_from_template_id: SIMPLE_TEMPLATE.id,
    next_fire_at: iso(3 * HOUR),
    last_fire_at: SCHEDULED_RUN.created_at,
    last_fire_status: "success",
    last_fire_error: null,
    last_run_id: SCHEDULED_RUN.id,
    pipeline_data: SIMPLE_TEMPLATE.pipeline_data,
    pipeline_vars: SIMPLE_TEMPLATE.pipeline_vars,
    pipeline_vars_secure: "API_TOKEN=[MASKED]",
    is_dry_run: false,
    log_level: "INFO",
    env_vars: null,
    pde_image: null,
    created_at: iso(-72 * HOUR),
    updated_at: iso(-24 * HOUR),
  },
  {
    id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
    name: "Hourly cleanup",
    description: "Paused until the next release.",
    cron_expression: "0 * * * *",
    timezone: "UTC",
    enabled: false,
    overlap_policy: "allow",
    profile_id: "default",
    created_from_template_id: null,
    next_fire_at: null,
    last_fire_at: iso(-30 * HOUR),
    last_fire_status: "skipped_overlap",
    last_fire_error: null,
    last_run_id: null,
    pipeline_data: "https://git.example.com/ci/pipelines.git//pipelines/cleanup.yaml",
    pipeline_vars: null,
    pipeline_vars_secure: null,
    is_dry_run: false,
    log_level: "INFO",
    env_vars: null,
    pde_image: null,
    created_at: iso(-96 * HOUR),
    updated_at: iso(-30 * HOUR),
  },
];

const REPOSITORY_CREDENTIALS = [
  {
    id: "repo-creds-847293610",
    name: "GitLab team credentials",
    url: "https://gitlab.example.com/team/",
    username: "oauth2",
    has_password: true,
    has_ssh_private_key: false,
  },
];

const REPOSITORIES = [
  {
    id: "repo-2936104311",
    name: "Team pipelines",
    url: "https://gitlab.example.com/team/pipelines.git",
    ref: "release/2.1",
    username: null,
    has_password: false,
    has_ssh_private_key: false,
    credential_source: "template",
    credential_template: "repo-creds-847293610",
  },
];

const REPOSITORY_CHECKS = {
  "repo-2936104311": {
    branch: "release/2.1",
    commit_sha: "9b8c7d6e5f4a3b2c1d0e9f8a7b6c5d4e3f2a1b0c",
    commit_message: "Release 2.1: add rollback stage",
    author: "John Smith",
    committed_at: iso(-6 * HOUR),
  },
};

function applyCredentialAuthFields(target, body) {
  if (body?.ssh_private_key) {
    target.username = null;
    target.has_password = false;
    target.has_ssh_private_key = true;
  } else if (body?.password) {
    target.username = body.username ?? target.username ?? null;
    target.has_password = true;
    target.has_ssh_private_key = false;
  } else if (body?.username) {
    target.username = body.username;
  }
}

function refreshRepositoryCredentialSource(repo) {
  const match = REPOSITORY_CREDENTIALS.filter((credential) => repo.url.startsWith(credential.url)).sort(
    (a, b) => b.url.length - a.url.length,
  )[0];
  const own = repo.has_password || repo.has_ssh_private_key;
  repo.credential_source = own ? "own" : match ? "template" : "none";
  repo.credential_template = own ? null : match ? match.id : null;
}

function applyRepositoryCredentialFields(repo, body, isEdit) {
  if (body?.clear_credentials) {
    repo.username = null;
    repo.has_password = false;
    repo.has_ssh_private_key = false;
  } else if (body?.ssh_private_key || body?.password || (isEdit && body?.username)) {
    applyCredentialAuthFields(repo, body);
  }
  refreshRepositoryCredentialSource(repo);
}

function refreshRepositoryCredentialSources() {
  REPOSITORIES.forEach(refreshRepositoryCredentialSource);
}

const TIMEZONES = ["UTC", "Europe/Berlin", "Europe/London", "Europe/Moscow", "America/New_York", "Asia/Tokyo"];

const MIME = {
  ".html": "text/html",
  ".js": "text/javascript",
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".woff2": "font/woff2",
  ".ttf": "font/ttf",
  ".txt": "text/plain",
};

function readPort() {
  const flagIndex = process.argv.indexOf("--port");
  const raw = (flagIndex > -1 ? process.argv[flagIndex + 1] : undefined) ?? process.env.PORT ?? DEFAULT_PORT;
  const port = Number(raw);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    console.error(`Invalid port: ${raw}`);
    process.exit(1);
  }
  return port;
}

function json(res, status, body) {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
}

function previewResponse(body) {
  const expression = String(body?.cron_expression || "").trim();
  const fields = expression.split(/\s+/).filter(Boolean);
  if (fields.length < 5 || fields.length > 6) {
    return { status: 400, body: { detail: `Cron expression must have 5 or 6 fields, got ${fields.length}: '${expression}'` } };
  }
  const secondsField = fields.length === 6 ? fields[0] : null;
  if (secondsField && /^\*\/\d+$/.test(secondsField) && Number(secondsField.slice(2)) < 60) {
    return { status: 400, body: { detail: `Cron expression fires every ${secondsField.slice(2)}s, which is below the minimum interval of 60s` } };
  }
  const minute = Number(fields[fields.length === 6 ? 1 : 0]);
  const hour = Number(fields[fields.length === 6 ? 2 : 1]);
  const base = new Date();
  const first = new Date(base);
  first.setSeconds(0, 0);
  if (Number.isInteger(hour)) first.setHours(hour);
  if (Number.isInteger(minute)) {
    first.setMinutes(minute);
    if (first <= base) first.setDate(first.getDate() + 1);
  } else {
    first.setMinutes(first.getMinutes() + 5);
  }
  const stepMs = Number.isInteger(hour) ? 24 * HOUR : HOUR;
  return { status: 200, body: { next_fire_times: [0, 1, 2].map((i) => new Date(first.getTime() + i * stepMs).toISOString()) } };
}

function apiResponse(method, pathname, { body, search }) {
  const runMatch = /^\/api\/v1\/runs\/([^/]+)$/.exec(pathname);
  const runAction = /^\/api\/v1\/runs\/([^/]+)\/(cancel|retry)$/.exec(pathname);
  const runOutputMatch = /^\/api\/v1\/runs\/([^/]+)\/output$/.exec(pathname);
  const templateMatch = /^\/api\/v1\/run-templates\/([^/]+)$/.exec(pathname);
  const templateCloneMatch = /^\/api\/v1\/run-templates\/([^/]+)\/clone$/.exec(pathname);
  const profileMatch = /^\/api\/v1\/profiles\/([^/]+)$/.exec(pathname);
  const scheduleMatch = /^\/api\/v1\/schedules\/([^/]+)$/.exec(pathname);
  const scheduleAction = /^\/api\/v1\/schedules\/([^/]+)\/(trigger|enable|disable)$/.exec(pathname);
  const repositoryMatch = /^\/api\/v1\/repositories\/([^/]+)$/.exec(pathname);
  const repositoryCheckMatch = /^\/api\/v1\/repositories\/([^/]+)\/check$/.exec(pathname);
  const repoCredentialMatch = /^\/api\/v1\/repo-credentials\/([^/]+)$/.exec(pathname);

  if (pathname === "/api/v1/capabilities") return { status: 200, body: { canWrite: true, username: "preview" } };

  if (pathname === "/api/v1/auth/me") {
    return previewLoggedIn
      ? { status: 200, body: { username: PREVIEW_USER, canWrite: true, provider: "local" } }
      : { status: 401, body: { detail: "not_authenticated" } };
  }
  if (pathname === "/api/v1/auth/login" && method === "POST") {
    const payload = body && typeof body === "object" ? body : {};
    if (payload.username === PREVIEW_USER && payload.password === PREVIEW_PASSWORD) {
      previewLoggedIn = true;
      const returnTo =
        typeof payload.returnTo === "string" && payload.returnTo.startsWith("/ui") ? payload.returnTo : "/ui/catalog";
      return { status: 200, body: { username: PREVIEW_USER, canWrite: true, provider: "local", returnTo } };
    }
    return { status: 401, body: { detail: "invalid_credentials" } };
  }
  if (pathname === "/api/v1/auth/logout" && method === "POST") {
    previewLoggedIn = false;
    return { status: 204, body: null };
  }

  if (pathname === "/api/v1/runs" && method === "GET") {
    const triggeredBy = search.get("triggered_by");
    const items = triggeredBy ? RUNS.filter((run) => run.triggered_by === triggeredBy) : RUNS;
    return { status: 200, body: { items, total: items.length, offset: 0, limit: 20 } };
  }
  if (pathname === "/api/v1/runs" && method === "POST") {
    return {
      status: 200,
      body: {
        id: "55555555-5555-4555-8555-555555555555",
        status: "QUEUED",
        execution_url: "/ui/runs/55555555-5555-4555-8555-555555555555/info",
        created_at: new Date().toISOString(),
      },
    };
  }
  if (runMatch && method === "GET") {
    const run = RUNS.find((r) => r.id === runMatch[1]);
    return run ? { status: 200, body: run } : { status: 404, body: { detail: "run not found" } };
  }
  if (runOutputMatch && method === "GET") {
    const run = RUNS.find((r) => r.id === runOutputMatch[1]);
    if (!run) return { status: 404, body: { detail: "run not found" } };
    return {
      status: 200,
      body: RUN_OUTPUTS[run.id] || EMPTY_OUTPUT,
    };
  }
  if (runAction) {
    const run = RUNS.find((r) => r.id === runAction[1]);
    if (!run) return { status: 404, body: { detail: "run not found" } };
    const status = runAction[2] === "cancel" ? "CANCEL_REQUESTED" : "QUEUED";
    return { status: 200, body: { ...run, id: runAction[2] === "retry" ? crypto.randomUUID() : run.id, status } };
  }
  if (pathname === "/api/v1/profiles") {
    return { status: 200, body: { items: [{ id: "default", pde_image: RICH_RUN.pde_image }], total: 1 } };
  }
  if (profileMatch && method === "GET") {
    return {
      status: 200,
      body: {
        id: profileMatch[1],
        pde_image: RICH_RUN.pde_image,
        env_vars: {},
        resources: {},
        created_at: iso(-72 * HOUR),
        updated_at: iso(-24 * HOUR),
      },
    };
  }
  if (pathname === "/api/v1/run-templates" && method === "GET") {
    const q = (search.get("q") || "").toLowerCase();
    const tag = search.get("tag") || "";
    const items = TEMPLATES.filter((t) => {
      const hitsQuery = !q || [t.id, t.name, t.description, ...(t.tags || [])].join(" ").toLowerCase().includes(q);
      const hitsTag = !tag || (t.tags || []).includes(tag);
      return hitsQuery && hitsTag;
    });
    return { status: 200, body: { items, total: items.length, offset: 0, limit: 20 } };
  }
  if (templateMatch && method === "GET") {
    const template = TEMPLATES.find((t) => t.id === templateMatch[1]);
    return template ? { status: 200, body: template } : { status: 404, body: { detail: "template not found" } };
  }
  if (templateMatch && method === "DELETE") {
    const index = TEMPLATES.findIndex((t) => t.id === templateMatch[1]);
    if (index < 0) return { status: 404, body: { detail: "template not found" } };
    TEMPLATES.splice(index, 1);
    return { status: 204, body: null };
  }
  if (templateCloneMatch && method === "POST") {
    const source = TEMPLATES.find((t) => t.id === templateCloneMatch[1]);
    if (!source) return { status: 404, body: { detail: "template not found" } };
    if (source.template_kind !== "simple") {
      return {
        status: 400,
        body: { detail: `Run template '${source.id}' is kind '${source.template_kind}', expected 'simple' for this operation` },
      };
    }
    const now = new Date().toISOString();
    const cloned = { ...source, id: crypto.randomUUID(), name: `${source.name} (clone)`, created_at: now, updated_at: now };
    TEMPLATES.unshift(cloned);
    return { status: 201, body: cloned };
  }
  if (pathname === "/api/v1/schedules/timezones") return { status: 200, body: { timezones: TIMEZONES } };
  if (pathname === "/api/v1/schedules/preview") return previewResponse(body);
  if (pathname === "/api/v1/schedules" && method === "GET") {
    return { status: 200, body: { items: SCHEDULES, total: SCHEDULES.length, offset: 0, limit: 20 } };
  }
  if (pathname === "/api/v1/schedules" && method === "POST") {
    const created = {
      ...SCHEDULES[0],
      ...body,
      id: crypto.randomUUID(),
      pipeline_vars_secure: body?.pipeline_vars_secure ? "API_TOKEN=[MASKED]" : null,
      next_fire_at: body?.enabled === false ? null : iso(HOUR),
      last_fire_at: null,
      last_fire_status: null,
      last_run_id: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };
    SCHEDULES.push(created);
    return { status: 201, body: created };
  }
  if (scheduleMatch && method === "GET") {
    const schedule = SCHEDULES.find((s) => s.id === scheduleMatch[1]);
    return schedule ? { status: 200, body: schedule } : { status: 404, body: { detail: "schedule not found" } };
  }
  if (scheduleMatch && method === "PUT") {
    const schedule = SCHEDULES.find((s) => s.id === scheduleMatch[1]);
    if (!schedule) return { status: 404, body: { detail: "schedule not found" } };
    Object.assign(schedule, body, { id: schedule.id, updated_at: new Date().toISOString() });
    return { status: 200, body: schedule };
  }
  if (scheduleMatch && method === "DELETE") {
    const index = SCHEDULES.findIndex((s) => s.id === scheduleMatch[1]);
    if (index < 0) return { status: 404, body: { detail: "schedule not found" } };
    SCHEDULES.splice(index, 1);
    return { status: 204, body: null };
  }
  if (scheduleAction) {
    const schedule = SCHEDULES.find((s) => s.id === scheduleAction[1]);
    if (!schedule) return { status: 404, body: { detail: "schedule not found" } };
    if (scheduleAction[2] === "trigger") {
      return {
        status: 201,
        body: { id: crypto.randomUUID(), status: "QUEUED", execution_url: null, created_at: new Date().toISOString() },
      };
    }
    schedule.enabled = scheduleAction[2] === "enable";
    schedule.next_fire_at = schedule.enabled ? iso(HOUR) : null;
    return { status: 200, body: schedule };
  }
  if (pathname === "/api/v1/repositories" && method === "GET") {
    return { status: 200, body: { items: REPOSITORIES } };
  }
  if (pathname === "/api/v1/repositories" && method === "POST") {
    const repo = {
      id: `repo-${Math.floor(Math.random() * 2 ** 32)}`,
      name: body?.name || null,
      url: body?.url || "",
      ref: body?.ref || null,
      username: null,
      has_password: false,
      has_ssh_private_key: false,
      credential_source: "none",
      credential_template: null,
    };
    applyRepositoryCredentialFields(repo, body, false);
    REPOSITORIES.push(repo);
    return { status: 201, body: repo };
  }
  if (repositoryCheckMatch && method === "GET") {
    const repo = REPOSITORIES.find((r) => r.id === repositoryCheckMatch[1]);
    if (!repo) return { status: 404, body: { detail: `Repository '${repositoryCheckMatch[1]}' not found` } };
    const check = REPOSITORY_CHECKS[repo.id] || {
      branch: repo.ref || "main",
      commit_sha: "f6e5d4c3b2a1908f7e6d5c4b3a291807f",
      commit_message: "Update pipeline configuration",
      author: "Jane Doe",
      committed_at: iso(-3 * HOUR),
    };
    return {
      status: 200,
      body: {
        ok: true,
        branch: check.branch,
        commit_sha: check.commit_sha,
        commit_message: check.commit_message,
        author: check.author,
        committed_at: check.committed_at,
        error: null,
      },
    };
  }
  if (repositoryMatch && method === "GET") {
    const repo = REPOSITORIES.find((r) => r.id === repositoryMatch[1]);
    return repo ? { status: 200, body: repo } : { status: 404, body: { detail: `Repository '${repositoryMatch[1]}' not found` } };
  }
  if (repositoryMatch && method === "PATCH") {
    const repo = REPOSITORIES.find((r) => r.id === repositoryMatch[1]);
    if (!repo) return { status: 404, body: { detail: `Repository '${repositoryMatch[1]}' not found` } };
    if (body && "name" in body) repo.name = body.name || null;
    if (body?.url) repo.url = body.url;
    if (body && "ref" in body) repo.ref = body.ref || null;
    applyRepositoryCredentialFields(repo, body, true);
    return { status: 200, body: repo };
  }
  if (repositoryMatch && method === "DELETE") {
    const index = REPOSITORIES.findIndex((r) => r.id === repositoryMatch[1]);
    if (index < 0) return { status: 404, body: { detail: `Repository '${repositoryMatch[1]}' not found` } };
    REPOSITORIES.splice(index, 1);
    return { status: 204, body: null };
  }
  if (pathname === "/api/v1/repo-credentials" && method === "GET") {
    return { status: 200, body: { items: REPOSITORY_CREDENTIALS } };
  }
  if (pathname === "/api/v1/repo-credentials" && method === "POST") {
    const template = {
      id: `repo-creds-${Math.floor(Math.random() * 2 ** 32)}`,
      name: body?.name || null,
      url: body?.url || "",
      username: body?.username || null,
      has_password: Boolean(body?.password),
      has_ssh_private_key: Boolean(body?.ssh_private_key),
    };
    REPOSITORY_CREDENTIALS.push(template);
    refreshRepositoryCredentialSources();
    return { status: 201, body: template };
  }
  if (repoCredentialMatch && method === "GET") {
    const template = REPOSITORY_CREDENTIALS.find((c) => c.id === repoCredentialMatch[1]);
    return template
      ? { status: 200, body: template }
      : { status: 404, body: { detail: `Credential template '${repoCredentialMatch[1]}' not found` } };
  }
  if (repoCredentialMatch && method === "PATCH") {
    const template = REPOSITORY_CREDENTIALS.find((c) => c.id === repoCredentialMatch[1]);
    if (!template) return { status: 404, body: { detail: `Credential template '${repoCredentialMatch[1]}' not found` } };
    if (body && "name" in body) template.name = body.name || null;
    if (body?.url) template.url = body.url;
    applyCredentialAuthFields(template, body);
    refreshRepositoryCredentialSources();
    return { status: 200, body: template };
  }
  if (repoCredentialMatch && method === "DELETE") {
    const index = REPOSITORY_CREDENTIALS.findIndex((c) => c.id === repoCredentialMatch[1]);
    if (index < 0) return { status: 404, body: { detail: `Credential template '${repoCredentialMatch[1]}' not found` } };
    REPOSITORY_CREDENTIALS.splice(index, 1);
    refreshRepositoryCredentialSources();
    return { status: 204, body: null };
  }

  return { status: 404, body: { detail: "preview stub has no route for this request" } };
}

function serveDist(res, pathname) {
  const rel = (pathname.startsWith("/ui/") ? pathname.slice(3) : pathname).replace(/^[/\\]+/, "");
  const requested = path.resolve(DIST, rel);
  // Anything that escapes dist/ (encoded traversal, stray separators) falls back to the SPA shell.
  const inDist = requested === DIST || requested.startsWith(DIST + path.sep);
  const file = inDist && fs.existsSync(requested) && fs.statSync(requested).isFile() ? requested : path.join(DIST, "index.html");
  if (!fs.existsSync(file)) {
    res.writeHead(500, { "Content-Type": "text/plain" });
    res.end("dist/standalone is missing - run `npm run build:standalone` first");
    return;
  }
  res.writeHead(200, { "Content-Type": MIME[path.extname(file).toLowerCase()] || "application/octet-stream" });
  fs.createReadStream(file).pipe(res);
}

function readBody(req) {
  return new Promise((resolve) => {
    const chunks = [];
    req.on("data", (chunk) => chunks.push(chunk));
    req.on("end", () => {
      const text = Buffer.concat(chunks).toString("utf-8");
      try {
        resolve(text ? JSON.parse(text) : null);
      } catch {
        resolve(null);
      }
    });
  });
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://localhost");
  const pathname = decodeURIComponent(url.pathname);
  const method = req.method || "GET";

  if (!pathname.startsWith("/api/")) {
    serveDist(res, pathname);
    return;
  }

  if (pathname === "/api/v1/auth/login/oidc") {
    res.writeHead(303, { Location: "/ui/login?error=oidc_not_configured" });
    res.end();
    return;
  }

  // Artifact downloads are what the Logs/Viewer tabs and export buttons fetch.
  const outputFilesMatch = /^\/api\/v1\/runs\/([^/]+)\/artifacts\/output_files$/.exec(pathname);
  if (outputFilesMatch && RUN_OUTPUTS[outputFilesMatch[1]]?.has_output_files) {
    res.writeHead(200, {
      "Content-Type": "application/zip",
      "Content-Disposition": 'attachment; filename="output_files.zip"',
    });
    res.end(EMPTY_ZIP);
    return;
  }
  if (ARTIFACT_KINDS.some((kind) => pathname.endsWith(`/artifacts/${kind}`))) {
    json(res, 404, { detail: "artifacts are not stubbed in preview" });
    return;
  }
  if (pathname === "/api/v1/manage/config/export" && method === "POST") {
    res.writeHead(200, {
      "Content-Type": "application/yaml",
      "Content-Disposition": 'attachment; filename="pde-config.yaml"',
    });
    res.end(PREVIEW_CONFIG_YAML);
    return;
  }

  const body = method === "POST" || method === "PUT" || method === "PATCH" ? await readBody(req) : null;
  const { status, body: responseBody } = apiResponse(method, pathname, { body, search: url.searchParams });
  if (status === 204 || responseBody === null) {
    res.writeHead(status);
    res.end();
    return;
  }
  json(res, status, responseBody);
});

const port = readPort();
server.listen(port, () => {
  console.log(`PDE UI preview: http://localhost:${port}/ui/catalog`);
  console.log(`  run detail : http://localhost:${port}/ui/runs/${RICH_RUN.id}/info`);
  console.log(`  empty run  : http://localhost:${port}/ui/runs/${EMPTY_RUN.id}/info`);
  console.log(`  run list   : http://localhost:${port}/ui/runs`);
  console.log(`  schedules  : http://localhost:${port}/ui/schedules`);
  console.log(`  login      : ${PREVIEW_USER} / ${PREVIEW_PASSWORD}`);
});
