# repo-manager

Secure command-line tools for managing GitHub organization repositories.

Repository changes are driven by a JSON configuration file, so desired settings can be edited without changing application code.

Hungarian documentation: [README.hu.md](README.hu.md)

## Requirements

- Python 3.13 or newer
- [uv](https://docs.astral.sh/uv/)
- A GitHub token with permission to list organization repositories and update repository administration settings
- macOS, Linux, or Windows

## Install

```bash
uv sync --locked
uv run repo-manager --help
```

## Authentication

The CLI never accepts a token as a command-line argument.

Credentials are resolved in this order:

1. `GH_TOKEN`
2. `GITHUB_TOKEN`
3. `gh auth token` from the GitHub CLI

Recommended fine-grained token permissions:

- Organization / repository **Metadata**: read
- Repository **Contents**: read and write (required to view merge settings)
- Repository **Administration**: write (required to change merge settings)

Classic tokens need the `repo` scope for private repositories.

Do not put tokens or other secrets in the configuration file.

## Configuration

The default configuration file is [`repo-manager.json`](repo-manager.json) in the current working directory.

Lookup order:

1. `--config PATH`
2. `REPO_MANAGER_CONFIG`
3. `./repo-manager.json`

Example:

```json
{
  "github": {
    "organization": "cloudmentor-hu"
  },
  "selection": {
    "include_archived": false,
    "repositories": [],
    "exclude": []
  },
  "settings": {
    "merge": {
      "allow_squash_merge": true,
      "allow_merge_commit": false,
      "allow_rebase_merge": false,
      "delete_branch_on_merge": true
    },
    "pull_request": {
      "required": true,
      "required_approving_review_count": 0
    }
  }
}
```

Only keys present under `settings.merge` are applied. Omitted keys stay unchanged.

- `allow_squash_merge`: allow **Squash and merge**
- `allow_merge_commit`: allow merge commits
- `allow_rebase_merge`: allow rebase merge
- `delete_branch_on_merge`: **Automatically delete head branches**

`settings.pull_request` protects the default branch with a managed repository ruleset named `repo-manager`:

- `required`: require a pull request before merging
- `required_approving_review_count`: number of required reviewers; `0` means a pull request is required, but no approval is required

`selection.repositories` limits the run to the listed names. An empty list means every repository in the organization. `selection.exclude` skips named repositories.

CLI flags override the matching configuration values: `--org`, `--repo`, and `--include-archived`.

## Apply configured settings

The command is a dry run by default. Nothing is written until you pass `--apply`.

```bash
# Preview changes for every non-archived repository in the configured organization
uv run repo-manager repos apply

# Use a different configuration file
uv run repo-manager repos apply --config ./repo-manager.json

# Limit the preview to one repository
uv run repo-manager repos apply --repo repo-manager

# Write the changes after an interactive confirmation
uv run repo-manager repos apply --apply

# Non-interactive apply, for example in automation
uv run repo-manager repos apply --apply --yes
```

Archived repositories are skipped unless `selection.include_archived` or `--include-archived` is set. Disabled repositories are always skipped.

## Safety defaults

- Dry run unless `--apply` is set
- Confirmation prompt before writes; `--yes` is required when stdin is not a TTY
- HTTPS-only GitHub API access with TLS verification
- Same-origin checks for redirects and pagination links
- Tokens and GitHub `temp_clone_token` values are never logged
- Strict organization, repository name, and configuration validation
- Unknown or duplicate JSON keys are rejected

See [SECURITY.md](SECURITY.md) for the security model.

## Development

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest
uv audit --locked
```

Pull requests run the same checks on macOS, Linux, and Windows.

## License

MIT. See [LICENSE](LICENSE).
