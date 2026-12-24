import React from "react";
import { apiJson } from "../../api/client";
import { errMsg } from "../../lib/format";
import type {
  Repository,
  RepositoryCheckResult,
  RepositoryCredential,
  RepositoryForm,
} from "../../lib/types";
import type { AppMessages } from "./useAppMessages";

const EMPTY_REPOSITORY_FORM: RepositoryForm = {
  id: "",
  name: "",
  url: "",
  ref: "",
  authMode: "none",
  username: "",
  password: "",
  sshPrivateKey: "",
  hasPassword: false,
  hasSshPrivateKey: false,
};

const EMPTY_CREDENTIAL_FORM: RepositoryForm = { ...EMPTY_REPOSITORY_FORM, authMode: "password" };

type RepoCheckState = { loading: boolean; result: RepositoryCheckResult | null };
type NamedEntity = { id: string; name: string | null };

type EntityFormConfig<E extends NamedEntity> = {
  endpoint: string;
  noun: string;
  emptyForm: RepositoryForm;
  toForm: (entity: E) => RepositoryForm;
  toPayload: (form: RepositoryForm, isEdit: boolean) => Record<string, unknown>;
};

function authPayload(form: RepositoryForm, isEdit: boolean): Record<string, unknown> {
  if (form.authMode === "none") {
    return isEdit && (form.hasPassword || form.hasSshPrivateKey) ? { clear_credentials: true } : {};
  }
  const payload: Record<string, unknown> = {};
  if (form.authMode === "password") {
    const username = form.username.trim();
    if (username) payload.username = username;
    if (form.password) payload.password = form.password;
  } else if (form.sshPrivateKey.trim()) {
    payload.ssh_private_key = form.sshPrivateKey.trim();
  }
  return payload;
}

const REPOSITORY_FORM_CONFIG: EntityFormConfig<Repository> = {
  endpoint: "/repositories",
  noun: "Repository",
  emptyForm: EMPTY_REPOSITORY_FORM,
  toForm: (repo) => ({
    id: repo.id,
    name: repo.name ?? "",
    url: repo.url,
    ref: repo.ref ?? "",
    authMode: repo.has_ssh_private_key ? "ssh" : repo.has_password ? "password" : "none",
    username: repo.username ?? "",
    password: "",
    sshPrivateKey: "",
    hasPassword: repo.has_password,
    hasSshPrivateKey: repo.has_ssh_private_key,
  }),
  toPayload: (form, isEdit) => ({
    name: form.name.trim(),
    url: form.url.trim(),
    ref: form.ref.trim(),
    ...authPayload(form, isEdit),
  }),
};

const CREDENTIAL_FORM_CONFIG: EntityFormConfig<RepositoryCredential> = {
  endpoint: "/repo-credentials",
  noun: "Credential template",
  emptyForm: EMPTY_CREDENTIAL_FORM,
  toForm: (template) => ({
    ...EMPTY_CREDENTIAL_FORM,
    id: template.id,
    name: template.name ?? "",
    url: template.url,
    authMode: template.has_ssh_private_key ? "ssh" : "password",
    username: template.username ?? "",
    hasPassword: template.has_password,
    hasSshPrivateKey: template.has_ssh_private_key,
  }),
  toPayload: (form, isEdit) => ({
    name: form.name.trim(),
    url: form.url.trim(),
    ...authPayload(form, isEdit),
  }),
};

