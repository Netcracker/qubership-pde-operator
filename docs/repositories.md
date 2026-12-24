# Connected git repositories

A connected git repository is a Kubernetes Secret that tells the operator where a Git repository lives and how to
authenticate to it. Repositories are stored in the operator namespace (`PDE_OPERATOR_K8S_NAMESPACE`, default
`pde-system`) and are marked with the label `pde.secret-type: repository`. Shared credentials use the label
`pde.secret-type: repo-creds`.

Create them from **Settings → Repositories** in the UI, through the REST API, or by applying the Secret directly
(`kubectl apply`, the Helm `gitRepositories` values, or a secret manager). The UI and API write the same Secrets, so
all three ways manage the same objects.

## Repository secret

A public repository needs only the label and a `url`:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: repo-sample-pipelines
  namespace: pde-system
  labels:
    pde.secret-type: repository
stringData:
  name: Sample pipelines
  url: https://github.com/Netcracker/qubership-pipelines-declarative-executor.git
```

A private repository over HTTPS stores a username and a token or password:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: repo-team-pipelines
  namespace: pde-system
  labels:
    pde.secret-type: repository
stringData:
  name: Team pipelines
  url: https://gitlab.example.com/team/pipelines.git
  ref: release/2.1
  username: oauth2
  password: glpat-xxxxxxxxxxxxxxxxxxxx
```

An SSH repository stores a private key:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: repo-infra-workflows
  namespace: pde-system
  labels:
    pde.secret-type: repository
stringData:
  url: git@gitlab.example.com:infra/workflows.git
  ref: main
  sshPrivateKey: |
    -----BEGIN OPENSSH PRIVATE KEY-----
    ...
    -----END OPENSSH PRIVATE KEY-----
```

| Key             | Required        | Description                                                                                                           |
|-----------------|-----------------|-----------------------------------------------------------------------------------------------------------------------|
| `url`           | yes             | Repository URL: `http://`, `https://`, `ssh://`, or `git@host:path`. `file://` and embedded credentials are rejected. |
| `ref`           | no              | Branch to check. A leading `refs/heads/` is stripped. When omitted, the remote default branch (`HEAD`) is used.       |
| `name`          | no              | Display name. The UI falls back to `metadata.name` when it is empty.                                                  |
| `username`      | with `password` | Username for HTTP(S) authentication, for example `oauth2` for GitLab tokens or `x-access-token` for GitHub.           |
| `password`      | with `username` | Token or password for HTTP(S) authentication.                                                                         |
| `sshPrivateKey` | for SSH URLs    | Private key for SSH authentication.                                                                                   |

- HTTP(S) URLs use `username` and `password`; SSH URLs use `sshPrivateKey`. Mixing the two, a username without a
  password, or a password without a username is rejected.
- `metadata.name` identifies the repository in the API and the UI. Secrets created through the UI or API get a
  generated name of the form `repo-<number>`; Secrets applied directly keep the name you choose.
- HTTPS URLs use normal certificate verification. Plain HTTP servers work when the URL starts with `http://`.

## Credential templates

A credential template (`pde.secret-type: repo-creds`) shares one credential between repositories. Its `url` is a URL
prefix; the path is optional, so `https://gitlab.example.com` matches every repository on that host.

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: repo-creds-gitlab-team
  namespace: pde-system
  labels:
    pde.secret-type: repo-creds
stringData:
  name: GitLab team credentials
  url: https://gitlab.example.com/team/
  username: oauth2
  password: glpat-xxxxxxxxxxxxxxxxxxxx
```

| Key                                           | Required | Description                                                  |
|-----------------------------------------------|----------|--------------------------------------------------------------|
| `url`                                         | yes      | URL prefix matched against the repository `url`.             |
| `name`                                        | no       | Display name.                                                |
| `username` and `password`, or `sshPrivateKey` | yes      | Shared credential. At least one credential form is required. |

How the operator picks a credential for a repository:

1. Credential fields set on the repository itself win over every template.
2. Otherwise, the template with the longest `url` prefix that matches the repository URL is used.
3. Matching is literal: an `https://gitlab.example.com/team/` template does not match `git@gitlab.example.com:team/pipelines.git`.
4. Templates without credential fields are ignored.

Secrets created through the UI or API get a generated name of the form `repo-creds-<number>`.

## Helm values

The chart renders the same Secrets from `gitRepositories`:

```yaml
gitRepositories:
  repositories:
    repo-sample-pipelines:
      name: Sample pipelines
      url: https://github.com/Netcracker/qubership-pipelines-declarative-executor.git
      ref: main
  credentialTemplates:
    repo-creds-gitlab-team:
      name: GitLab team credentials
      url: https://gitlab.example.com/team/
      username: oauth2
      password: glpat-xxxxxxxxxxxxxxxxxxxx
```

Each map key becomes the Secret `metadata.name`, and its fields become `stringData`. Helm renders the Secrets in the
operator namespace (`operator.k8sNamespace`, or the release namespace when empty). Secrets created through the UI or
API are not managed by Helm; see the [chart README](../pde_operator/charts/pde-operator/README.md) for the value list.
