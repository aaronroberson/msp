#!/usr/bin/env python3
"""Dependency manager for msp CLI."""

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional, List, Dict, Any

from src.command import (
    setup_completion,
    suggest_command,
    interactive_menu as cmd_interactive_menu,
    interactive_select,
)
from src.command import pause_for_enter

try:
    from rich.console import Console
    from rich.table import Table
    from rich import print as rprint
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False

console = Console() if RICH_AVAILABLE else None


class DepStatus(Enum):
    INSTALLED = "installed"
    MISSING = "missing"
    BROKEN = "broken"
    UNKNOWN = "unknown"


@dataclass
class Dependency:
    name: str
    description: str
    pkg_type: str
    required: bool
    auto_install: bool
    install_cmd: str
    verify_cmd: str
    path: Optional[str] = None
    status: DepStatus = DepStatus.UNKNOWN


class DependencyManager:
    """Manages msp dependencies."""

    def __init__(self, deps_file: str = None):
        if deps_file is None:
            deps_file = os.path.join(
                os.path.dirname(os.path.dirname(__file__)),
                "deps.json"
            )
        self.deps_file = deps_file
        self.deps = self._load_deps()

    def _load_deps(self) -> Dict[str, Any]:
        try:
            with open(self.deps_file, 'r') as f:
                data = json.load(f)
                return data.get("dependencies", {})
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _run_cmd(self, cmd: str, shell: bool = True) -> tuple[bool, str]:
        try:
            result = subprocess.run(
                cmd if shell else cmd.split(),
                shell=shell,
                capture_output=True,
                text=True,
                timeout=30
            )
            return result.returncode == 0, result.stdout + result.stderr
        except subprocess.TimeoutExpired:
            return False, "Command timed out"
        except Exception as e:
            return False, str(e)

    def check_dep(self, name: str) -> DepStatus:
        """Check if a dependency is installed and working."""
        if name not in self.deps:
            return DepStatus.UNKNOWN

        dep = self.deps[name]

        if dep.get("type") == "cask":
            app_path = dep.get("path", "")
            if app_path:
                return DepStatus.INSTALLED if os.path.exists(app_path) else DepStatus.MISSING

        verify_cmd = dep.get("verify_cmd", "")
        if verify_cmd:
            success, output = self._run_cmd(verify_cmd)
            if success:
                return DepStatus.INSTALLED
            return DepStatus.MISSING

        return DepStatus.UNKNOWN

    def check_all(self) -> Dict[str, DepStatus]:
        """Check all dependencies."""
        results = {}
        for name in self.deps:
            results[name] = self.check_dep(name)
        return results

    def install_dep(self, name: str, force: bool = False) -> tuple[bool, str]:
        """Install a dependency."""
        if name not in self.deps:
            return False, f"Unknown dependency: {name}"

        dep = self.deps[name]
        install_cmd = dep.get("install_cmd", "")

        if not install_cmd:
            return False, f"No install command for {name}"

        print(f"Installing {name}...")
        success, output = self._run_cmd(install_cmd)

        if success:
            return True, f"Successfully installed {name}"
        return False, f"Failed to install {name}: {output}"

    def install_required(self) -> List[tuple[str, bool, str]]:
        """Install all required dependencies."""
        results = []
        for name, dep in self.deps.items():
            if dep.get("required", False) and dep.get("auto_install", False):
                status = self.check_dep(name)
                if status != DepStatus.INSTALLED:
                    success, msg = self.install_dep(name)
                    results.append((name, success, msg))
        return results

    def install_all(self) -> List[tuple[str, bool, str]]:
        """Install all dependencies."""
        results = []
        for name in self.deps:
            status = self.check_dep(name)
            if status != DepStatus.INSTALLED:
                success, msg = self.install_dep(name)
                results.append((name, success, msg))
        return results

    def _sort_results(self, results: Dict[str, DepStatus], sort_by: str) -> Dict[str, DepStatus]:
        """Sort results by the specified key."""
        if sort_by == "name":
            return dict(sorted(results.items(), key=lambda x: x[0].lower()))
        elif sort_by == "status":
            status_order = {"installed": 0, "missing": 1, "broken": 2, "unknown": 3}
            return dict(sorted(results.items(), key=lambda x: (status_order.get(x[1].value, 4), x[0].lower())))
        elif sort_by == "required":
            return dict(sorted(results.items(), key=lambda x: (0 if self.deps.get(x[0], {}).get("required") else 1, x[0].lower())))
        return results

    def status_table(self, json_output: bool = False, sort_by: str = "name") -> None:
        """Show dependency status table."""
        results = self.check_all()
        results = self._sort_results(results, sort_by)

        if json_output:
            output = {}
            for name, status in results.items():
                dep = self.deps[name]
                output[name] = {
                    "status": status.value,
                    "description": dep.get("description", ""),
                    "required": dep.get("required", False),
                }
            print(json.dumps(output, indent=2))
            return

        if RICH_AVAILABLE and console:
            table = Table(title="msp Dependencies")
            table.add_column("Package", style="cyan")
            table.add_column("Status", style="yellow")
            table.add_column("Description")
            table.add_column("Required", style="magenta")

            for name, status in results.items():
                dep = self.deps[name]
                status_color = "green" if status == DepStatus.INSTALLED else "red"
                status_str = f"[{status_color}]{status.value}[/{status_color}]"
                table.add_row(
                    name,
                    status_str,
                    dep.get("description", ""),
                    "Yes" if dep.get("required") else "No"
                )
            console.print(table)
        else:
            for name, status in results.items():
                dep = self.deps[name]
                req = "Required" if dep.get("required") else "Optional"
                print(f"[{status.value}] {name} - {req}")

    # ── health (consumes persisted scan bundle — single source) ──

    _DOMAIN_HEADINGS = [
        ("shell", "Shell:"),
        ("system", "System:"),
        ("permissions", "Protected files:"),
        ("terminal", "Terminal (iTerm2):"),
        ("environment", "Project environment:"),
        ("security", "Security:"),
    ]

    def _offer_scan(self) -> None:
        """Offer to run a scan when no results are available (TTY only)."""
        if not sys.stdin.isatty():
            return
        try:
            from src.scanner import SecurityScanner
            from src.command import interactive_select
            choice = interactive_select([
                ("quick", "Quick scan (~30s) — shell, system, permissions", None),
                ("full", "Full scan (~5 min) — everything incl. persistence checks", None),
                ("skip", "Skip for now", None),
            ], title="No scan results found. Run a scan now?")
        except Exception:
            return
        if not choice:
            return
        mode = choice[0]
        if mode == "quick":
            SecurityScanner().scan_quick()
        elif mode == "full":
            SecurityScanner().scan_deep()

    def _render_health(self) -> bool:
        """Render persisted scan health plus a fresh project environment check."""
        from src.scanner import read_latest_scan, scan_bundle_path
        from src.env_audit import collect_environment_checks

        bundle = read_latest_scan()
        if bundle is None:
            self._offer_scan()
            bundle = read_latest_scan()

        live_environment = collect_environment_checks()
        stored_checks = (bundle or {}).get("checks", [])
        checks = [c for c in stored_checks if c.get("domain") != "environment"]
        checks.extend(live_environment)

        if bundle is None:
            print("Health:\n")
            print(f"  No scan results yet ({scan_bundle_path()}).")
            print("  Run 'msp scan quick' (fast) or 'msp scan deep' (thorough) to collect them.\n")
        else:
            from datetime import datetime as _dt
            try:
                ts = _dt.fromisoformat(bundle.get("timestamp", ""))
                age_days = (_dt.now() - ts).days
                if age_days >= 7:
                    print(f"  Note: scan results are {age_days} days old — run 'msp scan quick' to refresh.\n")
                print(f"Health (scan from {ts:%Y-%m-%d %H:%M}; environment checked now):\n")
            except (ValueError, TypeError):
                print("Health (environment checked now):\n")

        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for c in checks:
            grouped.setdefault(c.get("domain", "security"), []).append(c)

        rendered = False
        health_ok = True
        for domain, heading in self._DOMAIN_HEADINGS:
            entries = grouped.get(domain)
            if not entries:
                continue
            print(f"{heading}\n")
            for c in entries:
                rendered = True
                status = c.get("status", "n/a")
                title = c.get("title", "")
                detail = c.get("detail", "")
                if status == "ok":
                    if RICH_AVAILABLE and console:
                        console.print(f"  [green]✓[/green] {title} — {detail}")
                    else:
                        print(f"  [OK] {title} — {detail}")
                elif status == "n/a":
                    if RICH_AVAILABLE and console:
                        console.print(f"  [dim]– {title} — {detail}[/dim]")
                    else:
                        print(f"  [--] {title} — {detail}")
                else:
                    color = {"high": "red", "medium": "yellow", "low": "cyan"}.get(status, "white")
                    if RICH_AVAILABLE and console:
                        console.print(f"  [{color}]{status.upper()}[/{color}] {title}")
                    else:
                        print(f"  [{status.upper()}] {title}")
                    print(f"       {detail}")
                    if c.get("fixable"):
                        if RICH_AVAILABLE and console:
                            console.print(f"  [dim]       (fix: msp doctor fix)[/dim]")
                        else:
                            print(f"       (fix: msp doctor fix)")
                    health_ok = False
            print()

        if not rendered:
            print("  Health: no checks recorded in the scan bundle.\n")
        return health_ok

    def doctor_report(self) -> Dict[str, Any]:
        """Structured doctor result with persisted scan and live env validation."""
        from src.scanner import read_latest_scan, scan_bundle_path
        from src.env_audit import collect_environment_checks

        results = self.check_all()
        dependencies = [
            {
                "name": name,
                "status": status.value,
                "required": bool(self.deps[name].get("required")),
                "description": self.deps[name].get("description", ""),
                "install_cmd": self.deps[name].get("install_cmd", ""),
            }
            for name, status in sorted(results.items())
        ]
        missing = [dep for dep in dependencies if dep["status"] != DepStatus.INSTALLED.value]
        bundle = read_latest_scan()
        environment_checks = collect_environment_checks()
        checks = [
            c for c in (bundle or {}).get("checks", [])
            if c.get("domain") != "environment"
        ] + environment_checks
        health_ok = not any(check.get("status") not in {"ok", "n/a"} for check in checks)  # same rule as _render_health
        return {
            "ok": not any(dep["required"] for dep in missing) and health_ok,
            "dependencies": dependencies,
            "missing_required": [dep["name"] for dep in missing if dep["required"]],
            "missing_optional": [dep["name"] for dep in missing if not dep["required"]],
            "environment_checks": environment_checks,
            "scan": None if bundle is None else {
                "timestamp": bundle.get("timestamp"),
                "path": str(scan_bundle_path()),
                "checks": checks,
            },
        }

    def doctor(self, verbose: bool = False, json_output: bool = False) -> bool:
        """Run dependency check and show health from persisted scan results."""
        if json_output:
            report = self.doctor_report()
            print(json.dumps(report, indent=2, default=str))
            return bool(report["ok"])
        print("Running msp doctor...\n")
        results = self.check_all()
        total = len(results)
        n_required = sum(1 for dep in self.deps.values() if dep.get("required"))

        issues = []
        for name, status in results.items():
            if status != DepStatus.INSTALLED:
                dep = self.deps[name]
                if dep.get("required"):
                    issues.append((name, "required", dep))

        print("Dependencies:\n")
        if issues:
            for name, req_type, dep in issues:
                print(f"  - {name}: {dep.get('description', '')}")
                print(f"    Install: {dep.get('install_cmd', 'N/A')}\n")
        elif total == 0:
            print("  No dependencies defined — check skipped.\n")
        else:
            missing_optional = [name for name, status in results.items()
                                if status != DepStatus.INSTALLED
                                and not self.deps[name].get("required")]
            line = f"  All {n_required} required dependencies installed (checked {total})."
            if RICH_AVAILABLE and console:
                console.print(f"  [green]✓[/green] {line.strip()}")
            else:
                print(f"  [OK] {line.strip()}")
            if missing_optional:
                opt = f"  Optional, not installed ({len(missing_optional)}): {', '.join(missing_optional)}"
                (console.print if RICH_AVAILABLE and console else print)(opt)
            print()

        health_ok = self._render_health()

        if issues and not verbose:
            print("Run 'msp doctor --fix' to install missing dependencies.")

        return len(issues) == 0 and health_ok

    def fix(self) -> bool:
        """Install missing required dependencies."""
        print("Installing missing required dependencies...\n")
        results = self.install_required()

        all_success = True
        for name, success, msg in results:
            status = "✓" if success else "✗"
            print(f"{status} {name}: {msg}")
            if not success:
                all_success = False

        return all_success


