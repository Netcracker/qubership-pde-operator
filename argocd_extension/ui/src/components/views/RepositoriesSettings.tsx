import React from "react";
import type { RepositoriesState } from "../../app/hooks/useRepositories";
import { fmt, shortId } from "../../lib/format";
import type {
  Repository,
  RepositoryCredential,
  RepositoryForm,
} from "../../lib/types";
import { Btn, Field } from "../ui";

function subjectLine(message: string | null): string {
  return (message ?? "").split("\n")[0] ?? "";
}

function repositoryAuthLabel(repo: Repository): string {
  if (repo.credential_source === "own") {
    if (repo.has_ssh_private_key) return "SSH key";
    if (repo.has_password) return repo.username ? `Password (${repo.username})` : "Password";
    return "None";
  }
  if (repo.credential_source === "template") {
    return `Template: ${repo.credential_template ?? ""}`;
  }
  return "Public";
}

function credentialAuthLabel(template: RepositoryCredential): string {
  if (template.has_ssh_private_key) return "SSH key";
  return template.username ? `Password (${template.username})` : "Password";
}

function CheckResultView(props: { state: RepositoriesState["checks"][string] | undefined }) {
  const state = props.state;
  if (!state) return <span className="pde-muted">—</span>;
  if (state.loading) return <span className="pde-muted">Checking...</span>;
  const result = state.result;
  if (!result) return <span className="pde-muted">—</span>;
  if (!result.ok) {
    return <span className="pde-repositories-error">{result.error ?? "Check failed"}</span>;
  }
  return (
    <div className="pde-repositories-check" title={result.commit_message ?? ""}>
      <span className="pde-repositories-check-line">
        <span className="pde-mono">
          {result.branch ?? "HEAD"} · {shortId(result.commit_sha)}
        </span>{" "}
        {subjectLine(result.commit_message)}
      </span>
      <span className="pde-repositories-check-meta">
        {result.author ?? "Unknown author"} · {fmt(result.committed_at)}
      </span>
    </div>
  );
}

function EntityFormView(props: {
  form: RepositoryForm;
  showRef: boolean;
  allowNoneAuth: boolean;
  entityLabel: string;
  urlLabel: string;
  urlPlaceholder: string;
  submitting: boolean;
  onChange: (form: RepositoryForm) => void;
  onSubmit: () => void;
  onCancel: () => void;
}) {
  const { form } = props;
  const isEdit = Boolean(form.id);
  return (
    <form
      className="pde-form pde-repositories-form"
      onSubmit={(e: any) => {
        e.preventDefault();
        props.onSubmit();
      }}
    >
      <h3 className="pde-repositories-form-title">
        {isEdit ? `Edit ${props.entityLabel}` : `New ${props.entityLabel}`}
      </h3>
      <Field label="Display name (optional)">
        <input
          className="pde-input"
          type="text"
          value={form.name}
          onChange={(e: any) => props.onChange({ ...form, name: e.target.value })}
        />
      </Field>
      <Field label={props.urlLabel}>
        <input
          className="pde-input"
          type="text"
          value={form.url}
          required
          placeholder={props.urlPlaceholder}
          onChange={(e: any) => props.onChange({ ...form, url: e.target.value })}
        />
      </Field>
      {props.showRef ? (
        <Field label="Branch (optional)">
          <input
            className="pde-input"
            type="text"
            value={form.ref}
            placeholder="Leave empty to use the remote default branch (HEAD)"
            onChange={(e: any) => props.onChange({ ...form, ref: e.target.value })}
          />
        </Field>
      ) : null}
      <Field label="Authentication">
        <select
          className="pde-select"
          value={form.authMode}
          onChange={(e: any) => props.onChange({ ...form, authMode: e.target.value })}
        >
          {props.allowNoneAuth ? <option value="none">Public / no credentials</option> : null}
          <option value="password">Username and password</option>
          <option value="ssh">SSH key</option>
        </select>
      </Field>
      {form.authMode === "password" ? (
        <>
          <Field label="Username">
            <input
              className="pde-input"
              type="text"
              value={form.username}
              required
              onChange={(e: any) => props.onChange({ ...form, username: e.target.value })}
            />
          </Field>
          <Field label="Password or token">
            <input
              className="pde-input"
              type="password"
              value={form.password}
              required={!form.hasPassword}
              autoComplete="new-password"
              placeholder={form.hasPassword ? "Leave blank to keep the current password" : ""}
              onChange={(e: any) => props.onChange({ ...form, password: e.target.value })}
            />
          </Field>
        </>
      ) : null}
      {form.authMode === "ssh" ? (
        <Field label="SSH private key">
          <textarea
            className="pde-textarea"
            rows={4}
            value={form.sshPrivateKey}
            required={!form.hasSshPrivateKey}
            placeholder={form.hasSshPrivateKey ? "Leave blank to keep the current key" : "-----BEGIN OPENSSH PRIVATE KEY-----"}
            onChange={(e: any) => props.onChange({ ...form, sshPrivateKey: e.target.value })}
          />
        </Field>
      ) : null}
      <div className="pde-repositories-form-actions">
        <Btn primary type="submit" disabled={props.submitting}>
          {props.submitting ? "Saving..." : isEdit ? "Save changes" : `Create ${props.entityLabel}`}
        </Btn>
        <Btn onClick={props.onCancel}>Cancel</Btn>
      </div>
    </form>
  );
}