function useEntityForm<E extends NamedEntity>(
  config: EntityFormConfig<E>,
  messages: AppMessages,
  reload: () => Promise<void>,
) {
  const { setError, setFlash } = messages;
  const [form, setForm] = React.useState<RepositoryForm>(config.emptyForm);
  const [formOpen, setFormOpen] = React.useState(false);
  const [submitting, setSubmitting] = React.useState(false);

  const openCreate = React.useCallback(() => {
    setForm({ ...config.emptyForm });
    setFormOpen(true);
  }, [config.emptyForm]);

  const openEdit = React.useCallback(
    (entity: E) => {
      setForm(config.toForm(entity));
      setFormOpen(true);
    },
    [config],
  );

  const close = React.useCallback(() => {
    setFormOpen(false);
    setForm({ ...config.emptyForm });
  }, [config.emptyForm]);

  const submit = React.useCallback(async () => {
    setSubmitting(true);
    setError("");
    try {
      const isEdit = Boolean(form.id);
      const payload = config.toPayload(form, isEdit);
      if (isEdit) {
        await apiJson(`${config.endpoint}/${encodeURIComponent(form.id)}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
      } else {
        await apiJson(config.endpoint, { method: "POST", body: JSON.stringify(payload) });
      }
      setFormOpen(false);
      setForm({ ...config.emptyForm });
      setFlash(isEdit ? `${config.noun} updated` : `${config.noun} created`);
      await reload();
    } catch (e: any) {
      setError(errMsg(e));
    } finally {
      setSubmitting(false);
    }
  }, [config, form, reload, setError, setFlash]);

  const remove = React.useCallback(
    async (entity: E) => {
      const label = entity.name || entity.id;
      if (!window.confirm(`Delete ${config.noun.toLowerCase()} "${label}"?`)) return;
      setError("");
      try {
        await apiJson(`${config.endpoint}/${encodeURIComponent(entity.id)}`, { method: "DELETE" });
        setFlash(`${config.noun} deleted`);
        await reload();
      } catch (e: any) {
        setError(errMsg(e));
      }
    },
    [config, reload, setError, setFlash],
  );

  return { form, setForm, formOpen, submitting, openCreate, openEdit, close, submit, remove };
}

export function useRepositories({ messages }: { messages: AppMessages }) {
  const { setError } = messages;
  const [repositories, setRepositories] = React.useState<Repository[]>([]);
  const [credentials, setCredentials] = React.useState<RepositoryCredential[]>([]);
  const [loading, setLoading] = React.useState(false);
  const [checks, setChecks] = React.useState<Record<string, RepoCheckState>>({});
  const listLoadSeqRef = React.useRef(0);
  const checksGenerationRef = React.useRef(0);

  const loadRepositories = React.useCallback(async () => {
    const seq = ++listLoadSeqRef.current;
    setLoading(true);
    try {
      const [repoResponse, credentialResponse] = await Promise.all([
        apiJson("/repositories"),
        apiJson("/repo-credentials"),
      ]);
      if (seq !== listLoadSeqRef.current) return;
      setRepositories(((repoResponse as { items?: Repository[] })?.items ?? []) as Repository[]);
      setCredentials(
        ((credentialResponse as { items?: RepositoryCredential[] })?.items ?? []) as RepositoryCredential[],
      );
    } catch (e: any) {
      if (seq !== listLoadSeqRef.current) return;
      setError(errMsg(e));
    } finally {
      if (seq === listLoadSeqRef.current) setLoading(false);
    }
  }, [setError]);

  const reloadAfterMutation = React.useCallback(async () => {
    checksGenerationRef.current += 1;
    setChecks({});
    await loadRepositories();
  }, [loadRepositories]);

  const repositoryForm = useEntityForm(REPOSITORY_FORM_CONFIG, messages, reloadAfterMutation);
  const credentialForm = useEntityForm(CREDENTIAL_FORM_CONFIG, messages, reloadAfterMutation);
  const { close: closeRepositoryForm } = repositoryForm;
  const { close: closeCredentialForm } = credentialForm;

  const checkRepository = React.useCallback(async (id: string) => {
    const generation = checksGenerationRef.current;
    setChecks((prev) => ({ ...prev, [id]: { loading: true, result: null } }));
    try {
      const result = (await apiJson(`/repositories/${encodeURIComponent(id)}/check`)) as RepositoryCheckResult;
      if (generation !== checksGenerationRef.current) return;
      setChecks((prev) => ({ ...prev, [id]: { loading: false, result } }));
    } catch (e: any) {
      if (generation !== checksGenerationRef.current) return;
      setChecks((prev) => ({
        ...prev,
        [id]: {
          loading: false,
          result: {
            ok: false,
            branch: null,
            commit_sha: null,
            commit_message: null,
            author: null,
            committed_at: null,
            error: errMsg(e),
          },
        },
      }));
    }
  }, []);

  const resetRepositoriesForms = React.useCallback(() => {
    closeRepositoryForm();
    closeCredentialForm();
  }, [closeRepositoryForm, closeCredentialForm]);

  return {
    repositories,
    credentials,
    loading,
    submitting: repositoryForm.submitting || credentialForm.submitting,
    repoForm: repositoryForm.form,
    repoFormOpen: repositoryForm.formOpen,
    setRepoForm: repositoryForm.setForm,
    credentialForm: credentialForm.form,
    credentialFormOpen: credentialForm.formOpen,
    setCredentialForm: credentialForm.setForm,
    checks,
    loadRepositories,
    openCreateRepository: repositoryForm.openCreate,
    openEditRepository: repositoryForm.openEdit,
    closeRepositoryForm: repositoryForm.close,
    submitRepositoryForm: repositoryForm.submit,
    deleteRepository: repositoryForm.remove,
    checkRepository,
    openCreateCredential: credentialForm.openCreate,
    openEditCredential: credentialForm.openEdit,
    closeCredentialForm: credentialForm.close,
    submitCredentialForm: credentialForm.submit,
    deleteCredential: credentialForm.remove,
    resetRepositoriesForms,
  };
}

export type RepositoriesState = ReturnType<typeof useRepositories>;