def _print_fix_group(heading: str, results: List[tuple]) -> None:
    print(f"\n{heading}:")
    for name, success, msg in results:
        mark = "–" if success is None else "✓" if success else "✗"  # None: needs you, not a failure
        print(f"  {mark} {name}: {msg}")


def apply_doctor_fixes(dry_run: bool = False, json_output: bool = False) -> bool:
    """Apply every `msp doctor fix` fixer: zsh, protected-file permissions, iTerm2.

    Callers are responsible for approval (see main.doctor_fix_gate).
    Returns True when no fix failed.
    """
    from src.iterm2_audit import fix_iterm2_issues
    from src.scanner import fix_permission_issues
    from src.tune import Tuner

    shell_results = Tuner().fix(dry_run=dry_run, json_output=json_output)
    ok = not any(r.get("status") == "failed" for r in shell_results)
    groups = [
        ("Protected-file permissions", fix_permission_issues(dry=dry_run)),
        ("iTerm2 preferences", fix_iterm2_issues(dry=dry_run)),
    ]
    applied = False
    for heading, results in groups:
        if not results:
            continue
        ok = ok and all(s is not False for _, s, _ in results)
        applied = applied or any(s for _, s, _ in results)
        if not json_output:
            _print_fix_group(heading, results)
            if heading.startswith("iTerm2") and not dry_run and any(s for _, s, _ in results):
                print("  Restart iTerm2 for these to take effect.")
    if applied and not dry_run and not json_output:
        print("\nRe-run 'msp scan quick' to refresh results.")
    return ok