function SectionHeader(props: { title: string; children?: any }) {
  return (
    <div className="pde-repositories-header">
      <h2 className="pde-settings-section-title pde-repositories-title">{props.title}</h2>
      {props.children}
    </div>
  );
}

function NameCell(props: { id: string; name: string | null }) {
  return (
    <td>
      <div>{props.name || props.id}</div>
      {props.name && props.name !== props.id ? (
        <div className="pde-muted pde-mono pde-repositories-id">{props.id}</div>
      ) : null}
    </td>
  );
}

function EditDeleteButtons(props: { onEdit: () => void; onDelete: () => void }) {
  return (
    <>
      <Btn small onClick={props.onEdit} icon="pencil-alt">
        Edit
      </Btn>
      <Btn small onClick={props.onDelete} icon="times">
        Delete
      </Btn>
    </>
  );
}

export function RepositoriesSettings(props: { repositories: RepositoriesState; canWrite: boolean }) {
  const state = props.repositories;
  const { canWrite } = props;
  const { loadRepositories } = state;

  React.useEffect(() => {
    void loadRepositories();
  }, [loadRepositories]);

  return (
    <>
      <div className="pde-settings-section">
        <SectionHeader title="Repositories">
          {canWrite ? (
            <Btn onClick={state.openCreateRepository} icon="plus">
              Add repository
            </Btn>
          ) : null}
        </SectionHeader>
        <p className="pde-repositories-hint">
          Connected git repositories. Repositories without their own credentials use the longest matching credential
          template URL prefix.
        </p>
        {state.repoFormOpen && canWrite ? (
          <EntityFormView
            form={state.repoForm}
            showRef
            allowNoneAuth
            entityLabel="repository"
            urlLabel="Repository URL"
            urlPlaceholder="https://gitlab.example.com/team/pipelines.git"
            submitting={state.submitting}
            onChange={state.setRepoForm}
            onSubmit={state.submitRepositoryForm}
            onCancel={state.closeRepositoryForm}
          />
        ) : null}
        <div className="pde-table-wrap">
          <table>
            <thead>
              <tr>
                {["Name", "URL", "Branch", "Credentials", "Latest commit", ""].map((label, index) => (
                  <th key={index}>{label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {state.repositories.length === 0 ? (
                <tr>
                  <td colSpan={6} className="pde-muted">
                    {state.loading ? "Loading..." : "No connected repositories."}
                  </td>
                </tr>
              ) : (
                state.repositories.map((repo) => (
                  <tr key={repo.id}>
                    <NameCell id={repo.id} name={repo.name} />
                    <td className="pde-mono pde-repositories-url">{repo.url}</td>
                    <td className="pde-mono">{repo.ref || "HEAD (default)"}</td>
                    <td>{repositoryAuthLabel(repo)}</td>
                    <td className="pde-repositories-commit">
                      <CheckResultView state={state.checks[repo.id]} />
                    </td>
                    <td>
                      <div className="pde-row-actions">
                        <Btn
                          small
                          onClick={() => state.checkRepository(repo.id)}
                          disabled={state.checks[repo.id]?.loading}
                          icon="sync"
                        >
                          {state.checks[repo.id]?.loading ? "Checking..." : "Check"}
                        </Btn>
                        {canWrite ? (
                          <EditDeleteButtons
                            onEdit={() => state.openEditRepository(repo)}
                            onDelete={() => state.deleteRepository(repo)}
                          />
                        ) : null}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="pde-settings-section">
        <SectionHeader title="Credential templates">
          {canWrite ? (
            <Btn onClick={state.openCreateCredential} icon="plus">
              Add credential template
            </Btn>
          ) : null}
        </SectionHeader>
        <p className="pde-repositories-hint">
          Shared credentials matched by URL prefix. The longest matching prefix wins; credentials set on a repository
          itself take precedence.
        </p>
        {state.credentialFormOpen && canWrite ? (
          <EntityFormView
            form={state.credentialForm}
            showRef={false}
            allowNoneAuth={false}
            entityLabel="credential template"
            urlLabel="URL prefix"
            urlPlaceholder="https://gitlab.example.com/team/"
            submitting={state.submitting}
            onChange={state.setCredentialForm}
            onSubmit={state.submitCredentialForm}
            onCancel={state.closeCredentialForm}
          />
        ) : null}
        <div className="pde-table-wrap">
          <table>
            <thead>
              <tr>
                {["Name", "URL prefix", "Credentials", ""].map((label, index) => (
                  <th key={index}>{label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {state.credentials.length === 0 ? (
                <tr>
                  <td colSpan={4} className="pde-muted">
                    {state.loading ? "Loading..." : "No credential templates."}
                  </td>
                </tr>
              ) : (
                state.credentials.map((template) => (
                  <tr key={template.id}>
                    <NameCell id={template.id} name={template.name} />
                    <td className="pde-mono pde-repositories-url">{template.url}</td>
                    <td>{credentialAuthLabel(template)}</td>
                    <td>
                      {canWrite ? (
                        <div className="pde-row-actions">
                          <EditDeleteButtons
                            onEdit={() => state.openEditCredential(template)}
                            onDelete={() => state.deleteCredential(template)}
                          />
                        </div>
                      ) : null}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
