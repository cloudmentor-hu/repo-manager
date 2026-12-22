"""Command-line interface for repo-manager."""

from __future__ import annotations

import argparse
import logging
import sys
from typing import TYPE_CHECKING

from repo_manager import __version__
from repo_manager.auth import resolve_token
from repo_manager.config import load_config, resolve_config_path
from repo_manager.constants import DEFAULT_CONFIG_FILENAME
from repo_manager.errors import RepoManagerError, UsageError
from repo_manager.github import GitHubClient, default_user_agent
from repo_manager.http import UrllibTransport
from repo_manager.merge_defaults import apply_plans, build_plans, summarize
from repo_manager.validation import validate_org_name, validate_repo_name

if TYPE_CHECKING:
    from collections.abc import Sequence

    from repo_manager.config import AppConfig
    from repo_manager.models import RepoPlan


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point. Returns a process exit code."""
    _configure_stdio()
    parser = _build_parser()
    args = parser.parse_args(argv)
    _configure_logging(verbose=args.verbose)

    try:
        if args.command == "repos" and args.repos_command == "apply":
            return _cmd_apply(args)
        msg = "A command is required."
        raise UsageError(msg)
    except RepoManagerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-manager",
        description=(
            "Manage GitHub organization repositories from a JSON configuration file. "
            "Mutating commands default to dry-run and require --apply."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging on stderr.",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)
    repos_parser = subparsers.add_parser("repos", help="Repository administration commands.")
    repos_sub = repos_parser.add_subparsers(dest="repos_command", required=True)

    apply_parser = repos_sub.add_parser(
        "apply",
        help="Apply the repository settings defined in the JSON configuration file.",
    )
    apply_parser.add_argument(
        "--config",
        help=(
            "Path to the JSON configuration file. Defaults to "
            f"$REPO_MANAGER_CONFIG or ./{DEFAULT_CONFIG_FILENAME}."
        ),
    )
    apply_parser.add_argument(
        "--org",
        help="GitHub organization login. Overrides github.organization from the config file.",
    )
    apply_parser.add_argument(
        "--repo",
        action="append",
        default=[],
        dest="repos",
        help="Limit the change to a repository. Repeat to select multiple repositories.",
    )
    apply_parser.add_argument(
        "--include-archived",
        action="store_true",
        help="Include archived repositories. Overrides selection.include_archived.",
    )
    apply_parser.add_argument(
        "--apply",
        action="store_true",
        help="Write changes to GitHub. Without this flag the command is a dry run.",
    )
    apply_parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the confirmation prompt. Required with --apply when stdin is not a TTY.",
    )
    return parser


def _cmd_apply(args: argparse.Namespace) -> int:
    config = load_config(resolve_config_path(args.config))
    org = _resolve_org(args.org, config)
    repo_filters = (
        tuple(validate_repo_name(name) for name in args.repos)
        if args.repos
        else config.repositories
    )
    include_archived = True if args.include_archived else config.include_archived
    token = resolve_token()

    client = GitHubClient(
        token=token,
        api_base_url=config.api_url,
        transport=UrllibTransport(),
        timeout=config.timeout_seconds,
        user_agent=default_user_agent(__version__),
    )

    print(f"Configuration: {config.source}")
    plans = build_plans(
        client,
        org=org,
        desired=config.merge,
        pull_request=config.pull_request,
        repo_filters=repo_filters,
        exclude=config.exclude,
        include_archived=include_archived,
    )
    _print_plans(org, plans, dry_run=not args.apply)

    pending = [plan for plan in plans if plan.action == "update"]
    failed = summarize(plans)["failed"]
    if not args.apply:
        print("Dry run complete. Re-run with --apply to write these changes.")
        return 1 if failed else 0
    if failed and not pending:
        print("No repository updates to apply.")
        return 1
    if not pending:
        print("No repository updates to apply.")
        return 0
    if not _confirm_apply(org, len(pending), assume_yes=args.yes):
        print("Aborted. No repositories were changed.")
        return 1

    results = apply_plans(client, plans, config.merge)
    _print_plans(org, results, dry_run=False)
    failed = summarize(results)["failed"]
    if failed:
        noun = "repository" if failed == 1 else "repositories"
        print(f"Completed with {failed} failed {noun}.")
        return 1
    print("Configured repository settings applied.")
    return 0


def _resolve_org(cli_org: str | None, config: AppConfig) -> str:
    if cli_org:
        return validate_org_name(cli_org)
    if config.organization:
        return config.organization
    msg = "Organization is required. Set github.organization in the config file or pass --org."
    raise UsageError(msg)


def _print_plans(org: str, plans: Sequence[RepoPlan], *, dry_run: bool) -> None:
    mode = "DRY RUN" if dry_run else "RESULT"
    print(f"{mode}: organization {org}")
    if not plans:
        print("No repositories matched the selection.")
        return
    for plan in plans:
        if plan.action in {"update", "updated"}:
            verb = "would update" if plan.action == "update" else "updated"
            print(f"  {plan.repository.full_name}: {verb}")
            for change in plan.changes:
                print(f"    {change.field}: {change.current} -> {change.desired}")
        elif plan.action == "unchanged":
            print(f"  {plan.repository.full_name}: already compliant")
        else:
            reason = f" ({plan.reason})" if plan.reason else ""
            print(f"  {plan.repository.full_name}: {plan.action}{reason}")
    counts = summarize(plans)
    print(
        "Summary: "
        f"update={counts['update']} "
        f"updated={counts['updated']} "
        f"unchanged={counts['unchanged']} "
        f"skipped={counts['skipped']} "
        f"failed={counts['failed']}"
    )


def _confirm_apply(org: str, count: int, *, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        msg = "Refusing to apply changes without --yes when stdin is not a TTY."
        raise UsageError(msg)
    noun = "repository" if count == 1 else "repositories"
    prompt = f"Apply configured settings to {count} {noun} in {org}? [y/N] "
    answer = input(prompt).strip().lower()
    return answer in {"y", "yes"}


def _configure_logging(*, verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
        stream=sys.stderr,
        force=True,
    )


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8")