def interactive_menu(manager: DependencyManager, json_output: bool = False):
    """Interactive menu for dependency manager."""
    if not cmd_interactive_menu:
        manager.status_table(json_output=json_output)
        return

    sort_options = ["name", "status", "required"]
    current_sort = "name"

    while True:
        action = cmd_interactive_menu([
            {"name": "📊  Show all dependency status", "value": "status"},
            {"name": "🩺  Run doctor (health & shell checks)", "value": "doctor"},
            {"name": "🔍  Check a specific package", "value": "check"},
            {"name": "📦  Install a package", "value": "install"},
            {"name": "🔧  Install missing required dependencies", "value": "fix"},
            {"name": "⚡  Doctor fix (shell, file-permission and iTerm2 auto-fixes)", "value": "doctor_fix"},
            {"name": "🚀  Install all missing packages", "value": "install-all"},
            {"name": f"🔄  Change sort order (current: {current_sort})", "value": "sort"},
            {"name": "❌  Exit", "value": "exit"},
        ], title="=== Dependency Manager & System Doctor ===")

        if not action or action == "exit":
            break

        if action == "sort":
            sort_items = [(o, o + (" *" if o == current_sort else ""), None) for o in sort_options]
            sort_val = interactive_select(sort_items, title="Sort options")
            if sort_val:
                current_sort = sort_val[0]
                print(f"Sort set to: {current_sort}")
            continue

        if action == "status":
            manager.status_table(json_output=json_output, sort_by=current_sort)
        elif action == "doctor":
            manager.doctor()
        elif action == "check":
            name = input("Package name: ").strip()
            if name:
                status = manager.check_dep(name)
                print(f"{name}: {status.value}")
            else:
                print("Package name required")
        elif action == "install":
            name = input("Package name: ").strip()
            if name:
                success, msg = manager.install_dep(name)
                print(msg)
            else:
                print("Package name required")
        elif action == "fix":
            manager.fix()
        elif action == "doctor_fix":
            apply_doctor_fixes(dry_run=False, json_output=json_output)
        elif action == "install-all":
            results = manager.install_all()
            for name, success, msg in results:
                print(f"{'✓' if success else '✗'} {name}: {msg}")

        pause_for_enter()


