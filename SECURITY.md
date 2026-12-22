# Security Policy

## Supported versions

Only the latest commit on the default branch is supported.

## Reporting a vulnerability

Report security issues privately to the repository maintainers. Do not open a public issue for credential leaks, token handling bugs, or authorization bypasses.

## Security model

`repo-manager` is an administrative CLI. A successful run can change merge settings on every repository in a GitHub organization. The following controls are mandatory:

### Credentials

- Tokens are accepted only from `GH_TOKEN`, `GITHUB_TOKEN`, or `gh auth token`.
- Tokens are never accepted as CLI flags, which would expose them in process lists and shell history.
- Tokens are never written to logs, stdout, or error messages.
- GitHub responses may include `temp_clone_token`. The client extracts only the fields it needs and does not log raw payloads.

### Least privilege

Use a fine-grained token limited to the target organization and the minimum repository permissions:

- Metadata: read
- Contents: read and write
- Administration: write

### Safe mutation

- Mutating commands default to dry run.
- `--apply` is required to write.
- Interactive confirmation is required unless `--yes` is set.
- `--yes` is mandatory for `--apply` when stdin is not a TTY.
- Archived repositories are skipped by default.

### Transport

- API URLs must use HTTPS.
- TLS certificates are verified with the system trust store.
- Redirects and pagination `Link` URLs must stay on the configured API origin.
- Response bodies are size-limited.
- Requests have timeouts.

### Configuration

- Desired repository settings are loaded from a JSON file.
- Configuration files are size-limited and must be UTF-8 JSON objects.
- Unknown keys, duplicate keys, and invalid setting values are rejected.
- Pull-request protection is applied through a dedicated managed ruleset and does not rewrite unrelated rulesets.
- Tokens and other secrets are forbidden in the configuration file.

### Input validation

Organization names, repository names, timeouts, API URLs, and configuration values are validated before any network request. Path segments are URL-encoded.

### Supply chain

- Runtime code uses the Python standard library only.
- Dependencies are locked with `uv.lock`.
- CI installs from the lockfile, pins GitHub Actions to commit SHAs, and runs `uv audit`.

## Out of scope

This tool does not store tokens, create tokens, or manage GitHub Apps. Token issuance and rotation remain the operator's responsibility.