def main():
    import argparse
    parser = argparse.ArgumentParser(description="msp Dependency Manager & Doctor")
    parser.add_argument("action", nargs="?", choices=["status", "doctor", "check", "install", "fix", "install-all", ""], help="Action to perform (omit for interactive mode)")
    parser.add_argument("package", nargs="?", help="Package name for check/install")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument("--fix", action="store_true", help="Auto-fix issues")
    parser.add_argument("--install", metavar="PKG", help="Install specific package")
    parser.add_argument("--check", metavar="PKG", help="Check specific package")
    parser.add_argument("--sort", choices=["name", "status", "required"], help="Sort by: name, status, required")
    setup_completion(parser)
    args = parser.parse_args()

    manager = DependencyManager()

    if not args.action or args.action == "":
        if sys.stdin.isatty():
            interactive_menu(manager, args.json)
        else:
            manager.status_table(json_output=args.json, sort_by=args.sort or "name")
        return

    if args.action == "doctor":
        manager.doctor(json_output=args.json)
        return

    if args.check or args.action == "check":
        pkg = args.check or args.package or ""
        if pkg:
            status = manager.check_dep(pkg)
            if args.json:
                print(json.dumps({"package": pkg, "status": status.value}))
            else:
                print(f"{pkg}: {status.value}")
            sys.exit(0 if status == DepStatus.INSTALLED else 1)

    if args.install or args.action == "install":
        pkg = args.install or args.package or ""
        if pkg:
            success, msg = manager.install_dep(pkg)
            print(msg)
            sys.exit(0 if success else 1)

    if args.fix or args.action == "fix":
        manager.fix()
    elif args.action == "install-all":
        manager.install_all()
    else:
        manager.status_table(json_output=args.json, sort_by=args.sort or "name")


if __name__ == "__main__":
    main()
